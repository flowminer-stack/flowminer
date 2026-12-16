"""Password reset + email verification flows.

Both flows follow the same pattern: issue a short-lived JWT with a
specific ``type`` claim (``reset`` or ``verify``), email a link carrying it,
and accept the token back at a second endpoint. ``get_current_user``
refuses any token with a ``type`` claim, so neither can authenticate API
calls.

A reset token carries a fingerprint of the password hash it was issued
against. Using it changes the hash, so the same link can't be used twice,
and any other password change also kills links issued before it (X-011).
A verify token carries the address it was sent to, so it can't verify an
address the account switched to later.

Mail goes out after the response is sent, so the response time doesn't
depend on whether the address has an account (X-049). If SMTP isn't
configured the link is only logged, and only in development.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import decode_token, encode_token, find_user_by_email
from app.config import settings
from app.database import get_db
from app.models import User
from app.services.infra.password_policy import assert_strong_password
from app.services.infra.rate_limit import limiter

logger = logging.getLogger(__name__)

router = APIRouter()

RESET_TTL_MINUTES = 60
VERIFY_TTL_MINUTES = 60 * 24  # 24 hours
ADMIN_RESET_TTL_MINUTES = 60 * 24  # a link an admin passes on by hand


def _password_fingerprint(password_hash: str | None) -> str:
    return hashlib.sha256((password_hash or "").encode()).hexdigest()[:32]


def _issue_token(sub: str, kind: str, ttl_minutes: int, **claims) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": sub,
        "type": kind,
        "exp": now + timedelta(minutes=ttl_minutes),
        "iat": now,
        **claims,
    }
    return encode_token(payload)


def issue_reset_token(user: User, ttl_minutes: int = RESET_TTL_MINUTES) -> str:
    """A reset token that works until it is used or the password changes."""
    return _issue_token(str(user.id), "reset", ttl_minutes, pwh=_password_fingerprint(user.password_hash))


def issue_verify_token(user: User) -> str:
    return _issue_token(str(user.id), "verify", VERIFY_TTL_MINUTES, email=user.email)


def _decode_token(token: str, expected_kind: str) -> dict:
    try:
        payload = decode_token(token)
    except jwt.PyJWTError as e:
        raise HTTPException(status_code=400, detail="This link is invalid or has expired.") from e
    if payload.get("type") != expected_kind:
        raise HTTPException(status_code=400, detail="This link is invalid or has expired.")
    if not payload.get("sub"):
        raise HTTPException(status_code=400, detail="This link is invalid or has expired.")
    return payload


async def _user_from_token(db: AsyncSession, payload: dict) -> User:
    from uuid import UUID

    try:
        user_id = UUID(str(payload["sub"]))
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=400, detail="This link is invalid or has expired.") from e
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=400, detail="This link is invalid or has expired.")
    return user


def email_configured() -> bool:
    """True when the server can send mail (SMTP_HOST set, or a login for a
    local relay)."""
    return not (settings.SMTP_HOST in ("", "localhost") and not settings.SMTP_USER)


def app_link(path: str) -> str:
    """An absolute link into the web UI when FLOWMINER_PUBLIC_URL is set,
    otherwise the path. The UI turns a path into a full link itself."""
    base = (settings.PUBLIC_URL or "").rstrip("/")
    return f"{base}{path}" if base else path


def reset_link(token: str) -> str:
    return app_link(f"/reset-password?token={quote(token)}")


def _send_email(to: str, subject: str, body: str) -> bool:
    """Send one message. Returns True on success, False otherwise."""
    if not email_configured():
        return False
    try:
        import smtplib
        from email.message import EmailMessage

        msg = EmailMessage()
        msg["From"] = settings.SMTP_FROM
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body)

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
            smtp.starttls()
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASS)
            smtp.send_message(msg)
        return True
    except Exception as e:
        logger.warning("SMTP send failed: %s", e)
        return False


def send_email(to: str, subject: str, body: str) -> bool:
    """Public name for other auth routes (invitations)."""
    return _send_email(to, subject, body)


def _send_or_log(user_id, to: str, subject: str, body: str, what: str, token: str, link: str) -> None:
    """Background task: send the mail, or log why not. The token appears in
    the log only in development, where there may be no mail server."""
    if _send_email(to, subject, body):
        return
    if settings.ENV.lower() == "production":
        logger.warning("%s email NOT sent (SMTP not configured or failing) for user id=%s; token suppressed.",
                       what, user_id)
    else:
        logger.warning("%s email NOT sent (SMTP not configured or failing). Dev-mode token for %s: %s (link %s)",
                       what, to, token, link)


# ─── Password reset ──────────────────────────────────────────────────────


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


@router.post("/forgot-password")
@limiter.limit("5/minute")
async def forgot_password(
    request: Request,
    body: ForgotPasswordRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Email a password-reset link for the given address, if it has an
    account. The answer is the same either way, and the mail is sent after
    the answer, so neither the text nor the timing says whether the address
    is registered."""
    generic = {"detail": "If an account exists for that address, a reset link has been sent."}
    user = await find_user_by_email(db, body.email)
    # Inactive accounts get nothing, and neither do SSO-only accounts (their
    # placeholder hash starts with "!"): their identity provider decides how
    # they sign in.
    if user is None or not user.is_active or (user.password_hash or "").startswith("!"):
        return generic

    token = issue_reset_token(user)
    link = reset_link(token)
    body_text = (
        "Someone asked to reset the password for your FlowMiner account.\n\n"
        f"If this was you, open this link within {RESET_TTL_MINUTES} minutes:\n\n"
        f"{link}\n\n"
        "If you didn't ask for this, ignore this email. Your password stays the same."
    )
    background.add_task(_send_or_log, user.id, user.email, "FlowMiner password reset", body_text,
                        "Password reset", token, link)
    return generic


