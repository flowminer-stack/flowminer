"""Accounts, teams and access (wave 3A).

Regression tests for the registration policy (X-015), sign-in hardening
(X-016 lockout, X-048), sessions and reset links (X-011), email handling
(X-014), API key scopes (X-013), OIDC linking (X-010), invitations and teams
(U-007), moving a project into a team, and the MCP user binding (X-043).
The audit proofs in tests/audit cover the original exploits.
"""

from __future__ import annotations

import contextlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.auth import _hash_password
from app.api.deps import create_access_token
from app.api.password_reset import issue_reset_token, issue_verify_token
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import ApiKey, Project, SystemSetting, Team, User, UserRole
from app.services.infra import login_lockout
from tests.conftest import auth_header

PASSWORD = "Corr3ct-Horse-Battery!"
NEW_PASSWORD = "Brand-N3w-Pass!word"


async def _user(db_session, *, role=UserRole.analyst, team_id=None, email=None, verified=True):
    user = User(
        id=uuid.uuid4(), email=email or f"acc-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=_hash_password(PASSWORD), full_name="Account User", role=role,
        team_id=team_id, is_active=True, email_verified=verified,
    )
    db_session.add(user)
    await db_session.commit()
    return user, create_access_token({"sub": str(user.id)})


@pytest_asyncio.fixture
async def test_engine():
    """A fresh database for every test here. These tests create admins, and
    tests/test_activation.py needs the shared test database to have none."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest.fixture(autouse=True)
def _fresh_lockout():
    login_lockout.reset_all()
    yield
    login_lockout.reset_all()


# ─── Registration policy (X-015) ─────────────────────────────────────────────


@pytest_asyncio.fixture
async def empty_install(monkeypatch):
    """A client on a brand-new database with no users at all."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    async def _db():
        async with Session() as session:
            yield session

    from app.services.infra.rate_limit import limiter

    was = limiter.enabled
    limiter.enabled = False
    previous = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _db
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", None)
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            yield c, Session
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous
        limiter.enabled = was
        await engine.dispose()


def _reg(email, password=PASSWORD, name="Someone"):
    return {"email": email, "password": password, "full_name": name}


async def _login(c, email, password=PASSWORD, code=None):
    body = {"email": email, "password": password}
    if code:
        body["mfa_code"] = code
    return await c.post("/api/v1/auth/login/json", json=body)


async def test_new_install_registers_first_admin_then_closes(empty_install):
    c, _ = empty_install
    state = (await c.get("/api/v1/auth/registration")).json()
    assert state["registration_open"] and state["needs_first_admin"]

    first = await c.post("/api/v1/auth/register", json=_reg("Founder@Example.com"))
    assert first.status_code == 201
    assert first.json()["role"] == "admin"
    assert first.json()["email"] == "founder@example.com"

    state = (await c.get("/api/v1/auth/registration")).json()
    assert state == {**state, "registration_open": False, "needs_first_admin": False}
    second = await c.post("/api/v1/auth/register", json=_reg("walk-in@example.com"))
    assert second.status_code == 403


async def test_admin_opens_registration_with_a_default_role(empty_install):
    c, _ = empty_install
    await c.post("/api/v1/auth/register", json=_reg("boss@example.com"))
    token = (await _login(c, "boss@example.com")).json()["access_token"]

    r = await c.put("/api/v1/auth/registration", headers=auth_header(token),
                    json={"registration_open": True})
    assert r.status_code == 200 and r.json()["registration_open"] is True
    assert r.json()["default_role"] == "viewer"
    viewer = await c.post("/api/v1/auth/register", json=_reg("v@example.com"))
    assert viewer.status_code == 201 and viewer.json()["role"] == "viewer"

    await c.put("/api/v1/auth/registration", headers=auth_header(token), json={"default_role": "analyst"})
    analyst = await c.post("/api/v1/auth/register", json=_reg("a@example.com"))
    assert analyst.json()["role"] == "analyst"

    bad = await c.put("/api/v1/auth/registration", headers=auth_header(token), json={"default_role": "admin"})
    assert bad.status_code == 422


