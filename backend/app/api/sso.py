"""Optional OIDC SSO + TOTP MFA endpoints.

Both features are gated behind configuration — FlowMiner ships with
them disabled, and the endpoints return 503 until an administrator
configures a provider. This keeps the OSS surface simple while giving
enterprise deployers a first-class path to SSO.

SSO flow (authorization code with PKCE):
    GET /auth/sso/login          → authorization URL; sets a short-lived
                                   cookie with the state and PKCE verifier
    POST /auth/sso/callback      → checks the state against the cookie,
                                   exchanges the code, issues a FlowMiner JWT

Who signs in as whom (X-010):
  - An account linked to the IdP identity (issuer + subject) signs in.
  - Otherwise the IdP must say the email is verified. A local account with
    that address is linked only if its own address was verified, so an
    address someone registered without proving it can't be taken over,
    and can't take over the real owner either.
  - A new identity gets an account only when its domain is in
    OIDC_ALLOWED_DOMAINS, or self-registration is open. It gets
    OIDC_DEFAULT_ROLE (viewer unless set to analyst).
  - Deactivated accounts are refused.

MFA flow (TOTP):
    POST /auth/mfa/enroll        → returns provisioning URI, QR code and secret
    POST /auth/mfa/verify        → enables MFA if code is valid
    POST /auth/mfa/disable       → removes MFA secret
    (login endpoint in auth.py asks for TOTP if the user has a secret)
    These need a signed-in session; an API key can't change MFA.
"""

from __future__ import annotations

import base64
import hmac
import os
import secrets
import struct
import time
from hashlib import sha1, sha256
from urllib.parse import quote, urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    create_access_token,
    decode_token,
    encode_token,
    find_user_by_email,
    get_session_user,
    normalize_email,
)
from app.config import settings
from app.database import get_db
from app.models import User, UserRole
from app.services.infra.rate_limit import limiter

router = APIRouter()


# ─── SSO configuration ────────────────────────────────────────────────────
# Administrators set these via environment variables. If either is empty,
# every SSO endpoint returns 503.
OIDC_CLIENT_ID = os.getenv("OIDC_CLIENT_ID", "")
OIDC_CLIENT_SECRET = os.getenv("OIDC_CLIENT_SECRET", "")
OIDC_DISCOVERY_URL = os.getenv("OIDC_DISCOVERY_URL", "")
OIDC_REDIRECT_URI = os.getenv("OIDC_REDIRECT_URI", "")
SSO_ENABLED = bool(OIDC_CLIENT_ID and OIDC_DISCOVERY_URL and OIDC_REDIRECT_URI)
# Comma-separated email domains whose IdP users may get a new account on
# first sign-in, e.g. "example.com,example.org". Empty: only while
# self-registration is open.
OIDC_ALLOWED_DOMAINS = [
    d.strip().lower().lstrip("@") for d in os.getenv("OIDC_ALLOWED_DOMAINS", "").split(",") if d.strip()
]
# Role for accounts created by SSO: viewer (default) or analyst.
OIDC_DEFAULT_ROLE = os.getenv("OIDC_DEFAULT_ROLE", "viewer").strip().lower()

SSO_COOKIE = "flowminer_sso"
SSO_COOKIE_PATH = "/api/v1/auth/sso"
SSO_STATE_TTL_SECONDS = 600


def _require_sso_configured():
    if not SSO_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SSO is not configured on this FlowMiner instance",
        )


