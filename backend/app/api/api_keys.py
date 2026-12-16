"""API key management — create, list, revoke.

Keys are returned in cleartext exactly once, on create. After that only
the ``key_prefix`` is ever shown. The SDK passes the raw key as a bearer
token and ``get_current_user`` hashes it to look up the record.

Scopes and expiry (X-013):

- ``read`` (the default) reads data and runs analyses, like a viewer.
  ``read_write`` can also change data, up to the owner's role. The write
  guard enforces this for every non-GET route.
- ``expires_in_days`` sets an expiry; leave it out for a key that lasts
  until revoked.
- Every route here needs a signed-in session. A key can't create, list or
  revoke keys, so a leaked key can't mint its own replacement.

Keys created before scopes existed are ``read_write`` with no expiry, which
is what they could do then.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_session_user
from app.database import get_db
from app.models import ApiKey, User

router = APIRouter()

SCOPES = ("read", "read_write")


class ApiKeyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    scope: str = Field(default="read", pattern="^(read|read_write)$")
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)


def _generate_key() -> tuple[str, str, str]:
    """Return (raw_key, key_hash, key_prefix)."""
    raw = "fmk_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(raw.encode()).hexdigest()
    prefix = raw[:12]
    return raw, key_hash, prefix


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _key_dict(k: ApiKey) -> dict:
    expires_at = k.expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return {
        "id": str(k.id),
        "name": k.name,
        "key_prefix": k.key_prefix,
        "scope": k.scope or "read",
        "created_at": _iso(k.created_at),
        "last_used_at": _iso(k.last_used_at),
        "revoked_at": _iso(k.revoked_at),
        "expires_at": _iso(expires_at),
        "expired": bool(expires_at and expires_at <= datetime.now(timezone.utc)),
    }


@router.get("")
async def list_api_keys(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_session_user),
):
    """List the current user's API keys. Raw keys are never included."""
    result = await db.execute(
        select(ApiKey)
        .where(ApiKey.user_id == current_user.id)
        .order_by(ApiKey.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return [_key_dict(k) for k in result.scalars().all()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: ApiKeyCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_session_user),
):
    """Issue a new API key for the current user. Raw key returned ONCE."""
    raw, key_hash, prefix = _generate_key()
    api_key = ApiKey(
        user_id=current_user.id,
        name=body.name.strip(),
        key_hash=key_hash,
        key_prefix=prefix,
        scope=body.scope,
        expires_at=(
            datetime.now(timezone.utc) + timedelta(days=body.expires_in_days)
            if body.expires_in_days else None
        ),
    )
    db.add(api_key)
    await db.commit()
    await db.refresh(api_key)
    return {
        **_key_dict(api_key),
        "key": raw,
        "notice": "Save this key now. It won't be shown again.",
    }


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(
    key_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_session_user),
):
    """Revoke (soft-delete) an API key."""
    result = await db.execute(
        select(ApiKey).where(ApiKey.id == key_id, ApiKey.user_id == current_user.id)
    )
    api_key = result.scalar_one_or_none()
    if api_key is None:
        raise HTTPException(status_code=404, detail="API key not found")
    api_key.revoked_at = datetime.now(timezone.utc)
    await db.commit()
