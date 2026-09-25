"""Web tool runners for the global "Ask AI" system chat.

These runners are deliberately df-free (chat_tools._RUNNERS binds every runner
to a pandas DataFrame, but the system chat has no df in scope to pass in) and
deliberately SYNC: stream_with_tools calls tool_runner(name, args) synchronously
inside the ASGI event loop, so an async runner (or a sync blocking bridge such
as run_in_executor here) would raise RuntimeError in that context.
"""

from __future__ import annotations

import httpx
from html.parser import HTMLParser

from app.services.ai import llm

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
                "search the web and return up to five results with title, url "
                "and snippet; use ONLY when the user asks about external, "
                "current or web-published information not in the installation "
                "context."
            ),
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_web",
            "description": (
                "fetch a single public web page by absolute http(s) URL and "
                "return its text preview; use when you already have a URL and "
                "need its body."
            ),
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
]


def _tavily_api_key() -> str:
    """DB setting tavily.api_key first, env TAVILY_API_KEY as fallback."""
    return llm._config("tavily.api_key", "TAVILY_API_KEY")


def _error(code: str, summary: str) -> dict:
    return {"data": None, "render": None, "summary": summary, "error": code}


def web_search(args: dict, client: httpx.Client | None = None) -> dict:
    """Run a Tavily search and return a render-ready envelope."""
    query = str(args.get("query") or "").strip()
    if not query:
        return _error("empty_query", "Leere Suchanfrage.")

    key = _tavily_api_key()
    if not key:
        return _error("tavily_not_configured", "Websuche ist nicht konfiguriert.")

    headers = {"Authorization": f"Bearer {key}"}
    payload = {"query": query, "include_answer": True, "max_results": 5}

    _client = client or httpx.Client(timeout=DEFAULT_TIMEOUT_S)
    owner = client is None
    try:
        try:
            resp = _client.post(TAVILY_ENDPOINT, headers=headers, json=payload)
        except httpx.HTTPError:
            return _error("tavily_unavailable", "Websuche derzeit nicht erreichbar.")
        if resp.status_code in (429, 432):
            return _error("tavily_quota", "Such-Kontingent aufgebraucht")
        if resp.status_code >= 400:
            return _error(
                "tavily_http_error", f"Websuche fehlgeschlagen (HTTP {resp.status_code})."
            )
        try:
            body = resp.json()
        except ValueError:
            return _error("tavily_bad_response", "Websuche lieferte eine ungültige Antwort.")
        if not isinstance(body, dict):
            return _error("tavily_bad_response", "Websuche lieferte eine ungültige Antwort.")
    finally:
        if owner:
            _client.close()

    raw_results = body.get("results")
    if not isinstance(raw_results, list):
        raw_results = []
    data = []
    for r in raw_results[:5]:
        if not isinstance(r, dict):
            continue
        data.append(
            {
                "title": r.get("title") or "",
                "url": r.get("url") or "",
                "content": r.get("content") or "",
                "score": r.get("score"),
            }
        )
    render = "\n".join(
        f"{i + 1}. {r.get('title')} - {r.get('url')}" for i, r in enumerate(data)
    ) or "Keine Treffer."
    summary = (body.get("answer") or render)[:TEXT_PREVIEW_LIMIT]
    return {"data": data, "render": render, "summary": summary}