@router.post("/reset-password")
@limiter.limit("10/hour")
async def reset_password(
    request: Request,
    body: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
):
    """Consume the reset token and set a new password.

    The token works once: it names the password hash it was issued for, and
    setting the new password changes that hash. Every session issued before
    the reset stops working (X-011).
    """
    from app.api.auth import _hash_password, password_changed_now

    payload = _decode_token(body.token, "reset")
    user = await _user_from_token(db, payload)
    if not hmac.compare_digest(str(payload.get("pwh") or ""), _password_fingerprint(user.password_hash)):
        raise HTTPException(
            status_code=400,
            detail="This reset link has already been used or is out of date. Ask for a new one.",
        )
    if not user.is_active:
        raise HTTPException(status_code=400, detail="This account is deactivated. Ask an admin.")
    if (user.password_hash or "").startswith("!"):
        raise HTTPException(status_code=400, detail="This account signs in with single sign-on.")

    assert_strong_password(
        body.new_password,
        hint_fields=(user.email, user.full_name or ""),
    )
    user.password_hash = _hash_password(body.new_password)
    password_changed_now(user)
    await db.commit()
    return {"detail": "Password updated successfully"}


# ─── Email verification ──────────────────────────────────────────────────


class SendVerificationRequest(BaseModel):
    email: EmailStr


class VerifyEmailRequest(BaseModel):
    token: str


def queue_verification_email(background: BackgroundTasks, user: User) -> None:
    token = issue_verify_token(user)
    link = app_link(f"/verify-email?token={quote(token)}")
    background.add_task(
        _send_or_log, user.id, user.email, "Verify your FlowMiner email",
        f"Confirm this address for your FlowMiner account by opening this link:\n\n{link}\n\n"
        f"Or submit this token to /api/v1/auth/verify-email:\n\n{token}\n",
        "Verification", token, link,
    )


@router.post("/send-verification")
@limiter.limit("5/minute")
async def send_verification(
    request: Request,
    body: SendVerificationRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    generic = {"detail": "If an account exists for that address, a verification link has been sent."}
    user = await find_user_by_email(db, body.email)
    if user is None:
        return generic
    queue_verification_email(background, user)
    return generic


@router.post("/verify-email")
@limiter.limit("20/hour")
async def verify_email(
    request: Request,
    body: VerifyEmailRequest,
    db: AsyncSession = Depends(get_db),
):
    payload = _decode_token(body.token, "verify")
    user = await _user_from_token(db, payload)
    # The token names the address it was mailed to. After an email change it
    # can't vouch for the new address.
    if (payload.get("email") or "").lower() != (user.email or "").lower():
        raise HTTPException(status_code=400, detail="This link is invalid or has expired.")
    # Verifying an address proves control of the mailbox and nothing else.
    # It must never touch is_active: an admin deactivates a leaver, and the
    # leaver still receives mail, so setting is_active here re-opened the
    # account (X-009).
    user.email_verified = True
    await db.commit()
    return {"detail": "Email verified"}