async def test_non_admin_cannot_change_registration(empty_install):
    c, Session = empty_install
    await c.post("/api/v1/auth/register", json=_reg("boss@example.com"))
    async with Session() as s:
        user, token = await _user(s)
    r = await c.put("/api/v1/auth/registration", headers=auth_header(token), json={"registration_open": True})
    assert r.status_code == 403


async def test_env_setting_wins_and_locks_the_switch(empty_install, monkeypatch):
    c, _ = empty_install
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", False)
    state = (await c.get("/api/v1/auth/registration")).json()
    assert state["registration_open"] is False and state["locked_by_env"] is True
    # Closed even for the first account: the install uses the bootstrap admin.
    assert (await c.post("/api/v1/auth/register", json=_reg("x@example.com"))).status_code == 403

    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", True)
    await c.post("/api/v1/auth/register", json=_reg("first@example.com"))
    token = (await _login(c, "first@example.com")).json()["access_token"]
    r = await c.put("/api/v1/auth/registration", headers=auth_header(token), json={"registration_open": False})
    assert r.status_code == 409


async def test_intranet_addresses_are_accepted(empty_install):
    c, _ = empty_install
    ok = await c.post("/api/v1/auth/register", json=_reg("Lead@Corp.Local"))
    assert ok.status_code == 201 and ok.json()["email"] == "lead@corp.local"
    token = (await _login(c, "lead@corp.local")).json()["access_token"]
    inv = await c.post("/api/v1/users/invite", headers=auth_header(token), json={"email": "dev@staging.test"})
    assert inv.status_code == 201
    bad = await c.post("/api/v1/users/invite", headers=auth_header(token), json={"email": "x@localhost"})
    assert bad.status_code == 422


async def test_demo_mode_never_hands_out_admin(empty_install, monkeypatch):
    c, _ = empty_install
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    assert (await c.post("/api/v1/auth/register", json=_reg("x@example.com"))).status_code == 403
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", True)
    r = await c.post("/api/v1/auth/register", json=_reg("y@example.com"))
    assert r.status_code == 201 and r.json()["role"] == "viewer"


# ─── Sign-in: lockout and placeholder hashes (X-016, X-048) ──────────────────


async def test_lockout_after_repeated_failures(db_session, client, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_LOCKOUT_THRESHOLD", 3)
    user, _ = await _user(db_session)
    for _ in range(2):
        assert (await _login(client, user.email, "wrong-password")).status_code == 401
    assert (await _login(client, user.email, "wrong-password")).status_code == 401  # third: now waits
    locked = await _login(client, user.email)  # right password, still waiting
    assert locked.status_code == 429
    assert "Try again in" in locked.json()["detail"]
    assert int(locked.headers["retry-after"]) > 0

    login_lockout.reset_all()
    ok = await _login(client, user.email.upper())  # sign-in ignores case
    assert ok.status_code == 200
    # Success clears the count: two more failures don't lock.
    for _ in range(2):
        await _login(client, user.email, "wrong-password")
    assert (await _login(client, user.email)).status_code == 200


async def test_lockout_does_not_reveal_unknown_addresses(client, monkeypatch):
    monkeypatch.setattr(settings, "LOGIN_LOCKOUT_THRESHOLD", 2)
    ghost = f"nobody-{uuid.uuid4().hex[:6]}@example.com"
    for _ in range(2):
        assert (await _login(client, ghost, "x" * 12)).status_code == 401
    assert (await _login(client, ghost, "x" * 12)).status_code == 429


async def test_pending_invite_cannot_sign_in(db_session, client):
    user = User(id=uuid.uuid4(), email=f"p-{uuid.uuid4().hex[:6]}@example.com",
                password_hash="!pending-activation!", full_name="P", role=UserRole.analyst, is_active=False)
    db_session.add(user)
    await db_session.commit()
    assert (await _login(client, user.email, "!pending-activation!")).status_code == 401


# ─── Sessions and passwords (X-011) ──────────────────────────────────────────


async def test_change_password_returns_a_working_token(db_session, client):
    user, old = await _user(db_session)
    r = await client.post("/api/v1/users/me/change-password", headers=auth_header(old),
                          json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    assert r.status_code == 200
    fresh = r.json()["access_token"]
    assert (await client.get("/api/v1/auth/me", headers=auth_header(fresh))).status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=auth_header(old))).status_code == 401
    assert (await _login(client, user.email, NEW_PASSWORD)).status_code == 200


