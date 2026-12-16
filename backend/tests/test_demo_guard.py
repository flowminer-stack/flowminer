"""The demo write guard is an allowlist (X-033).

The anonymous demo account is shared by every visitor of a DEMO_MODE install.
These tests send every non-GET operation in the app through the guard as the
demo user and check that only the compute routes the demo needs get through.
A new route is blocked until someone adds it to ``DEMO_ALLOWED_WRITES`` and to
``EXPECTED_ALLOWED`` below, so widening the allowlist always shows up in review.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.routing import Match

from app.api.deps import create_access_token
from app.main import app
from app.middleware import demo_guard
from app.middleware.demo_guard import DEMO_ALLOWED_WRITES, DemoWriteGuardMiddleware

DEMO_ID = uuid.uuid4()
OTHER_ID = uuid.uuid4()

# Deliberately a copy of DEMO_ALLOWED_WRITES: changing what the demo user may
# write takes an edit here too.
EXPECTED_ALLOWED = {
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
    ("POST", "/api/v1/analytics/benchmark"),
    ("POST", "/api/v1/analytics/sustainability"),
    ("POST", "/api/v1/analytics/text-to-widget"),
    ("POST", "/api/v1/competitive/bpmn-q"),
    ("POST", "/api/v1/competitive/cohort-significance"),
    ("POST", "/api/v1/competitive/filter-expression"),
    ("POST", "/api/v1/competitive/hierarchy"),
    ("POST", "/api/v1/competitive/whatif-bottleneck"),
    ("POST", "/api/v1/ai/chat"),
    ("POST", "/api/v1/ai/explain"),
    ("POST", "/api/v1/ai/explain-variant"),
    ("POST", "/api/v1/ai/agent/run"),
    ("POST", "/api/v1/ai/text-to-bpmn"),
    ("POST", "/api/v1/ai/extract-log"),
    ("POST", "/api/v1/ocel/{ocel_id}/state-aware"),
    ("POST", "/api/v1/ocel/{ocel_id}/improvement-report/explain"),
    ("POST", "/api/v1/ocel/{ocel_id}/improvement-report/narrate"),
    ("POST", "/api/v1/ocel/{ocel_id}/improvement-report/job"),
    ("POST", "/api/v1/task-mining/cross-link"),
    ("POST", "/api/v1/dashboard-data/widget"),
    ("POST", "/api/v1/dashboard-data/shared/{share_token}/widgets/{widget_id}"),
    ("POST", "/api/v1/auth/demo"),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/login/json"),
    ("POST", "/api/v1/auth/logout"),
}

# Writes the audit found open to the demo user (X-033) and the ETL route that
# leads to X-019. Each must be in the operation list and blocked.
MUST_BLOCK = {
    ("POST", "/api/v1/etl"),
    ("POST", "/api/v1/etl/{pipeline_id}/execute"),
    ("POST", "/api/v1/etl/{pipeline_id}/preview"),
    ("POST", "/api/v1/connectors"),
    ("POST", "/api/v1/event-logs/upload"),
    ("POST", "/api/v1/event-logs/{event_log_id}/column-mapping"),
    ("POST", "/api/v1/log-builder/upload-raw"),
    ("POST", "/api/v1/ocel/upload"),
    ("POST", "/api/v1/projects"),
    ("POST", "/api/v1/dashboards"),
    ("PUT", "/api/v1/dashboards/{dashboard_id}"),
    ("POST", "/api/v1/annotations"),
    ("POST", "/api/v1/streaming/ingest/{event_log_id}"),
    ("POST", "/api/v1/auth/mfa/enroll"),
    ("POST", "/api/v1/analytics/sql-sandbox"),
}


def _flat_routes() -> list:
    """Every route in dispatch order, including those inside included routers.

    FastAPI 0.168 keeps included routers as ``_IncludedRouter`` entries in
    ``app.routes``; older versions copy their routes in. Handle both.
    """
    flat = []
    for route in app.router.routes:
        contexts = getattr(route, "effective_route_contexts", None)
        if contexts is not None:
            flat.extend(contexts())
        else:
            flat.append(route)
    return flat


def _write_operations() -> set[tuple[str, str]]:
    """Every non-read operation: the OpenAPI schema plus routes hidden from it."""
    ops: set[tuple[str, str]] = set()
    for path, item in app.openapi()["paths"].items():
        for method in item:
            if method.upper() not in demo_guard.SAFE_METHODS:
                ops.add((method.upper(), path))
    for route in _flat_routes():
        for method in getattr(route, "methods", None) or ():
            if method not in demo_guard.SAFE_METHODS:
                ops.add((method, route.path))
    return ops


def _concrete(template: str) -> str:
    return re.sub(r"\{[^}/]+\}", lambda _m: str(uuid.uuid4()), template)


class _Inner:
    """Stands in for the app behind the guard and records what reached it."""

    def __init__(self):
        self.calls = 0

    async def __call__(self, scope, receive, send):
        self.calls += 1
        if scope["type"] == "http":
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"reached"})


@pytest.fixture
def guard(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "DEMO_MODE", True)

    async def resolve(self):
        return str(DEMO_ID)

    monkeypatch.setattr(DemoWriteGuardMiddleware, "_resolve_demo_user_id", resolve)
    inner = _Inner()
    return DemoWriteGuardMiddleware(inner), inner


async def _http(mw, method: str, path: str, headers: list[tuple[bytes, bytes]]) -> tuple[int, bytes]:
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": method, "path": path, "headers": headers, "query_string": b""}
    await mw(scope, receive, send)
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body


def _bearer(user_id: uuid.UUID) -> list[tuple[bytes, bytes]]:
    token = create_access_token({"sub": str(user_id)})
    return [(b"authorization", f"Bearer {token}".encode())]


def test_allowlist_matches_the_reviewed_copy():
    assert set(DEMO_ALLOWED_WRITES) == EXPECTED_ALLOWED


def test_every_read_only_compute_route_is_open_in_the_demo():
    """A POST that viewers may call because it only computes should work for
    demo visitors too, unless DEMO_EXCLUDED_COMPUTE says why not."""
    from app.api.write_guard import READ_ONLY_COMPUTE
    from app.middleware.demo_guard import DEMO_EXCLUDED_COMPUTE

    allowed = {f"{m} {p}" for m, p in DEMO_ALLOWED_WRITES}
    missing = sorted(set(READ_ONLY_COMPUTE) - allowed - set(DEMO_EXCLUDED_COMPUTE))
    assert missing == [], f"compute routes blocked in the demo without a reason: {missing}"
    # An exclusion must name a real compute route that the demo does block.
    for key, reason in DEMO_EXCLUDED_COMPUTE.items():
        assert key in READ_ONLY_COMPUTE
        assert key not in allowed
        assert reason.strip()


def test_every_allowlist_entry_is_a_real_route():
    ops = _write_operations()
    stale = EXPECTED_ALLOWED - ops
    assert not stale, f"allowlist entries with no matching route: {sorted(stale)}"
    missing = MUST_BLOCK - ops
    assert not missing, f"routes the test expects to block no longer exist: {sorted(missing)}"


@pytest.mark.asyncio
async def test_guard_blocks_every_write_outside_the_allowlist(guard):
    mw, inner = guard
    ops = _write_operations()
    assert len(ops) > 100, "the operation list looks incomplete"
    let_through, wrong_block = [], []
    for method, template in sorted(ops):
        before = inner.calls
        status, body = await _http(mw, method, _concrete(template), _bearer(DEMO_ID))
        reached = inner.calls > before
        if (method, template) in EXPECTED_ALLOWED:
            if not reached:
                wrong_block.append((method, template))
        else:
            if reached:
                let_through.append((method, template))
            else:
                assert status == 403 and json.loads(body)["demo_mode"] is True
    assert not let_through, f"the demo user can still write to: {let_through}"
    assert not wrong_block, f"compute routes the demo needs are blocked: {wrong_block}"
    assert not (MUST_BLOCK & EXPECTED_ALLOWED)


@pytest.mark.asyncio
async def test_guard_ignores_other_users_and_anonymous_requests(guard):
    mw, inner = guard
    for method, template in sorted(MUST_BLOCK):
        status, _ = await _http(mw, method, _concrete(template), _bearer(OTHER_ID))
        assert status == 200, (method, template)
        status, _ = await _http(mw, method, _concrete(template), [])
        assert status == 200, (method, template)


@pytest.mark.asyncio
async def test_guard_is_off_without_demo_mode(guard, monkeypatch):
    from app.config import settings

    mw, _inner = guard
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    status, _ = await _http(mw, "POST", "/api/v1/etl", _bearer(DEMO_ID))
    assert status == 200


@pytest.mark.asyncio
async def test_guard_needs_a_full_path_match(guard):
    mw, _inner = guard
    for path in (
        "/api/v1/mining/discover/../../etl",
        "/api/v1/mining/discoverx",
        "/api/v1/mining/cluster/a/b",
        "/api/v1/ai/chat/",
        "//api/v1/mining/discover",
    ):
        status, _ = await _http(mw, "POST", path, _bearer(DEMO_ID))
        assert status == 403, path


@pytest.mark.asyncio
async def test_guard_checks_every_authorization_header(guard):
    mw, _inner = guard
    headers = _bearer(OTHER_ID) + _bearer(DEMO_ID)
    status, _ = await _http(mw, "POST", "/api/v1/etl", headers)
    assert status == 403


def test_allowed_paths_route_to_the_allowed_operation():
    """A sample path for each allowlist entry must reach that route and no other."""
    for method, template in sorted(EXPECTED_ALLOWED):
        path = _concrete(template)
        scope = {"type": "http", "method": method, "path": path, "root_path": ""}
        first = None
        for route in _flat_routes():
            match, _ = route.matches(scope)
            if match == Match.FULL:
                first = route
                break
        assert first is not None and first.path == template, (template, first and first.path)


@pytest.mark.asyncio
async def test_demo_api_key_is_blocked(guard, monkeypatch, test_engine, make_user):
    """An ``fmk_`` API key owned by the demo user is the demo user too."""
    from app.models import ApiKey

    user, _ = await make_user()
    Session = async_sessionmaker(test_engine, expire_on_commit=False, class_=AsyncSession)
    raw = f"fmk_{uuid.uuid4().hex}"
    async with Session() as s:
        s.add(ApiKey(user_id=user.id, name="demo", key_hash=hashlib.sha256(raw.encode()).hexdigest(),
                     key_prefix=raw[:12]))
        await s.commit()
    monkeypatch.setattr("app.database.async_session", Session)

    async def resolve(self):
        return str(user.id)

    monkeypatch.setattr(DemoWriteGuardMiddleware, "_resolve_demo_user_id", resolve)
    mw, _inner = guard
    status, _ = await _http(mw, "POST", "/api/v1/etl", [(b"authorization", f"Bearer {raw}".encode())])
    assert status == 403
    status, _ = await _http(mw, "POST", "/api/v1/mining/discover",
                            [(b"authorization", f"Bearer {raw}".encode())])
    assert status == 200


async def _websocket(mw, headers, query: bytes = b"") -> list[dict]:
    sent: list[dict] = []
    incoming = [{"type": "websocket.connect"}]

    async def receive():
        return incoming.pop(0) if incoming else {"type": "websocket.disconnect", "code": 1000}

    async def send(message):
        sent.append(message)

    scope = {"type": "websocket", "path": f"/api/v1/streaming/ws/{uuid.uuid4()}",
             "headers": headers, "query_string": query}
    await mw(scope, receive, send)
    return sent


@pytest.mark.asyncio
async def test_demo_websocket_is_refused(guard):
    mw, inner = guard
    demo = create_access_token({"sub": str(DEMO_ID)})
    other = create_access_token({"sub": str(OTHER_ID)})

    sent = await _websocket(mw, [(b"sec-websocket-protocol", f"flowminer.jwt, {demo}".encode())])
    assert sent and sent[0]["type"] == "websocket.close" and sent[0]["code"] == 1008
    assert inner.calls == 0

    sent = await _websocket(mw, [], query=f"token={other}&token={demo}".encode())
    assert sent and sent[0]["type"] == "websocket.close", "a decoy token hid the demo token"
    assert inner.calls == 0

    await _websocket(mw, [(b"sec-websocket-protocol", f"flowminer.jwt, {other}".encode())])
    assert inner.calls == 1
