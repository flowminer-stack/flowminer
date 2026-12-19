"""API tests for /api/v1/dashboard-data: widget data, shared widgets, sources, filter options."""

import uuid

import pytest

from app.models import UserRole
from tests.conftest import auth_header
from tests.dashboard_helpers import data_widget, kpi_period_arithmetic, make_log, make_project  # noqa: F401


async def _owner_with_log(client, db_session, make_user, tmp_path):
    user, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    return user, token, project_id, log_id


# ─── POST /widget ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_widget_requires_auth(client):
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={"event_log_id": str(uuid.uuid4()), "kind": "kpi", "params": {"metric": "total_cases"}},
    )
    assert r.status_code == 401, r.text


@pytest.mark.asyncio
async def test_widget_envelope(client, db_session, make_user, tmp_path, kpi_period_arithmetic):
    _user, token, _project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={"event_log_id": log_id, "kind": "kpi", "params": {"metric": "avg_case_duration"}},
        headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "kpi"
    assert body["event_log_id"] == log_id
    assert body["event_log_name"] == "log.csv"
    assert body["total_cases"] == 5 and body["filtered_cases"] == 5
    assert body["time_range"]["start"].startswith("2024-01-01")
    assert body["data"]["value"] == pytest.approx(5.8 * 86400)
    assert body["data"]["change_pct"] == -35.0


@pytest.mark.asyncio
async def test_widget_applies_filters(client, db_session, make_user, tmp_path):
    _user, token, _project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={
            "event_log_id": log_id,
            "kind": "cases",
            "filters": {"activities_exclude": ["B"]},
            "params": {"limit": 5},
        },
        headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_cases"] == 5
    assert body["filtered_cases"] == 1
    assert [c["case_id"] for c in body["data"]["items"]] == ["3"]


@pytest.mark.asyncio
async def test_widget_empty_after_filters(client, db_session, make_user, tmp_path):
    _user, token, _project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={
            "event_log_id": log_id,
            "kind": "trend",
            "filters": {"activities_include": ["nothing"]},
            "params": {"metric": "events"},
        },
        headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["filtered_cases"] == 0
    assert body["time_range"] is None
    assert body["data"]["series"] == []


@pytest.mark.asyncio
async def test_widget_denies_other_users_log(client, db_session, make_user, tmp_path):
    _owner, _token, _project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    _other, other_token = await make_user()
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={"event_log_id": log_id, "kind": "kpi", "params": {"metric": "total_cases"}},
        headers=auth_header(other_token),
    )
    assert r.status_code == 404, r.text


@pytest.mark.asyncio
async def test_widget_bad_kind_and_params(client, db_session, make_user, tmp_path):
    _user, token, _project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={"event_log_id": log_id, "kind": "sparkles"},
        headers=auth_header(token),
    )
    assert r.status_code == 400, r.text
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={"event_log_id": log_id, "kind": "kpi", "params": {}},
        headers=auth_header(token),
    )
    assert r.status_code == 400, r.text
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={"event_log_id": log_id, "kind": "cases", "params": {"limit": 0}},
        headers=auth_header(token),
    )
    assert r.status_code == 400, r.text


@pytest.mark.asyncio
async def test_widget_ocel_log_rejected(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path, log_type="ocel")
    r = await client.post(
        "/api/v1/dashboard-data/widget",
        json={"event_log_id": log_id, "kind": "kpi", "params": {"metric": "total_cases"}},
        headers=auth_header(token),
    )
    assert r.status_code == 400, r.text


# ─── POST /shared/{token}/widgets/{id} ───────────────────────────────────────


