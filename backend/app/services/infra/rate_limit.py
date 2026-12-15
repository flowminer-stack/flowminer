"""Rate limiting using slowapi with Redis as the shared backend.

Rationale:
  - Login needs brute-force protection (dictionary attacks, credential stuffing)
  - Mining endpoints are CPU-expensive — a single abusive user can pin a worker
  - Audit log queries can scan a lot of rows — rate-limit to keep them cheap

Every limit is keyed on the client's IP address (X-016). The routes that use
limits are the sign-in flows (login, register, activate, password reset, MFA,
SSO, logout). Keying them on a JWT subject, as before, let anyone with an
account move each guess into a fresh bucket just by sending their own bearer
token with it.

The IP is the real client's, not the proxy's. uvicorn's proxy-header support
rewrites ``request.client`` from X-Forwarded-For when the connection comes
from an address in FORWARDED_ALLOW_IPS (docker-compose.yml sets it to the
private ranges the bundled nginx and a reverse proxy live in). It reads the
list from the right and stops at the first untrusted address, so a client
can't choose its bucket by sending its own X-Forwarded-For. Before this,
every request behind nginx had nginx's address, and ten bad passwords from
anyone locked everyone out of logging in for a minute.

If Redis is unreachable the limits keep working from process memory, and
Redis is used again once it answers (S-019). Before, every limited route,
login included, answered 500 during a Redis outage.
"""

from __future__ import annotations

import logging

from fastapi import Request
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.responses import JSONResponse

from app.config import settings

logger = logging.getLogger(__name__)


def _key(request: Request) -> str:
    """The client IP, whatever Authorization header the request carries."""
    return f"ip:{get_remote_address(request)}"


def build_limiter(storage_uri: str) -> Limiter:
    """The app's limiter on ``storage_uri``, falling back to memory if that
    storage stops answering."""
    redis_storage = storage_uri.startswith(("redis://", "rediss://"))
    return Limiter(
        key_func=_key,
        storage_uri=storage_uri,
        # Fail over quickly: a dead Redis host must not add a long TCP
        # connect timeout to every login.
        storage_options={"socket_connect_timeout": 2, "socket_timeout": 2} if redis_storage else {},
        in_memory_fallback_enabled=True,
        default_limits=[],  # Opt-in per-route, not a blanket limit
    )


limiter = build_limiter(settings.REDIS_URL or "memory://")


# ─── Tiered rate limits ──────────────────────────────────────────────────
# The values below are the per-user per-minute budget for heavy endpoints,
# resolved by the caller's team plan. The per-route @limiter.limit()
# decorator still applies for unauthenticated endpoints (like /login);
# these tiers layer on top for authenticated heavy calls.

TIER_LIMITS = {
    "free": {
        "mining_per_hour": 60,
        "llm_per_hour": 20,
        "connector_syncs_per_hour": 10,
        "task_events_per_minute": 5000,
    },
    "standard": {
        "mining_per_hour": 300,
        "llm_per_hour": 200,
        "connector_syncs_per_hour": 60,
        "task_events_per_minute": 20000,
    },
    "enterprise": {
        "mining_per_hour": 3000,
        "llm_per_hour": 2000,
        "connector_syncs_per_hour": 600,
        "task_events_per_minute": 200000,
    },
}


def limits_for_plan(plan: str) -> dict:
    """Look up the numeric limits for a team's plan. Unknown plans fall
    back to `free`."""
    return TIER_LIMITS.get((plan or "free").lower(), TIER_LIMITS["free"])


def mining_limit_for(user) -> str:
    """Return a slowapi-style limit string for mining endpoints, based on
    the user's team plan. Used as a per-route decorator argument."""
    plan = getattr(getattr(user, "team", None), "plan", None) if user else None
    n = limits_for_plan(plan)["mining_per_hour"]
    return f"{n}/hour"


def llm_limit_for(user) -> str:
    plan = getattr(getattr(user, "team", None), "plan", None) if user else None
    n = limits_for_plan(plan)["llm_per_hour"]
    return f"{n}/hour"


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Return a JSON 429 instead of slowapi's default plaintext response."""
    return JSONResponse(
        status_code=429,
        content={
            "detail": "Rate limit exceeded — slow down and retry after a moment.",
            "limit": str(exc.detail),
        },
    )
