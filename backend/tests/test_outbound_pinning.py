"""Outbound HTTP connects only to the address the URL guard approved (X-032).

The connector client and the webhook client resolve a host once per
connection, check every address and connect to an approved one. A second DNS
answer can't move the request, and the operator allowlist
(``FLOWMINER_CONNECTOR_ALLOWED_NETWORKS``) still opens private ranges for
connectors.
"""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.services.infra.url_guard import UnsafeUrlError


@pytest.fixture(autouse=True)
def _no_proxy_env(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def local_server():
    hits: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            hits.append(self.headers.get("Host", ""))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.hits = hits
    yield server
    server.shutdown()


def _rebinding(monkeypatch, name: str):
    """The first lookup of ``name`` is public, every later one is loopback."""
    real = socket.getaddrinfo
    answers = iter(["93.184.216.34"])

    def fake(host, *args, **kwargs):
        if host == name:
            return real(next(answers, "127.0.0.1"), *args, **kwargs)
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake)


async def test_connector_client_refuses_a_rebound_name(local_server, monkeypatch):
    from app.services.connectors.http_base import guarded_client

    monkeypatch.delenv("FLOWMINER_CONNECTOR_ALLOWED_NETWORKS", raising=False)
    _rebinding(monkeypatch, "rebind.pin.test")
    port = local_server.server_address[1]
    async with guarded_client(timeout=3) as client:
        with pytest.raises(UnsafeUrlError):
            await client.get(f"http://rebind.pin.test:{port}/")
    assert not local_server.hits


async def test_connector_allowlist_still_opens_private_networks(local_server, monkeypatch):
    from app.services.connectors.http_base import guarded_client

    # CI runners resolve localhost to ::1 as well as 127.0.0.1, and the guard
    # refuses a name if any of its addresses is outside the allowed ranges.
    monkeypatch.setenv("FLOWMINER_CONNECTOR_ALLOWED_NETWORKS", "127.0.0.0/8,::1/128")
    port = local_server.server_address[1]
    async with guarded_client(timeout=3) as client:
        r = await client.get(f"http://localhost:{port}/")
    assert r.status_code == 200 and r.text == "ok"
    # The Host header keeps the name; only the socket uses the checked address.
    assert local_server.hits == [f"localhost:{port}"]


async def test_connector_allowlist_never_opens_metadata(monkeypatch):
    from app.services.connectors.http_base import guarded_client

    monkeypatch.setenv("FLOWMINER_CONNECTOR_ALLOWED_NETWORKS", "100.64.0.0/10,169.254.0.0/16")
    async with guarded_client(timeout=3) as client:
        for url in ("http://100.100.100.200/latest/meta-data/", "http://169.254.169.254/"):
            with pytest.raises(UnsafeUrlError):
                await client.get(url)


def test_webhook_client_refuses_private_addresses(local_server):
    from app.services.infra.url_guard import public_client

    port = local_server.server_address[1]
    with public_client(timeout=3) as client:
        with pytest.raises(UnsafeUrlError):
            client.get(f"http://localhost:{port}/")
    assert not local_server.hits


def test_url_guard_refuses_cgnat_and_nat64_loopback():
    from app.services.infra.url_guard import validate_public_url

    for url in ("http://100.64.0.1/", "http://[64:ff9b::7f00:1]/", "http://[::ffff:100.100.100.200]/"):
        with pytest.raises(UnsafeUrlError):
            validate_public_url(url)
    assert validate_public_url("http://93.184.216.34/") == "http://93.184.216.34/"


def test_egress_proxy_turns_pinning_off(monkeypatch):
    """Behind a proxy the proxy resolves and connects, so clients keep using
    it (as before) and only the URL guard's request check applies."""
    from app.services.infra.url_guard import pinning_enabled

    assert pinning_enabled()
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.internal:3128")
    assert not pinning_enabled()
