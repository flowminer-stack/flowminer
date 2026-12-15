"""Authentication and session findings (security audit, X-008 to X-016).

Uses the standard fixtures from tests/conftest.py. Users that must log in with
a password get a real bcrypt hash; everyone else gets a minted JWT.
"""

from __future__ import annotations

import uuid

import pytest
from jose import jwt
from sqlalchemy import select

from app.api.auth import _hash_password
from app.api.deps import create_access_token
from app.api.password_reset import _issue_token
from app.config import settings
from app.models import ApiKey, User, UserRole
from tests.conftest import auth_header

PASSWORD = "Corr3ct-Horse-Battery!"


async def _user_with_password(db_session, *, role=UserRole.analyst, mfa_secret=None, email=None):
    user = User(
        id=uuid.uuid4(), email=email or f"pw-{uuid.uuid4().hex[:8]}@example.com",
        password_hash=_hash_password(PASSWORD), full_name="Password User", role=role,
        is_active=True, mfa_secret=mfa_secret,
    )
    db_session.add(user)
    await db_session.commit()
    return user


# ─── X-008: MFA ──────────────────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-008: /auth/login/json issues a token without the TOTP code")
async def test_x008_login_json_skips_mfa(db_session, client):
    user = await _user_with_password(db_session, mfa_secret="JBSWY3DPEHPK3PXP")
    form = await client.post("/api/v1/auth/login", data={"username": user.email, "password": PASSWORD})
    assert form.status_code == 401, "the form login asks for the TOTP code"
    js = await client.post("/api/v1/auth/login/json", json={"email": user.email, "password": PASSWORD})
    assert js.status_code == 401, f"/login/json returned {js.status_code} and a token, MFA skipped"


@pytest.mark.xfail(strict=True, reason="X-008: MFA can be removed without a TOTP code or password")
async def test_x008_mfa_disable_needs_no_code(db_session, client):
    user = await _user_with_password(db_session, mfa_secret="JBSWY3DPEHPK3PXP")
    token = create_access_token({"sub": str(user.id)})
    r = await client.post("/api/v1/auth/mfa/disable", headers=auth_header(token))
    assert r.status_code in (400, 401, 403, 422), f"mfa/disable answered {r.status_code} with no proof"


# ─── X-009: account lifecycle ────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-009: verify-email re-activates an account an admin deactivated")
async def test_x009_verify_email_reactivates_deactivated_user(db_session, make_user, client):
    user, token = await make_user()
    db_user = await db_session.get(User, user.id)
    db_user.is_active = False
    await db_session.commit()
    assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).status_code == 403

    verify = _issue_token(str(user.id), "verify", 60)  # what /auth/send-verification emails
    await client.post("/api/v1/auth/verify-email", json={"token": verify})
    me = await client.get("/api/v1/auth/me", headers=auth_header(token))
    assert me.status_code == 403, "the deactivated user is active again"


async def test_deactivated_user_token_is_refused(db_session, make_user, client):
    user, token = await make_user()
    db_user = await db_session.get(User, user.id)
    db_user.is_active = False
    await db_session.commit()
    for path in ("/api/v1/auth/me", "/api/v1/projects", "/api/v1/api-keys"):
        assert (await client.get(path, headers=auth_header(token))).status_code == 403


# ─── X-010: OIDC SSO ─────────────────────────────────────────────────────────


class _FakeResponse:
    def __init__(self, data):
        self._data = data

    def json(self):
        return self._data

    def raise_for_status(self):
        return None


class _FakeIdP:
    """Stands in for httpx.AsyncClient inside app.api.sso."""

    userinfo: dict = {}

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return None

    async def get(self, url, **k):
        if "userinfo" in url:
            return _FakeResponse(self.userinfo)
        return _FakeResponse({"token_endpoint": "https://idp.test/token",
                              "userinfo_endpoint": "https://idp.test/userinfo",
                              "authorization_endpoint": "https://idp.test/auth"})

    async def post(self, url, **k):
        return _FakeResponse({"access_token": "idp-token"})


@pytest.fixture
def sso_enabled(monkeypatch):
    import httpx

    from app.api import sso

    monkeypatch.setattr(sso, "SSO_ENABLED", True)
    monkeypatch.setattr(sso, "OIDC_DISCOVERY_URL", "https://idp.test/.well-known/openid-configuration")
    monkeypatch.setattr(sso, "OIDC_REDIRECT_URI", "https://flowminer.test/sso")
    monkeypatch.setattr(sso, "OIDC_CLIENT_ID", "flowminer")
    monkeypatch.setattr(httpx, "AsyncClient", _FakeIdP)
    return _FakeIdP


@pytest.mark.xfail(strict=True, reason="X-010: SSO links any IdP identity to the local account with the same email")
async def test_x010_sso_takes_over_account_by_unverified_email(db_session, make_user, client, sso_enabled):
    # Any local account works; an admin is the obvious target. (No admin is
    # created here: tests/test_activation.py needs the shared test DB to have none.)
    victim, _ = await make_user(email=f"cfo-{uuid.uuid4().hex[:6]}@corp.example")
    sso_enabled.userinfo = {"email": victim.email, "email_verified": False, "name": "Attacker"}
    r = await client.post("/api/v1/auth/sso/callback", json={"code": "attacker-code"})
    assert r.json().get("user_id") != str(victim.id), "the IdP identity logged in as the local account"


