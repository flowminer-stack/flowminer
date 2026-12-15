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
