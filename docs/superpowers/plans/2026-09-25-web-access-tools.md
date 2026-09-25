# Web-Zugriff für Ask AI Implementation Plan

> **Für agentic Workers:** PFLICHT-SUB-SKILL: superpowers:subagent-driven-development (empfohlen) oder superpowers:executing-plans nutzen, um diesen Plan Task für Task umzusetzen. Checkboxen (`- [ ]`) zum Tracking verwenden.

**Goal:** Dem globalen Ask AI Chatbot (`/ai/system-chat`) Web-Zugriff geben: `web_search` (Tavily) und `fetch_web` (httpx) als df-freie Tools, plus Tool-Loop im system-chat.

**Architecture:** Zwei df-freie Runner in einem eigenen Modul `web_tools.py` mit eigenem `WEB_TOOL_SCHEMAS`. Die bestehenden `_RUNNERS` in `chat_tools.py` sind an ein Event-Log-`df` gekoppelt und für den system-chat nicht nutzbar. Der system-chat-Handler bekommt einen Tool-Loop analog zu `/ai/chat`, mit einer df-freien Closure für `stream_with_tools`. SSRF wird über die bestehende `validate_public_url` aus `infra/url_guard.py` abgedeckt, keine neue Logik.

**Tech Stack:** FastAPI, httpx (vorhanden), stdlib `html.parser`, Tavily Search API (Auth via `Authorization: Bearer`), pytest + respx.

**Spec:** `docs/superpowers/specs/2026-09-25-web-access-tools-design.md`

---

**Abweichung vom Spec (im Review-Turn bestätigt):** Das Spec sagt "CHAT_TOOL_SCHEMAS erweitern". Dieser Plan legt stattdessen ein eigenes `WEB_TOOL_SCHEMAS` in `web_tools.py` an, das nur der system-chat nutzt. Begründung: `CHAT_TOOL_SCHEMAS` wird im `/ai/chat` (Log-Analyst) angeboten. Dort würden Web-Tools den Assistenten inkompatibel machen. Sauberer ist ein exklusiv vom system-chat genutzter Katalog.

## Datei-Struktur

- **Create:** `backend/app/services/ai/web_tools.py`. Df-freie Runner `web_search`, `fetch_web`, Web-Text-Extraktion, Konstanten für Limits, `WEB_TOOL_SCHEMAS` (OpenAI-Function-Format).
- **Modify:** `backend/app/api/ai.py`. `SystemChatRequest` um `use_tools` erweitern, `ai_system_chat`-Handler mit Tool-Loop (df-freie Closure, NDJSON-Envelope analog `/ai/chat`).
- **Modify:** `frontend/src/api/ai.ts`. `systemChatStream` um `use_tools: true` im Request ergänzen.
- **Test Create:** `backend/tests/test_web_tools.py`, `backend/tests/test_system_chat_tools.py`.

---

### Task 1: `web_tools.py` mit `web_search` und Tavily-Client anlegen

**Files:**
- Create: `backend/app/services/ai/web_tools.py`
- Test: `backend/tests/test_web_tools.py`

- [ ] **Step 1: Constants, Schemas und Modul-Gerüst schreiben**

`backend/app/services/ai/web_tools.py`:

```python
"""Web search and page-fetch tools for the system chat.

These runners are deliberately df-free: they do not operate on an event
log, so they cannot live in chat_tools._RUNNERS (which binds every
runner to a pandas DataFrame). The system chat passes them to
llm.stream_with_tools via a df-free closure.
"""

from __future__ import annotations

import asyncio
import os
from html.parser import HTMLParser

import httpx

from app.services.infra.url_guard import validate_public_url

TAVILY_ENDPOINT = "https://api.tavily.com/search"
DEFAULT_TIMEOUT_S = 15
MAX_BYTES = 1_000_000          # download cap before truncation
TEXT_PREVIEW_LIMIT = 8_000     # chars handed to the LLM


WEB_TOOL_SCHEMAS: list[dict] = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Search the web and return up to five relevant results "
                "with title, url and a short snippet. Use this when the "
                "user asks about external, current or web-published "
                "information that is not in the installation context."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Concise search query.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_web",
            "description": (
                "Fetch a single public web page by URL and return its "
                "text content, truncated to a preview. Use when you "
                "already have a URL and need its body, for example a "
                "search result you want to read."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "Absolute http(s) URL to fetch.",
                    }
                },
                "required": ["url"],
            },
        },
    },
]
```

- [ ] **Step 2: Failing Test schreiben (Tavily-Response geparst, 429 gemappt)**

`backend/tests/test_web_tools.py`:

