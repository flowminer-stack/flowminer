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
    listing = "\n".join(
        f"{i + 1}. {r['title']} - {r['url']}" for i, r in enumerate(data)
    ) or "Keine Treffer."
    summary = str(body.get("answer") or listing)[:TEXT_PREVIEW_LIMIT]
    # ponytail: render is None, the frontend renderer knows only chart shapes
    return {"data": data, "render": None, "summary": summary}


class _TextExtractor(HTMLParser):
    """Visible text only: skips script/style/noscript bodies. stdlib only."""
    _SKIP = {"script", "style", "noscript", "template"}

    def __init__(self):
        super().__init__()
        self._parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth:
            self._parts.append(data)

    def text(self) -> str:
        return _text_preview(" ".join(self._parts))


def _text_preview(text: str, limit: int = TEXT_PREVIEW_LIMIT) -> str:
    """Collapse whitespace and truncate."""
    return " ".join(text.split())[:limit]


def _extract(raw: bytes) -> str:
    parser = _TextExtractor()
    parser.feed(raw.decode("utf-8", "replace"))
    parser.close()
    return parser.text()


def fetch_web(args: dict, client: httpx.Client | None = None) -> dict:
    """Fetch a single public web page, extract visible text, return a render envelope."""
    url = str(args.get("url") or "").strip()
    if not url:
        return _error("empty_url", "Keine URL angegeben.")

    try:
        validate_public_url(url, allow_schemes={"http", "https"})
    except ValueError:  # UnsafeUrlError subclasses it; urlparse raises bare ValueError
        return _error("fetch_blocked", "Zugriff verweigert.")

    # An injected client with follow_redirects=True would follow the 302 into a
    # possibly private target that url_guard never validated. Refuse it outright.
    if getattr(client, "follow_redirects", False):
        return _error("fetch_blocked", "Zugriff verweigert.")

    _client = client or httpx.Client(timeout=DEFAULT_TIMEOUT_S, follow_redirects=False)
    owner = client is None
    try:
        try:
            with _client.stream("GET", url, headers={"User-Agent": "FlowMiner/1.0"}) as resp:
                if 300 <= resp.status_code < 400:
                    return _error(
                        "fetch_redirect_blocked", "Weiterleitungen werden nicht gefolgt."
                    )
                if resp.status_code >= 400:
                    return _error(
                        "fetch_http_error",
                        f"Seite nicht abrufbar (HTTP {resp.status_code}).",
                    )
                buf = bytearray()
                for chunk in resp.iter_bytes():
                    buf.extend(chunk)
                    if len(buf) >= MAX_BYTES:
                        break
                raw = bytes(buf[:MAX_BYTES])
                status = resp.status_code
        except (httpx.HTTPError, httpx.InvalidURL):
            return _error("fetch_unavailable", "Seite derzeit nicht erreichbar.")
    finally:
        if owner:
            _client.close()

    text = _extract(raw)
    return {
        "data": {"url": url, "status": status, "text_preview": text},
        "render": None,
        "summary": text or "Seite enthielt keinen lesbaren Text.",
    }
