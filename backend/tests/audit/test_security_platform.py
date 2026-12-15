"""Secrets, demo mode and deployment defaults (security audit, X-005, X-033 to X-046).

Some checks read the repo's deployment files (nginx.conf, docker-compose.yml,
.env.example) because that is where the defect lives.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.audit.security_harness import CANARY, fresh_client, get_world

REPO = Path(__file__).resolve().parents[3]


def _h(world, actor):
    return world.actors[actor].headers


# ─── X-005: connector secrets ────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-005: Jira/Zendesk api_token and similar fields are stored and returned in plaintext")
async def test_x005_viewer_reads_connector_api_token():
    world = await get_world()
    token = f"JIRA-TOKEN-{CANARY}"
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/connectors", headers=_h(world, "owner"), json={
            "project_id": world.ids["project_id"], "name": "jira", "connector_type": "jira",
            "config": {"url": "https://example.atlassian.net", "email": "a@b.c",
                       "api_token": token, "project_key": "OPS"}})
        assert r.status_code == 201, r.text
        listed = await c.get("/api/v1/connectors", headers=_h(world, "viewer"),
                             params={"project_id": world.ids["project_id"]})
    assert token not in listed.text, "a team viewer read the Jira API token"


@pytest.mark.xfail(strict=True, reason="X-005: unlisted secret fields land in the database unencrypted")
async def test_x005_api_token_stored_unencrypted():
    import sqlite3

    world = await get_world()
    token = f"ZENDESK-TOKEN-{uuid.uuid4().hex}"
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/connectors", headers=_h(world, "owner"), json={
            "project_id": world.ids["project_id"], "name": "zd", "connector_type": "zendesk",
            "config": {"subdomain": "acme", "email": "a@b.c", "api_token": token}})
        assert r.status_code == 201, r.text
    con = sqlite3.connect(world.db_path)
    rows = con.execute("SELECT config FROM connectors").fetchall()
    con.close()
    assert not any(token in str(row[0]) for row in rows), "the token is readable in the connectors table"


async def test_password_fields_are_encrypted_and_masked():
    """Regression: keys in _SENSITIVE_CONFIG_KEYS (password, client_secret...) are fine."""
    world = await get_world()
    secret = f"pw-{uuid.uuid4().hex}"
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/connectors", headers=_h(world, "owner"), json={
            "project_id": world.ids["project_id"], "name": "pg", "connector_type": "postgresql",
            "config": {"dialect": "postgresql", "host": "db.example.com", "port": 5432,
                       "database": "x", "user": "u", "password": secret}})
        listed = await c.get("/api/v1/connectors", headers=_h(world, "viewer"),
                             params={"project_id": world.ids["project_id"]})
    assert r.status_code == 201 and secret not in listed.text


# ─── X-033: demo mode write guard ────────────────────────────────────────────


@pytest.fixture
def demo_mode(monkeypatch):
    from app.config import settings
    from app.middleware.demo_guard import DemoWriteGuardMiddleware

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    holder = {}

    async def resolve(self):
        return holder.get("id")

    monkeypatch.setattr(DemoWriteGuardMiddleware, "_resolve_demo_user_id", resolve)
    return holder


# No longer xfail: the demo user is a viewer, and since X-004 the central
# write guard (app/api/write_guard.py) refuses every write a viewer isn't
# allowed. The demo middleware's own blocklist (X-033) is unchanged.
async def test_x033_demo_user_can_write(demo_mode):
    world = await get_world()
    demo_mode["id"] = world.actors["viewer"].id  # the demo user is a viewer in a seeded project
    h = _h(world, "viewer")
    P, L = world.ids["project_id"], world.ids["event_log_id"]
    async with fresh_client(world) as c:
        blocked = await c.post("/api/v1/projects", headers=h, json={"name": "x"})
        open_writes = {
            "dashboards": (await c.post("/api/v1/dashboards", headers=h,
                                        json={"project_id": P, "name": "defaced"})).status_code,
            "annotations": (await c.post("/api/v1/annotations", headers=h,
                                         json={"project_id": P, "event_log_id": L, "content": "x"})).status_code,
            "column-mapping": (await c.post(f"/api/v1/event-logs/{L}/column-mapping", headers=h, json={
                "case_id_column": "resource", "activity_column": "case",
                "timestamp_column": "timestamp"})).status_code,
            "etl": (await c.post("/api/v1/etl", headers=h, json={"project_id": P, "name": "x"})).status_code,
            "upload-raw": (await c.post("/api/v1/log-builder/upload-raw", headers=h,
                                        files={"file": ("a.csv", b"a,b\n1,2\n", "text/csv")})).status_code,
        }
    assert blocked.status_code == 403, "control: POST /projects is on the blocklist"
    opened = {k: v for k, v in open_writes.items() if v < 300}
    assert not opened, f"the demo user wrote through: {opened}"


# ─── X-034: the documented install runs in development mode ──────────────────


@pytest.mark.xfail(strict=True, reason="X-034: .env.example (copied by make init-env) sets ENV=development")
def test_x034_env_template_defaults_to_production():
    env = (REPO / ".env.example").read_text()
    m = re.search(r"^ENV=(\S+)", env, re.M)
    assert m and m.group(1) == "production", f"make init-env writes ENV={m.group(1) if m else '?'}"


async def test_dev_mode_logs_reset_tokens(make_user, client, caplog, monkeypatch):
    """What X-034 costs: with ENV=development a reset request writes the token
    to the log, and anyone who can read logs can take over the account."""
    from app.config import settings

    monkeypatch.setattr(settings, "ENV", "development")
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    user, _ = await make_user(email=f"logged-{uuid.uuid4().hex[:6]}@example.com")
    with caplog.at_level("WARNING"):
        await client.post("/api/v1/auth/forgot-password", json={"email": user.email})
    assert re.search(r"Dev-mode token for .*: eyJ", caplog.text)


# ─── X-035: the SPA is served without browser security headers ───────────────


@pytest.mark.xfail(strict=True, reason="X-035: nginx serves index.html without CSP or X-Frame-Options")
def test_x035_nginx_sets_security_headers_for_the_spa():
    conf = (REPO / "frontend" / "nginx.conf").read_text()
    for header in ("Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options"):
        assert f"add_header {header}" in conf, f"nginx.conf does not set {header}"
    assert "server_tokens off" in conf


# ─── X-037: container hardening ──────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-037: no read-only root filesystems, dropped capabilities or pid limits")
def test_x037_compose_hardening():
    compose = (REPO / "docker-compose.yml").read_text()
    assert "read_only: true" in compose
    assert "cap_drop" in compose
    assert "pids_limit" in compose


# ─── X-041: readiness probe leaks internals ──────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-041: /health/ready is public (nginx proxies it) and returns raw exception text")
async def test_x041_readiness_returns_exception_text(client, monkeypatch):
    import app.database as database

    class _Broken:
        def connect(self):
            raise RuntimeError("could not connect to postgresql://flowminer:hunter2@db:5432")

    monkeypatch.setattr(database, "engine", _Broken())
    r = await client.get("/health/ready")
    assert "hunter2" not in r.text and "postgresql://" not in r.text, r.text[:200]


# ─── X-044: Shopify webhook receiver ─────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-044: a non-ASCII HMAC header crashes the Shopify receiver with a 500")
async def test_x044_shopify_non_ascii_hmac_is_a_500():
    world = await get_world()
    async with fresh_client(world) as c:
        conn = await c.post("/api/v1/connectors", headers=_h(world, "owner"), json={
            "project_id": world.ids["project_id"], "name": "shop", "connector_type": "shopify",
            "config": {"shop_domain": "acme.myshopify.com", "access_token": "t",
                       "webhook_secret": "whsec"}})
        assert conn.status_code == 201, conn.text
        try:
            r = await c.post(f"/api/v1/webhooks/shopify/{conn.json()['id']}", content=b"{}", headers={
                "X-Shopify-Hmac-Sha256": "été".encode("latin-1"), "X-Shopify-Topic": "orders/create",
                "X-Shopify-Shop-Domain": "acme.myshopify.com", "Content-Type": "application/json"})
            status = r.status_code
        except Exception:
            status = 500
    assert status in (400, 401, 403)


# ─── X-046: share links ──────────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-046: turning sharing off and on again revives the old public link")
async def test_x046_share_token_survives_unshare():
    world = await get_world()
    did, old = world.ids["dashboard_id"], world.ids["share_token"]
    async with fresh_client(world) as c:
        off = await c.put(f"/api/v1/dashboards/{did}", headers=_h(world, "owner"), json={"is_shared": False})
        dead = await c.get(f"/api/v1/dashboards/shared/{old}")
        on = await c.put(f"/api/v1/dashboards/{did}", headers=_h(world, "owner"), json={"is_shared": True})
        revived = await c.get(f"/api/v1/dashboards/shared/{old}")
    assert off.status_code == 200 and dead.status_code in (403, 404), "control: unsharing closes the link"
    assert on.status_code == 200
    assert revived.status_code in (403, 404), "the link that was handed out before is live again"


async def test_share_token_entropy_and_unknown_token():
    world = await get_world()
    assert re.fullmatch(r"[0-9a-f]{32}", world.ids["share_token"])  # uuid4().hex, 122 random bits
    async with fresh_client(world) as c:
        r = await c.get(f"/api/v1/dashboards/shared/{uuid.uuid4().hex}")
    assert r.status_code == 404
