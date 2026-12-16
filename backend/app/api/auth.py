"""
Authentication router: registration and its policy, sign-in, activation,
and current-user retrieval.
"""

import hashlib
import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
import jwt
from passlib.context import CryptContext
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import SystemSetting, User, UserRole
from app.schemas.user import ActivateRequest, Token, UserCreate, UserLogin, UserResponse
from app.api.deps import (
    create_access_token,
    decode_token,
    find_user_by_email,
    get_current_active_user,
    normalize_email,
    oauth2_scheme,
    require_admin,
)
from app.api.sso import require_login_mfa
from app.services.infra import login_lockout
from app.services.infra.password_policy import assert_strong_password
from app.services.infra.rate_limit import limiter
from app.services.infra.secret_box import decrypt_value, encrypt_value
from app.services.infra.token_revocation import revoke_jti

router = APIRouter()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# A bcrypt hash of a throwaway string. A sign-in for an address with no
# account, or with no usable password, is checked against it, so it takes as
# long as a real check and the response time doesn't say which addresses
# exist.
_DUMMY_HASH = "$2b$12$XhnTp4l.houLfS32BRbZnu1L9ufOnt/ZvykoR4tIfUVAEmZUN0Gpy"


def _hash_password(password: str) -> str:
    return pwd_context.hash(password)


def _verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """False for a wrong password and for a hash passlib can't read.

    SSO-only and pending accounts hold a placeholder (``!sso-only!``,
    ``!pending-activation!``). passlib raises on those, which became a 500
    that told an attacker which accounts were SSO-only or pending (X-048).
    """
    try:
        return pwd_context.verify(plain_password, hashed_password)
    except (ValueError, TypeError):
        pwd_context.verify(plain_password, _DUMMY_HASH)
        return False


def password_changed_now(user: User) -> datetime:
    """Record a new password on ``user``. Sessions issued before this second
    stop working (X-011), and the address's failed sign-ins are forgotten."""
    now = datetime.now(timezone.utc)
    user.password_changed_at = now
    login_lockout.clear(user.email)
    return now


# ─── Registration policy (X-015) ────────────────────────────────────────

_REG_OPEN_KEY = "auth.registration_open"
_REG_ROLE_KEY = "auth.registration_role"
SELF_REGISTRATION_ROLES = ("viewer", "analyst")
DEFAULT_SELF_REGISTRATION_ROLE = "viewer"


async def _read_setting(db: AsyncSession, key: str):
    row = await db.get(SystemSetting, key)
    if row is None or row.value_encrypted is None:
        return None
    return decrypt_value(row.value_encrypted)


async def _write_setting(db: AsyncSession, key: str, value, user_id) -> None:
    row = await db.get(SystemSetting, key)
    if row is None:
        db.add(SystemSetting(key=key, value_encrypted=encrypt_value(value), updated_by=user_id))
    else:
        row.value_encrypted = encrypt_value(value)
        row.updated_by = user_id


async def _first_admin_needed(db: AsyncSession) -> bool:
    """True on a new install: no account yet, apart from the seeded demo
    visitor. A public demo never hands out admin this way."""
    if settings.DEMO_MODE:
        return False
    count = (
        await db.execute(
            select(func.count()).select_from(User)
            .where(func.lower(User.email) != normalize_email(settings.DEMO_USER_EMAIL))
        )
    ).scalar() or 0
    return count == 0


async def registration_state(db: AsyncSession) -> dict:
    """Who may self-register, and as what.

    ``ALLOW_REGISTRATION`` in the environment decides when set. Otherwise a
    new install is open for its first account, which becomes admin, and
    after that the admin's switch decides, closed until an admin opens it.
    """
    first_admin = await _first_admin_needed(db)
    stored_open = await _read_setting(db, _REG_OPEN_KEY)
    if settings.ALLOW_REGISTRATION is not None:
        is_open = bool(settings.ALLOW_REGISTRATION)
    elif first_admin:
        is_open = True
    else:
        is_open = bool(stored_open)
    role = await _read_setting(db, _REG_ROLE_KEY)
    if role not in SELF_REGISTRATION_ROLES:
        role = DEFAULT_SELF_REGISTRATION_ROLE
    from app.api.password_reset import email_configured

    return {
        "registration_open": is_open,
        "needs_first_admin": first_admin and is_open,
        "locked_by_env": settings.ALLOW_REGISTRATION is not None,
        "default_role": role,
        "email_enabled": email_configured(),
    }