def _sso_refused(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


@router.get("/sso/status")
async def sso_status():
    """Public endpoint so the login page can show/hide the SSO button."""
    return {"enabled": SSO_ENABLED, "provider": OIDC_DISCOVERY_URL if SSO_ENABLED else None}


def _pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=")


@router.get("/sso/login")
async def sso_login(request: Request, response: Response):
    """Start the OIDC authorization-code flow. Returns a URL the client
    should redirect the user to.

    The state and the PKCE verifier go into a signed, HttpOnly cookie for
    this browser. The callback accepts only the state that cookie holds, so
    a sign-in can't be finished in a browser that didn't start it (login
    CSRF), and an intercepted code is useless without the verifier.
    """
    _require_sso_configured()
    try:
        import httpx

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(OIDC_DISCOVERY_URL)
            resp.raise_for_status()
            meta = resp.json()
    except Exception:
        raise HTTPException(status_code=502, detail="The identity provider didn't answer. Try again.")

    authorization_endpoint = meta.get("authorization_endpoint")
    if not authorization_endpoint:
        raise HTTPException(status_code=502, detail="OIDC provider missing authorization_endpoint")

    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    params = {
        "client_id": OIDC_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": OIDC_REDIRECT_URI,
        "scope": "openid email profile",
        "state": state,
        "code_challenge": _pkce_challenge(verifier),
        "code_challenge_method": "S256",
    }
    cookie = encode_token({
        "type": "sso_state",
        "state": state,
        "verifier": verifier,
        "exp": int(time.time()) + SSO_STATE_TTL_SECONDS,
    })
    response.set_cookie(
        SSO_COOKIE, cookie, max_age=SSO_STATE_TTL_SECONDS, httponly=True, samesite="lax",
        secure=request.url.scheme == "https", path=SSO_COOKIE_PATH,
    )
    return {
        "authorization_url": f"{authorization_endpoint}?{urlencode(params)}",
        "state": state,
    }


class SSOCallback(BaseModel):
    code: str
    state: str | None = None


def _pending_sso(request: Request, state: str | None) -> dict:
    """The state cookie set by /sso/login, if it matches ``state``."""
    raw = request.cookies.get(SSO_COOKIE)
    if not raw or not state:
        raise _sso_refused("This sign-in didn't start here or took too long. Start again.")
    try:
        pending = decode_token(raw)
    except jwt.PyJWTError:
        raise _sso_refused("This sign-in didn't start here or took too long. Start again.")
    if pending.get("type") != "sso_state" or not hmac.compare_digest(
        str(pending.get("state") or ""), state
    ):
        raise _sso_refused("This sign-in didn't start here or took too long. Start again.")
    return pending


def _claim_true(value) -> bool:
    return value is True or (isinstance(value, str) and value.lower() == "true")


async def _resolve_sso_user(db: AsyncSession, issuer: str, userinfo: dict) -> User:
    subject = str(userinfo.get("sub") or "").strip()
    if not subject:
        raise HTTPException(status_code=400, detail="The identity provider sent no subject id")

    linked = (
        await db.execute(select(User).where(User.sso_issuer == issuer, User.sso_subject == subject))
    ).scalar_one_or_none()
    if linked is not None:
        return linked

    email = normalize_email(userinfo.get("email"))
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="The identity provider sent no email address")
    if not _claim_true(userinfo.get("email_verified")):
        raise _sso_refused("Your identity provider hasn't verified this email address.")
    domain = email.rsplit("@", 1)[1]
    domain_allowed = domain in OIDC_ALLOWED_DOMAINS
    if OIDC_ALLOWED_DOMAINS and not domain_allowed:
        raise _sso_refused("Accounts from this email domain can't sign in here.")

    user = await find_user_by_email(db, email)
    if user is not None:
        if user.sso_subject:
            raise _sso_refused("This account is linked to a different single sign-on identity.")
        if not user.email_verified:
            raise _sso_refused(
                "An account with this email exists but its address was never verified. "
                "Ask an admin to verify it, or sign in with your password."
            )
        user.sso_issuer, user.sso_subject = issuer, subject
        await db.commit()
        return user

    from app.api.auth import registration_state

    if not domain_allowed and not (await registration_state(db))["registration_open"]:
        raise _sso_refused("You don't have an account here. Ask an admin for an invitation.")
    role = UserRole.analyst if OIDC_DEFAULT_ROLE == "analyst" else UserRole.viewer
    user = User(
        email=email,
        password_hash="!sso-only!",  # password disabled for SSO users
        full_name=userinfo.get("name") or email.split("@")[0],
        role=role,
        is_active=True,
        email_verified=True,
        sso_issuer=issuer,
        sso_subject=subject,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/sso/callback")
async def sso_callback(
    body: SSOCallback,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """Check the state, exchange the authorization code (with the PKCE
    verifier) for tokens, resolve the user as described at the top of this
    module, and issue a FlowMiner JWT."""
    _require_sso_configured()
    pending = _pending_sso(request, body.state)
    response.delete_cookie(SSO_COOKIE, path=SSO_COOKIE_PATH)
    try:
        import httpx

        async with httpx.AsyncClient(timeout=10.0) as client:
            meta = (await client.get(OIDC_DISCOVERY_URL)).json()
            token_endpoint = meta["token_endpoint"]
            userinfo_endpoint = meta["userinfo_endpoint"]

            token_resp = await client.post(
                token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": body.code,
                    "redirect_uri": OIDC_REDIRECT_URI,
                    "client_id": OIDC_CLIENT_ID,
                    "client_secret": OIDC_CLIENT_SECRET,
                    "code_verifier": pending.get("verifier") or "",
                },
            )
            token_resp.raise_for_status()
            oidc_tokens = token_resp.json()

            userinfo_resp = await client.get(
                userinfo_endpoint,
                headers={"Authorization": f"Bearer {oidc_tokens['access_token']}"},
            )
            userinfo_resp.raise_for_status()
            userinfo = userinfo_resp.json()
    except Exception:
        raise HTTPException(status_code=502, detail="Sign-in with the identity provider failed. Try again.")

    issuer = str(meta.get("issuer") or OIDC_DISCOVERY_URL)
    user = await _resolve_sso_user(db, issuer, userinfo)
    if not user.is_active:
        raise _sso_refused("User account is deactivated")

    token = create_access_token({"sub": str(user.id)})
    return {"access_token": token, "token_type": "bearer", "user_id": str(user.id)}


# ─── TOTP MFA (RFC 6238) ──────────────────────────────────────────────────
# We implement TOTP inline rather than pulling in pyotp — it's ~30 lines and
# lets us avoid a runtime dep. The secret is stored on the User record in
# a new `mfa_secret` column (nullable; MFA is optional per user).


def _b32_secret(length: int = 20) -> str:
    return base64.b32encode(os.urandom(length)).decode("ascii").rstrip("=")


def _totp_code(secret_b32: str, at: int | None = None, step: int = 30, digits: int = 6) -> str:
    if at is None:
        at = int(time.time())
    counter = at // step
    # Pad and decode the base32 secret back to raw bytes.
    secret = secret_b32 + "=" * ((8 - len(secret_b32) % 8) % 8)
    key = base64.b32decode(secret, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits)


def _provisioning_uri(email: str, secret: str, issuer: str = "FlowMiner") -> str:
    label = quote(f"{issuer}:{email}", safe=":@")
    params = {"secret": secret, "issuer": issuer, "algorithm": "SHA1", "digits": "6", "period": "30"}
    return f"otpauth://totp/{label}?{urlencode(params)}"


TOTP_STEP = 30


def _matching_step(secret_b32: str, code: str) -> int | None:
    """The 30-second step whose code equals ``code``: the current step or,
    for clock skew, the one before. None when neither matches."""
    code = (code or "").strip()
    if not secret_b32 or not code:
        return None
    now_step = int(time.time()) // TOTP_STEP
    for step in (now_step, now_step - 1):
        if hmac.compare_digest(_totp_code(secret_b32, at=step * TOTP_STEP).encode(), code.encode()):
            return step
    return None


async def consume_totp(db: AsyncSession, user: User, code: str | None) -> bool:
    """Check ``code`` against the user's secret and use it up.

    A code is good for one sign-in or one MFA change. The step it belongs to
    is stored in ``mfa_last_step`` with a conditional UPDATE, so a code that
    was already used (or a race between two requests with the same code)
    fails: X-008 found codes could be replayed inside their 60 s window.
    """
    step = _matching_step(user.mfa_secret or "", code or "")
    if step is None:
        return False
    result = await db.execute(
        update(User)
        .where(User.id == user.id)
        .where(or_(User.mfa_last_step.is_(None), User.mfa_last_step < step))
        .values(mfa_last_step=step)
        .execution_options(synchronize_session="fetch")
    )
    await db.commit()
    return result.rowcount == 1


async def require_login_mfa(db: AsyncSession, user: User, code: str | None) -> None:
    """The one MFA gate for every password login route (/login and
    /login/json). A user with a TOTP secret must send a fresh code."""
    if not user.mfa_secret:
        return
    if not (code or "").strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="MFA code required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not await consume_totp(db, user, code):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid MFA code",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def _require_mfa_proof(
    db: AsyncSession, user: User, code: str | None, password: str | None
) -> None:
    """Before MFA is removed or replaced, the caller proves they are the
    account holder and not just the holder of a stolen session: a current
    code for the existing secret, or the account password."""
    if not (code or "").strip() and not password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Send the current MFA code or your password",
        )
    if code and await consume_totp(db, user, code):
        return
    if password:
        from app.api.auth import _verify_password

        # False for the placeholder hash SSO-only accounts hold.
        if _verify_password(password, user.password_hash):
            return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid MFA code or password")


