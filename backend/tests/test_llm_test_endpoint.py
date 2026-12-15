"""POST /system-settings/llm/test reports the true provider state."""

from app.models import UserRole
from app.services.ai import llm
from tests.conftest import auth_header


async def test_requires_admin(client, make_user):
    _user, token = await make_user(role=UserRole.viewer)
    r = await client.post("/api/v1/system-settings/llm/test", headers=auth_header(token))
    assert r.status_code == 403


async def test_reports_success(client, make_user, monkeypatch):
    _admin, token = await make_user(role=UserRole.admin)
    monkeypatch.setattr(
        llm,
        "probe",
        lambda **kw: {"ok": True, "provider": "openrouter", "model": "m",
                      "latency_ms": 42, "error": None, "sample": "pong"},
    )
    r = await client.post("/api/v1/system-settings/llm/test", headers=auth_header(token))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["latency_ms"] == 42


async def test_reports_failure_without_leaking_key(client, make_user, monkeypatch):
    _admin, token = await make_user(role=UserRole.admin)
    monkeypatch.setattr(
        llm,
        "probe",
        lambda **kw: {"ok": False, "provider": "openrouter", "model": "m",
                      "latency_ms": 7, "error": "RuntimeError: 401 invalid api key",
                      "sample": None},
    )
    r = await client.post("/api/v1/system-settings/llm/test", headers=auth_header(token))
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert "401" in body["error"]
    assert "sk-or" not in r.text
