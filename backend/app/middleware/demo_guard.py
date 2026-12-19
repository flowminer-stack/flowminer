"""Demo write-guard middleware (armed only when DEMO_MODE is set)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from urllib.parse import parse_qs
from uuid import UUID

from app.config import settings

logger = logging.getLogger(__name__)


# Requests with these methods only read, so the demo user may always make them.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

# The only non-GET operations the anonymous demo user may call. Each entry is a
# FastAPI route template; ``{param}`` matches one path segment. Everything that
# is not listed here is refused, including routes added later. Before you add a
# route, check that its handler writes nothing to the database, the upload
# directory or a shared cache, and that it doesn't reach the network on the
# caller's behalf.
DEMO_ALLOWED_WRITES: frozenset[tuple[str, str]] = frozenset({
    # Process mining compute. These return results and persist nothing.
    ("POST", "/api/v1/mining/discover"),
    ("POST", "/api/v1/mining/compare"),
    ("POST", "/api/v1/mining/compare-logs"),
    ("POST", "/api/v1/mining/simulate"),
    ("POST", "/api/v1/mining/simulate/monte-carlo"),
    ("POST", "/api/v1/mining/simulate/des/{event_log_id}"),
    ("POST", "/api/v1/mining/cluster/{event_log_id}"),
    ("POST", "/api/v1/mining/cluster-dbscan/{event_log_id}"),
    ("POST", "/api/v1/mining/four-eyes/{event_log_id}"),
    ("POST", "/api/v1/mining/ltl-check/{event_log_id}"),
    ("POST", "/api/v1/compliance/timed-declare/{event_log_id}"),
    ("POST", "/api/v1/scorecards/cost-of-quality/{event_log_id}"),
    ("POST", "/api/v1/scorecards/dp-benchmark"),
    # Analytics. /analytics/sql-sandbox stays blocked: it runs arbitrary SQL on
    # the event loop with no time limit (X-022), so one anonymous visitor could
    # stall the API for everyone.
    ("POST", "/api/v1/analytics/benchmark"),
    ("POST", "/api/v1/analytics/sustainability"),
    ("POST", "/api/v1/analytics/text-to-widget"),
    ("POST", "/api/v1/competitive/bpmn-q"),
    ("POST", "/api/v1/competitive/cohort-significance"),
    ("POST", "/api/v1/competitive/filter-expression"),
    ("POST", "/api/v1/competitive/hierarchy"),
    ("POST", "/api/v1/competitive/whatif-bottleneck"),
    # AI. Every tool these call is read-only.
    ("POST", "/api/v1/ai/chat"),
    ("POST", "/api/v1/ai/explain"),
    ("POST", "/api/v1/ai/explain-variant"),
    ("POST", "/api/v1/ai/agent/run"),
    ("POST", "/api/v1/ai/text-to-bpmn"),
    ("POST", "/api/v1/ai/extract-log"),
    # OCEL compute on the seeded OCEL logs. /ocel/convert and /ocel/.../flatten
    # create new logs, so they stay blocked.
    ("POST", "/api/v1/ocel/{ocel_id}/state-aware"),
    ("POST", "/api/v1/ocel/{ocel_id}/improvement-report/explain"),
    ("POST", "/api/v1/ocel/{ocel_id}/improvement-report/narrate"),
    # Queues the report GET /improvement-report already computes for any
    # reader. At most one job runs per log, and it only fills the result cache.
    ("POST", "/api/v1/ocel/{ocel_id}/improvement-report/job"),
    # Task mining: string matching between the project's patterns and a log.
    ("POST", "/api/v1/task-mining/cross-link"),
    # Dashboard widget data is a read with a request body.
    ("POST", "/api/v1/dashboard-data/widget"),
    ("POST", "/api/v1/dashboard-data/shared/{share_token}/widgets/{widget_id}"),
    # Session housekeeping. None of these change the shared demo account: the
    # login routes ignore the bearer token the SPA attaches, and logout revokes
    # only the visitor's own token.
    ("POST", "/api/v1/auth/demo"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/login/json"),
    ("POST", "/api/v1/auth/logout"),
})


# Routes in write_guard.READ_ONLY_COMPUTE that the demo still refuses, with
# the reason. tests/test_demo_guard_allowlist.py fails when a compute route
# is in neither list, so a new one gets a decision.
DEMO_EXCLUDED_COMPUTE: dict[str, str] = {
    "POST /api/v1/analytics/sql-sandbox": (
        "runs arbitrary SQL on the event loop with no time limit (X-022)"
    ),
    "POST /api/v1/initiatives/measure-preview": (
        "only the create-initiative dialog calls it, and the demo can't create initiatives"
    ),
}


def _template_to_regex(template: str) -> re.Pattern[str]:
    parts = re.split(r"(\{[^}/]+\})", template)
    body = "".join("[^/]+" if p.startswith("{") else re.escape(p) for p in parts)
    return re.compile(body)


_ALLOWED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (method, _template_to_regex(template)) for method, template in sorted(DEMO_ALLOWED_WRITES)
)


def is_demo_request_allowed(method: str, path: str) -> bool:
    """True if the demo user may make this HTTP request.

    Read methods always pass. Any other method passes only when the path
    matches an entry in ``DEMO_ALLOWED_WRITES`` in full.
    """
    method = method.upper()
    if method in SAFE_METHODS:
        return True
    return any(m == method and pattern.fullmatch(path) for m, pattern in _ALLOWED_PATTERNS)


_READ_ONLY_DETAIL = (
    "Demo sessions are read-only. Self-host FlowMiner to upload logs, "
    "create projects, or change settings. See https://github.com/flowminer/flowminer."
)


def _bearer_tokens(scope) -> list[str]:
    """Every bearer token in the request's Authorization headers."""
    tokens = []
    for name, value in scope.get("headers", []):
        if name == b"authorization":
            header = value.decode("latin-1", errors="ignore")
            if header.lower().startswith("bearer "):
                token = header.split(None, 1)[1].strip()
                if token:
                    tokens.append(token)
    return tokens


