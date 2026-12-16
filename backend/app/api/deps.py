"""
FastAPI dependency injection functions for authentication, authorization,
and JWT token management.
"""

import uuid
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
import jwt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import User, UserRole
from app.services.infra.token_revocation import is_token_revoked

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def encode_token(claims: dict) -> str:
    """Sign ``claims`` with the app's key and algorithm (HS256)."""
    return jwt.encode(claims, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_token(token: str) -> dict:
    """Verify and decode a token this app signed.

    The one place that decodes our JWTs. ``algorithms`` is pinned to the
    configured HMAC algorithm, so a token that names another algorithm
    (``none``, or RS256 with our key as the "public key") is refused, and
    ``exp`` must be present. Raises ``jwt.PyJWTError`` on any problem.
    """
    return jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.ALGORITHM],
        options={"require": ["exp"]},
    )


def create_access_token(data: dict) -> str:
    """
    Create a signed JWT access token with an expiration claim.

    Every issued token gets a unique ``jti`` so the revocation list in
    Redis can target it individually (logout / admin force-invalidate).

    Args:
        data: Payload dictionary. Must include a "sub" key with the user identifier.

    Returns:
        Encoded JWT string.
    """
    to_encode = data.copy()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    to_encode.update({
        "exp": expire,
        # Sub-second precision, so a token issued just before a password
        # change in the same second is still cut off (X-011).
        "iat": now.timestamp(),
        "jti": uuid.uuid4().hex,
    })
    return encode_token(to_encode)


def normalize_email(email: str | None) -> str:
    """How an address is stored and compared: trimmed and lowercased (X-014)."""
    return (email or "").strip().lower()


async def find_user_by_email(db: AsyncSession, email: str | None) -> User | None:
    """The account for ``email``, ignoring case.

    New addresses are stored lowercased. A pre-migration row that differs
    only in case from another one is still found; the exact match wins.
    """
    wanted = normalize_email(email)
    if not wanted:
        return None
    rows = (
        await db.execute(select(User).where(func.lower(User.email) == wanted))
    ).scalars().all()
    if not rows:
        return None
    exact = [u for u in rows if u.email == (email or "").strip()]
    return (exact or rows)[0]


# The API key a request authenticated with, kept on the User instance for
# the rest of that request. The instance lives in the request's own session,
# so nothing carries over between requests.
_API_KEY_ATTR = "_fm_api_key"


def api_key_of(user: User):
    """The ApiKey this request authenticated with, or None for a session."""
    return getattr(user, _API_KEY_ATTR, None)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Decode the bearer token and retrieve the corresponding user.

    Accepts two token shapes:
      1. A JWT access token issued by ``/auth/login`` (sub = user id).
         It is refused when it was issued before the user's last password
         change (X-011).
      2. An API key prefixed with ``fmk_``, looked up via SHA-256 hash in
         the ``api_keys`` table. Revoked and expired keys are refused. The
         key's owner is returned, ``last_used_at`` is bumped, and the key is
         remembered for ``api_key_of`` so scope checks can see it (X-013).

    Raises HTTP 401 if neither path resolves to a user.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # ── API key path ────────────────────────────────────────────────────
    if token.startswith("fmk_"):
        import hashlib

        from app.models import ApiKey

        key_hash = hashlib.sha256(token.encode()).hexdigest()
        result = await db.execute(select(ApiKey).where(ApiKey.key_hash == key_hash))
        api_key = result.scalar_one_or_none()
        if api_key is None or api_key.revoked_at is not None:
            raise credentials_exception
        now = datetime.now(timezone.utc)
        expires_at = _as_utc(api_key.expires_at)
        if expires_at is not None and expires_at <= now:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This API key has expired",
                headers={"WWW-Authenticate": "Bearer"},
            )
        api_key.last_used_at = now
        user_result = await db.execute(select(User).where(User.id == api_key.user_id))
        user = user_result.scalar_one_or_none()
        if user is None or not user.is_active:
            raise credentials_exception
        await db.commit()
        setattr(user, _API_KEY_ATTR, api_key)
        return user

    # ── JWT path ────────────────────────────────────────────────────────
    try:
        payload = decode_token(token)
    except jwt.PyJWTError:
        raise credentials_exception
    user_id_str: str | None = payload.get("sub")
    if user_id_str is None:
        raise credentials_exception

    # Reject any token that's on the revocation blocklist (logout /
    # admin force-invalidate). Password-reset and email-verify tokens
    # use the SECRET_KEY too but carry a `type` claim — they are
    # explicitly rejected here so a stolen reset token cannot be used
    # to authenticate against protected routes.
    if payload.get("type") is not None:
        raise credentials_exception
    jti = payload.get("jti")
    if jti and is_token_revoked(jti):
        raise credentials_exception

    try:
        user_id = UUID(user_id_str)
    except (ValueError, TypeError):
        raise credentials_exception

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None:
        raise credentials_exception

    # A password change or reset ends every session issued before it
    # (X-011). The token the change itself hands out is issued after it.
    changed_at = _as_utc(user.password_changed_at)
    if changed_at is not None:
        issued_at = payload.get("iat")
        if not isinstance(issued_at, (int, float)) or float(issued_at) < changed_at.timestamp():
            raise credentials_exception

    setattr(user, _API_KEY_ATTR, None)
    return user