class MFAEnrollResponse(BaseModel):
    secret: str
    provisioning_uri: str
    # The provisioning URI as a QR code, an SVG data URI for an <img> tag.
    qr_svg: str | None = None


def _qr_data_uri(text: str) -> str | None:
    try:
        import segno
    except ImportError:  # the UI falls back to the secret for manual entry
        return None
    return segno.make(text, error="m").svg_data_uri(scale=4, border=2)


class MFAVerifyRequest(BaseModel):
    secret: str
    code: str
    # Needed only when MFA is already on (re-enrolment): proof for the
    # existing secret, either a current code or the password.
    current_code: str | None = None
    password: str | None = None


class MFADisableRequest(BaseModel):
    code: str | None = None
    password: str | None = None


@router.post("/mfa/enroll", response_model=MFAEnrollResponse)
async def mfa_enroll(
    current_user: User = Depends(get_session_user),
):
    """Generate a fresh TOTP secret for the current user. The client shows
    the QR code to the user (via the provisioning URI) and calls /mfa/verify
    to finalize enrollment. Nothing is stored until verify succeeds."""
    secret = _b32_secret()
    uri = _provisioning_uri(current_user.email, secret)
    return MFAEnrollResponse(secret=secret, provisioning_uri=uri, qr_svg=_qr_data_uri(uri))


