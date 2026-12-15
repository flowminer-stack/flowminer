"""Regression tests for the wave 1 security fixes (X-003, X-004, X-008).

The audit PoCs in the other test_security_* files prove each attack is gone.
These cover what the PoCs don't reach: legacy rows the migration could not
place, the shape of the write guard, and the MFA flows end to end.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.audit.security_harness import CANARY, bound_client, fresh_client, get_world

MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "alembic" / "versions" / "b9c0d1e2f3a4_security_audit_fixes.py"
)


def _h(world, actor):
    return world.actors[actor].headers


async def _insert(world, obj) -> str:
    engine = create_async_engine(world.async_url, poolclass=NullPool)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)() as s:
            s.add(obj)
            await s.commit()
            return str(obj.id)
    finally:
        await engine.dispose()


# ─── X-003: governance scoping ───────────────────────────────────────────────


async def test_x003_legacy_entry_without_project_is_admin_only():
    from app.models import GovernanceEntry

    world = await get_world()
    world.restore()
    entry_id = await _insert(world, GovernanceEntry(
        name=f"{CANARY} legacy entry", created_by=uuid.UUID(world.actors["owner"].id)))
    async with bound_client(world) as c:
        owner_list = await c.get("/api/v1/governance/entries", headers=_h(world, "owner"))
        admin_list = await c.get("/api/v1/governance/entries", headers=_h(world, "admin"))
        owner_delete = await c.delete(f"/api/v1/governance/entries/{entry_id}", headers=_h(world, "owner"))
        admin_history = await c.get(f"/api/v1/governance/entries/{entry_id}/history",
                                    headers=_h(world, "admin"))
    assert owner_list.status_code == 200 and entry_id not in owner_list.text
    assert entry_id in admin_list.text
    assert owner_delete.status_code == 404
    assert admin_history.status_code == 200


async def test_x003_teammate_sees_team_entries_and_capabilities():
    world = await get_world()
    async with fresh_client(world) as c:
        entries = await c.get("/api/v1/governance/entries", headers=_h(world, "teammate"))
        caps = await c.get("/api/v1/governance/capabilities",
                           params={"project_id": world.ids["project_id"]}, headers=_h(world, "teammate"))
    assert world.ids["entry_id"] in entries.text
    assert world.ids["cap_id"] in caps.text
    assert entries.json()[0]["project_id"] == world.ids["project_id"]


async def test_x003_non_admin_must_name_a_project():
    world = await get_world()
    async with fresh_client(world) as c:
        entry = await c.post("/api/v1/governance/entries", headers=_h(world, "owner"), json={"name": "x"})
        cap = await c.post("/api/v1/governance/capabilities", headers=_h(world, "owner"), json={"name": "x"})
        ok = await c.post("/api/v1/governance/entries", headers=_h(world, "owner"),
                          json={"name": "x", "project_id": world.ids["project_id"]})
    assert entry.status_code == 422
    assert cap.status_code == 422
    assert ok.status_code == 200 and ok.json()["project_id"] == world.ids["project_id"]


async def test_x003_capability_cannot_link_or_adopt_foreign_rows():
    world = await get_world()
    out = _h(world, "outsider")
    async with fresh_client(world) as c:
        mine = await c.post("/api/v1/governance/capabilities", headers=out,
                            json={"name": "mine", "project_id": world.outsider_ids["project_id"]})
        assert mine.status_code == 200, mine.text
        link = await c.put(f"/api/v1/governance/capabilities/{mine.json()['id']}", headers=out,
                           json={"linked_event_log_ids": [world.ids["event_log_id"]]})
        child = await c.post("/api/v1/governance/capabilities", headers=out,
                             json={"name": "child", "parent_id": world.ids["cap_id"]})
        version = await c.post("/api/v1/governance/log-versions", headers=out,
                               json={"name": "v", "event_log_id": world.outsider_ids["event_log_id"],
                                     "parent_id": world.ids["log_version_id"]})
    assert link.status_code == 404
    assert child.status_code == 404
    assert version.status_code == 404


def test_x003_migration_backfills_projects(tmp_path):
    """Run the migration's upgrade on a SQLite copy of the schema with legacy
    rows: entries take their log's project, capabilities their links', their
    parent's or their children's; the rest stay NULL (admin-only)."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    import app.models  # noqa: F401
    from app.database import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    Base.metadata.create_all(engine)
    user, proj, other, log, log_other = (uuid.uuid4().hex for _ in range(5))
    e_log, e_none = uuid.uuid4().hex, uuid.uuid4().hex
    root, child, mixed, orphan = (uuid.uuid4().hex for _ in range(4))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, email, password_hash, full_name, role, is_active,"
                          " email_verified) VALUES (:i, 'm@x.io', 'x', 'm', 'analyst', 1, 1)"), {"i": user})
        for p in (proj, other):
            conn.execute(text("INSERT INTO projects (id, name, created_by) VALUES (:i, 'p', :u)"),
                         {"i": p, "u": user})
        for lid, pid in ((log, proj), (log_other, other)):
            conn.execute(text("INSERT INTO event_logs (id, project_id, name, source_type, status,"
                              " log_type, hidden) VALUES (:i, :p, 'l', 'upload', 'ready', 'standard', 0)"),
                         {"i": lid, "p": pid})
        for eid, lid in ((e_log, log), (e_none, None)):
            conn.execute(text("INSERT INTO governance_entries (id, name, event_log_id, version, status,"
                              " created_by) VALUES (:i, 'e', :l, '1.0', 'draft', :u)"),
                         {"i": eid, "l": lid, "u": user})
        caps = (
            (root, None, "[]"),
            (child, root, f'["{uuid.UUID(log)}"]'),
            (mixed, None, f'["{uuid.UUID(log)}", "{uuid.UUID(log_other)}"]'),
            (orphan, None, "[]"),
        )
        for cid, parent, linked in caps:
            conn.execute(text("INSERT INTO capabilities (id, name, parent_id, linked_event_log_ids)"
                              " VALUES (:i, 'c', :p, :l)"), {"i": cid, "p": parent, "l": linked})

    spec = importlib.util.spec_from_file_location("security_migration", MIGRATION)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()
        entries = dict(conn.execute(text("SELECT id, project_id FROM governance_entries")).all())
        caps = dict(conn.execute(text("SELECT id, project_id FROM capabilities")).all())
    engine.dispose()

    assert entries == {e_log: proj, e_none: None}
    assert caps[child] == proj, "linked log"
    assert caps[root] == proj, "single child's project"
    assert caps[mixed] is None, "logs in two projects: admin-only"
    assert caps[orphan] is None