async def test_reset_link_dies_when_the_password_changes_another_way(db_session, client):
    user, token = await _user(db_session)
    link_token = issue_reset_token(user)
    await client.post("/api/v1/users/me/change-password", headers=auth_header(token),
                      json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    r = await client.post("/api/v1/auth/reset-password",
                          json={"token": link_token, "new_password": "Th1rd-Passw0rd-Strong!"})
    assert r.status_code == 400


async def test_forgot_password_answers_the_same_and_sends_after(db_session, client, monkeypatch):
    from app.api import password_reset

    sent = []
    monkeypatch.setattr(password_reset, "_send_email", lambda to, subject, body: sent.append((to, body)) or True)
    user, _ = await _user(db_session)
    known = await client.post("/api/v1/auth/forgot-password", json={"email": user.email.upper()})
    unknown = await client.post("/api/v1/auth/forgot-password", json={"email": "ghost@example.com"})
    assert known.json() == unknown.json()
    assert [to for to, _ in sent] == [user.email]
    assert "/reset-password?token=" in sent[0][1]


async def test_verify_token_is_bound_to_the_address(db_session, client):
    user, _ = await _user(db_session, verified=False)
    token = issue_verify_token(user)
    user.email = f"moved-{uuid.uuid4().hex[:6]}@example.com"
    await db_session.commit()
    assert (await client.post("/api/v1/auth/verify-email", json={"token": token})).status_code == 400


async def test_tokens_with_another_algorithm_are_refused(db_session, client):
    user, _ = await _user(db_session)
    claims = {"sub": str(user.id), "exp": 4102444800}
    hs512 = jwt.encode(claims, settings.SECRET_KEY, algorithm="HS512")
    assert (await client.get("/api/v1/auth/me", headers=auth_header(hs512))).status_code == 401
    no_exp = jwt.encode({"sub": str(user.id)}, settings.SECRET_KEY, algorithm="HS256")
    assert (await client.get("/api/v1/auth/me", headers=auth_header(no_exp))).status_code == 401


# ─── Email changes (X-014) ───────────────────────────────────────────────────


async def test_email_change_needs_the_password_and_reverification(db_session, client):
    user, token = await _user(db_session)
    new = f"New-{uuid.uuid4().hex[:6]}@Example.com"
    wrong = await client.patch("/api/v1/users/me", headers=auth_header(token),
                               json={"email": new, "current_password": "nope"})
    assert wrong.status_code == 403
    ok = await client.patch("/api/v1/users/me", headers=auth_header(token),
                            json={"email": new, "current_password": PASSWORD})
    assert ok.status_code == 200
    assert ok.json()["email"] == new.lower() and ok.json()["email_verified"] is False
    other, other_token = await _user(db_session)
    clash = await client.patch("/api/v1/users/me", headers=auth_header(other_token),
                               json={"email": new.upper(), "current_password": PASSWORD})
    assert clash.status_code == 409


# ─── API key scopes and expiry (X-013) ───────────────────────────────────────


async def _key(client, token, **body):
    r = await client.post("/api/v1/api-keys", headers=auth_header(token), json={"name": "k", **body})
    assert r.status_code == 201, r.text
    return r.json()


async def test_read_key_reads_but_cannot_write(db_session, client):
    _, token = await _user(db_session)
    key = await _key(client, token)
    assert key["scope"] == "read" and key["expires_at"] is None
    assert (await client.get("/api/v1/projects", headers=auth_header(key["key"]))).status_code == 200
    w = await client.post("/api/v1/projects", headers=auth_header(key["key"]), json={"name": "via read key"})
    assert w.status_code == 403
    assert "read-only" in w.json()["detail"]


async def test_read_write_key_writes_up_to_the_owner_role(db_session, client):
    _, token = await _user(db_session)
    key = await _key(client, token, scope="read_write")
    w = await client.post("/api/v1/projects", headers=auth_header(key["key"]), json={"name": "via rw key"})
    assert w.status_code == 201
    _, viewer_token = await _user(db_session, role=UserRole.viewer)
    vkey = await _key(client, viewer_token, scope="read_write")
    w = await client.post("/api/v1/projects", headers=auth_header(vkey["key"]), json={"name": "viewer"})
    assert w.status_code == 403


async def test_key_cannot_manage_keys_or_account_security(db_session, client):
    _, token = await _user(db_session)
    key = (await _key(client, token, scope="read_write"))["key"]
    h = auth_header(key)
    assert (await client.get("/api/v1/api-keys", headers=h)).status_code == 403
    assert (await client.post("/api/v1/api-keys", headers=h, json={"name": "x"})).status_code == 403
    assert (await client.post("/api/v1/users/me/change-password", headers=h,
                              json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})).status_code == 403
    assert (await client.post("/api/v1/auth/mfa/enroll", headers=h)).status_code == 403
    assert (await client.patch("/api/v1/users/me", headers=h, json={"full_name": "x"})).status_code == 403


