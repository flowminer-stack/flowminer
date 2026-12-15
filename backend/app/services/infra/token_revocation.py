"""JWT revocation via a Redis blocklist, with a local copy for Redis outages.

Access tokens live 24 hours. To end one early:

  - ``create_access_token`` stamps a fresh ``jti`` (hex UUID) on every
    issued token.
  - ``POST /auth/logout`` calls ``revoke_jti``, which writes
    ``flowminer:revoked_jti:<jti>`` to Redis with a TTL equal to the
    token's remaining lifetime, so the blocklist cleans itself up.
  - Every authenticated request calls ``is_token_revoked`` from the auth
    dependency and gets a 401 for a revoked jti.

What happens while Redis is down (S-019, X-012). Before, a lookup that
failed answered "not revoked", so a logged-out token worked again for the
length of the outage, and a logout during the outage was silently lost.
Now this process also keeps its own copy of every revocation it wrote or
saw, until the token would have expired anyway:

  - a token revoked here, or found revoked in Redis earlier, stays
    rejected while Redis is unreachable;
  - a logout that couldn't reach Redis is kept locally and written to
    Redis once it answers again, so other API processes learn about it;
  - a token this process has never seen revoked is accepted during the
    outage. Rejecting every token instead would sign every user out
    whenever Redis blips. That gap is limited to tokens revoked in another
    API process (WEB_CONCURRENCY > 1) or before a restart, that this
    process hasn't checked since.

After a failure, Redis isn't retried for ``_RETRY_AFTER_SECONDS``, so an
outage doesn't add a connection timeout to every request.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

import redis

from app.config import settings

logger = logging.getLogger(__name__)

_REVOCATION_PREFIX = "flowminer:revoked_jti:"
_RETRY_AFTER_SECONDS = 5.0
# Upper bound on the local copy. Each entry is a 32-char jti and a float;
# 50k entries is a few MB. Expired entries go first when it fills up.
_LOCAL_MAX = 50_000

_redis_client: Optional[redis.Redis] = None
_redis_down_until = 0.0

_lock = threading.Lock()
# jti -> unix time the token expires (after which revocation is moot).
_local_revoked: dict[str, float] = {}
# jti -> seconds left at revoke time, for revocations Redis hasn't stored yet.
_pending: dict[str, float] = {}


def _get_redis() -> Optional[redis.Redis]:
    """Lazily built sync Redis client, or None when Redis is unset or was
    unreachable in the last few seconds."""
    global _redis_client, _redis_down_until
    if _redis_client is not None:
        return _redis_client
    if time.monotonic() < _redis_down_until:
        return None
    url = getattr(settings, "REDIS_URL", "") or ""
    if not url:
        return None
    try:
        client = redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2)
        client.ping()
        _redis_client = client
    except Exception as e:
        logger.warning("Token revocation Redis unavailable: %s", e)
        _redis_down_until = time.monotonic() + _RETRY_AFTER_SECONDS
    return _redis_client


def _mark_redis_down(error: Exception) -> None:
    global _redis_client, _redis_down_until
    logger.warning("Token revocation Redis call failed: %s", error)
    _redis_client = None
    _redis_down_until = time.monotonic() + _RETRY_AFTER_SECONDS


def _remember(jti: str, expires_at: float) -> None:
    with _lock:
        if len(_local_revoked) >= _LOCAL_MAX:
            now = time.time()
            for key in [k for k, exp in _local_revoked.items() if exp <= now]:
                _local_revoked.pop(key, None)
            while len(_local_revoked) >= _LOCAL_MAX:
                _local_revoked.pop(next(iter(_local_revoked)))
        _local_revoked[jti] = expires_at


def _locally_revoked(jti: str) -> bool:
    with _lock:
        expires_at = _local_revoked.get(jti)
        if expires_at is None:
            return False
        if expires_at <= time.time():
            _local_revoked.pop(jti, None)
            return False
        return True


def _flush_pending(client: redis.Redis) -> None:
    """Write revocations made while Redis was down."""
    with _lock:
        pending = list(_pending.items())
    for jti, expires_at in pending:
        remaining = int(expires_at - time.time())
        if remaining > 0:
            client.set(f"{_REVOCATION_PREFIX}{jti}", "1", ex=remaining)
        with _lock:
            _pending.pop(jti, None)


def revoke_jti(jti: str, ttl_seconds: int) -> bool:
    """Mark a JWT id as revoked until ``ttl_seconds`` from now.

    The revocation always takes effect in this process. Returns True when
    Redis stored it too (so every API process sees it), False when it is
    held locally until Redis is back.
    """
    if not jti or ttl_seconds <= 0:
        return False
    expires_at = time.time() + ttl_seconds
    _remember(jti, expires_at)
    client = _get_redis()
    if client is not None:
        try:
            client.set(f"{_REVOCATION_PREFIX}{jti}", "1", ex=ttl_seconds)
            _flush_pending(client)
            return True
        except Exception as e:
            _mark_redis_down(e)
    with _lock:
        _pending[jti] = expires_at
    logger.warning("Token revocation for jti=%s held locally until Redis is back", jti)
    return False


def is_token_revoked(jti: str, expires_at: float | None = None) -> bool:
    """True if the token with this jti was revoked.

    ``expires_at`` (the token's ``exp``) bounds how long a revocation found
    in Redis is remembered locally; without it, a day.
    """
    if not jti:
        return False
    if _pending:
        # Logouts from an outage reach Redis on the first request after it.
        client = _get_redis()
        if client is not None:
            try:
                _flush_pending(client)
            except Exception as e:
                _mark_redis_down(e)
    if _locally_revoked(jti):
        return True
    client = _get_redis()
    if client is None:
        return False
    try:
        revoked = client.exists(f"{_REVOCATION_PREFIX}{jti}") > 0
    except Exception as e:
        _mark_redis_down(e)
        return False
    if revoked:
        _remember(jti, expires_at if expires_at else time.time() + 24 * 3600)
    return revoked
