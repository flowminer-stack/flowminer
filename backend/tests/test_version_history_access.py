"""Version history checks access for every entity type it keeps (X-017)."""

from __future__ import annotations

import uuid

from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project


async def test_owner_snapshots_and_reads_an_event_log_version(client, db_session, make_user, tmp_path):
    _, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    h = auth_header(token)

    w = await client.post("/api/v1/versions/snapshot", headers=h, json={"note": "v1"},
                          params={"entity_type": "event_log", "entity_id": log_id})
    assert w.status_code == 200, w.text
    listed = await client.get(f"/api/v1/versions/event_log/{log_id}", headers=h)
    assert [v["id"] for v in listed.json()] == [w.json()["id"]]

    # /detail/{id} used to be shadowed by /{entity_type}/{entity_id} and
    # answered [] for every id.
    detail = await client.get(f"/api/v1/versions/detail/{w.json()['id']}", headers=h)
    assert detail.status_code == 200
    assert detail.json()["snapshot"] == {"note": "v1"}


async def test_stranger_cannot_read_a_version_by_id(client, db_session, make_user, tmp_path):
    _, owner = await make_user()
    _, stranger = await make_user()
    project_id = await make_project(client, owner)
    w = await client.post("/api/v1/versions/snapshot", headers=auth_header(owner), json={"n": 1},
                          params={"entity_type": "project", "entity_id": project_id})
    assert w.status_code == 200, w.text
    r = await client.get(f"/api/v1/versions/detail/{w.json()['id']}", headers=auth_header(stranger))
    assert r.status_code == 404


async def test_unknown_entity_types_are_refused(client, make_user):
    _, token = await make_user()
    any_id = str(uuid.uuid4())
    w = await client.post("/api/v1/versions/snapshot", headers=auth_header(token), json={},
                          params={"entity_type": "kpi", "entity_id": any_id})
    r = await client.get(f"/api/v1/versions/kpi/{any_id}", headers=auth_header(token))
    assert w.status_code == 404 and r.status_code == 404