async def get_current_active_user(
    user: User = Depends(get_current_user),
) -> User:
    """
    Ensure the authenticated user's account is active.
    Raises HTTP 403 if the user has been deactivated.
    """
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user account",
        )
    return user


async def get_session_user(
    user: User = Depends(get_current_active_user),
) -> User:
    """The signed-in user, for routes an API key must never reach.

    Creating, listing and revoking API keys, and changing the password, MFA
    or email, need a real sign-in. Before, a leaked key could mint its own
    replacement before it was revoked (X-013).
    """
    if api_key_of(user) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API keys can't manage keys or account security. Sign in to do this.",
        )
    return user


def assert_key_can_write(user: User) -> None:
    """Refuse a change made with a read-only API key (X-013)."""
    key = api_key_of(user)
    if key is not None and (key.scope or "read") != "read_write":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This API key is read-only. Create a read and write key to change data.",
        )


async def require_admin(
    user: User = Depends(get_current_active_user),
) -> User:
    """
    Require the authenticated user to have the admin role.
    Raises HTTP 403 if the user is not an admin.
    """
    if user.role != UserRole.admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required",
        )
    return user


async def require_analyst(
    user: User = Depends(get_current_active_user),
) -> User:
    """
    Require the authenticated user to have admin or analyst role.
    Raises HTTP 403 if the user is a viewer.
    """
    if user.role not in (UserRole.admin, UserRole.analyst):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Analyst or admin privileges required",
        )
    return user


# ─── Row-level resource ownership helpers ─────────────────────────────────────
#
# Every resource endpoint that takes an id-in-the-path (projects, event logs,
# dashboards, alerts, ...) needs to enforce that the authenticated user is
# actually allowed to see it. Before these dependencies existed, any logged-in
# user could read / mutate any resource by guessing its UUID (classic IDOR).
#
# The rule:
#   - Admins can access everything.
#   - If the resource has a project, the user must be the project creator, or
#     belong to the project's team if the project has a team_id.
#   - If the resource has no project link (rare, e.g. global templates), admins
#     only.


def _user_can_access_project(user: User, project) -> bool:
    """Pure predicate — used by the dependencies below AND when filtering list
    queries so we only return rows the caller is actually allowed to see."""
    from app.models import Project  # local to avoid circular import at module load

    if not isinstance(project, Project):
        return False
    if user.role == UserRole.admin:
        return True
    if project.created_by == user.id:
        return True
    if project.team_id is not None and user.team_id is not None and user.team_id == project.team_id:
        return True
    return False