class RegistrationSettings(BaseModel):
    registration_open: bool | None = Field(
        default=None, description="Let anyone who can reach the server create an account"
    )
    default_role: str | None = Field(
        default=None, pattern="^(viewer|analyst)$", description="Role a self-registered account gets"
    )


@router.get("/registration")
async def get_registration(db: AsyncSession = Depends(get_db)):
    """Public. Tells the sign-in and register pages what to offer: whether
    registration is open, whether the install still needs its first admin,
    and whether the server can send email (for password reset)."""
    return await registration_state(db)


@router.put("/registration")
async def update_registration(
    body: RegistrationSettings,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Admin only. Open or close self-registration and pick the role new
    accounts get. ``registration_open`` is refused while the
    ALLOW_REGISTRATION environment variable is set."""
    if body.registration_open is not None:
        if settings.ALLOW_REGISTRATION is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The server's ALLOW_REGISTRATION setting controls registration. "
                "Change it there.",
            )
        await _write_setting(db, _REG_OPEN_KEY, bool(body.registration_open), admin.id)
    if body.default_role is not None:
        await _write_setting(db, _REG_ROLE_KEY, body.default_role, admin.id)
    await db.commit()
    return await registration_state(db)


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def register(
    request: Request,
    body: UserCreate,
    db: AsyncSession = Depends(get_db),
):
    """Register a new user account, when registration is open.

    The first account on a new install becomes ``admin``, so the operator
    doesn't need a manual SQL UPDATE. Later accounts get the role an admin
    chose for self-registration (``viewer`` unless changed). Whether this
    route is open at all is ``registration_state`` above.
    """
    # Two first visitors must not both become admin: on Postgres, the count
    # and the insert run under one transaction-level lock.
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(text("SELECT pg_advisory_xact_lock(724163001)"))

    state = await registration_state(db)
    if not state["registration_open"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is closed on this server. Ask an admin for an invitation.",
        )

    email = normalize_email(body.email)
    # Enforce the shared password policy (length + complexity +
    # common-password blocklist) before anything else.
    assert_strong_password(body.password, hint_fields=(email, body.full_name))

    if await find_user_by_email(db, email) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    first_admin = await _first_admin_needed(db)
    user = User(
        email=email,
        password_hash=_hash_password(body.password),
        full_name=body.full_name.strip(),
        role=UserRole.admin if first_admin else UserRole(state["default_role"]),
        # Nobody has checked a self-registered address yet. SSO won't link
        # an IdP identity to it until it is verified (X-010, X-014). The
        # operator who sets up the install is trusted with theirs.
        email_verified=first_admin,
    )

    db.add(user)
    await db.commit()
    await db.refresh(user)

    return user


@router.post("/activate", response_model=Token)
@limiter.limit("5/minute")
async def activate(
    request: Request,
    body: ActivateRequest,
    db: AsyncSession = Depends(get_db),
):
    """Activate a pending account via a single-use, expiring token.

    Created by the bootstrap-admin-from-env flow (or any operator who sets a
    user's activation_token_hash). Validates the token, enforces the password
    policy, sets the password, marks the user active + verified, burns the
    token, and returns a JWT so the SPA can sign the user straight in.
    """
    token_hash = hashlib.sha256(body.token.encode()).hexdigest()
    result = await db.execute(
        select(User).where(User.activation_token_hash == token_hash)
    )
    user = result.scalar_one_or_none()

    invalid = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid or expired activation link.",
    )
    # Lookup is by hash; the constant-time compare is defense-in-depth.
    if user is None or not user.activation_token_hash or not hmac.compare_digest(
        user.activation_token_hash, token_hash
    ):
        raise invalid

    expires = user.activation_token_expires_at
    if expires is None:
        raise invalid
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        raise invalid

    assert_strong_password(body.password, hint_fields=(user.email, user.full_name))

    user.password_hash = _hash_password(body.password)
    user.is_active = True
    user.email_verified = True
    user.activation_token_hash = None  # single-use
    user.activation_token_expires_at = None
    password_changed_now(user)
    await db.commit()

    return Token(access_token=create_access_token({"sub": str(user.id)}))


async def _sign_in(db: AsyncSession, email: str, password: str, mfa_code: str | None) -> Token:
    """The checks both password sign-in routes share.

    1. The address's lockout (X-016): too many failures in a row and it
       must wait, whatever the password.
    2. The password. A missing account or a placeholder hash costs the same
       bcrypt check as a real one and gives the same 401 (X-048).
    3. The account is active.
    4. MFA, when the account has it. A wrong code counts as a failure.
    """
    wait = login_lockout.seconds_locked(email)
    if wait:
        minutes = max(1, (wait + 59) // 60)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed sign-ins for this account. Try again in "
            f"{minutes} minute{'s' if minutes != 1 else ''}.",
            headers={"Retry-After": str(wait)},
        )

    user = await find_user_by_email(db, email)
    if user is None:
        _verify_password(password, _DUMMY_HASH)
        ok = False
    else:
        ok = _verify_password(password, user.password_hash)
    if not ok:
        login_lockout.record_failure(email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is deactivated",
        )

    try:
        await require_login_mfa(db, user, mfa_code)
    except HTTPException as e:
        if e.detail == "Invalid MFA code":
            login_lockout.record_failure(email)
        raise

    login_lockout.clear(email)
    return Token(access_token=create_access_token(data={"sub": str(user.id)}), token_type="bearer")


@router.post("/login", response_model=Token)
@limiter.limit("10/minute")
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    """
    Authenticate a user and return a JWT access token.

    Accepts the standard OAuth2 password form (username field contains the email).
    If the user has MFA enabled, the TOTP code must be passed as the ``scope``
    field of the form (this is how fastapi.security's OAuth2PasswordRequestForm
    exposes arbitrary side-channel data without breaking the OAuth2 flow).
    """
    return await _sign_in(
        db, form_data.username, form_data.password,
        form_data.scopes[0] if form_data.scopes else None,
    )


@router.post("/login/json", response_model=Token)
@limiter.limit("10/minute")
async def login_json(
    request: Request,
    body: UserLogin,
    db: AsyncSession = Depends(get_db),
):
    """
    Authenticate a user using a JSON body with email and password.
    Returns a JWT access token. Rate-limited to match the form-based
    /login endpoint — otherwise this alternate path was a trivial
    brute-force bypass. A user with MFA sends the TOTP code as
    ``mfa_code``; the same check as /login applies.
    """
    return await _sign_in(db, body.email, body.password, body.mfa_code)


@router.get("/me", response_model=UserResponse)
async def read_current_user(
    current_user: User = Depends(get_current_active_user),
):
    """Return the currently authenticated user's profile."""
    return current_user


@router.post("/demo", response_model=Token)
@limiter.limit("30/minute")
async def demo_login(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Issue a JWT for the demo user without credentials.

    Only enabled when ``settings.DEMO_MODE`` is true — returns 404
    otherwise so normal deployments don't expose an unauthenticated
    token factory. The write-guard middleware makes sure the returned
    token can only hit read endpoints + the analytics allowlist, so
    anonymous visitors can't mutate anything the seeder restored.
    """
    if not settings.DEMO_MODE:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Demo mode is not enabled on this deployment.",
        )

    result = await db.execute(
        select(User).where(User.email == settings.DEMO_USER_EMAIL)
    )
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Demo user has not been provisioned yet. Try again shortly.",
        )

    access_token = create_access_token(data={"sub": str(user.id)})
    return Token(access_token=access_token, token_type="bearer")


@router.post("/logout", status_code=status.HTTP_200_OK)
@limiter.limit("60/minute")
async def logout(
    request: Request,
    token: str = Depends(oauth2_scheme),
):
    """Revoke the caller's current JWT by adding its jti to the
    Redis blocklist. Subsequent requests that present the same token
    will be rejected with 401 by ``get_current_user``.

    The blocklist entry auto-expires in Redis at the token's original
    ``exp`` so the keyspace never grows unboundedly. This turns a
    24-hour access token from "valid until expiry regardless" into
    "valid until logout OR expiry", closing the window where a
    compromised token stayed usable after an obvious incident.
    """
    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        # Don't leak whether the token was valid — callers only need
        # to know their session is gone as of this call.
        return {"detail": "Logged out"}

    jti = payload.get("jti")
    exp = payload.get("exp")
    if jti and exp:
        remaining = int(exp) - int(datetime.now(timezone.utc).timestamp())
        if remaining > 0:
            revoke_jti(jti, remaining)
    return {"detail": "Logged out"}
