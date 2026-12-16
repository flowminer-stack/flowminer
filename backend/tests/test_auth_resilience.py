"""Sign-in under a Redis outage and behind proxies (S-019, X-012, X-016)."""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from slowapi.errors import RateLimitExceeded
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.services.infra import token_revocation
from app.services.infra.rate_limit import build_limiter, rate_limit_handler

COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _limited_app(storage_uri: str) -> FastAPI:
    limiter = build_limiter(storage_uri)
    app = FastAPI()
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)

    @app.post("/login")
    @limiter.limit("2/minute")
    async def login(request: Request):
        return {"ok": True}

    return app


# ─── S-019: Redis down must not turn login into a 500 ────────────────────────


async def test_login_limit_keeps_working_from_memory_when_redis_is_down():
    # Nothing listens on port 1: every Redis call is refused at once.
    app = _limited_app("redis://127.0.0.1:1/0")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        codes = [(await c.post("/login")).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


# ─── X-016: one bucket per real client, not per proxy or per token ───────────


def _compose_trusted_proxies() -> str:
    if not COMPOSE.exists():
        pytest.skip("docker-compose.yml not next to the backend")
    m = re.search(r"FORWARDED_ALLOW_IPS: \$\{FLOWMINER_TRUSTED_PROXIES:-([^}]*)\}", COMPOSE.read_text())
    assert m, "docker-compose.yml no longer passes FORWARDED_ALLOW_IPS to uvicorn"
    return m.group(1)


async def test_clients_behind_nginx_get_their_own_bucket_and_cannot_spoof_one():
    """What uvicorn does with the compose default, behind the bundled nginx.

    nginx (172.18.0.5) appends the address it saw to X-Forwarded-For. A
    client's own X-Forwarded-For entries sit to the left of it and are ignored.
    """
    app = ProxyHeadersMiddleware(_limited_app("memory://"), trusted_hosts=_compose_trusted_proxies())
    transport = ASGITransport(app=app, client=("172.18.0.5", 40000))
    async with AsyncClient(transport=transport, base_url="http://t") as c:
        attacker = [
            (await c.post("/login", headers={"X-Forwarded-For": f"10.9.{i}.1, 198.51.100.7"})).status_code
            for i in range(3)
        ]
        bystander = (await c.post("/login", headers={"X-Forwarded-For": "203.0.113.20"})).status_code
    assert attacker == [200, 200, 429], "a made-up X-Forwarded-For entry opened a fresh bucket"
    assert bystander == 200, "another client shared the attacker's bucket (the proxy's address was the key)"


async def test_bearer_token_does_not_change_the_bucket():
    app = _limited_app("memory://")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        codes = [
            (await c.post("/login", headers={"Authorization": f"Bearer token-{i}"})).status_code
            for i in range(3)
        ]
    assert codes == [200, 200, 429]


# ─── X-012: revocation while Redis is down ───────────────────────────────────


class _FakeRedis:
    def __init__(self):
        self.keys: dict[str, str] = {}
        self.down = False

    def _check(self):
        if self.down:
            raise ConnectionError("redis is down")

    def set(self, key, value, ex=None):
        self._check()
        self.keys[key] = value

    def exists(self, key):
        self._check()
        return int(key in self.keys)


@pytest.fixture
def fake_redis(monkeypatch):
    fake = _FakeRedis()

    def get():
        return None if fake.down else fake

    monkeypatch.setattr(token_revocation, "_get_redis", get)
    monkeypatch.setattr(token_revocation, "_local_revoked", {})
    monkeypatch.setattr(token_revocation, "_pending", {})
    return fake


def test_token_seen_revoked_stays_revoked_when_redis_goes_down(fake_redis):
    jti = uuid.uuid4().hex
    fake_redis.keys[f"flowminer:revoked_jti:{jti}"] = "1"  # revoked by another API process
    assert token_revocation.is_token_revoked(jti, time.time() + 600)

    fake_redis.down = True
    assert token_revocation.is_token_revoked(jti), "a logged-out token worked again during the outage"


def test_logout_during_an_outage_reaches_redis_once_it_is_back(fake_redis):
    jti = uuid.uuid4().hex
    fake_redis.down = True
    assert token_revocation.revoke_jti(jti, 600) is False  # held locally
    assert token_revocation.is_token_revoked(jti)

    fake_redis.down = False
    # The next lookup flushes, even one answered from the local copy.
    assert token_revocation.is_token_revoked(jti)
    assert f"flowminer:revoked_jti:{jti}" in fake_redis.keys
    assert token_revocation._pending == {}


def test_unknown_token_is_accepted_while_redis_is_down(fake_redis):
    """Availability: an outage must not sign everyone out."""
    fake_redis.down = True
    assert token_revocation.is_token_revoked(uuid.uuid4().hex) is False


def test_expired_local_entries_are_forgotten(fake_redis):
    jti = uuid.uuid4().hex
    token_revocation._remember(jti, time.time() - 1)
    fake_redis.down = True
    assert token_revocation.is_token_revoked(jti) is False
    assert jti not in token_revocation._local_revoked