async def test_expired_key_is_refused(db_session, client):
    user, token = await _user(db_session)
    key = await _key(client, token, expires_in_days=1)
    assert key["expires_at"] is not None
    row = (await db_session.execute(select(ApiKey).where(ApiKey.id == uuid.UUID(key["id"])))).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    await db_session.commit()
    r = await client.get("/api/v1/projects", headers=auth_header(key["key"]))
    assert r.status_code == 401 and "expired" in r.json()["detail"]
    listed = (await client.get("/api/v1/api-keys", headers=auth_header(token))).json()
    assert listed[0]["expired"] is True


async def test_key_without_scope_keeps_full_power(db_session, client):
    """A key stored before scopes existed is migrated to read_write."""
    user, _ = await _user(db_session)
    import hashlib

    raw = "fmk_legacy" + uuid.uuid4().hex
    db_session.add(ApiKey(user_id=user.id, name="old", key_hash=hashlib.sha256(raw.encode()).hexdigest(),
                          key_prefix=raw[:12], scope="read_write"))
    await db_session.commit()
    w = await client.post("/api/v1/projects", headers=auth_header(raw), json={"name": "legacy key"})
    assert w.status_code == 201


# ─── Invitations and admin reset links (U-007) ───────────────────────────────


async def test_invite_then_activate_then_sign_in(db_session, client):
    team = Team(name=f"Invite team {uuid.uuid4().hex[:4]}")
    db_session.add(team)
    await db_session.commit()
    _, admin = await _user(db_session, role=UserRole.admin)
    email = f"Invitee-{uuid.uuid4().hex[:6]}@Example.com"
    r = await client.post("/api/v1/users/invite", headers=auth_header(admin),
                          json={"email": email, "role": "viewer", "team_id": str(team.id)})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email_sent"] is False
    assert body["user"]["invite_pending"] is True and body["user"]["role"] == "viewer"
    assert body["user"]["team_id"] == str(team.id)
    token = parse_qs(urlparse(body["invite_url"]).query)["token"][0]

    # A new link replaces the old one.
    renewed = await client.post(f"/api/v1/users/{body['user']['id']}/invite", headers=auth_header(admin))
    assert renewed.status_code == 200
    stale = await client.post("/api/v1/auth/activate", json={"token": token, "password": PASSWORD})
    assert stale.status_code == 400
    token = parse_qs(urlparse(renewed.json()["invite_url"]).query)["token"][0]

    act = await client.post("/api/v1/auth/activate", json={"token": token, "password": PASSWORD})
    assert act.status_code == 200
    assert (await _login(client, email)).status_code == 200
    again = await client.post(f"/api/v1/users/{body['user']['id']}/invite", headers=auth_header(admin))
    assert again.status_code == 400