async def get_owned_project(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    """Fetch a project by id and verify the caller is allowed to access it.

    Raises 404 if the row doesn't exist (we do NOT leak existence to
    unauthorized users) and 403 only if the row exists but the user can't
    see it — the admin role is the only case where this distinction matters.
    """
    from sqlalchemy import select
    from app.models import Project

    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    if not _user_can_access_project(user, project):
        # Pretend the resource doesn't exist so we don't reveal its existence.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


async def get_deletable_project(
    project=Depends(get_owned_project),
    user: User = Depends(get_current_active_user),
):
    """A project only its creator or an admin may delete.

    Team members can read and edit a team project, but deleting it removes
    every log, dashboard and result the team built in it, so a teammate
    gets 403 here. Admins can still clean up after a creator who left.
    """
    if user.role != UserRole.admin and project.created_by != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the project's creator or an admin can delete it",
        )
    return project


async def get_accessible_event_log(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    """Fetch an event log and verify the caller has access to its parent project."""
    from sqlalchemy import select
    from app.models import EventLog, Project

    result = await db.execute(select(EventLog).where(EventLog.id == event_log_id))
    event_log = result.scalar_one_or_none()
    if event_log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")

    proj_result = await db.execute(select(Project).where(Project.id == event_log.project_id))
    project = proj_result.scalar_one_or_none()
    if project is None or not _user_can_access_project(user, project):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")

    return event_log


async def assert_project_access(
    project_id: UUID,
    db: AsyncSession,
    user: User,
) -> None:
    """Imperative helper for endpoints that accept a project_id in the body
    rather than the URL path. Mirrors get_owned_project's semantics."""
    from sqlalchemy import select
    from app.models import Project

    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if project is None or not _user_can_access_project(user, project):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")


async def assert_event_log_access(
    event_log_id: UUID,
    db: AsyncSession,
    user: User,
):
    """Imperative helper for endpoints that accept an event_log_id in the body."""
    from sqlalchemy import select
    from app.models import EventLog, Project

    result = await db.execute(select(EventLog).where(EventLog.id == event_log_id))
    event_log = result.scalar_one_or_none()
    if event_log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")
    proj_result = await db.execute(select(Project).where(Project.id == event_log.project_id))
    project = proj_result.scalar_one_or_none()
    if project is None or not _user_can_access_project(user, project):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")
    return event_log


async def assert_event_log_in_project(
    event_log_id: UUID,
    project_id: UUID,
    db: AsyncSession,
    user: User,
):
    """For bodies that name both a project and an event log.

    Checking only ``project_id`` let a caller attach another tenant's log to
    a rule, alert or initiative in their own project, and the follow-up
    routes then read that log for them (X-002). The log must be one the
    caller can open AND it must live in the same project.
    """
    event_log = await assert_event_log_access(event_log_id, db, user)
    if event_log.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The event log belongs to a different project",
        )
    return event_log


def accessible_project_ids(user: User):
    """A ``SELECT projects.id`` of every project ``user`` may open, for
    filtering list queries. Mirrors ``_user_can_access_project``. Returns
    None for admins, who see everything."""
    from app.models import Project

    if user.role == UserRole.admin:
        return None
    clause = Project.created_by == user.id
    if user.team_id is not None:
        clause = clause | (Project.team_id == user.team_id)
    return select(Project.id).where(clause)


async def assert_dashboard_access(
    dashboard,
    db: AsyncSession,
    user: User,
) -> None:
    """Imperative helper for every dashboard route.

    A project dashboard follows ``assert_project_access``. A cross-project
    dashboard (``project_id`` is None) is visible and editable only by its
    creator and by admins; anyone else gets the same 404 as a missing row.
    """
    if dashboard.project_id is None:
        if user.role == UserRole.admin or dashboard.created_by == user.id:
            return
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found")
    await assert_project_access(dashboard.project_id, db, user)
