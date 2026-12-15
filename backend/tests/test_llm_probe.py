"""probe() must report the real provider outcome instead of falling back."""

from app.services.ai import llm


def test_probe_reports_unconfigured_null_provider():
    """With the null provider there is nothing to test and no error."""
    result = llm.probe(provider="null")
    assert result["ok"] is False
    assert result["provider"] == "null"
    assert "no provider" in result["error"].lower()


def test_probe_surfaces_provider_exception(monkeypatch):
    """A failing provider call must reach the caller, not become null text."""

    def boom(*args, **kwargs):
        raise RuntimeError("401 invalid api key")

    monkeypatch.setattr(llm, "_provider", lambda: "openrouter")
    monkeypatch.setattr(llm, "_api_key", lambda p=None: "sk-or-v1-bogus")
    monkeypatch.setattr(llm, "_openrouter_complete", boom)

    result = llm.probe(provider="openrouter")

    assert result["ok"] is False
    assert "401 invalid api key" in result["error"]
    assert result["latency_ms"] >= 0


def test_probe_reports_success(monkeypatch):
    monkeypatch.setattr(llm, "_provider", lambda: "openrouter")
    monkeypatch.setattr(llm, "_api_key", lambda p=None: "sk-or-v1-good")
    monkeypatch.setattr(llm, "_openrouter_complete", lambda *a, **k: "pong")

    result = llm.probe(provider="openrouter", model="openai/gpt-4.1-mini")

    assert result["ok"] is True
    assert result["error"] is None
    assert result["model"] == "openai/gpt-4.1-mini"
