"""Is there a Celery broker to hand work to?

Calling ``.delay()`` with no broker retries the connection for about twenty
seconds before it fails. Endpoints that can do the work in the request
instead ask here first: one Redis ping with a short timeout, remembered for a
little while so a busy page doesn't ping on every call.
"""

from __future__ import annotations

import logging
import time

from app.config import settings

logger = logging.getLogger(__name__)

_CACHE_SECONDS = 15.0
_state: dict = {"at": 0.0, "ok": False, "url": None}


def broker_available() -> bool:
    url = getattr(settings, "REDIS_URL", "") or ""
    if not url:
        return False
    now = time.monotonic()
    if _state["url"] == url and now - _state["at"] < _CACHE_SECONDS:
        return _state["ok"]
    ok = False
    try:
        import redis

        client = redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)
        ok = bool(client.ping())
    except Exception as e:
        logger.info("Celery broker unavailable, running work in the request: %s", e)
    _state.update(at=now, ok=ok, url=url)
    return ok


def reset_cache() -> None:
    _state.update(at=0.0, ok=False, url=None)