# ─── X-008: MFA ──────────────────────────────────────────────────────────────

SECRET = "JBSWY3DPEHPK3PXP"
OTHER_SECRET = "KRSXG5CTMVRXEZLU"
PASSWORD = "Corr3ct-Horse-Battery!"


async def _mfa_user(db_session, secret=SECRET):
    from app.api.auth import _hash_password
    from app.models import User, UserRole

    user = User(id=uuid.uuid4(), email=f"mfa-{uuid.uuid4().hex[:8]}@example.com",
                password_hash=_hash_password(PASSWORD), full_name="MFA user",
                role=UserRole.analyst, is_active=True, mfa_secret=secret)
    db_session.add(user)
    await db_session.commit()
    return user


def _code(secret=SECRET):
    from app.api.sso import _totp_code

    return _totp_code(secret)


async def test_x008_both_login_routes_accept_a_code_once(db_session, client):
    user = await _mfa_user(db_session)
    code = _code()
    first = await client.post("/api/v1/auth/login/json",
                              json={"email": user.email, "password": PASSWORD, "mfa_code": code})
    replay_json = await client.post("/api/v1/auth/login/json",
                                    json={"email": user.email, "password": PASSWORD, "mfa_code": code})
    replay_form = await client.post("/api/v1/auth/login", data={
        "username": user.email, "password": PASSWORD, "scope": code})
    wrong = await client.post("/api/v1/auth/login/json",
                              json={"email": user.email, "password": PASSWORD, "mfa_code": "000000"})
    assert first.status_code == 200 and first.json()["access_token"]
    assert replay_json.status_code == 401
    assert replay_form.status_code == 401
    assert wrong.status_code == 401


async def test_x008_form_login_still_works_with_a_fresh_code(db_session, client):
    user = await _mfa_user(db_session)
    r = await client.post("/api/v1/auth/login", data={
        "username": user.email, "password": PASSWORD, "scope": _code()})
    assert r.status_code == 200


