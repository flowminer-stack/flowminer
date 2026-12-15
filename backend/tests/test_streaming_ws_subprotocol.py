"""WebSocket auth through Sec-WebSocket-Protocol (``flowminer.jwt, <token>``).

The token moves out of the URL so it no longer lands in proxy access logs.
``?token=`` keeps working as a deprecated fallback. Auth still happens before
``accept()``, and the server must answer with the ``flowminer.jwt``
subprotocol or browsers drop the connection.
"""

import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import WebSocketDisconnect, status

from app.api import streaming
from app.api.deps import create_access_token
from app.models import Dashboard, EventLog
from tests.test_dashboard_collab_authz import _FakeWS, _seed


class _FakeLogWS(_FakeWS):
    async def receive_text(self):
        raise WebSocketDisconnect()


def _header(token: str) -> dict:
    return {"sec-websocket-protocol": f"flowminer.jwt, {token}"}


@pytest_asyncio.fixture
async def seeded(monkeypatch):
    engine, Session, owner, attacker, dashboard = await _seed()
    log = EventLog(id=uuid.uuid4(), project_id=dashboard.project_id, name="live.csv")
    cross = Dashboard(id=uuid.uuid4(), project_id=None, name="Portfolio", created_by=owner.id)
    async with Session() as s:
        s.add_all([log, cross])
        await s.commit()
    monkeypatch.setattr(streaming, "async_session", Session)
    yield owner, attacker, dashboard, log, cross
    await engine.dispose()


@pytest.mark.asyncio
async def test_dashboard_ws_accepts_token_from_subprotocol(seeded):
    owner, _attacker, dashboard, _log, _cross = seeded
    ws = _FakeWS(headers=_header(create_access_token({"sub": str(owner.id)})))
    await streaming.dashboard_collab_ws(ws, str(dashboard.id), token=None)
    assert ws.accepted is True
    assert ws.subprotocol == "flowminer.jwt"


@pytest.mark.asyncio
async def test_dashboard_ws_query_token_fallback(seeded):
    owner, _attacker, dashboard, _log, _cross = seeded
    ws = _FakeWS()
    await streaming.dashboard_collab_ws(
        ws, str(dashboard.id), token=create_access_token({"sub": str(owner.id)})
    )
    assert ws.accepted is True
    assert ws.subprotocol is None


@pytest.mark.asyncio
async def test_dashboard_ws_rejects_bad_header_token_before_accept(seeded):
    owner, _attacker, dashboard, _log, _cross = seeded
    ws = _FakeWS(headers=_header("not-a-jwt"))
    # A valid ?token= does not rescue a bad header token: the header wins.
    await streaming.dashboard_collab_ws(
        ws, str(dashboard.id), token=create_access_token({"sub": str(owner.id)})
    )
    assert ws.accepted is False
    assert ws.closed_code == status.WS_1008_POLICY_VIOLATION

    ws = _FakeWS(headers={"sec-websocket-protocol": "flowminer.jwt"})
    await streaming.dashboard_collab_ws(ws, str(dashboard.id), token=None)
    assert ws.accepted is False
    assert ws.closed_code == status.WS_1008_POLICY_VIOLATION


@pytest.mark.asyncio
async def test_dashboard_ws_cross_tenant_still_denied(seeded):
    _owner, attacker, dashboard, _log, _cross = seeded
    ws = _FakeWS(headers=_header(create_access_token({"sub": str(attacker.id)})))
    await streaming.dashboard_collab_ws(ws, str(dashboard.id), token=None)
    assert ws.accepted is False
    assert ws.closed_code == status.WS_1008_POLICY_VIOLATION


@pytest.mark.asyncio
async def test_cross_project_dashboard_ws_creator_only(seeded):
    owner, attacker, _dashboard, _log, cross = seeded
    assert await streaming._ws_can_access_dashboard(owner, str(cross.id)) is True
    assert await streaming._ws_can_access_dashboard(attacker, str(cross.id)) is False


@pytest.mark.asyncio
async def test_event_log_ws_subprotocol(seeded):
    owner, attacker, _dashboard, log, _cross = seeded
    ws = _FakeLogWS(headers=_header(create_access_token({"sub": str(owner.id)})))
    await streaming.websocket_endpoint(ws, log.id, token=None)
    assert ws.accepted is True
    assert ws.subprotocol == "flowminer.jwt"

    ws = _FakeLogWS(headers=_header(create_access_token({"sub": str(attacker.id)})))
    await streaming.websocket_endpoint(ws, log.id, token=None)
    assert ws.accepted is False
    assert ws.closed_code == status.WS_1008_POLICY_VIOLATION


def test_handshake_echoes_subprotocol(monkeypatch):
    """A real handshake through the app: the server answers with flowminer.jwt."""
    from fastapi.testclient import TestClient

    from app.main import app

    seen = {}

    async def fake_auth(token):
        seen["token"] = token
        return SimpleNamespace(email="viewer@example.com", is_active=True) if token == "good" else None

    async def allow(user, dashboard_id):
        return True

    monkeypatch.setattr(streaming, "_authenticate_ws", fake_auth)
    monkeypatch.setattr(streaming, "_ws_can_access_dashboard", allow)

    client = TestClient(app)
    with client.websocket_connect(
        f"/api/v1/streaming/dashboards/{uuid.uuid4()}", subprotocols=["flowminer.jwt", "good"]
    ) as ws:
        assert ws.accepted_subprotocol == "flowminer.jwt"
        presence = ws.receive_json()
        assert presence["type"] == "presence"
        assert presence["viewers"] == ["viewer@example.com"]
    assert seen["token"] == "good"

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(
            f"/api/v1/streaming/dashboards/{uuid.uuid4()}", subprotocols=["flowminer.jwt", "bad"]
        ):
            pass