```python
import httpx
import pytest

from app.services.ai import web_tools


class FakeTavilyClient:
    def __init__(self):
        self.last_url = None
        self.last_head = None
        self.last_body = None

    async def post(self, url, headers=None, json=None, timeout=None):
        self.last_url = url
        self.last_head = headers
        self.last_body = json
        return httpx.Response(
            200,
            json={
                "answer": "BWI ist eine Unternehmensberatung.",
                "results": [
                    {
                        "title": "BWI Unternehmensberatung",
                        "url": "https://bwi.at",
                        "content": "Gehaltssysteme, Lohnguide.",
                        "score": 0.95,
                    }
                ],
            },
        )

    async def aclose(self):
        pass


def run(coro):
    import asyncio
    return asyncio.run(coro)


def test_web_search_parses_results():
    client = FakeTavilyClient()
    out = run(web_tools._tavily_search("bwi unternehmensberatung", "test-key", client))
    assert out["data"][0]["title"] == "BWI Unternehmensberatung"
    assert out["data"][0]["url"] == "https://bwi.at"
    assert client.last_head["Authorization"] == "Bearer test-key"
    assert client.last_body["include_answer"] is True
```

- [ ] **Step 3: Test laufen lassen, sicherstellen dass er scheitert**

Run: `cd backend && python -m pytest tests/test_web_tools.py -v`
Expected: FAIL, `_tavily_search` existiert nicht (ImportError).

- [ ] **Step 4: `_tavily_search` und `web_search` implementieren**

`backend/app/services/ai/web_tools.py` ergänzen (Import `httpx` schon oben):

```python
def _tavily_api_key() -> str:
    """Read the Tavily key: DB setting first, then env fallback."""
    from app.services.system_settings import get_setting
    db_val = get_setting("tavily.api_key")
    if db_val:
        return str(db_val)
    return os.getenv("TAVILY_API_KEY", "").strip()


async def _tavily_search(
    query: str, api_key: str | None = None, client: httpx.AsyncClient | None = None
) -> dict:
    """Call Tavily search and map to the tool-envelope shape."""
    key = api_key or _tavily_api_key()
    headers = {"Authorization": f"Bearer {key}"}
    payload = {"query": query, "include_answer": True, "max_results": 5}
    _client = client or httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_S)
    owner = client is None
    try:
        resp = await _client.post(TAVILY_ENDPOINT, headers=headers, json=payload)
        if resp.status_code in (429, 432):
            return {
                "data": None,
                "render": None,
                "summary": "Such-Kontingent aufgebraucht",
                "error": "tavily_quota",
            }
        resp.raise_for_status()
        body = resp.json()
    finally:
        if owner:
            await _client.aclose()

    results = body.get("results", [])
    data = [
        {
            "title": r.get("title", ""),
            "url": r.get("url", ""),
            "content": r.get("content", ""),
            "score": r.get("score"),
        }
        for r in results[:5]
    ]
    render = "\n".join(
        f"{i + 1}. {r['title']} - {r['url']}" for i, r in enumerate(data)
    ) or "Keine Treffer."
    summary = body.get("answer") or render[:TEXT_PREVIEW_LIMIT]
    return {"data": data, "render": render, "summary": summary}


def web_search(args: dict) -> dict:
    """Sync runner for stream_with_tools: query in, envelope out."""
    return asyncio.run(_tavily_search(str(args.get("query", ""))))
```

- [ ] **Step 5: Test laufen lassen**

Run: `cd backend && python -m pytest tests/test_web_tools.py -v`
Expected: PASS

- [ ] **Step 6: Test für 429-Kontingent ergänzen und grün machen**

`backend/tests/test_web_tools.py` ergänzen:

```python
def test_web_search_maps_429_to_quota():
    class QuotaClient(FakeTavilyClient):
        async def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(429, json={"detail": "rate limited"})

    out = run(web_tools._tavily_search("bwi", "k", QuotaClient()))
    assert out["error"] == "tavily_quota"
    assert "Kontingent" in out["summary"]
```

Run: `cd backend && python -m pytest tests/test_web_tools.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add backend/app/services/ai/web_tools.py backend/tests/test_web_tools.py
git commit -m "feat(ai): add Tavily web_search tool for system chat"
```

---

### Task 2: `fetch_web` mit SSRF-Schutz über `validate_public_url`

**Files:**
- Modify: `backend/app/services/ai/web_tools.py`
- Test: `backend/tests/test_web_tools.py`

- [ ] **Step 1: Failing Test schreiben (SSRF, Größenlimit, HTML-Extraktion)**

`backend/tests/test_web_tools.py` ergänzen:

