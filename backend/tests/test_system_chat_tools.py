"""Tool loop for the global "Ask AI" system chat endpoint."""

import json

from app.services.ai import llm


class FakeUser:
    id = 1
    email = "tester@example.org"
    username = "tester"


def _install_tool_capable(monkeypatch, ai_module, fake_stream):
    async def fake_build_system_context(db, current_user):
        return "Fake installation context."
    monkeypatch.setattr(ai_module, "_build_system_context", fake_build_system_context)
    monkeypatch.setattr(llm, "stream_with_tools", fake_stream)
    monkeypatch.setattr(llm, "_provider", lambda: "openrouter")
    monkeypatch.setattr(llm, "is_llm_configured", lambda: True)
    monkeypatch.setattr(llm, "model_for", lambda task=None: None)


async def _collect(resp):
    raw = b"".join([chunk if isinstance(chunk, bytes) else chunk.encode() async for chunk in resp.body_iterator])
    return [json.loads(line) for line in raw.decode().splitlines() if line.strip()]


async def test_system_chat_streams_tool_events(monkeypatch):
    from app.api import ai as ai_module

    seen = {}

    async def fake_stream_with_tools(system, user, tools, tool_runner, **kw):
        seen["system"] = system
        seen["user"] = user
        seen["tools"] = tools
        seen["kw"] = kw
        args = {"query": "bwi"}
        yield {"kind": "tool_start", "id": "call_1", "name": "web_search", "args": args}
        r = tool_runner("web_search", args)
        yield {"kind": "tool_result", "id": "call_1", "name": "web_search", "result": r}
        yield {"kind": "text", "text": "BWI ist eine Unternehmensberatung."}
        yield {"kind": "done"}

    _install_tool_capable(monkeypatch, ai_module, fake_stream_with_tools)
    # the runner must reach web_tools.web_search; stub it so no network is used
    from app.services.ai import web_tools
    monkeypatch.setattr(web_tools, "web_search",
                        lambda args, client=None: {"data": [{"title": "BWI", "url": "https://bwi.at"}],
                                                    "render": "1. BWI - https://bwi.at",
                                                    "summary": "BWI Beratung"})

    body = ai_module.SystemChatRequest(question="Wer ist BWI?", stream=True, use_tools=True)
    resp = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    events = await _collect(resp)
    kinds = [e["type"] for e in events]

    assert "tool_start" in kinds
    assert "tool_result" in kinds
    assert "warning" not in kinds
    assert any(e["type"] == "chunk" and "BWI" in e["text"] for e in events)
    assert kinds[-1] == "done"
    tr = next(e for e in events if e["type"] == "tool_result")
    assert tr["id"] == "call_1" and tr["name"] == "web_search"
    assert tr["result"]["data"][0]["url"] == "https://bwi.at"
    assert seen["tools"] is web_tools.WEB_TOOL_SCHEMAS
    assert "Fake installation context." in seen["user"]
    assert "Wer ist BWI?" in seen["user"]
    assert seen["system"] == ai_module._WEB_SYSTEM_PROMPT
    assert seen["kw"]["max_turns"] == 5


async def test_system_chat_emits_warning_on_tool_error(monkeypatch):
    from app.api import ai as ai_module
    from app.services.ai import web_tools

    async def fake_stream_with_tools(system, user, tools, tool_runner, **kw):
        args = {"query": "bwi"}
        yield {"kind": "tool_start", "id": "c1", "name": "web_search", "args": args}
        yield {"kind": "tool_result", "id": "c1", "name": "web_search", "result": tool_runner("web_search", args)}
        yield {"kind": "text", "text": "Ich konnte nicht suchen."}
        yield {"kind": "done"}

    _install_tool_capable(monkeypatch, ai_module, fake_stream_with_tools)
    monkeypatch.setattr(web_tools, "web_search",
                        lambda args, client=None: {"data": None, "render": None,
                                                    "summary": "Such-Kontingent aufgebraucht",
                                                    "error": "tavily_quota"})

    body = ai_module.SystemChatRequest(question="Wer ist BWI?")
    resp = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    events = await _collect(resp)
    kinds = [e["type"] for e in events]

    w = next(e for e in events if e["type"] == "warning")
    assert "Kontingent" in w["message"]
    # warning precedes the tool_result it belongs to
    assert kinds.index("warning") < kinds.index("tool_result")
    assert kinds[-1] == "done"


