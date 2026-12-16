"""LLM provider calls: bounded in time and kept off the event loop (S-015)."""

from __future__ import annotations

import asyncio
import time

import pytest


class _RecordingClient:
    """Stands in for openai.OpenAI / anthropic.Anthropic and records its kwargs."""

    instances: list[dict] = []

    def __init__(self, **kwargs):
        type(self).instances.append(kwargs)
        self.chat = self
        self.completions = self
        self.messages = self

    def create(self, **_kwargs):
        raise TimeoutError("provider did not answer")


@pytest.fixture
def openai_provider(monkeypatch):
    import openai

    from app.services.ai import llm

    monkeypatch.setattr(llm, "_from_system_settings", lambda _key: None)
    monkeypatch.setenv("FLOWMINER_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    _RecordingClient.instances = []
    monkeypatch.setattr(openai, "OpenAI", _RecordingClient)
    return _RecordingClient.instances


def test_provider_clients_get_a_timeout_and_one_retry(openai_provider):
    from app.services.ai import llm

    llm.complete("system", "user")
    assert openai_provider == [{"api_key": "sk-test", "timeout": 60.0, "max_retries": 1}]


def test_the_timeout_is_configurable(openai_provider, monkeypatch):
    from app.services.ai import llm

    monkeypatch.setenv("FLOWMINER_LLM_TIMEOUT_SECONDS", "15")
    llm.complete("system", "user")
    assert openai_provider[0]["timeout"] == 15.0
    monkeypatch.setenv("FLOWMINER_LLM_TIMEOUT_SECONDS", "nonsense")
    llm.complete("system", "user")
    assert openai_provider[1]["timeout"] == 60.0


async def test_acomplete_runs_off_the_event_loop(monkeypatch):
    from app.services.ai import llm

    def slow(*_a, **_k):
        time.sleep(0.5)
        return "answer"

    monkeypatch.setattr(llm, "complete", slow)
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.02)
            ticks += 1

    t = asyncio.create_task(ticker())
    assert await llm.acomplete("s", "u") == "answer"
    t.cancel()
    assert ticks >= 10  # the loop kept running during the 0.5 s call


# ─── S-016 / U-003: say why there is no answer, never echo the prompt ────────

PROMPT = "Context: Total cases: 6. SECRET-CONTEXT-MARKER"


def test_unreachable_provider_is_not_reported_as_unconfigured(openai_provider):
    from app.services.ai import llm

    text = llm.complete("system", PROMPT)
    assert "No LLM provider is configured" not in text
    assert "(openai) did not answer" in text and "TimeoutError" in text
    assert "SECRET-CONTEXT-MARKER" not in text

    with pytest.raises(llm.LLMUnavailable) as exc:
        llm.complete("system", PROMPT, strict=True)
    assert exc.value.reason == llm.PROVIDER_ERROR


def test_no_provider_says_so_without_the_prompt(monkeypatch):
    from app.services.ai import llm

    monkeypatch.setattr(llm, "_from_system_settings", lambda _key: None)
    monkeypatch.setenv("FLOWMINER_LLM_PROVIDER", "null")
    text = llm.complete("system", PROMPT)
    assert text.startswith("No LLM provider is configured")
    assert "SECRET-CONTEXT-MARKER" not in text
    with pytest.raises(llm.LLMUnavailable) as exc:
        llm.complete("system", PROMPT, strict=True)
    assert exc.value.reason == llm.NOT_CONFIGURED


async def _log_for(client, make_user, db_session, tmp_path):
    from tests.dashboard_helpers import make_log, make_project

    _, token = await make_user()
    project_id = await make_project(client, token)
    return token, await make_log(db_session, project_id, tmp_path)


async def test_narrate_and_chat_without_a_provider(client, make_user, db_session, tmp_path, monkeypatch):
    from app.services.ai import llm
    from tests.conftest import auth_header

    monkeypatch.setattr(llm, "_from_system_settings", lambda _key: None)
    monkeypatch.setenv("FLOWMINER_LLM_PROVIDER", "null")
    token, log_id = await _log_for(client, make_user, db_session, tmp_path)
    h = auth_header(token)

    body = (await client.get(f"/api/v1/ai/narrate/{log_id}", headers=h)).json()
    assert body["markdown"] is None and body["llm_configured"] is False
    assert body["unavailable"]["reason"] == "not_configured"
    assert "Total cases" not in body["unavailable"]["message"]

    body = (await client.post("/api/v1/ai/chat", json={"event_log_id": log_id, "question": "q", "stream": False}, headers=h)).json()
    assert body["answer"] is None and body["unavailable"]["reason"] == "not_configured"

    r = await client.post("/api/v1/ai/chat", json={"event_log_id": log_id, "question": "q"}, headers=h)
    lines = [__import__("json").loads(x) for x in r.text.splitlines() if x.strip()]
    assert [x["type"] for x in lines] == ["unavailable", "done"]
    assert lines[0]["reason"] == "not_configured"

    body = (await client.get(f"/api/v1/ai/suggest-best-practice/{log_id}", headers=h)).json()
    assert body["recommendations"] == [] and body["unavailable"]["reason"] == "not_configured"


async def test_narrate_and_chat_with_an_unreachable_provider(
    client, make_user, db_session, tmp_path, openai_provider, monkeypatch
):
    import openai

    from tests.conftest import auth_header

    class _FailingStream(_RecordingClient):
        async def create(self, **_kwargs):
            raise ConnectionError("connection refused")

    monkeypatch.setattr(openai, "AsyncOpenAI", _FailingStream)
    token, log_id = await _log_for(client, make_user, db_session, tmp_path)
    h = auth_header(token)

    body = (await client.get(f"/api/v1/ai/narrate/{log_id}", headers=h)).json()
    assert body["markdown"] is None and body["llm_configured"] is True
    assert body["unavailable"]["reason"] == "provider_error"
    assert "TimeoutError" in body["unavailable"]["message"]

    for use_tools in (True, False):
        r = await client.post(
            "/api/v1/ai/chat",
            json={"event_log_id": log_id, "question": "q", "use_tools": use_tools},
            headers=h,
        )
        lines = [__import__("json").loads(x) for x in r.text.splitlines() if x.strip()]
        kinds = [x["type"] for x in lines]
        assert "unavailable" in kinds and kinds[-1] == "done", kinds
        msg = next(x for x in lines if x["type"] == "unavailable")
        assert msg["reason"] == "provider_error" and "ConnectionError" in msg["message"]


async def test_token_usage_from_a_worker_thread_is_written_on_the_callers_loop(monkeypatch):
    """The provider call runs in a thread. Its usage used to be written with
    asyncio.run() in that thread, driving the app's pooled database
    connections from a second loop, which segfaulted the API process."""
    import threading

    from app.services.ai import llm
    from app.services.infra import usage

    seen = []

    async def fake_record_usage(*_a, **_k):
        seen.append((asyncio.get_running_loop(), threading.get_ident()))

    monkeypatch.setattr(usage, "record_usage", fake_record_usage)

    def complete_in_thread(*_a, **_k):
        llm._record_token_usage(42)
        return "answer"

    monkeypatch.setattr(llm, "complete", complete_in_thread)
    with llm.usage_context(user=None, resource_id="x"):
        assert await llm.acomplete("s", "u") == "answer"
    await asyncio.sleep(0.05)
    assert seen == [(asyncio.get_running_loop(), threading.get_ident())]