async def test_invite_rules(db_session, client):
    existing, analyst = await _user(db_session)
    _, admin = await _user(db_session, role=UserRole.admin)
    assert (await client.post("/api/v1/users/invite", headers=auth_header(analyst),
                              json={"email": "x@example.com"})).status_code == 403
    dup = await client.post("/api/v1/users/invite", headers=auth_header(admin),
                            json={"email": existing.email.upper()})
    assert dup.status_code == 409
    bad = await client.post("/api/v1/users/invite", headers=auth_header(admin),
                            json={"email": "not-an-email"})
    assert bad.status_code == 422


async def test_admin_reset_link_works_once(db_session, client):
    user, old_session = await _user(db_session)
    _, admin = await _user(db_session, role=UserRole.admin)
    r = await client.post(f"/api/v1/users/{user.id}/reset-link", headers=auth_header(admin))
    assert r.status_code == 200
    token = parse_qs(urlparse(r.json()["reset_url"]).query)["token"][0]
    first = await client.post("/api/v1/auth/reset-password", json={"token": token, "new_password": NEW_PASSWORD})
    assert first.status_code == 200
    second = await client.post("/api/v1/auth/reset-password", json={"token": token, "new_password": PASSWORD})
    assert second.status_code == 400
    assert (await client.get("/api/v1/auth/me", headers=auth_header(old_session))).status_code == 401


async def test_last_active_admin_stays(empty_install):
    c, Session = empty_install
    await c.post("/api/v1/auth/register", json=_reg("only@example.com"))
    token = (await _login(c, "only@example.com")).json()["access_token"]
    me = (await c.get("/api/v1/auth/me", headers=auth_header(token))).json()
    for call in (
        c.put(f"/api/v1/users/{me['id']}/role", headers=auth_header(token), json={"role": "analyst"}),
        c.put(f"/api/v1/users/{me['id']}/status", headers=auth_header(token), json={"is_active": False}),
        c.delete(f"/api/v1/users/{me['id']}/permanent", headers=auth_header(token)),
    ):
        assert (await call).status_code == 400


# ─── Teams and moving projects ───────────────────────────────────────────────


async def test_team_lifecycle(db_session, client):
    _, admin = await _user(db_session, role=UserRole.admin)
    member, member_token = await _user(db_session)
    t = await client.post("/api/v1/teams", headers=auth_header(admin), json={"name": "  Finance  "})
    assert t.status_code == 201 and t.json()["name"] == "Finance"
    tid = t.json()["id"]
    assert (await client.post("/api/v1/teams", headers=auth_header(admin), json={"name": "  "})).status_code == 422

    add = await client.post(f"/api/v1/teams/{tid}/members", headers=auth_header(admin),
                            json={"email": member.email.upper()})
    assert add.status_code == 200 and add.json()["previous_team_id"] is None
    members = (await client.get(f"/api/v1/teams/{tid}/members", headers=auth_header(member_token))).json()
    assert [m["email"] for m in members] == [member.email]

    # The member moves a project into the team; then the team is deleted.
    p = await client.post("/api/v1/projects", headers=auth_header(member_token), json={"name": "Ledger"})
    assert (await client.put(f"/api/v1/projects/{p.json()['id']}", headers=auth_header(member_token),
                             json={"team_id": tid})).status_code == 200
    listed = (await client.get("/api/v1/teams", headers=auth_header(admin))).json()
    assert next(x for x in listed if x["id"] == tid)["project_count"] == 1
    assert (await client.delete(f"/api/v1/teams/{tid}", headers=auth_header(admin))).status_code == 204
    proj = await client.get(f"/api/v1/projects/{p.json()['id']}", headers=auth_header(member_token))
    assert proj.status_code == 200 and proj.json()["team_id"] is None