@pytest.mark.xfail(strict=True, reason="X-010: the SSO callback never checks the state it handed out")
async def test_x010_sso_callback_accepts_any_state(make_user, client, sso_enabled):
    sso_enabled.userinfo = {"email": f"new-{uuid.uuid4().hex[:6]}@corp.example", "email_verified": True}
    r = await client.post("/api/v1/auth/sso/callback", json={"code": "c", "state": "never-issued"})
    assert r.status_code in (400, 401, 403), f"callback with a forged state answered {r.status_code}"


@pytest.mark.xfail(strict=True, reason="X-010: SSO issues a token for a deactivated account")
async def test_x010_sso_logs_in_deactivated_user(db_session, make_user, client, sso_enabled):
    user, _ = await make_user()
    db_user = await db_session.get(User, user.id)
    db_user.is_active = False
    await db_session.commit()
    sso_enabled.userinfo = {"email": user.email, "email_verified": True}
    r = await client.post("/api/v1/auth/sso/callback", json={"code": "c"})
    assert r.status_code in (401, 403), f"deactivated user got {r.status_code}"


# ─── X-011: sessions and reset tokens ────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-011: a password reset token works more than once")
async def test_x011_reset_token_replay(db_session, client):
    user = await _user_with_password(db_session)
    token = _issue_token(str(user.id), "reset", 60)
    first = await client.post("/api/v1/auth/reset-password",
                              json={"token": token, "new_password": "N3w-Passw0rd-Strong!x"})
    assert first.status_code == 200
    second = await client.post("/api/v1/auth/reset-password",
                               json={"token": token, "new_password": "An0ther-Passw0rd-Str!"})
    assert second.status_code == 400, "the same reset token changed the password twice"


@pytest.mark.xfail(strict=True, reason="X-011: existing sessions survive a password change")
async def test_x011_old_jwt_survives_password_change(db_session, client):
    user = await _user_with_password(db_session)
    token = create_access_token({"sub": str(user.id)})
    r = await client.post("/api/v1/users/me/change-password", headers=auth_header(token),
                          json={"current_password": PASSWORD, "new_password": "Brand-N3w-Pass!word"})
    assert r.status_code == 200
    me = await client.get("/api/v1/auth/me", headers=auth_header(token))
    assert me.status_code == 401, "a token issued before the password change still works"


@pytest.mark.xfail(strict=True, reason="X-011: existing sessions survive a password reset")
async def test_x011_old_jwt_survives_password_reset(db_session, client):
    user = await _user_with_password(db_session)
    session = create_access_token({"sub": str(user.id)})  # the attacker's stolen session
    reset = _issue_token(str(user.id), "reset", 60)
    await client.post("/api/v1/auth/reset-password",
                      json={"token": reset, "new_password": "N3w-Passw0rd-Strong!x"})
    me = await client.get("/api/v1/auth/me", headers=auth_header(session))
    assert me.status_code == 401, "resetting the password did not end the stolen session"


# ─── X-012: revocation fails open ────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-012: logout says 'Logged out' but the token keeps working without Redis")
async def test_x012_logout_without_redis_leaves_token_valid(make_user, client, monkeypatch):
    from app.services.infra import token_revocation

    monkeypatch.setattr(token_revocation, "_get_redis", lambda: None)
    _, token = await make_user()
    out = await client.post("/api/v1/auth/logout", headers=auth_header(token))
    assert out.status_code == 200
    me = await client.get("/api/v1/auth/me", headers=auth_header(token))
    assert me.status_code == 401, "the logged-out token still authenticates"


# ─── JWT basics (regression, these pass) ─────────────────────────────────────


async def test_jwt_alg_none_and_wrong_key_are_rejected(make_user, client):
    user, _ = await make_user()
    claims = {"sub": str(user.id), "jti": "x"}
    none_token = jwt.encode(claims, "", algorithm="HS256").rsplit(".", 1)[0] + "."
    wrong_key = jwt.encode(claims, "not-the-secret-key-at-all", algorithm="HS256")
    for token in (none_token, wrong_key):
        assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).status_code == 401


async def test_expired_jwt_is_rejected(make_user, client):
    user, _ = await make_user()
    token = jwt.encode({"sub": str(user.id), "exp": 1}, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).status_code == 401


async def test_reset_and_verify_tokens_cannot_authenticate(make_user, client):
    user, _ = await make_user()
    for kind in ("reset", "verify"):
        token = _issue_token(str(user.id), kind, 60)
        assert (await client.get("/api/v1/auth/me", headers=auth_header(token))).status_code == 401


async def test_self_service_cannot_change_role_or_active(make_user, client):
    user, token = await make_user(role=UserRole.viewer)
    r = await client.patch("/api/v1/users/me", headers=auth_header(token), json={"role": "admin"})
    assert r.status_code in (400, 403)
    me = await client.get("/api/v1/auth/me", headers=auth_header(token))
    assert me.json()["role"] == "viewer"


