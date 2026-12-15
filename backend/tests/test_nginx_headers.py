"""The SPA's nginx config sends browser security headers (X-035).

The policy was checked by serving the production build through this config
and loading the main pages, the dashboard WebSocket, the PNG export and the
BPMN view with no CSP violations. These tests keep the parts that matter for
XSS (X-020, X-036) and clickjacking from loosening unnoticed.
"""

from __future__ import annotations

import re
from pathlib import Path

CONF = (Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf").read_text()


def _location(prefix: str) -> str:
    m = re.search(r"location " + re.escape(prefix) + r" \{(.*?)\n    \}", CONF, re.S)
    assert m, f"no location {prefix} block"
    return m.group(1)


def _csp() -> dict[str, list[str]]:
    m = re.search(r'add_header Content-Security-Policy "([^"]+)" always;', _location("/"))
    assert m, "location / sets no Content-Security-Policy"
    out = {}
    for part in m.group(1).split(";"):
        words = part.split()
        if words:
            out[words[0]] = words[1:]
    return out


def test_csp_blocks_inline_script_and_framing():
    csp = _csp()
    assert csp["script-src"] == ["'self'"], "inline script or eval would let X-020/X-036 payloads run"
    assert csp["default-src"] == ["'self'"]
    assert csp["object-src"] == ["'none'"]
    assert csp["frame-ancestors"] == ["'none'"]
    assert csp["base-uri"] == ["'self'"]


def test_spa_headers_are_sent_on_every_status():
    spa = _location("/")
    for header in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy"):
        line = next((l for l in spa.splitlines() if f"add_header {header} " in l), None)
        assert line and line.rstrip().endswith("always;"), f"{header} missing or not sent with 'always'"
    assert "server_tokens off;" in CONF


def test_api_responses_keep_only_the_backend_headers():
    """The backend's SecurityHeadersMiddleware covers /api; a second set from
    nginx would send two CSPs and two X-Frame-Options."""
    assert "add_header" not in _location("/api")
