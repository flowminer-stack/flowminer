"""Discovery runs over the API: start, watch, change, build, and who may."""

import asyncio

import pytest

from app.models import UserRole
from app.services.ai import llm
from app.services.process_finder import agent as agent_module
from tests.conftest import auth_header
from tests.connectors.test_connection_flow_api import DB_CONFIG, _add_rows, _create, source_db  # noqa: F401
from tests.dashboard_helpers import make_project

API = "/api/v1/discovery/runs"
PLAN = {"name": "Orders", "case_label": "order", "summary": "", "tables": [{
    "table": "order_events", "case_id_column": "order_id", "resource_column": "changed_by",
    "events": [{"name_column": "status", "time_column": "changed_at"}]}]}


@pytest.fixture
def model(monkeypatch):
    seen = []

    def loop(system, user, tools, *, tool_runner, **_):
        seen.append(user)
        tool_runner("list_tables", {})
        tool_runner("submit", {"plan": PLAN, "questions": [{"question": "Keep it?", "options": ["Yes", "No"]}]})

    monkeypatch.setattr(llm, "is_llm_configured", lambda: True)
    monkeypatch.setattr(agent_module.llm, "call_with_tools", loop)
    return seen


@pytest.fixture
def sessions(test_engine, monkeypatch, tmp_path):
    """Runs work in a session of their own, next to the request."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.api import discovery
    from app.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(discovery, "async_session", async_sessionmaker(test_engine, expire_on_commit=False))


async def _finished(client, token, run_id):
    from app.api import discovery

    # The test database has a single connection, so a request in between
    # would share the run's transaction.
    await asyncio.gather(*discovery._tasks)
    return (await client.get(f"{API}/{run_id}", headers=auth_header(token))).json()


async def test_from_a_connection_to_a_log_that_refreshes(client, make_user, source_db, model, sessions):  # noqa: F811
    _, token = await make_user()
    head = auth_header(token)
    project = await make_project(client, token)
    connector = await _create(client, token, project, config=DB_CONFIG)

    r = await client.post(API, headers=head, json={"project_id": project, "connector_id": connector["id"], "goal": "orders",
                                                     "business": "We ship shoes"})
    assert r.status_code == 202, r.text
    run = await _finished(client, token, r.json()["id"])
    assert run["status"] == "ready", run["error"]
    assert run["report"]["cases_found"] == 3 and run["steps"][0]["text"].startswith("Read the list")
    assert "orders" in model[0] and "We ship shoes" in model[0]
    # Remembered for the next search, and offered in a new project.
    for p in (project, await make_project(client, token)):
        r = await client.get("/api/v1/discovery/status", headers=head, params={"project_id": p})
        assert r.json()["business"] == "We ship shoes"

    r = await client.post(f"{API}/{run['id']}/refine", headers=head, json={"message": "Only paid orders", "plan": PLAN})
    assert r.status_code == 202, r.text
    run = await _finished(client, token, run["id"])
    assert "Only paid orders" in model[1] and "order_events" in model[1]
    assert [s["text"] for s in run["steps"] if s.get("by") == "user"] == ["Only paid orders"]

    plan = {**PLAN, "labels": {"paid": "Receive payment"}}
    built = (await client.post(f"{API}/{run['id']}/build", headers=head, json={"plan": plan})).json()
    assert built["connector_id"] == connector["id"]
    r = await client.post(f"/api/v1/connectors/{connector['id']}/sync", headers=head)
    assert r.json()["status"] == "succeeded", r.text
    log_id = r.json()["event_log_id"]
    log = (await client.get(f"/api/v1/event-logs/{log_id}", headers=head)).json()
    assert (log["total_events"], log["total_cases"]) == (6, 3)

    # The next sync reads the source again and keeps the same log.
    _add_rows(source_db, [("SO-4", "created", "2026-03-01 08:00:00", "web", 1.0)])
    again = (await client.post(f"/api/v1/connectors/{connector['id']}/sync", headers=head)).json()
    assert again["event_log_id"] == log_id
    assert (await client.get(f"/api/v1/event-logs/{log_id}", headers=head)).json()["total_events"] == 7

    # A second process from the same connection leaves the first log alone.
    other = (await client.post(f"{API}/{run['id']}/build", headers=head, json={"plan": {**PLAN, "name": "Other"}})).json()
    assert other["connector_id"] != connector["id"]
    r = await client.post(f"/api/v1/connectors/{other['connector_id']}/sync", headers=head)
    assert r.json()["status"] == "succeeded" and r.json()["event_log_id"] != log_id


async def test_from_an_uploaded_file(client, make_user, upload_dir, model, sessions, monkeypatch):  # noqa: F811
    from app.services.infra import celery_dispatch

    monkeypatch.setattr(celery_dispatch, "broker_available", lambda: False)
    _, token = await make_user()
    head = auth_header(token)
    project = await make_project(client, token)
    rows = "order_id,status,changed_at,changed_by\nA,new,2026-01-01 08:00,eva\nA,paid,2026-01-02 08:00,jan\n"
    up = (await client.post("/api/v1/log-builder/upload-raw", headers=head, files={"file": ("order_events.csv", rows)})).json()
    r = await client.post(API, headers=head, json={"project_id": project, "files": [{"path": up["staging_path"], "name": "order_events.csv"}]})
    run = await _finished(client, token, r.json()["id"])
    assert run["status"] == "ready", run["error"]
    built = (await client.post(f"{API}/{run['id']}/build", headers=head, json={"plan": PLAN})).json()
    assert built["total_events"] == 2 and built["event_log_id"]
    r = await client.post(API, headers=head, json={"project_id": project, "files": [{"path": "../../etc/passwd"}]})
    assert r.status_code == 400


async def test_who_may_and_without_a_model(client, make_user, source_db, model, sessions, monkeypatch):  # noqa: F811
    _, owner = await make_user()
    _, stranger = await make_user()
    _, viewer = await make_user(role=UserRole.viewer)
    project = await make_project(client, owner)
    connector = await _create(client, owner, project, config=DB_CONFIG)
    body = {"project_id": project, "connector_id": connector["id"]}
    assert (await client.post(API, headers=auth_header(stranger), json=body)).status_code in (403, 404)
    assert (await client.post(API, headers=auth_header(viewer), json=body)).status_code == 403
    run = (await client.post(API, headers=auth_header(owner), json=body)).json()
    await _finished(client, owner, run["id"])
    assert (await client.get(f"{API}/{run['id']}", headers=auth_header(stranger))).status_code in (403, 404)
    build = await client.post(f"{API}/{run['id']}/build", headers=auth_header(stranger), json={"plan": PLAN})
    assert build.status_code in (403, 404)
    monkeypatch.setattr(llm, "is_llm_configured", lambda: False)
    r = await client.post(API, headers=auth_header(owner), json=body)
    assert r.status_code == 409 and "No AI model" in r.json()["detail"]


async def test_a_known_system_needs_no_model(client, make_user, sessions, monkeypatch):
    import httpx
    import respx

    from tests.connectors.test_discovery_sources import JIRA, _issue

    monkeypatch.setattr(llm, "is_llm_configured", lambda: False)
    _, token = await make_user()
    head = auth_header(token)
    project = await make_project(client, token)
    config = {**JIRA, "url": "https://jira.example.com"}
    r = await client.post("/api/v1/connectors", headers=head, json={
        "project_id": project, "name": "Jira", "connector_type": "jira", "config": config})
    assert r.status_code == 201, r.text
    body = {"project_id": project, "connector_id": r.json()["id"]}
    with respx.mock(assert_all_mocked=True) as mock:
        mock.get("https://jira.example.com/rest/api/3/search/jql").mock(
            return_value=httpx.Response(200, json={"issues": [_issue(i) for i in range(20)]}))
        run = await _finished(client, token, (await client.post(API, headers=head, json=body)).json()["id"])
    assert run["status"] == "ready", run["error"]
    assert run["proposal"]["plan"]["case_label"] == "issue" and run["report"]["cases_found"] == 20
    # A wish takes the model.
    assert (await client.post(API, headers=head, json={**body, "goal": "only bugs"})).status_code == 409