async def _dashboard(client, token, project_id, widgets, layout=None, shared=True) -> dict:
    r = await client.post(
        "/api/v1/dashboards",
        json={"project_id": project_id, "name": "Shared one"},
        headers=auth_header(token),
    )
    assert r.status_code == 201, r.text
    dash = r.json()
    body = {"widgets": widgets, "is_shared": shared}
    if layout is not None:
        body["layout"] = layout
    r = await client.put(f"/api/v1/dashboards/{dash['id']}", json=body, headers=auth_header(token))
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_shared_widget_uses_stored_filters(client, db_session, make_user, tmp_path):
    _user, token, project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    dash = await _dashboard(
        client, token, project_id,
        [data_widget("w1", log_id)],
        layout={"filters": {"activities_exclude": ["B"]}, "refresh_interval_s": 0},
    )
    # The body is ignored: no filters, kind or log can be smuggled in.
    r = await client.post(
        f"/api/v1/dashboard-data/shared/{dash['share_token']}/widgets/w1",
        json={"filters": None, "kind": "cases", "event_log_id": str(uuid.uuid4())},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kind"] == "kpi"
    assert body["event_log_id"] == log_id
    assert body["total_cases"] == 5
    assert body["filtered_cases"] == 1
    assert body["data"]["value"] == 1


@pytest.mark.asyncio
async def test_shared_widget_errors(client, db_session, make_user, tmp_path):
    _user, token, project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    text = {"id": "note", "type": "text_note", "title": "n", "config": {"text": "hi"},
            "position": {"x": 0, "y": 0, "w": 3, "h": 2}}
    dash = await _dashboard(client, token, project_id, [data_widget("w1", log_id), text], shared=False)
    base = f"/api/v1/dashboard-data/shared/{dash['share_token']}/widgets"

    r = await client.post(f"{base}/w1", json={})
    assert r.status_code == 403, r.text

    r = await client.put(
        f"/api/v1/dashboards/{dash['id']}", json={"is_shared": True}, headers=auth_header(token)
    )
    assert r.status_code == 200
    r = await client.post(f"{base}/missing", json={})
    assert r.status_code == 404, r.text
    r = await client.post(f"{base}/note", json={})
    assert r.status_code == 400, r.text
    r = await client.post("/api/v1/dashboard-data/shared/no-such-token/widgets/w1", json={})
    assert r.status_code == 404, r.text


@pytest.mark.asyncio
async def test_shared_widget_rejects_log_from_another_project(client, db_session, make_user, tmp_path):
    _user, token, project_id, _log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    # A log in another project of the SAME user is still off limits for a
    # project dashboard.
    other_project = await make_project(client, token, "Other project")
    other_log = await make_log(db_session, other_project, tmp_path)
    dash = await _dashboard(client, token, project_id, [data_widget("w1", other_log)])
    r = await client.post(f"/api/v1/dashboard-data/shared/{dash['share_token']}/widgets/w1", json={})
    assert r.status_code == 404, r.text


@pytest.mark.asyncio
async def test_shared_cross_project_dashboard_follows_creator(client, db_session, make_user, tmp_path):
    _owner, token, _project_id, own_log = await _owner_with_log(client, db_session, make_user, tmp_path)
    _stranger, stranger_token = await make_user()
    foreign_project = await make_project(client, stranger_token, "Not yours")
    foreign_log = await make_log(db_session, foreign_project, tmp_path)

    dash = await _dashboard(
        client, token, None,
        [data_widget("mine", own_log), data_widget("theirs", foreign_log)],
    )
    assert dash["project_id"] is None
    base = f"/api/v1/dashboard-data/shared/{dash['share_token']}/widgets"
    r = await client.post(f"{base}/mine", json={})
    assert r.status_code == 200, r.text
    r = await client.post(f"{base}/theirs", json={})
    assert r.status_code == 404, r.text


# ─── GET /sources and /filter-options ────────────────────────────────────────


@pytest.mark.asyncio
async def test_sources_lists_accessible_logs_across_projects(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    p_beta = await make_project(client, token, "beta project")
    p_alpha = await make_project(client, token, "Alpha project")
    b_log = await make_log(db_session, p_beta, tmp_path, name="b.csv")
    a2 = await make_log(db_session, p_alpha, tmp_path, name="z.csv")
    a1 = await make_log(db_session, p_alpha, tmp_path, name="a.csv")
    await make_log(db_session, p_alpha, tmp_path, name="hidden.csv", hidden=True)
    await make_log(db_session, p_alpha, tmp_path, name="busy.csv", ready=False)

    _other, other_token = await make_user()
    other_project = await make_project(client, other_token, "Aaa other")
    await make_log(db_session, other_project, tmp_path, name="secret.csv")

    r = await client.get("/api/v1/dashboard-data/sources", headers=auth_header(token))
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [row["id"] for row in rows] == [a1, a2, b_log]
    # The upload date tells two logs with one name apart in pickers.
    assert rows[0].pop("created_at")
    assert rows[0] == {
        "id": a1,
        "name": "a.csv",
        "project_id": p_alpha,
        "project_name": "Alpha project",
        "total_cases": 5,
        "log_type": "standard",
    }


@pytest.mark.asyncio
async def test_sources_admin_sees_everything(client, db_session, make_user, tmp_path):
    _user, token, _project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    _admin, admin_token = await make_user(role=UserRole.admin)
    r = await client.get("/api/v1/dashboard-data/sources", headers=auth_header(admin_token))
    assert r.status_code == 200
    assert log_id in {row["id"] for row in r.json()}


@pytest.mark.asyncio
async def test_filter_options_union(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project_id = await make_project(client, token)
    log_a = await make_log(db_session, project_id, tmp_path)
    log_b = await make_log(
        db_session, project_id, tmp_path,
        cases={"9": [("Z", "02-01"), ("A", "02-03")]},
    )
    r = await client.get(
        "/api/v1/dashboard-data/filter-options",
        params={"event_log_ids": f"{log_a},{log_b}"},
        headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["activities"] == ["A", "B", "C", "Z"]
    assert body["resources"] == ["mike", "sara"]
    assert body["time_range"]["start"].startswith("2024-01-01")
    assert body["time_range"]["end"].startswith("2024-02-03")
    region = next(a for a in body["attributes"] if a["column"] == "region")
    assert region["values"] == ["north", "south"]
    assert all(a["column"] not in ("case", "resource", "cost") for a in body["attributes"])


@pytest.mark.asyncio
async def test_filter_options_access_and_validation(client, db_session, make_user, tmp_path):
    _owner, _token, _project_id, log_id = await _owner_with_log(client, db_session, make_user, tmp_path)
    _other, other_token = await make_user()
    r = await client.get(
        "/api/v1/dashboard-data/filter-options",
        params={"event_log_ids": log_id},
        headers=auth_header(other_token),
    )
    assert r.status_code == 404, r.text
    r = await client.get(
        "/api/v1/dashboard-data/filter-options",
        params={"event_log_ids": "not-a-uuid"},
        headers=auth_header(other_token),
    )
    assert r.status_code == 400, r.text