async def test_system_chat_unknown_tool_is_reported_not_raised(monkeypatch):
    from app.api import ai as ai_module

    async def fake_stream_with_tools(system, user, tools, tool_runner, **kw):
        yield {"kind": "tool_start", "id": "c9", "name": "nope", "args": {}}
        yield {"kind": "tool_result", "id": "c9", "name": "nope", "result": tool_runner("nope", {})}
        yield {"kind": "done"}

    _install_tool_capable(monkeypatch, ai_module, fake_stream_with_tools)
    body = ai_module.SystemChatRequest(question="x")
    resp = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    events = await _collect(resp)
    tr = next(e for e in events if e["type"] == "tool_result")
    assert tr["result"]["error"] == "unknown_tool"
    assert any(e["type"] == "warning" for e in events)


async def test_system_chat_tool_warning_maps_to_warning(monkeypatch):
    from app.api import ai as ai_module

    async def fake_stream_with_tools(system, user, tools, tool_runner, **kw):
        yield {"kind": "tool_warning", "text": "Tool loop hit the 5-turn limit."}
        yield {"kind": "done"}

    _install_tool_capable(monkeypatch, ai_module, fake_stream_with_tools)
    body = ai_module.SystemChatRequest(question="x")
    resp = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    events = await _collect(resp)
    assert events[0] == {"type": "warning", "message": "Tool loop hit the 5-turn limit."}
    assert events[-1] == {"type": "done"}


async def test_system_chat_stream_exception_becomes_error_event(monkeypatch):
    from app.api import ai as ai_module

    async def broken(system, user, tools, tool_runner, **kw):
        yield {"kind": "text", "text": "partial"}
        raise RuntimeError("provider exploded")

    _install_tool_capable(monkeypatch, ai_module, broken)
    body = ai_module.SystemChatRequest(question="x")
    resp = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    events = await _collect(resp)
    assert events[0]["type"] == "chunk"
    assert events[-1]["type"] == "error"
    assert "provider exploded" in events[-1]["message"]


async def test_system_chat_use_tools_false_uses_plain_stream(monkeypatch):
    from app.api import ai as ai_module

    called = {"tools": False, "plain": False}

    async def fake_stream_with_tools(*a, **kw):
        called["tools"] = True
        yield {"kind": "done"}

    async def fake_stream(system, user, **kw):
        called["plain"] = True
        yield "plain answer"

    _install_tool_capable(monkeypatch, ai_module, fake_stream_with_tools)
    monkeypatch.setattr(llm, "stream", fake_stream)
    body = ai_module.SystemChatRequest(question="x", use_tools=False)
    resp = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    events = await _collect(resp)
    assert called == {"tools": False, "plain": True}
    assert events[0] == {"type": "chunk", "text": "plain answer"}
    assert events[-1] == {"type": "done"}


async def test_system_chat_unsupported_provider_uses_plain_stream(monkeypatch):
    from app.api import ai as ai_module

    called = {"tools": False, "plain": False}

    async def fake_stream_with_tools(*a, **kw):
        called["tools"] = True
        yield {"kind": "done"}

    async def fake_stream(system, user, **kw):
        called["plain"] = True
        yield "plain"

    _install_tool_capable(monkeypatch, ai_module, fake_stream_with_tools)
    monkeypatch.setattr(llm, "_provider", lambda: "anthropic")
    monkeypatch.setattr(llm, "stream", fake_stream)
    body = ai_module.SystemChatRequest(question="x")
    resp = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    events = await _collect(resp)
    assert called == {"tools": False, "plain": True}
    assert events[-1] == {"type": "done"}


async def test_system_chat_non_stream_uses_complete_not_tools(monkeypatch):
    from app.api import ai as ai_module

    called = {"tools": False}

    async def fake_stream_with_tools(*a, **kw):
        called["tools"] = True
        yield {"kind": "done"}

    _install_tool_capable(monkeypatch, ai_module, fake_stream_with_tools)
    monkeypatch.setattr(llm, "complete", lambda *a, **k: "One project.")
    monkeypatch.setattr(llm, "call_with_tools", lambda *a, **k: (_ for _ in ()).throw(AssertionError("call_with_tools must not be used")))
    body = ai_module.SystemChatRequest(question="x", stream=False)
    out = await ai_module.ai_system_chat(body=body, db=None, current_user=FakeUser())
    assert out["answer"] == "One project."
    assert called["tools"] is False
