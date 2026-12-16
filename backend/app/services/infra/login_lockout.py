"""Per-account sign-in lockout (the per-account half of X-016).

The per-IP limit (10 tries a minute) slows one client down. It does nothing
against guesses for one account spread over many addresses. This module
counts failed sign-ins per address and makes it wait once they pile up:

  - failures 1 to ``LOGIN_LOCKOUT_THRESHOLD - 1`` (default 4): no wait;
  - the next failure: 30 seconds, then each further failure doubles the
    wait, up to ``LOGIN_LOCKOUT_MAX_SECONDS`` (default 15 minutes).

A successful sign-in or a password reset clears the count. Failures older
than an hour are forgotten. ``LOGIN_LOCKOUT_THRESHOLD=0`` turns it off.

The count is kept per submitted address, whether or not an account has it,
so a locked answer doesn't tell anyone which addresses are registered. Only
a SHA-256 of the lowercased address is stored. Counts live in Redis so every
API process sees them, with a process-local copy while Redis is down.

The cost: anyone can make an account wait, up to the maximum, by failing to
sign in as it. The wait ends on its own, and the per-IP limit caps how fast
one client can keep it going.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time

from app.config import settings
from app.services.infra import token_revocation

logger = logging.getLogger(__name__)

_PREFIX = "flowminer:login_fail:"
_WINDOW_SECONDS = 3600
_FIRST_WAIT_SECONDS = 30
_LOCAL_MAX = 50_000

_lock = threading.Lock()
# key -> (failures, locked_until unix time, forget_at unix time)
_local: dict[str, tuple[int, float, float]] = {}


def _key(email: str) -> str:
    digest = hashlib.sha256((email or "").strip().lower().encode()).hexdigest()
    return f"{_PREFIX}{digest[:40]}"


def _threshold() -> int:
    return max(0, int(getattr(settings, "LOGIN_LOCKOUT_THRESHOLD", 5)))


def _wait_for(failures: int) -> int:
    threshold = _threshold()
    if threshold == 0 or failures < threshold:
        return 0
    wait = _FIRST_WAIT_SECONDS * (2 ** min(failures - threshold, 16))
    return int(min(wait, max(1, int(settings.LOGIN_LOCKOUT_MAX_SECONDS))))


def _local_get(key: str) -> tuple[int, float]:
    with _lock:
        entry = _local.get(key)
        if entry is None:
            return 0, 0.0
        failures, until, forget_at = entry
        if forget_at <= time.time():
            _local.pop(key, None)
            return 0, 0.0
        return failures, until


def _local_put(key: str, failures: int, until: float) -> None:
    with _lock:
        if len(_local) >= _LOCAL_MAX and key not in _local:
            now = time.time()
            for k in [k for k, v in _local.items() if v[2] <= now]:
                _local.pop(k, None)
            while len(_local) >= _LOCAL_MAX:
                _local.pop(next(iter(_local)))
        _local[key] = (failures, until, time.time() + _WINDOW_SECONDS)


def seconds_locked(email: str) -> int:
    """How long ``email`` must still wait before the next sign-in, or 0."""
    if _threshold() == 0:
        return 0
    key = _key(email)
    until = 0.0
    client = token_revocation._get_redis()
    if client is not None:
        try:
            raw = client.hget(key, "until")
            until = float(raw) if raw else 0.0
        except Exception as e:  # Redis went away: use what this process knows
            token_revocation._mark_redis_down(e)
            until = _local_get(key)[1]
    else:
        until = _local_get(key)[1]
    return max(0, int(until - time.time() + 0.999))


def record_failure(email: str) -> int:
    """Count a failed sign-in for ``email``. Returns the wait it now has."""
    if _threshold() == 0:
        return 0
    key = _key(email)
    failures = None
    client = token_revocation._get_redis()
    if client is not None:
        try:
            failures = int(client.hincrby(key, "count", 1))
            client.expire(key, _WINDOW_SECONDS)
        except Exception as e:
            token_revocation._mark_redis_down(e)
            failures = None
    if failures is None:
        failures = _local_get(key)[0] + 1
    wait = _wait_for(failures)
    until = time.time() + wait if wait else 0.0
    _local_put(key, failures, until)
    if client is not None and wait:
        try:
            client.hset(key, "until", f"{until:.3f}")
        except Exception as e:
            token_revocation._mark_redis_down(e)
    if wait:
        logger.warning("sign-in: %d failures in a row for one address; it waits %d s", failures, wait)
    return wait


def clear(email: str) -> None:
    """Forget the failures for ``email`` (successful sign-in, password reset)."""
    key = _key(email)
    with _lock:
        _local.pop(key, None)
    client = token_revocation._get_redis()
    if client is not None:
        try:
            client.delete(key)
        except Exception as e:
            token_revocation._mark_redis_down(e)


def reset_all() -> None:
    """Drop the process-local counts (tests)."""
    with _lock:
        _local.clear()