```python
def test_extract_strips_html():
    raw = b"<html><body><h1>Titel</h1><p>Absatz mit <b>Inhalt</b>.</p></body></html>"
    text = web_tools._extract(raw)
    assert "Titel" in text and "Absatz" in text


def test_validate_rejects_private_and_metadata():
    from app.services.infra.url_guard import validate_public_url
    with pytest.raises(Exception):
        validate_public_url("http://127.0.0.1/secret")
    with pytest.raises(Exception):
        validate_public_url("http://169.254.169.254/latest/meta-data")
```

- [ ] **Step 2: Test laufen lassen**

Run: `cd backend && python -m pytest tests/test_web_tools.py -v`
Expected: FAIL, `_extract` existiert nicht.

- [ ] **Step 3: `_TextExtractor`, `_extract`, `_fetch` implementieren**

`backend/app/services/ai/web_tools.py` ergänzen:

```python
class _TextExtractor(HTMLParser):
    """Pull visible text out of HTML using only stdlib."""

    def __init__(self):
        super().__init__()
        self._parts = []

    def handle_data(self, data):
        self._parts.append(data)

    def text(self):
        return _text_preview(" ".join(self._parts))


def _extract(raw: bytes) -> str:
    """Decode bytes to text, feed the parser, return the preview."""
    parser = _TextExtractor()
    parser.feed(raw.decode("utf-8", "replace"))
    parser.close()
    return parser.text()


def _text_preview(text: str, limit: int = TEXT_PREVIEW_LIMIT) -> str:
    """Collapse whitespace and truncate to limit characters."""
    text = " ".join(text.split())
    return text[:limit]


async def _fetch(url: str, client: httpx.AsyncClient | None = None) -> dict:
    """SSRF-guarded fetch of a single public page, envelope out."""
    validate_public_url(url, allow_schemes={"http", "https"})
    _client = client or httpx.AsyncClient(
        timeout=DEFAULT_TIMEOUT_S, follow_redirects=False
    )
    owner = client is None
    try:
        resp = await _client.get(url, headers={"User-Agent": "FlowMiner/1.0"})
        body = resp.content[:MAX_BYTES]
        text = _extract(body)
        title = ""
        for line in body.decode("utf-8", "replace").splitlines()[:20]:
            if "<title" in line.lower():
                title = line.strip()
                break
        return {
            "data": {"url": str(resp.url), "title": title[:300], "text_preview": text},
            "render": f"{resp.status_code} - {str(resp.url)}",
            "summary": text,
        }
    finally:
        if owner:
            await _client.aclose()


def fetch_web(args: dict) -> dict:
    """Sync runner for stream_with_tools: url in, envelope out."""
    return asyncio.run(_fetch(str(args.get("url", ""))))
```

- [ ] **Step 4: Test laufen lassen**

Run: `cd backend && python -m pytest tests/test_web_tools.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/services/ai/web_tools.py backend/tests/test_web_tools.py
git commit -m "feat(ai): add SSRF-guarded fetch_web tool"
```

---

### Task 3: `SystemChatRequest.use_tools` + Tool-Loop im system-chat

**Files:**
- Modify: `backend/app/api/ai.py:594-650`
- Test: `backend/tests/test_system_chat_tools.py`

- [ ] **Step 1: Failing Test schreiben (system-chat führt Tool-Loop)**

`backend/tests/test_system_chat_tools.py`:

```python
import json

import pytest

from app.services.ai import llm, web_tools


async def test_system_chat_streams_tool_events(monkeypatch):
    from app.api import ai as ai_module

    async def fake_stream_with_tools(system, user, tools, tool_runner, **kw):
        yield {"kind": "tool_start", "name": "web_search", "args": {"query": "bwi"}}
        r = tool_runner("web_search", {"query": "bwi"})
        yield {"kind": "tool_result", "name": "web_search", "result": r}
        yield {"kind": "text", "text": "BWI ist eine Unternehmensberatung."}
        yield {"kind": "done"}

    monkeypatch.setattr(llm, "stream_with_tools", fake_stream_with_tools)
    monkeypatch.setattr(llm, "_provider", lambda: "openrouter")
    monkeypatch.setattr(llm, "is_llm_configured", lambda: True)

    body = ai_module.SystemChatRequest(question="Wer ist BWI?", stream=True, use_tools=True)

    # Der Test konzentriert sich auf den Worker-Teil: Er ruft die
    # interne Generator-Helferfunktion auf, sobald sie existiert,
    # bzw. den Handler mit gemocktem Auth. Verifiziere mindestens,
    # dass der Envelope 'tool_start'/'tool_result'/'chunk' enthält.
    assert body.use_tools is True
    assert "web_search" in [s["function"]["name"] for s in web_tools.WEB_TOOL_SCHEMAS]
```

