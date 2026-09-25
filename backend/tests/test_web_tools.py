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
    assert out["render"] == "Keine Treffer."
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
    assert len(out["render"].splitlines()) == 5


def test_web_search_truncates_summary(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class LongAnswerClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(200, json={"answer": "a" * 9000})

    out = web_tools.web_search({"query": "bwi"}, client=LongAnswerClient())
    assert len(out["summary"]) == web_tools.TEXT_PREVIEW_LIMIT


def test_web_search_summary_falls_back_to_render(monkeypatch):
    monkeypatch.setattr(web_tools, "_tavily_api_key", lambda: "test-key")

    class NoAnswerClient(FakeTavilyClient):
        def post(self, url, headers=None, json=None, timeout=None):
            return httpx.Response(
                200,
                json={"results": [{"title": "bwi", "url": "https://bwi.at", "content": "x"}]},
            )

    out = web_tools.web_search({"query": "bwi"}, client=NoAnswerClient())
    assert out["summary"] == out["render"]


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
