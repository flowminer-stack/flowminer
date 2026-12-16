"""frontend/nginx.conf regressions (stability audit S-017, S-026; UX U-027).

Text checks only; the live behaviour (gzip, cache headers, nginx starting
before the backend resolves, following a recreated backend) was verified
against nginx 1.27.5 when this was written.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

CONF_PATH = Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf"

pytestmark = pytest.mark.skipif(not CONF_PATH.exists(), reason="frontend/nginx.conf not next to the backend")


def _conf() -> str:
    # Drop comments so a commented-out directive doesn't count.
    return "\n".join(line.split("#", 1)[0] for line in CONF_PATH.read_text().splitlines())


def _location(conf: str, opener: str) -> str:
    start = conf.index(opener)
    depth = 0
    for i in range(start, len(conf)):
        if conf[i] == "{":
            depth += 1
        elif conf[i] == "}":
            depth -= 1
            if depth == 0:
                return conf[start:i]
    raise AssertionError(f"unterminated block {opener!r}")


def test_backend_is_resolved_in_the_background_not_per_request():
    """S-017: requests waited up to 30 s on Docker DNS and failed with 502."""
    conf = _conf()
    assert re.search(r"server\s+backend:8000\s+resolve\s*;", conf)
    assert re.search(r"resolver\s+127\.0\.0\.11[^;]*ipv6=off", conf)
    assert re.search(r"resolver_timeout\s+\d+s\s*;", conf)
    # No location builds the upstream from a variable any more (that is
    # what made nginx resolve per request).
    assert "$backend_upstream" not in conf
    for loc in ("location = /health ", "location = /health/ready", "location /api"):
        assert "proxy_pass http://flowminer_backend;" in _location(conf, loc), loc


def test_hashed_assets_cache_for_a_year_and_index_html_revalidates():
    """S-026 / U-027: no Cache-Control anywhere, so every load re-fetched 1.6 MB."""
    conf = _conf()
    assets = _location(conf, "location /assets/")
    assert 'Cache-Control "public, max-age=31536000, immutable"' in assets
    # A missing chunk must not come back as index.html with a 200.
    assert "try_files $uri =404;" in assets
    spa = _location(conf, "location / ")
    assert 'Cache-Control "no-cache"' in spa
    assert "try_files $uri $uri/ /index.html;" in spa


def test_text_responses_are_gzipped_but_the_chat_stream_is_not():
    conf = _conf()
    assert re.search(r"^\s*gzip\s+on\s*;", conf, re.M)
    types = re.search(r"gzip_types([^;]*);", conf).group(1).split()
    for t in ("application/javascript", "text/css", "application/json"):
        assert t in types
    assert "application/x-ndjson" not in types


def test_spa_security_headers_survive_the_cache_changes():
    """X-035 headers must still reach index.html, which `location /` serves."""
    spa = _location(_conf(), "location / ")
    for header in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy"):
        assert f"add_header {header}" in spa