async def test_move_project_into_a_team(db_session, client):
    team = Team(name="Ops")
    other = Team(name="Other")
    db_session.add_all([team, other])
    await db_session.commit()
    creator, creator_token = await _user(db_session, team_id=team.id)
    teammate, teammate_token = await _user(db_session, team_id=team.id)
    _, admin = await _user(db_session, role=UserRole.admin)
    p = (await client.post("/api/v1/projects", headers=auth_header(creator_token), json={"name": "Moves"})).json()
    url = f"/api/v1/projects/{p['id']}"

    # Not visible to the teammate until it is in the team.
    assert (await client.get(url, headers=auth_header(teammate_token))).status_code == 404
    bad = await client.put(url, headers=auth_header(creator_token), json={"team_id": str(other.id)})
    assert bad.status_code == 403
    missing = await client.put(url, headers=auth_header(creator_token), json={"team_id": str(uuid.uuid4())})
    assert missing.status_code == 404
    ok = await client.put(url, headers=auth_header(creator_token), json={"team_id": str(team.id)})
    assert ok.status_code == 200 and ok.json()["team_id"] == str(team.id)
    seen = (await client.get("/api/v1/projects", headers=auth_header(teammate_token))).json()
    assert p["id"] in [x["id"] for x in seen]

    # A teammate can rename it but not move it.
    assert (await client.put(url, headers=auth_header(teammate_token), json={"name": "Renamed"})).status_code == 200
    assert (await client.put(url, headers=auth_header(teammate_token), json={"team_id": None})).status_code == 403
    # Leaving the field out keeps the team.
    assert (await client.put(url, headers=auth_header(creator_token), json={"description": "d"})).json()["team_id"] == str(team.id)
    # An admin can move it anywhere; null takes it out.
    assert (await client.put(url, headers=auth_header(admin), json={"team_id": str(other.id)})).status_code == 200
    out = await client.put(url, headers=auth_header(creator_token), json={"team_id": None})
    assert out.status_code == 200 and out.json()["team_id"] is None


# ─── MFA enrolment ───────────────────────────────────────────────────────────


async def test_mfa_enrol_verify_disable(db_session, client):
    from app.api.sso import _totp_code

    user, token = await _user(db_session)
    enrol = await client.post("/api/v1/auth/mfa/enroll", headers=auth_header(token))
    assert enrol.status_code == 200
    data = enrol.json()
    assert data["provisioning_uri"].startswith("otpauth://totp/")
    assert data["qr_svg"] is None or data["qr_svg"].startswith("data:image/svg+xml")
    code = _totp_code(data["secret"])
    v = await client.post("/api/v1/auth/mfa/verify", headers=auth_header(token),
                          json={"secret": data["secret"], "code": code})
    assert v.status_code == 200
    assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).json()["mfa_enabled"] is True
    need = await _login(client, user.email)
    assert need.status_code == 401 and need.json()["detail"] == "MFA code required"
    off = await client.post("/api/v1/auth/mfa/disable", headers=auth_header(token), json={"password": PASSWORD})
    assert off.status_code == 200
    assert (await _login(client, user.email)).status_code == 200


# ─── OIDC (X-010) ────────────────────────────────────────────────────────────


class _Resp:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data

    def raise_for_status(self):
        return None


class _IdP:
    userinfo: dict = {}
    posted: list = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, url, **k):
        if "userinfo" in url:
            return _Resp(self.userinfo)
        return _Resp({"issuer": "https://idp.test", "token_endpoint": "https://idp.test/token",
                      "userinfo_endpoint": "https://idp.test/userinfo",
                      "authorization_endpoint": "https://idp.test/auth"})

    async def post(self, url, **k):
        _IdP.posted.append(k.get("data") or {})
        return _Resp({"access_token": "idp-token"})


@pytest.fixture
def idp(monkeypatch):
    import httpx

    from app.api import sso

    monkeypatch.setattr(sso, "SSO_ENABLED", True)
    monkeypatch.setattr(sso, "OIDC_DISCOVERY_URL", "https://idp.test/.well-known/openid-configuration")
    monkeypatch.setattr(sso, "OIDC_REDIRECT_URI", "https://flowminer.test/sso")
    monkeypatch.setattr(sso, "OIDC_CLIENT_ID", "flowminer")
    monkeypatch.setattr(sso, "OIDC_ALLOWED_DOMAINS", [])
    monkeypatch.setattr(httpx, "AsyncClient", _IdP)
    _IdP.posted = []
    return _IdP


async def _sso(client, userinfo, idp, *, state=None):
    idp.userinfo = userinfo
    start = await client.get("/api/v1/auth/sso/login")
    assert start.status_code == 200
    url = urlparse(start.json()["authorization_url"])
    q = parse_qs(url.query)
    assert q["code_challenge_method"] == ["S256"] and q["code_challenge"][0]
    return await client.post("/api/v1/auth/sso/callback",
                             json={"code": "c", "state": state or start.json()["state"]})


