"""Template install from a URL checks every hop and hides remote errors (X-006)."""

from __future__ import annotations

import socket

import httpx
import pytest
import respx

from app.models import UserRole
from tests.conftest import auth_header

MANIFEST_URL = "https://templates.example.com/pack.json"


@pytest.fixture(autouse=True)
def _public_dns(monkeypatch):
    """templates.example.com resolves to a public address; nothing connects
    because respx answers every request."""
    real = socket.getaddrinfo

    def fake(host, *args, **kwargs):
        if host in ("templates.example.com", "cdn.example.com"):
            return real("93.184.216.34", *args, **kwargs)
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake)


async def _admin(make_user):
    _, token = await make_user(role=UserRole.admin)
    return auth_header(token)


@respx.mock
async def test_redirect_to_an_internal_address_is_refused(client, make_user):
    respx.get(MANIFEST_URL).mock(return_value=httpx.Response(
        302, headers={"Location": "http://127.0.0.1:6379/"}))
    internal = respx.get("http://127.0.0.1:6379/").mock(return_value=httpx.Response(200, json=[]))
    r = await client.post("/api/v1/templates/install-from-url", headers=await _admin(make_user),
                          json={"url": MANIFEST_URL})
    assert r.status_code == 400
    assert not internal.called
    assert "127.0.0.1" not in r.text


@respx.mock
async def test_https_redirect_to_a_private_address_is_refused(client, make_user):
    respx.get(MANIFEST_URL).mock(return_value=httpx.Response(
        301, headers={"Location": "https://10.1.2.3/pack.json"}))
    internal = respx.get("https://10.1.2.3/pack.json").mock(return_value=httpx.Response(200, json=[]))
    r = await client.post("/api/v1/templates/install-from-url", headers=await _admin(make_user),
                          json={"url": MANIFEST_URL})
    assert r.status_code == 400
    assert not internal.called


@respx.mock
async def test_remote_error_body_is_not_echoed(client, make_user):
    respx.get(MANIFEST_URL).mock(return_value=httpx.Response(500, text="internal-secret-banner"))
    r = await client.post("/api/v1/templates/install-from-url", headers=await _admin(make_user),
                          json={"url": MANIFEST_URL})
    assert r.status_code == 502
    assert "internal-secret-banner" not in r.text


@respx.mock
async def test_public_redirect_installs_the_manifest(client, make_user):
    respx.get(MANIFEST_URL).mock(return_value=httpx.Response(
        302, headers={"Location": "https://cdn.example.com/pack.json"}))
    respx.get("https://cdn.example.com/pack.json").mock(return_value=httpx.Response(200, json=[
        {"name": "X-006 community pack", "category": "community"}, "not-a-dict"]))
    r = await client.post("/api/v1/templates/install-from-url", headers=await _admin(make_user),
                          json={"url": MANIFEST_URL})
    assert r.status_code == 201, r.text
    assert r.json()["installed"] == 1
