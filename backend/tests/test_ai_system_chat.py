"""The system context describes the installation, not one event log."""

from app.models import UserRole
from app.services.ai import llm
from tests.conftest import auth_header


async def test_system_context_lists_projects(client, make_user, db_session):
    from app.api.ai import _build_system_context

    user, token = await make_user(role=UserRole.admin)
    created = await client.post(
        "/api/v1/projects", json={"name": "Context Project"}, headers=auth_header(token)
    )
    assert created.status_code in (200, 201)

    text = await _build_system_context(db_session, user)

    assert "Context Project" in text
    assert "event log" in text.lower()


async def test_system_context_survives_empty_installation(client, make_user, db_session):
    from app.api.ai import _build_system_context

    user, _token = await make_user(role=UserRole.analyst)

    text = await _build_system_context(db_session, user)

    assert isinstance(text, str)
    assert text.strip() != ""
    assert "Projects visible to this user: 0" in text


async def test_system_chat_requires_auth(client):
    r = await client.post("/api/v1/ai/system-chat", json={"question": "hello"})
    assert r.status_code in (401, 403)


async def test_system_chat_streams_without_an_event_log(client, make_user, monkeypatch):
    _user, token = await make_user(role=UserRole.analyst)

    seen = {}

    async def fake_stream(system, user_msg, **kwargs):
        seen["system"] = system
        seen["user"] = user_msg
        yield "You have one project."
        yield " It has one log."

    monkeypatch.setattr(llm, "stream", fake_stream)

    r = await client.post(
        "/api/v1/ai/system-chat",
        json={"question": "which processes do I have?", "stream": True},
        headers=auth_header(token),
    )
    assert r.status_code == 200
    assert '"type": "chunk"' in r.text
    assert '"type": "done"' in r.text
    assert "You have one project." in r.text
    # The context block travels in the user prompt; `system` is the
    # standing system prompt, which does not carry installation data.
    assert "System context" in seen["user"]


async def test_system_chat_reports_stream_errors(client, make_user, monkeypatch):
    _user, token = await make_user(role=UserRole.analyst)

    async def broken_stream(system, user_msg, **kwargs):
        yield "partial"
        raise RuntimeError("provider exploded")

    monkeypatch.setattr(llm, "stream", broken_stream)

    r = await client.post(
        "/api/v1/ai/system-chat",
        json={"question": "summary?", "stream": True},
        headers=auth_header(token),
    )
    assert r.status_code == 200
    assert '"type": "error"' in r.text
    assert "provider exploded" in r.text


async def test_system_chat_non_streaming(client, make_user, monkeypatch):
    _user, token = await make_user(role=UserRole.analyst)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "One project.")

    r = await client.post(
        "/api/v1/ai/system-chat",
        json={"question": "summary?", "stream": False},
        headers=auth_header(token),
    )
    assert r.status_code == 200
    assert r.json()["answer"] == "One project."