@router.post("/mfa/verify")
@limiter.limit("10/minute")
async def mfa_verify(
    request: Request,
    body: MFAVerifyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_session_user),
):
    """Confirm the user can produce the current TOTP code, then persist the
    secret on the User row. After this call, both password login routes
    require a valid TOTP for this user on every sign-in.

    Replacing an existing secret needs proof for the old one (``current_code``
    or ``password``), or a stolen session could swap in the attacker's secret.
    """
    if current_user.mfa_secret:
        await _require_mfa_proof(db, current_user, body.current_code, body.password)
    step = _matching_step(body.secret, body.code)
    if step is None:
        raise HTTPException(status_code=400, detail="Invalid TOTP code")

    current_user.mfa_secret = body.secret
    # The enrolment code counts as used, so it can't also sign in.
    current_user.mfa_last_step = step
    await db.commit()
    return {"status": "verified", "mfa_enabled": True}


@router.post("/mfa/disable")
@limiter.limit("10/minute")
async def mfa_disable(
    request: Request,
    body: MFADisableRequest | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_session_user),
):
    """Clear the stored MFA secret. Needs a current code or the password."""
    if not current_user.mfa_secret:
        return {"status": "disabled"}
    body = body or MFADisableRequest()
    await _require_mfa_proof(db, current_user, body.code, body.password)
    current_user.mfa_secret = None
    current_user.mfa_last_step = None
    await db.commit()
    return {"status": "disabled"}
