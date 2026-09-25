import contextlib
import json

import httpx

from app.services.ai import web_tools


class FakeTavilyClient:
    """Sync stand-in for httpx.Client, so tests need no network."""

    def __init__(self):
        self.last_url = None
        self.last_head = None
        self.last_body = None

    def post(self, url, headers=None, json=None, timeout=None):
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


class RaisingClient(FakeTavilyClient):
    """Injected client whose ``post`` raises a caller-supplied exception."""

    def __init__(self, exc):
        super().__init__()
        self.exc = exc

    def post(self, url, headers=None, json=None, timeout=None):
        raise self.exc


def test_web_search_parses_results(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")
    client = FakeTavilyClient()
    out = web_tools.web_search({"query": "bwi unternehmensberatung"}, client=client)
    assert client.last_url == web_tools.TAVILY_ENDPOINT
    assert out["data"][0]["title"] == "BWI Unternehmensberatung"
    assert out["data"][0]["url"] == "https://bwi.at"
    assert client.last_head["Authorization"] == "Bearer test-key"
    assert "api_key" not in client.last_body
    assert client.last_body["include_answer"] is True
    assert client.last_body["max_results"] == 5
    assert out["summary"] == "BWI ist eine Unternehmensberatung."
    assert "error" not in out


def test_web_search_maps_429_to_quota(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class QuotaClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(429, json={"detail": "rate limited"})

    out = web_tools.web_search({"query": "bwi"}, client=QuotaClient())
    assert out["error"] == "tavily_quota"
    assert "Kontingent" in out["summary"]
    assert out["data"] is None


def test_web_search_maps_432_to_quota(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class PlanLimitClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(432, json={"detail": "plan limit"})

    out = web_tools.web_search({"query": "bwi"}, client=PlanLimitClient())
    assert out["error"] == "tavily_quota"


def test_web_search_empty_query_returns_error_without_network(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    client = RaisingClient(AssertionError("network must not be called for empty query"))
    out = web_tools.web_search({"query": "   "}, client=client)
    assert out["error"] == "empty_query"
    assert out["data"] is None


def test_web_search_missing_key_returns_error_without_network(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "")

    client = RaisingClient(AssertionError("network must not be called without key"))
    out = web_tools.web_search({"query": "bwi"}, client=client)
    assert out["error"] == "tavily_not_configured"
    assert out["data"] is None


def test_web_search_non_json_2xx_returns_error(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class HtmlClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(200, text="<html>maintenance</html>")

    out = web_tools.web_search({"query": "bwi"}, client=HtmlClient())
    assert out["error"] == "tavily_bad_response"
    assert out["data"] is None


def test_web_search_tolerates_malformed_results(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class OopsClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(200, json={"results": "oops"})

    out = web_tools.web_search({"query": "bwi"}, client=OopsClient())
    assert out["data"] == []
    assert out["render"] is None
    assert out["summary"] == "Keine Treffer."
    assert "error" not in out

    class JunkClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(
                200, json={"results": [{"title": "x"}, "junk"]}
            )

    out = web_tools.web_search({"query": "bwi"}, client=JunkClient())
    assert len(out["data"]) == 1
    assert out["data"][0]["title"] == "x"
    assert out["data"][0]["url"] == ""


def test_web_search_network_error_returns_envelope(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    client = RaisingClient(httpx.ConnectError("boom"))
    out = web_tools.web_search({"query": "bwi"}, client=client)
    assert out["error"] == "tavily_unavailable"


def test_web_search_non_string_answer_returns_string(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class IntAnswerClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(
                200,
                json={
                    "answer": 42,
                    "results": [
                        {"title": "bwi", "url": "https://bwi.at", "content": "x"}
                    ],
                },
            )

    out = web_tools.web_search({"query": "bwi"}, client=IntAnswerClient())
    assert out["summary"] == "42"
    assert out["data"][0]["title"] == "bwi"
    assert "error" not in out


def test_web_search_caps_results_at_five(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class SixClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            results = [
                {"title": f"t{i}", "url": f"https://e{i}.at", "content": "x"}
                for i in range(6)
            ]
            return httpx.Response(200, json={"results": results})

    out = web_tools.web_search({"query": "bwi"}, client=SixClient())
    assert len(out["data"]) == 5
    assert len(out["summary"].splitlines()) == 5


def test_web_search_truncates_summary(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class LongAnswerClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(200, json={"answer": "a" * 9000})

    out = web_tools.web_search({"query": "bwi"}, client=LongAnswerClient())
    assert len(out["summary"]) == web_tools.TEXT_PREVIEW_LIMIT


def test_web_search_summary_falls_back_to_listing(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class NoAnswerClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(
                200,
                json={"results": [{"title": "bwi", "url": "https://bwi.at", "content": "x"}]},
            )

    out = web_tools.web_search({"query": "bwi"}, client=NoAnswerClient())
    assert out["render"] is None
    assert out["summary"] == "1. bwi - https://bwi.at"


def test_web_search_non_dict_body_returns_error(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class ListBodyClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(200, json=["x"])

    out = web_tools.web_search({"query": "bwi"}, client=ListBodyClient())
    assert out["error"] == "tavily_bad_response"
    assert out["data"] is None


def test_web_search_401_returns_http_error(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class UnauthClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(401, json={"detail": "invalid key"})

    out = web_tools.web_search({"query": "bwi"}, client=UnauthClient())
    assert out["error"] == "tavily_http_error"
    assert "401" in out["summary"]


class FakeStreamResponse:
    """Minimal stand-in for httpx streaming responses."""

    def __init__(self, status_code, body: bytes, url="https://example.org/page"):
        self.status_code = status_code
        self._body = body
        self.url = url
        self.headers = {}
        self.consumed = 0

    def iter_bytes(self):
        # yield in small pieces so the cap logic is exercised
        for i in range(0, len(self._body), 4096):
            self.consumed += min(4096, len(self._body) - i)
            yield self._body[i:i + 4096]


class FakeFetchClient:
    """Sync stand-in for httpx.Client whose stream returns one canned response."""

    def __init__(self, response=None, exc=None):
        self.response = response
        self.exc = exc
        self.calls = []

    @contextlib.contextmanager
    def stream(self, method, url, headers=None):
        self.calls.append((method, url, headers))
        if self.exc:
            raise self.exc
        yield self.response


GOOD_HTML = (
    b"<html><head><style>p{}</style><script>var x=1;</script></head>"
    b"<body><h1>Titel</h1><p>Absatz mit <b>Inhalt</b>.</p></body></html>"
)


def test_extract_strips_html_and_scripts():
    text = web_tools._extract(GOOD_HTML)
    assert "Titel" in text
    assert "Absatz mit Inhalt" in text
    assert "var x" not in text
    assert "p{}" not in text


def test_text_preview_collapses_and_truncates():
    assert web_tools._text_preview("a   b\n\nc", limit=3) == "a b"


def test_fetch_web_returns_text_preview(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(FakeStreamResponse(200, GOOD_HTML))
    out = web_tools.fetch_web({"url": "https://example.org/page"}, client=client)
    assert out["data"]["url"] == "https://example.org/page"
    assert out["data"]["status"] == 200
    assert "Titel" in out["summary"]
    assert "error" not in out
    assert client.calls[0][0] == "GET"
    assert "User-Agent" in client.calls[0][2]


def test_fetch_web_caps_body_at_max_bytes(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    monkeypatch.setattr(web_tools, "MAX_BYTES", 1_000)
    monkeypatch.setattr(web_tools, "TEXT_PREVIEW_LIMIT", 5_000)
    body = b"x" * 10_000
    resp = FakeStreamResponse(200, body)
    client = FakeFetchClient(resp)
    out = web_tools.fetch_web({"url": "https://example.org/big"}, client=client)
    assert len(out["data"]["text_preview"]) == 1_000
    assert resp.consumed < len(body)


def test_fetch_web_blocks_private_ip_without_network():
    client = FakeFetchClient(FakeStreamResponse(200, b"secret"))
    out = web_tools.fetch_web({"url": "http://127.0.0.1/secret"}, client=client)
    assert out["error"] == "fetch_blocked"
    assert out["summary"] == "Zugriff verweigert."
    assert client.calls == []
    assert "127.0.0.1" not in json.dumps(out)


def test_fetch_web_blocks_imds_and_private_range():
    client = FakeFetchClient(FakeStreamResponse(200, b"nope"))
    for url in (
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.1/",
        "http://[::1]/",
    ):
        out = web_tools.fetch_web({"url": url}, client=client)
        assert out["error"] == "fetch_blocked"
        assert client.calls == []


def test_fetch_web_rejects_non_http_scheme():
    client = FakeFetchClient(FakeStreamResponse(200, b"nope"))
    for url in ("file:///etc/passwd", "gopher://example.org"):
        out = web_tools.fetch_web({"url": url}, client=client)
        assert out["error"] == "fetch_blocked"
        assert client.calls == []


def test_fetch_web_empty_url():
    client = FakeFetchClient(FakeStreamResponse(200, b"nope"))
    out = web_tools.fetch_web({"url": ""}, client=client)
    assert out["error"] == "empty_url"
    assert client.calls == []


def test_fetch_web_does_not_follow_redirects(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(FakeStreamResponse(302, b""))
    out = web_tools.fetch_web({"url": "https://example.org/moved"}, client=client)
    assert out["error"] == "fetch_redirect_blocked"
    assert client.calls


def test_fetch_web_http_error(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(FakeStreamResponse(404, b"not found"))
    out = web_tools.fetch_web({"url": "https://example.org/missing"}, client=client)
    assert out["error"] == "fetch_http_error"
    assert "404" in out["summary"]


def test_fetch_web_network_error(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(exc=httpx.ConnectTimeout("slow"))
    out = web_tools.fetch_web({"url": "https://example.org/"}, client=client)
    assert out["error"] == "fetch_unavailable"


def test_fetch_web_default_client_disables_redirects(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    captured = {}

    class RecordingClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        @contextlib.contextmanager
        def stream(self, method, url, headers=None):
            yield FakeStreamResponse(200, b"<p>ok</p>")

        def close(self):
            captured["closed"] = True

    monkeypatch.setattr(web_tools.httpx, "Client", RecordingClient)
    out = web_tools.fetch_web({"url": "https://example.org/"})
    assert "error" not in out
    assert captured["follow_redirects"] is False
    assert captured["timeout"] == web_tools.DEFAULT_TIMEOUT_S
    assert captured.get("closed") is True


def test_fetch_web_malformed_url_is_blocked():
    client = FakeFetchClient(FakeStreamResponse(200, b"nope"))
    for url in ("http://[::1", "http://]"):
        out = web_tools.fetch_web({"url": url}, client=client)
        assert out["error"] == "fetch_blocked"
        assert client.calls == []


def test_fetch_web_invalid_url_from_httpx_is_envelope(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(exc=httpx.InvalidURL("bad"))
    out = web_tools.fetch_web({"url": "https://example.org/"}, client=client)
    assert out["error"] == "fetch_unavailable"


def test_fetch_web_rejects_client_that_follows_redirects(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(FakeStreamResponse(200, GOOD_HTML))
    client.follow_redirects = True
    out = web_tools.fetch_web({"url": "https://example.org/"}, client=client)
    assert out["error"] == "fetch_blocked"
    assert client.calls == []


HTML_WITHOUT_TEXT = b"<script>var x=1;</script><style>p{}</style>"


def test_fetch_web_empty_text_after_extraction(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(FakeStreamResponse(200, HTML_WITHOUT_TEXT))
    out = web_tools.fetch_web({"url": "https://example.org/"}, client=client)
    assert out["summary"] == "Seite enthielt keinen lesbaren Text."
    assert out["data"]["text_preview"] == ""


def test_fetch_web_tolerates_latin1_body(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(
        FakeStreamResponse(200, ("<p>Grüße</p>").encode("latin-1"))
    )
    out = web_tools.fetch_web({"url": "https://example.org/"}, client=client)
    assert "Gr" in out["data"]["text_preview"]
    assert "error" not in out


def test_fetch_web_decodes_html_entities(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    client = FakeFetchClient(FakeStreamResponse(200, b"<p>A &amp; B</p>"))
    out = web_tools.fetch_web({"url": "https://example.org/"}, client=client)
    assert "A & B" in out["data"]["text_preview"]


def test_fetch_web_owned_client_closes_on_early_return(monkeypatch):
    monkeypatch.setattr(web_tools, "validate_public_url", lambda url, **kw: url)
    captured = {}

    class RecordingClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        @contextlib.contextmanager
        def stream(self, method, url, headers=None):
            yield FakeStreamResponse(302, b"")

        def close(self):
            captured["closed"] = True

    monkeypatch.setattr(web_tools.httpx, "Client", RecordingClient)
    out = web_tools.fetch_web({"url": "https://example.org/"})
    assert out["error"] == "fetch_redirect_blocked"
    assert captured.get("closed") is True
