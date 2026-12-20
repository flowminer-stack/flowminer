"""Role gate for every state-changing request (X-004).

Viewers are read-only. Before this module only ``POST /templates`` checked
the role, so a viewer could delete the team project, publish a dashboard to
anonymous visitors, run connector syncs and so on.

``main.py`` mounts every router with ``require_write_role(prefix)`` as a
router-level dependency, so the rule lives here and not on each route:

- GET, HEAD and OPTIONS pass. So do WebSocket handshakes, which carry no
  method; the WebSocket handlers check access themselves.
- Any other method needs an active analyst or admin, unless the route is in
  ``VIEWER_ALLOWED`` below. A request made with an API key also needs a
  ``read_write`` key (X-013); a ``read`` key gets the same routes a viewer
  does.

The allowlist is the documented set of non-GET routes a viewer (or an
anonymous visitor) legitimately calls. It fails closed: a new POST route is
analyst-only until someone adds it here, and a new anonymous POST route
answers 401 until it is listed under ``ANONYMOUS``. Keys are
``"METHOD /full/path/template"``, the same shape as the security sweeps.
"""

from __future__ import annotations

from fastapi import Depends
from fastapi.requests import HTTPConnection
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    assert_key_can_write,
    get_current_active_user,
    get_current_user,
    oauth2_scheme,
    require_analyst,
)
from app.database import get_db

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# No user yet: signing in, recovering an account, public share links and
# signed third-party webhooks. Each route does its own checks.
ANONYMOUS: dict[str, str] = {
    "POST /api/v1/auth/register": "self-registration",
    "POST /api/v1/auth/activate": "first password for a pending account",
    "POST /api/v1/auth/login": "sign in",
    "POST /api/v1/auth/login/json": "sign in",
    "POST /api/v1/auth/demo": "demo sign in (DEMO_MODE only)",
    "POST /api/v1/auth/forgot-password": "request a reset email",
    "POST /api/v1/auth/reset-password": "reset with the emailed token",
    "POST /api/v1/auth/send-verification": "request a verification email",
    "POST /api/v1/auth/verify-email": "verify with the emailed token",
    "POST /api/v1/auth/sso/callback": "OIDC sign in",
    "POST /api/v1/dashboard-data/shared/{share_token}/widgets/{widget_id}":
        "widget data for a public share link",
    "POST /api/v1/webhooks/shopify/{connector_id}": "HMAC-signed Shopify webhook",
}

# The caller's own account. Nobody else's data changes. These routes refuse
# API keys themselves (deps.get_session_user), whatever the key's scope.
SELF_SERVICE: dict[str, str] = {
    "POST /api/v1/auth/logout": "revoke own token",
    "POST /api/v1/search/no-results": "count a search that found nothing (no query text)",
    "POST /api/v1/auth/mfa/enroll": "own MFA",
    "POST /api/v1/auth/mfa/verify": "own MFA",
    "POST /api/v1/auth/mfa/disable": "own MFA",
    "PATCH /api/v1/users/me": "own profile",
    "POST /api/v1/users/me/change-password": "own password",
    "POST /api/v1/api-keys": "own API key, at most the owner's role",
    "DELETE /api/v1/api-keys/{key_id}": "revoke own API key",
}

# POSTs that only compute: they read logs the caller can already open
# (each route checks that) and return a result. They store nothing beyond
# in-process caches and call nothing outside except the configured LLM.
# Routes that send notifications, fetch URLs or replace stored results are
# NOT here, even when they look like analyses: alert tests, report sends,
# ETL previews, task-mining /mine, KPI /compute, the log builder.
READ_ONLY_COMPUTE: dict[str, str] = {
    "POST /api/v1/ai/agent/run": "LLM over a readable log",
    "POST /api/v1/ai/chat": "LLM over a readable log",
    "POST /api/v1/ai/explain": "LLM over a readable log",
    "POST /api/v1/ai/explain-variant": "LLM over a readable log",
    "POST /api/v1/ai/extract-log": "LLM copilot, no data access",
    "POST /api/v1/ai/text-to-bpmn": "LLM, no data access",
    "POST /api/v1/analytics/benchmark": "analysis",
    "POST /api/v1/analytics/sql-sandbox": "read-only SQL over a readable log",
    "POST /api/v1/analytics/sustainability": "analysis",
    "POST /api/v1/analytics/text-to-widget": "returns a widget spec, saves nothing",
    "POST /api/v1/competitive/bpmn-q": "analysis",
    "POST /api/v1/competitive/cohort-significance": "analysis",
    "POST /api/v1/competitive/filter-expression": "analysis",
    "POST /api/v1/competitive/hierarchy": "analysis",
    "POST /api/v1/initiatives/measure-preview": "measures a metric on a readable log, saves nothing",
    "POST /api/v1/competitive/whatif-bottleneck": "analysis",
    "POST /api/v1/compliance/timed-declare/{event_log_id}": "analysis",
    "POST /api/v1/dashboard-data/widget": "widget data for dashboards the viewer reads",
    "POST /api/v1/mining/cluster-dbscan/{event_log_id}": "analysis",
    "POST /api/v1/mining/cluster/{event_log_id}": "analysis",
    "POST /api/v1/mining/compare": "analysis",
    "POST /api/v1/mining/compare-logs": "analysis",
    "POST /api/v1/mining/discover": "process map",
    "POST /api/v1/mining/four-eyes/{event_log_id}": "analysis",
    "POST /api/v1/mining/ltl-check/{event_log_id}": "analysis",
    "POST /api/v1/mining/simulate": "analysis",
    "POST /api/v1/mining/simulate/des/{event_log_id}": "analysis",
    "POST /api/v1/mining/simulate/monte-carlo": "analysis",
    "POST /api/v1/ocel/{ocel_id}/improvement-report/explain": "LLM over a readable OCEL",
    "POST /api/v1/ocel/{ocel_id}/improvement-report/narrate": "LLM over a readable OCEL",
    "POST /api/v1/ocel/{ocel_id}/improvement-report/job":
        "queues the report GET /improvement-report shows viewers; one job per log",
    "POST /api/v1/ocel/{ocel_id}/state-aware": "analysis",
    "POST /api/v1/scorecards/cost-of-quality/{event_log_id}": "analysis",
    "POST /api/v1/scorecards/dp-benchmark": "analysis",
    "POST /api/v1/task-mining/cross-link": "analysis",
}

VIEWER_ALLOWED: dict[str, str] = {**ANONYMOUS, **SELF_SERVICE, **READ_ONLY_COMPUTE}


def route_key(method: str, prefix: str, path: str) -> str:
    return f"{method} {prefix}{path}"


def require_write_role(prefix: str):
    """Router-level dependency for the router mounted at ``prefix``.

    FastAPI gives a dependency the route as declared on its own router
    (without the mount prefix), so ``main.py`` builds one guard per mount.
    """

    async def _write_role_guard(
        conn: HTTPConnection,
        db: AsyncSession = Depends(get_db),
    ) -> None:
        method = conn.scope.get("method")
        if method is None or method in SAFE_METHODS:
            return
        route = conn.scope.get("route")
        if route_key(method, prefix, getattr(route, "path", "")) in VIEWER_ALLOWED:
            return
        # Same steps and errors as the route's own auth: 401 without a valid
        # token, 403 for a deactivated account, 403 for a viewer.
        token = await oauth2_scheme(conn)
        user = await get_current_user(token=token, db=db)
        user = await get_current_active_user(user=user)
        await require_analyst(user=user)
        assert_key_can_write(user)

    return _write_role_guard