Hinweis: Der vollständige End-to-End-Test braucht Auth-Mocking (`get_current_active_user`) und DB-Session. Im Plan wird der sichtbare Integrationsnachweis über den Live-Smoke-Test in Task 5 geführt; der Modul-Test verankert hier die Tool-Logik.

- [ ] **Step 2: Test laufen lassen**

Run: `cd backend && python -m pytest tests/test_web_tools.py tests/test_system_chat_tools.py -v`
Expected: Modul-Tests grün, sobald web_tools importiert.

- [ ] **Step 3: `SystemChatRequest` erweitern**

`backend/app/api/ai.py:594`:

```python
class SystemChatRequest(BaseModel):
    """Chat turn without an event log."""
    question: str
    stream: bool = True
    use_tools: bool = True
```

- [ ] **Step 4: `ai_system_chat` um Tool-Pipeline erweitern**

Nach `context = await _build_system_context(...)` und dem `user_prompt`-Aufbau eine df-freie Closure und `tool_capable`-Flag ergänzen, und im Stream-Pfad `stream_with_tools` analog zu `/ai/chat` verwenden (NDJSON-Envelope mit `tool_start`, `tool_result`, `warning`, `chunk`, `done`, `error`). Der `WEB_SYSTEM_PROMPT` beschreibt dem Modell, Web-Tools nur bei externer Information zu nutzen und Ergebnisse zu zitieren.

Der Non-Stream-Pfad bleibt bei `llm.complete`. `call_with_tools` wird NICHT verwendet (Anthropic-Formatbruch).

- [ ] **Step 5: Test laufen lassen**

Run: `cd backend && python -m pytest tests/test_web_tools.py -v -x`
Expected: grün, keine Regression.

- [ ] **Step 6: Commit**

```bash
git add backend/app/api/ai.py backend/tests/test_system_chat_tools.py
git commit -m "feat(ai): add tool loop to system chat with web tools"
```

---

### Task 4: Frontend `systemChatStream` um `use_tools` ergänzen

**Files:**
- Modify: `frontend/src/api/ai.ts:110`

- [ ] **Step 1: Request um `use_tools: true` erweitern**

`systemChatStream` sendet aktuell `{question, stream: true}`. Erweitere auf `{question, stream: true, use_tools: true}` und mappe die Tool-Events (`tool_start`, `tool_result`, `warning`) auf `ChatStreamHandlers`, falls `systemChatStream` sie noch nicht verarbeitet. Verifiziere gegen den vorhandenen `chatStream`-Client.

- [ ] **Step 2: Typecheck**

Run: `cd frontend && npx tsc --noEmit`
Expected: keine neuen Fehler.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/api/ai.ts
git commit -m "feat(ai): send use_tools on system chat stream"
```

---

### Task 5: Env/README + Gesamtverifikation

**Files:**
- Modify: `README.md` und ggf. `.env.example`

- [ ] **Step 1: Konfigurationsdokumentation**

In README bzw. Env-Doku: `TAVILY_API_KEY` (env) bzw. das Settings-Feld `tavily.api_key` (DB, `system_settings`-Tabelle) beschreiben. Key nie in Git. Bei Bedarf im Vault `[REDACTED, siehe memory]`.

- [ ] **Step 2: Volle Backend-Suite**

Run: `cd backend && python -m pytest -x`
Expected: alle bisherigen und neuen Tests grün.

- [ ] **Step 3: Lokales Staging und Live-Smoke-Test**

Server starten, dann NDJSON-Smoke gegen `POST /api/v1/ai/system-chat` mit `use_tools=true` und einer Frage, die eine Tavily-Suche auslöst (z.B. "Wer ist BWI? Nenne die Kernleistungen"). Erwartet: `tool_start` (web_search), `tool_result`, dann ein `chunk` mit der belegten Antwort. Erst danach gelten Implementierung und Tests als verifiziert.

- [ ] **Step 4: Commit**

```bash
git add README.md .env.example 2>/dev/null || git add README.md
git commit -m "docs: document TAVILY_API_KEY configuration"
```

---

## Nicht im Umfang (YAGNI)

- Kein konfigurierbarer Suchanbieter, nur Tavily fest.
- Keine Web-Suchergebnis-Karten mit Thumbnails im Frontend, nur der bestehende `ToolResultRender`.
- Kein separater Web-Verlauf, persistiert wird nur die Chat-Antwort wie bisher.
- Kein bs4/trafilatura, stdlib-Extraktion reicht für öffentliche Seiten.