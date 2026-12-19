"""Public dashboard links expire (P2-8): 30 days by default, 7 days or never
on request, enforced on both public endpoints, and revoked by turning
sharing off."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.models import Dashboard
from tests.conftest import auth_header
from tests.dashboard_helpers import data_widget, make_log, make_project


async def _shared_dashboard(client, db_session, make_user, tmp_path, **share):
    _user, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    r = await client.post("/api/v1/dashboards", json={"project_id": project_id, "name": "Ops"}, headers=auth_header(token))
    dash = r.json()
    r = await client.put(
        f"/api/v1/dashboards/{dash['id']}",
        json={"widgets": [data_widget("w1", log_id)], "is_shared": True, **share},
        headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    return token, r.json()


def _days_left(iso: str) -> float:
    when = datetime.fromisoformat(iso)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when - datetime.now(timezone.utc)).total_seconds() / 86400


@pytest.mark.asyncio
async def test_link_expires_in_30_days_by_default(client, db_session, make_user, tmp_path):
    _token, dash = await _shared_dashboard(client, db_session, make_user, tmp_path)
    assert 29.9 < _days_left(dash["share_expires_at"]) <= 30


@pytest.mark.asyncio
async def test_seven_days_and_never(client, db_session, make_user, tmp_path):
    token, dash = await _shared_dashboard(client, db_session, make_user, tmp_path, share_expiry="7d")
    assert 6.9 < _days_left(dash["share_expires_at"]) <= 7
    r = await client.put(f"/api/v1/dashboards/{dash['id']}", json={"share_expiry": "never"}, headers=auth_header(token))
    assert r.json()["share_expires_at"] is None
    assert r.json()["share_token"] == dash["share_token"]  # same link, new expiry


@pytest.mark.asyncio
async def test_expired_link_is_refused_on_both_public_endpoints(client, db_session, make_user, tmp_path):
    token, dash = await _shared_dashboard(client, db_session, make_user, tmp_path)
    share = dash["share_token"]
    assert (await client.get(f"/api/v1/dashboards/shared/{share}")).status_code == 200
    assert (await client.post(f"/api/v1/dashboard-data/shared/{share}/widgets/w1", json={})).status_code == 200

    await db_session.execute(
        update(Dashboard)
        .where(Dashboard.id == uuid.UUID(dash["id"]))
        .values(share_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
    )
    await db_session.commit()

    r = await client.get(f"/api/v1/dashboards/shared/{share}")
    assert r.status_code == 410
    assert "expired" in r.json()["detail"]
    r = await client.post(f"/api/v1/dashboard-data/shared/{share}/widgets/w1", json={})
    assert r.status_code == 410

    # Sharing again gives a new link; the expired one stays dead.
    r = await client.put(f"/api/v1/dashboards/{dash['id']}", json={"is_shared": True}, headers=auth_header(token))
    fresh = r.json()
    assert fresh["share_token"] != share
    assert _days_left(fresh["share_expires_at"]) > 29
    assert (await client.get(f"/api/v1/dashboards/shared/{share}")).status_code in (404, 410)
    assert (await client.get(f"/api/v1/dashboards/shared/{fresh['share_token']}")).status_code == 200


@pytest.mark.asyncio
async def test_revoke_kills_the_link(client, db_session, make_user, tmp_path):
    token, dash = await _shared_dashboard(client, db_session, make_user, tmp_path, share_expiry="never")
    r = await client.put(f"/api/v1/dashboards/{dash['id']}", json={"is_shared": False}, headers=auth_header(token))
    assert r.json()["share_expires_at"] is None
    assert (await client.get(f"/api/v1/dashboards/shared/{dash['share_token']}")).status_code == 404


@pytest.mark.asyncio
async def test_unknown_expiry_choice_is_rejected(client, db_session, make_user, tmp_path):
    token, dash = await _shared_dashboard(client, db_session, make_user, tmp_path)
    r = await client.put(f"/api/v1/dashboards/{dash['id']}", json={"share_expiry": "90d"}, headers=auth_header(token))
    assert r.status_code == 422