def _websocket_tokens(scope) -> list[str]:
    """Every token a WebSocket handshake carries.

    streaming.py reads the token from ``Sec-WebSocket-Protocol: flowminer.jwt,
    <token>`` or the ``?token=`` query parameter. The guard collects all of
    them, so a decoy value can't hide the demo token from it.
    """
    tokens = []
    for name, value in scope.get("headers", []):
        if name == b"sec-websocket-protocol":
            tokens.extend(p.strip() for p in value.decode("latin-1", errors="ignore").split(",") if p.strip())
    query = parse_qs(scope.get("query_string", b"").decode("latin-1", errors="ignore"))
    tokens.extend(query.get("token", []))
    tokens.extend(_bearer_tokens(scope))
    return [t for t in tokens if t != "flowminer.jwt"]


class DemoWriteGuardMiddleware:
    """Make the anonymous demo account read-only.

    Only armed when ``settings.DEMO_MODE`` is true. For requests that
    authenticate as the demo user, it lets through read methods and the
    compute routes in ``DEMO_ALLOWED_WRITES``, and answers everything else
    with 403. WebSocket handshakes from the demo user are refused: the
    dashboard collaboration channel rebroadcasts whatever a client sends, and
    the streaming socket ingests events.

    Requests from other users, and requests without a token, pass through
    untouched. The route's own auth dependency handles those.

    Pure ASGI (not BaseHTTPMiddleware) to avoid buffering streaming
    responses from endpoints like ``/api/v1/ai/chat``.
    """

    def __init__(self, app) -> None:
        self.app = app
        # The demo user's UUID is resolved lazily on first request so
        # this middleware can be instantiated before the seeder runs.
        self._demo_user_id: str | None = None

    async def _resolve_demo_user_id(self) -> str | None:
        if self._demo_user_id is not None:
            return self._demo_user_id
        try:
            from sqlalchemy import select

            from app.database import async_session
            from app.models import User

            async with async_session() as session:
                result = await session.execute(
                    select(User.id).where(User.email == settings.DEMO_USER_EMAIL)
                )
                row = result.first()
                if row is None:
                    return None
                self._demo_user_id = str(row[0])
                return self._demo_user_id
        except Exception:
            logger.exception("demo guard: failed to resolve demo user id")
            return None

    async def _token_user_id(self, token: str) -> UUID | None:
        """The user a token authenticates as, or None if it doesn't resolve.

        Covers both shapes ``get_current_user`` accepts: a JWT (``sub``) and an
        ``fmk_`` API key. A token that doesn't resolve passes the guard, and
        the route's auth dependency then rejects it.
        """
        if token.startswith("fmk_"):
            try:
                from sqlalchemy import select

                from app.database import async_session
                from app.models import ApiKey

                key_hash = hashlib.sha256(token.encode()).hexdigest()
                async with async_session() as session:
                    result = await session.execute(
                        select(ApiKey.user_id).where(ApiKey.key_hash == key_hash)
                    )
                    row = result.first()
                return row[0] if row else None
            except Exception:
                logger.exception("demo guard: failed to resolve API key owner")
                return None
        try:
            import jwt

            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            return UUID(str(payload.get("sub") or ""))
        except Exception:
            return None

    async def _is_demo_user(self, tokens: list[str]) -> bool:
        """True if any of the tokens authenticates as the demo user."""
        if not tokens:
            return False
        demo_user_id = await self._resolve_demo_user_id()
        if demo_user_id is None:
            return False
        try:
            demo_uuid = UUID(str(demo_user_id))
        except ValueError:
            return False
        for token in tokens:
            if await self._token_user_id(token) == demo_uuid:
                return True
        return False

    async def __call__(self, scope, receive, send) -> None:
        if not settings.DEMO_MODE or scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        if scope["type"] == "websocket":
            if await self._is_demo_user(_websocket_tokens(scope)):
                await self._refuse_websocket(receive, send)
                return
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "").upper()
        if is_demo_request_allowed(method, scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        if not await self._is_demo_user(_bearer_tokens(scope)):
            await self.app(scope, receive, send)
            return

        body = json.dumps({"detail": _READ_ONLY_DETAIL, "demo_mode": True}).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 403,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    async def _refuse_websocket(receive, send) -> None:
        message = await receive()
        if message.get("type") != "websocket.connect":
            return
        # Closing before accept makes the server answer the handshake with 403.
        await send({"type": "websocket.close", "code": 1008, "reason": "demo session is read-only"})
