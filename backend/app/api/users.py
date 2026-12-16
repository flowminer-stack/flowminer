"""
User management router: the caller's own profile, and for admins listing,
inviting, updating, deactivating and deleting users.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import Team, User, UserRole
from app.schemas.user import PasswordChange, UserResponse, UserUpdate
from app.api.deps import (
    create_access_token,
    find_user_by_email,
    get_current_active_user,
    get_session_user,
    normalize_email,
    require_admin,
)
from app.services.infra.password_policy import assert_strong_password

PENDING_PASSWORD = "!pending-activation!"


# --- Admin-only request bodies ---

class UpdateRoleRequest(BaseModel):
    role: str  # "admin", "analyst", "viewer"


class UpdateStatusRequest(BaseModel):
    is_active: bool


class InviteRequest(BaseModel):
    email: EmailStr
    full_name: str | None = Field(default=None, max_length=200)
    role: str = Field(default="analyst", pattern="^(admin|analyst|viewer)$")
    team_id: UUID | None = None


router = APIRouter()


def _parse_role(role: str) -> UserRole:
    try:
        return UserRole(role)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid role '{role}'. Must be one of: admin, analyst, viewer",
        )


async def _get_user_or_404(db: AsyncSession, user_id: UUID) -> User:
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


async def _keep_one_admin(db: AsyncSession, user: User, *, role: UserRole | None = None,
                          active: bool | None = None, deleting: bool = False) -> None:
    """Refuse a change that would leave no active admin. Without one, nobody
    can manage users or settings again short of editing the database."""
    if user.role != UserRole.admin or not user.is_active:
        return
    stays_admin = (
        not deleting
        and (role is None or role == UserRole.admin)
        and (active is None or active)
    )
    if stays_admin:
        return
    others = (
        await db.execute(
            select(func.count()).select_from(User).where(
                User.role == UserRole.admin, User.is_active.is_(True), User.id != user.id
            )
        )
    ).scalar() or 0
    if others == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This is the only active admin. Make someone else an admin first.",
        )


@router.get("/me", response_model=UserResponse)
async def get_me(
    current_user: User = Depends(get_current_active_user),
):
    """Return the currently authenticated user's profile.

    Convenience alias so the frontend doesn't need its own user id —
    used by the Settings page.
    """
    return current_user


@router.patch("/me", response_model=UserResponse)
async def update_me(
    body: UserUpdate,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_session_user),
):
    """Update the current user's own profile (name + email).

    Role and is_active changes are rejected for self-service — those
    require admin via ``PUT /{id}/role`` and ``PUT /{id}/status``.

    A new email needs the current password, and the new address starts
    unverified with a verification email sent to it. Before, anyone holding
    a session could move the account to any address and claim it for a
    later SSO sign-in (X-014).
    """
    from app.api.auth import _verify_password
    from app.api.password_reset import queue_verification_email

    if body.role is not None or body.is_active is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Role and active-status changes require admin",
        )

    if body.full_name is not None:
        if not body.full_name.strip():
            raise HTTPException(status_code=422, detail="Full name can't be empty")
        current_user.full_name = body.full_name.strip()

    email_changed = False
    if body.email is not None:
        new_email = normalize_email(body.email)
        if new_email != normalize_email(current_user.email):
            if not body.current_password or not _verify_password(
                body.current_password, current_user.password_hash
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Enter your current password to change your email",
                )
            existing = await find_user_by_email(db, new_email)
            if existing is not None and existing.id != current_user.id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists",
                )
            current_user.email = new_email
            current_user.email_verified = False
            email_changed = True

    await db.commit()
    await db.refresh(current_user)
    if email_changed:
        queue_verification_email(background, current_user)
    return current_user


@router.post("/me/change-password")
async def change_my_password(
    body: PasswordChange,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_session_user),
):
    """Change the current user's password.

    Requires the current password. Every other session ends: tokens issued
    before the change stop working (X-011). The response carries a new
    token so the caller stays signed in.
    """
    from app.api.auth import _hash_password, _verify_password, password_changed_now

    # 400, not 401: the web app reads any 401 as an ended session and
    # signed the user out for a typo.
    if not _verify_password(body.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    if body.current_password == body.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must differ from the current password",
        )

    assert_strong_password(
        body.new_password,
        hint_fields=(current_user.email, current_user.full_name),
    )
    current_user.password_hash = _hash_password(body.new_password)
    password_changed_now(current_user)
    await db.commit()
    return {
        "detail": "Password updated successfully",
        "access_token": create_access_token({"sub": str(current_user.id)}),
        "token_type": "bearer",
    }


@router.get("", response_model=list[UserResponse])
async def list_users(
    team_id: UUID | None = Query(default=None, description="Filter by team ID"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """List all users. Admin only. Optionally filter by team_id."""
    query = select(User)
    if team_id is not None:
        query = query.where(User.team_id == team_id)
    query = query.order_by(User.created_at.desc()).limit(limit).offset(offset)

    result = await db.execute(query)
    users = result.scalars().all()
    return users


# ─── Invitations (U-007) ─────────────────────────────────────────────────


def _new_activation(user: User) -> str:
    """Give ``user`` a fresh single-use activation token; return the raw one."""
    raw = secrets.token_urlsafe(32)
    user.activation_token_hash = hashlib.sha256(raw.encode()).hexdigest()
    user.activation_token_expires_at = datetime.now(timezone.utc) + timedelta(
        hours=settings.INVITE_EXPIRE_HOURS
    )
    return raw


def _send_invite(user: User, inviter: User, raw_token: str) -> tuple[str, bool]:
    from app.api.password_reset import app_link, send_email

    link = app_link(f"/activate?token={quote(raw_token)}")
    days = max(1, settings.INVITE_EXPIRE_HOURS // 24)
    sent = send_email(
        user.email,
        "You're invited to FlowMiner",
        f"{inviter.full_name} invited you to FlowMiner.\n\n"
        f"Open this link to set your password and sign in:\n\n{link}\n\n"
        f"The link works once, for {days} day{'s' if days != 1 else ''}.",
    )
    return link, sent


def _invite_response(user: User, link: str, sent: bool) -> dict:
    return {
        "user": UserResponse.model_validate(user).model_dump(mode="json"),
        "invite_url": link,
        "email_sent": sent,
        "expires_at": user.activation_token_expires_at.isoformat()
        if user.activation_token_expires_at else None,
    }


@router.post("/invite", status_code=status.HTTP_201_CREATED)
async def invite_user(
    body: InviteRequest,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Admin only. Create an account that waits for its owner to set a
    password, with a role and optionally a team.

    When the server can send mail, the invitation goes to the address. The
    response always carries the link too, so an admin can pass it on by hand
    when there is no mail server. The link works once and expires after
    INVITE_EXPIRE_HOURS (7 days by default).
    """
    email = normalize_email(body.email)
    if await find_user_by_email(db, email) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )
    if body.team_id is not None and await db.get(Team, body.team_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found")

    user = User(
        email=email,
        password_hash=PENDING_PASSWORD,
        full_name=(body.full_name or "").strip() or email.split("@", 1)[0],
        role=_parse_role(body.role),
        team_id=body.team_id,
        is_active=False,
        email_verified=False,
    )
    raw = _new_activation(user)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    link, sent = _send_invite(user, admin, raw)
    return _invite_response(user, link, sent)


@router.post("/{user_id}/invite")
async def renew_invite(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Admin only. Issue a new invitation link for an account that hasn't
    set its password yet. The old link stops working."""
    user = await _get_user_or_404(db, user_id)
    if user.is_active or user.password_hash != PENDING_PASSWORD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This person has already accepted their invitation",
        )
    raw = _new_activation(user)
    await db.commit()
    await db.refresh(user)
    link, sent = _send_invite(user, admin, raw)
    return _invite_response(user, link, sent)


@router.post("/{user_id}/reset-link")
async def admin_reset_link(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Admin only. A password reset link for someone who can't use "Forgot
    password", for example because the server can't send mail. The admin
    passes it on. It works once, for 24 hours, and signs out the account's
    other sessions when used."""
    from app.api.password_reset import ADMIN_RESET_TTL_MINUTES, issue_reset_token, reset_link

    user = await _get_user_or_404(db, user_id)
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account isn't active. Activate it or send a new invitation.",
        )
    if user.password_hash.startswith("!"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This account signs in with SSO and has no password here.",
        )
    token = issue_reset_token(user, ttl_minutes=ADMIN_RESET_TTL_MINUTES)
    return {"reset_url": reset_link(token), "expires_in_hours": ADMIN_RESET_TTL_MINUTES // 60}


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get a user by ID.

    Non-admins may only look up their own record — otherwise this
    endpoint would enumerate every user's email / role for anyone
    holding any JWT (IDOR, security audit finding).
    """
    is_admin = current_user.role == UserRole.admin
    if not is_admin and current_user.id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only look up your own user record",
        )
    return await _get_user_or_404(db, user_id)


@router.put("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: UUID,
    body: UserUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Update a user. Admins can update any user. Non-admins can only update
    their own name; email changes go through ``PATCH /users/me``.
    """
    user = await _get_user_or_404(db, user_id)

    is_admin = current_user.role == UserRole.admin
    is_self = current_user.id == user.id

    if not is_admin and not is_self:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only update your own profile",
        )

    if body.full_name is not None:
        user.full_name = body.full_name

    if body.role is not None:
        if not is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admins can change user roles",
            )
        role = _parse_role(body.role)
        await _keep_one_admin(db, user, role=role)
        user.role = role

    if body.is_active is not None:
        if not is_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only admins can change active status",
            )
        await _keep_one_admin(db, user, active=body.is_active)
        user.is_active = body.is_active

    await db.commit()
    await db.refresh(user)
    return user