async def test_registration_ignores_role_and_team(client):
    r = await client.post("/api/v1/auth/register", json={
        "email": f"reg-{uuid.uuid4().hex[:6]}@example.com", "password": "Sup3r-Str0ng-Pass!",
        "full_name": "R", "role": "admin", "team_id": str(uuid.uuid4())})
    assert r.status_code == 201
    assert r.json()["role"] != "admin" and r.json()["team_id"] is None


# ─── X-013: API keys ─────────────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-013: an API key can mint more API keys (no scopes)")
async def test_x013_api_key_mints_api_key(make_user, client):
    _, token = await make_user()
    key = (await client.post("/api/v1/api-keys", headers=auth_header(token), json={"name": "ci"})).json()["key"]
    child = await client.post("/api/v1/api-keys", headers=auth_header(key), json={"name": "persistence"})
    assert child.status_code == 403, "a leaked key can create its own replacement before it is revoked"


async def test_api_keys_are_stored_hashed(db_session, make_user, client):
    _, token = await make_user()
    key = (await client.post("/api/v1/api-keys", headers=auth_header(token), json={"name": "k"})).json()["key"]
    rows = (await db_session.execute(select(ApiKey))).scalars().all()
    assert all(key != r.key_hash and key not in (r.key_prefix or "")[:-1] for r in rows)


# ─── X-014: email handling ───────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-014: registration accepts strings that are not email addresses")
async def test_x014_register_accepts_non_email(client):
    r = await client.post("/api/v1/auth/register", json={
        "email": "not-an-email", "password": "Sup3r-Str0ng-Pass!", "full_name": "x"})
    assert r.status_code == 422


@pytest.mark.xfail(strict=True, reason="X-014: the same mailbox can hold two accounts that differ in case")
async def test_x014_register_case_duplicates(client):
    tag = uuid.uuid4().hex[:6]
    a = await client.post("/api/v1/auth/register", json={
        "email": f"Dup-{tag}@Example.com", "password": "Sup3r-Str0ng-Pass!", "full_name": "a"})
    b = await client.post("/api/v1/auth/register", json={
        "email": f"dup-{tag}@example.com", "password": "Sup3r-Str0ng-Pass!", "full_name": "b"})
    assert a.status_code == 201
    assert b.status_code == 409


@pytest.mark.xfail(strict=True, reason="X-014: a user changes their email without the password or a verification")
async def test_x014_email_change_without_reauth(make_user, client):
    _, token = await make_user()
    r = await client.patch("/api/v1/users/me", headers=auth_header(token),
                           json={"email": f"ceo-{uuid.uuid4().hex[:6]}@victim.example"})
    assert r.status_code in (400, 403, 422)


# ─── X-015: open registration ────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-015: there is no way to turn self-registration off")
async def test_x015_registration_can_be_closed(client, monkeypatch):
    if "ALLOW_REGISTRATION" not in type(settings).model_fields:
        pytest.fail("no setting closes /auth/register; anyone who can reach the UI gets an analyst account")
    monkeypatch.setattr(settings, "ALLOW_REGISTRATION", False)
    r = await client.post("/api/v1/auth/register", json={
        "email": f"walk-in-{uuid.uuid4().hex[:6]}@example.com", "password": "Sup3r-Str0ng-Pass!",
        "full_name": "anyone on the internet"})
    assert r.status_code == 403, "a stranger registered an analyst account"


# ─── X-016: login rate limit key ─────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-016: any bearer token moves a login attempt into a fresh rate-limit bucket")
async def test_x016_bearer_header_resets_login_bucket(make_user, client):
    from app.services.infra.rate_limit import _key

    _, attacker = await make_user()

    class _Req:
        def __init__(self, headers):
            self.headers = headers
            self.client = type("C", (), {"host": "203.0.113.9"})()
            self.scope = {"type": "http", "client": ("203.0.113.9", 1234)}

    anonymous = _key(_Req({}))
    with_token = _key(_Req({"authorization": f"Bearer {attacker}"}))
    assert anonymous == with_token, (
        f"login bucket {anonymous!r} becomes {with_token!r} once a bearer header is added; "
        "each registered account adds 10 guesses a minute against any victim")


# ─── X-048: placeholder password hashes ──────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-048: login to an SSO-only or pending account is a 500, not a 401")
async def test_x048_login_to_placeholder_hash_is_a_500(db_session, client):
    for placeholder in ("!sso-only!", "!pending-activation!"):
        user = User(id=uuid.uuid4(), email=f"ph-{uuid.uuid4().hex[:8]}@example.com",
                    password_hash=placeholder, full_name="P", role=UserRole.analyst, is_active=True)
        db_session.add(user)
        await db_session.commit()
        try:
            r = await client.post("/api/v1/auth/login/json", json={"email": user.email, "password": "x" * 12})
            status = r.status_code
        except Exception:  # the test transport re-raises what becomes a 500
            status = 500
        assert status == 401, f"{placeholder}: {status} tells an attacker which accounts are SSO-only or pending"