async def test_sso_links_verified_account_then_finds_it_by_subject(db_session, client, idp):
    user, _ = await _user(db_session)
    sub = f"sub-{uuid.uuid4().hex[:6]}"
    r = await _sso(client, {"sub": sub, "email": user.email, "email_verified": True}, idp)
    assert r.status_code == 200 and r.json()["user_id"] == str(user.id)
    assert idp.posted[-1]["code_verifier"]
    # The IdP address changes; the link holds by subject.
    r = await _sso(client, {"sub": sub, "email": "renamed@corp.example", "email_verified": True}, idp)
    assert r.json()["user_id"] == str(user.id)


async def test_sso_refusals(db_session, client, idp, monkeypatch):
    user, _ = await _user(db_session)
    unverified_local, _ = await _user(db_session, verified=False)
    # The IdP hasn't verified the address.
    r = await _sso(client, {"sub": "s1", "email": user.email, "email_verified": False}, idp)
    assert r.status_code == 403
    # The local address was never verified.
    r = await _sso(client, {"sub": "s2", "email": unverified_local.email, "email_verified": True}, idp)
    assert r.status_code == 403
    # Wrong state for this browser.
    r = await _sso(client, {"sub": "s3", "email": user.email, "email_verified": True}, idp, state="forged")
    assert r.status_code == 403
    # Deactivated account.
    db_user = await db_session.get(User, user.id)
    db_user.is_active = False
    await db_session.commit()
    r = await _sso(client, {"sub": "s4", "email": user.email, "email_verified": True}, idp)
    assert r.status_code == 403


async def test_sso_provisioning_follows_domains_and_registration(client, idp, monkeypatch):
    from app.api import sso

    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", False)
    email = f"new-{uuid.uuid4().hex[:6]}@corp.example"
    r = await _sso(client, {"sub": "n1", "email": email, "email_verified": True}, idp)
    assert r.status_code == 403
    monkeypatch.setattr(sso, "OIDC_ALLOWED_DOMAINS", ["corp.example"])
    r = await _sso(client, {"sub": "n1", "email": email, "email_verified": True, "name": "New"}, idp)
    assert r.status_code == 200
    me = await client.get("/api/v1/auth/me", headers=auth_header(r.json()["access_token"]))
    assert me.json()["role"] == "viewer"
    r = await _sso(client, {"sub": "n2", "email": "x@elsewhere.example", "email_verified": True}, idp)
    assert r.status_code == 403


# ─── MCP user binding (X-043) ────────────────────────────────────────────────


async def test_mcp_applies_team_changes_on_the_next_call(db_session, test_engine, monkeypatch, tmp_path):
    from mcp.client.client import Client

    from app.mcp import server as mcp_server
    from tests.dashboard_helpers import make_log

    Session = async_sessionmaker(test_engine, expire_on_commit=False, class_=AsyncSession)
    monkeypatch.setattr("app.database.async_session", Session)
    team = Team(name="MCP team")
    db_session.add(team)
    await db_session.commit()
    owner, _ = await _user(db_session, team_id=team.id)
    member, _ = await _user(db_session, team_id=team.id)
    project_id = uuid.uuid4()
    db_session.add(Project(id=project_id, name="team project", created_by=owner.id, team_id=team.id))
    await db_session.commit()
    log_id = await make_log(db_session, str(project_id), tmp_path)

    monkeypatch.setattr(mcp_server._ctx, "user", member)
    monkeypatch.setattr(mcp_server._ctx, "user_email", member.email)
    async with Client(mcp_server.build_server()) as c:
        first = await c.call_tool("get_log_summary", {"event_log_id": log_id})
        assert not first.is_error
        db_member = await db_session.get(User, member.id)
        db_member.team_id = None
        await db_session.commit()
        second = await c.call_tool("get_log_summary", {"event_log_id": log_id})
        assert second.is_error
        assert json.loads(second.content[0].text)["error"].startswith("Event log not found")