@router.delete("/{user_id}", status_code=status.HTTP_200_OK)
async def deactivate_user(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Deactivate a user account. Admin only."""
    user = await _get_user_or_404(db, user_id)
    await _keep_one_admin(db, user, active=False)
    user.is_active = False
    await db.commit()

    return {"detail": "User deactivated", "user_id": str(user_id)}


@router.put("/{user_id}/role", response_model=UserResponse)
async def update_user_role(
    user_id: UUID,
    body: UpdateRoleRequest,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """
    Update a user's role. Admin only.
    Valid roles: admin, analyst, viewer.
    """
    user = await _get_user_or_404(db, user_id)
    role = _parse_role(body.role)
    await _keep_one_admin(db, user, role=role)
    user.role = role
    await db.commit()
    await db.refresh(user)
    return user


@router.put("/{user_id}/status", response_model=UserResponse)
async def toggle_user_status(
    user_id: UUID,
    body: UpdateStatusRequest,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """
    Activate or deactivate a user account. Admin only.
    Pass is_active=true to re-activate a deactivated account. An invited
    account that hasn't set its password can't be activated here; send it a
    new invitation instead.
    """
    user = await _get_user_or_404(db, user_id)
    if body.is_active and user.password_hash == PENDING_PASSWORD:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This person hasn't accepted their invitation yet. Send a new link instead.",
        )
    await _keep_one_admin(db, user, active=body.is_active)
    user.is_active = body.is_active
    await db.commit()
    await db.refresh(user)
    return user


@router.delete("/{user_id}/permanent", status_code=status.HTTP_200_OK)
async def delete_user(
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """
    Permanently delete a user account from the database. Admin only.
    This is irreversible — use PUT /{user_id}/status to deactivate instead
    if you want to preserve the record.
    """
    user = await _get_user_or_404(db, user_id)
    await _keep_one_admin(db, user, deleting=True)
    await db.delete(user)
    await db.commit()

    return {"detail": "User permanently deleted", "user_id": str(user_id)}