async def test_x008_disable_needs_a_code_or_the_password(db_session, client):
    from app.api.deps import create_access_token
    from tests.conftest import auth_header

    user = await _mfa_user(db_session)
    h = auth_header(create_access_token({"sub": str(user.id)}))
    wrong = await client.post("/api/v1/auth/mfa/disable", headers=h, json={"password": "nope"})
    assert wrong.status_code == 403
    ok = await client.post("/api/v1/auth/mfa/disable", headers=h, json={"password": PASSWORD})
    assert ok.status_code == 200
    await db_session.refresh(user)
    assert user.mfa_secret is None

    other = await _mfa_user(db_session)
    h2 = auth_header(create_access_token({"sub": str(other.id)}))
    by_code = await client.post("/api/v1/auth/mfa/disable", headers=h2, json={"code": _code()})
    assert by_code.status_code == 200


async def test_x008_reenrolment_needs_proof_for_the_old_secret(db_session, client):
    from app.api.deps import create_access_token
    from tests.conftest import auth_header

    user = await _mfa_user(db_session)
    h = auth_header(create_access_token({"sub": str(user.id)}))
    body = {"secret": OTHER_SECRET, "code": _code(OTHER_SECRET)}
    no_proof = await client.post("/api/v1/auth/mfa/verify", headers=h, json=body)
    assert no_proof.status_code == 400
    await db_session.refresh(user)
    assert user.mfa_secret == SECRET

    with_proof = await client.post("/api/v1/auth/mfa/verify", headers=h,
                                   json={**body, "current_code": _code()})
    assert with_proof.status_code == 200
    await db_session.refresh(user)
    assert user.mfa_secret == OTHER_SECRET
    # The enrolment code is used up: it can't sign in as well.
    login = await client.post("/api/v1/auth/login/json", json={
        "email": user.email, "password": PASSWORD, "mfa_code": body["code"]})
    assert login.status_code == 401


# ─── X-004: the central write guard ──────────────────────────────────────────


async def test_x004_viewer_keeps_reads_analyses_and_own_account():
    world = await get_world()
    v = _h(world, "viewer")
    async with fresh_client(world) as c:
        discover = await c.post("/api/v1/mining/discover", headers=v,
                                json={"event_log_id": world.ids["event_log_id"]})
        widget = await c.post("/api/v1/dashboard-data/widget", headers=v, json={
            "kind": "kpi", "event_log_id": world.ids["event_log_id"], "params": {"metric": "total_cases"}})
        profile = await c.patch("/api/v1/users/me", headers=v, json={"full_name": "Viewer renamed"})
        key = await c.post("/api/v1/api-keys", headers=v, json={"name": "viewer key"})
        assert key.status_code == 201, key.text
        raw = key.json().get("key") or key.json().get("api_key")
        # A viewer's API key carries the viewer role: still no writes.
        via_key = await c.post("/api/v1/projects", headers={"Authorization": f"Bearer {raw}"},
                               json={"name": "through a key"})
    assert discover.status_code == 200, discover.text
    assert widget.status_code == 200, widget.text
    assert profile.status_code == 200
    assert via_key.status_code == 403


async def test_x004_anonymous_routes_are_untouched_and_unlisted_writes_fail_closed():
    world = await get_world()
    async with fresh_client(world) as c:
        shared = await c.post(
            f"/api/v1/dashboard-data/shared/{world.ids['share_token']}/widgets/w-canary")
        demo = await c.post("/api/v1/auth/demo")
        webhook = await c.post(f"/api/v1/webhooks/shopify/{uuid.uuid4()}", content=b"{}", headers={
            "X-Shopify-Hmac-Sha256": "x", "X-Shopify-Topic": "orders/create"})
        no_token = await c.post("/api/v1/projects", json={"name": "anonymous"})
    assert shared.status_code == 200
    assert demo.status_code == 404, "DEMO_MODE is off: the route's own 404, not the guard's 401"
    assert webhook.status_code == 404, "unknown connector: the route's own answer"
    assert no_token.status_code == 401


async def test_x004_only_creator_or_admin_deletes_a_team_project():
    """Decision recorded with X-004: teammates edit a team project but can't
    delete it, because that removes everything the team built in it."""
    world = await get_world()
    url = f"/api/v1/projects/{world.ids['project_id']}"
    async with fresh_client(world) as c:
        teammate = await c.delete(url, headers=_h(world, "teammate"))
        renamed = await c.put(url, headers=_h(world, "teammate"), json={"name": "renamed by teammate"})
    assert teammate.status_code == 403
    assert renamed.status_code == 200
    async with fresh_client(world) as c:
        owner = await c.delete(url, headers=_h(world, "owner"))
    async with fresh_client(world) as c:
        admin = await c.delete(url, headers=_h(world, "admin"))
    assert owner.status_code == 200
    assert admin.status_code == 200


def test_x004_every_router_is_mounted_with_the_guard():
    """A router added to main._routers without the guard would reopen X-004."""
    from fastapi.routing import APIRoute

    from app.main import app

    def guarded(deps) -> bool:
        return "_write_role_guard" in {getattr(d.dependency, "__name__", "") for d in deps}

    seen, unguarded = 0, []
    for route in app.routes:
        include = getattr(route, "include_context", None)  # FastAPI >= 0.16x
        if include is not None:
            seen += 1
            if not guarded(include.dependencies):
                unguarded.append(include.prefix)
        elif isinstance(route, APIRoute) and set(route.methods or ()) - {"GET", "HEAD", "OPTIONS"}:
            seen += 1  # older FastAPI copies routes, with the include deps
            if not guarded(route.dependencies):
                unguarded.append(route.path)
    assert seen, "found no API routers to check"
    assert not unguarded, f"mounted without require_write_role: {unguarded}"


@pytest.mark.parametrize("role, ingests", [("viewer", False), ("analyst", True)])
async def test_x004_websocket_ingest_needs_analyst(monkeypatch, role, ingests):
    """The live-stream socket is open to viewers for watching, but an "event"
    message is the same write as POST /streaming/ingest."""
    import json
    from types import SimpleNamespace

    from fastapi import WebSocketDisconnect

    from app.api import streaming
    from app.models import UserRole

    added, kpis = [], {"total_events": 1}

    class _WS:
        headers: dict = {}

        def __init__(self):
            self.sent, self.messages = [], [json.dumps({"type": "event", "case_id": "c", "activity": "x"})]

        async def accept(self, subprotocol=None):
            pass

        async def close(self, code=None):
            pass

        async def send_json(self, data):
            self.sent.append(data)

        async def receive_text(self):
            if not self.messages:
                raise WebSocketDisconnect()
            return self.messages.pop()

    async def fake_auth(token):
        return SimpleNamespace(role=UserRole(role), is_active=True, email=f"{role}@x.io")

    async def allow(user, log_id):
        return True

    async def add_event(log_id, event):
        added.append(event)

    async def get_kpis(log_id):
        return kpis

    async def broadcast(log_id, msg):
        pass

    monkeypatch.setattr(streaming, "_authenticate_ws", fake_auth)
    monkeypatch.setattr(streaming, "_ws_can_access_event_log", allow)
    monkeypatch.setattr(streaming.live_metrics, "add_event", add_event)
    monkeypatch.setattr(streaming.live_metrics, "get_kpis", get_kpis)
    monkeypatch.setattr(streaming.live_metrics, "broadcast", broadcast)
    ws = _WS()
    await streaming.websocket_endpoint(ws, uuid.uuid4(), token="t")
    assert bool(added) is ingests
    assert any(m.get("type") == ("event_ack" if ingests else "error") for m in ws.sent)


def test_x004_allowlist_keys_match_what_the_guard_sees():
    """The guard builds its key from the mount prefix plus the route path as
    declared on the module's router. An allowlist entry that doesn't match
    that shape would silently lock viewers out of the route."""
    import importlib

    from app.api.write_guard import VIEWER_ALLOWED
    from app.main import _routers

    keys = set()
    for module_path, prefix, _tags in _routers:
        for route in importlib.import_module(module_path).router.routes:
            for method in getattr(route, "methods", None) or ():
                keys.add(f"{method} {prefix}{route.path}")
    assert not set(VIEWER_ALLOWED) - keys, sorted(set(VIEWER_ALLOWED) - keys)
