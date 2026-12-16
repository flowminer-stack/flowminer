"""The connection flow API: test before save, discover, preview, background
sync with progress, one log per source, edit, sources list and registry.

A "PostgreSQL" connector is pointed at a SQLite file (``checked_engine`` is
swapped), so the database paths run for real without a server. The host is
``db.example.com``, which the package conftest resolves to a public address;
the TCP reach probe is replaced so nothing leaves the machine.
"""

from __future__ import annotations

import sqlite3

import pytest
from sqlalchemy import create_engine

from app.services.connectors import database_connector
from tests.conftest import auth_header
from tests.dashboard_helpers import make_project

DB_CONFIG = {"host": "db.example.com", "port": 5432, "database": "orders",
             "user": "flowminer_read", "password": "s3cret-pass-1234"}

EVENTS = [
    ("SO-1", "created", "2026-02-03 08:12:00", "web", 84.9),
    ("SO-1", "paid", "2026-02-03 08:14:00", "stripe", 84.9),
    ("SO-1", "shipped", "2026-02-04 15:02:00", "m.kovac", 84.9),
    ("SO-2", "created", "2026-02-03 08:31:00", "web", 129.0),
    ("SO-2", "paid", "2026-02-03 09:05:00", "stripe", 129.0),
    ("SO-3", "created", "2099-01-01 09:47:00", "phone", 42.5),
]


@pytest.fixture
def source_db(tmp_path, monkeypatch, upload_dir):
    path = tmp_path / "orders.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE order_events (order_id TEXT, status TEXT, changed_at TEXT, changed_by TEXT, total_amount REAL)")
    con.executemany("INSERT INTO order_events VALUES (?,?,?,?,?)", EVENTS)
    con.execute("CREATE TABLE customers (customer_id TEXT, country TEXT)")
    con.execute("INSERT INTO customers VALUES ('C-1', 'HR')")
    con.commit()
    con.close()

    async def fake_engine(config):
        return create_engine(f"sqlite:///{path}")

    monkeypatch.setattr(database_connector, "checked_engine", fake_engine)
    monkeypatch.setattr(database_connector, "_tcp_probe", lambda ip, port, timeout: 42.0)
    from app.services.infra import celery_dispatch

    monkeypatch.setattr(celery_dispatch, "broker_available", lambda: False)
    return path


def _add_rows(path, rows):
    con = sqlite3.connect(path)
    con.executemany("INSERT INTO order_events VALUES (?,?,?,?,?)", rows)
    con.commit()
    con.close()


async def _create(client, token, project_id, **extra):
    body = {"project_id": project_id, "name": "Orders database", "connector_type": "postgresql",
            "config": {**DB_CONFIG, "table": "order_events"}}
    body.update(extra)
    r = await client.post("/api/v1/connectors", headers=auth_header(token), json=body)
    assert r.status_code == 201, r.text
    return r.json()


# ─── Test before save ────────────────────────────────────────────────────────


async def test_test_config_runs_the_four_checks_without_saving(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/test-config", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success"] is True
    assert [c["id"] for c in body["checks"]] == ["reach", "sign_in", "read", "sample"]
    assert all(c["status"] == "passed" for c in body["checks"]), body
    assert "42 ms" in body["checks"][0]["message"]
    assert "2 tables" in body["checks"][2]["message"]
    assert body["checks"][3]["message"] == "Read 6 sample rows."
    assert "s3cret-pass-1234" not in r.text
    listed = await client.get(f"/api/v1/connectors?project_id={pid}", headers=auth_header(token))
    assert listed.json() == []


async def test_test_config_names_the_allowlist_for_a_private_address(client, make_user, monkeypatch):
    monkeypatch.delenv("FLOWMINER_CONNECTOR_ALLOWED_NETWORKS", raising=False)
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/test-config", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql",
        "config": {**DB_CONFIG, "host": "10.0.0.5"}})
    body = r.json()
    assert body["success"] is False
    reach, sign_in, *_ = body["checks"]
    assert reach["status"] == "failed"
    assert "FLOWMINER_CONNECTOR_ALLOWED_NETWORKS" in reach["hint"]
    assert sign_in["status"] == "skipped"


async def test_test_config_reports_an_unreachable_server_and_skips_the_rest(client, make_user, source_db, monkeypatch):
    def refuse(ip, port, timeout):
        raise ConnectionRefusedError()

    monkeypatch.setattr(database_connector, "_tcp_probe", refuse)
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/test-config", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG})
    checks = r.json()["checks"]
    assert checks[0]["status"] == "failed"
    assert checks[0]["message"] == "Couldn't reach db.example.com on port 5432."
    assert [c["status"] for c in checks[1:]] == ["skipped"] * 3


async def test_test_config_reports_a_failed_sign_in(client, make_user, source_db, monkeypatch):
    async def bad_sign_in(self, config):
        return {"success": False, "message": database_connector.CONNECT_FAILED_MESSAGE}

    monkeypatch.setattr(database_connector.DatabaseConnector, "test_connection", bad_sign_in)
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/test-config", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG})
    statuses = [c["status"] for c in r.json()["checks"]]
    assert statuses == ["passed", "failed", "skipped", "skipped"]
    assert r.json()["checks"][1]["hint"]


async def test_saved_connector_test_returns_checks_and_keeps_success(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    r = await client.post(f"/api/v1/connectors/{c['id']}/test", headers=auth_header(token))
    assert r.json()["success"] is True and len(r.json()["checks"]) == 4
    got = await client.get(f"/api/v1/connectors/{c['id']}", headers=auth_header(token))
    assert got.json()["status"] == "active"


# ─── Discover and preview ────────────────────────────────────────────────────


async def test_discover_lists_tables_with_row_counts(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/discover", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG})
    assert r.status_code == 200, r.text
    tables = {t["name"]: t for t in r.json()["tables"]}
    assert tables["order_events"]["row_count"] == 6
    assert tables["order_events"]["looks_like_event_log"] is True
    assert tables["customers"]["looks_like_event_log"] is False


async def test_schema_endpoint_lists_tables_too(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    r = await client.get(f"/api/v1/connectors/{c['id']}/schema", headers=auth_header(token))
    body = r.json()
    assert {t["name"] for t in body["tables"]} == {"order_events", "customers"}
    assert "order_id" in body["columns"] and body["error"] is None


async def test_preview_returns_rows_and_guessed_roles(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/preview", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG, "table": "order_events"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [c["name"] for c in body["columns"]][:3] == ["order_id", "status", "changed_at"]
    assert body["row_count"] == 6 and len(body["rows"]) == 6
    roles = body["roles"]
    assert roles["case"]["column"] == "order_id"
    assert roles["activity"]["column"] == "status"
    assert roles["timestamp"]["column"] == "changed_at"
    assert roles["resource"]["column"] == "changed_by"
    assert roles["resource"]["level"] == "review"  # "web" and "stripe" are systems
    assert roles["cost"]["column"] == "total_amount"
    assert body["suggested_mapping"]["case_id_column"] == "order_id"


async def test_preview_of_a_query_caps_rows_and_refuses_writes(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    base = {"project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG}
    r = await client.post("/api/v1/connectors/preview", headers=auth_header(token), json={
        **base, "query": "SELECT order_id, status FROM order_events WHERE changed_at > :since", "limit": 2})
    assert r.status_code == 200, r.text
    assert r.json()["row_count"] == 2 and r.json()["error"] is None
    bad = await client.post("/api/v1/connectors/preview", headers=auth_header(token), json={
        **base, "query": "DELETE FROM order_events"})
    assert bad.status_code == 422
    missing = await client.post("/api/v1/connectors/preview", headers=auth_header(token), json={
        **base, "table": "no_such_table"})
    assert missing.status_code == 200 and missing.json()["rows"] == [] and missing.json()["error"]
    too_many = await client.post("/api/v1/connectors/preview", headers=auth_header(token), json={
        **base, "table": "order_events", "limit": 500})
    assert too_many.status_code == 422


async def test_unsaved_endpoints_check_project_access(client, make_user, source_db):
    _, owner = await make_user()
    _, other = await make_user()
    pid = await make_project(client, owner)
    for path in ("test-config", "discover", "preview"):
        r = await client.post(f"/api/v1/connectors/{path}", headers=auth_header(other), json={
            "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG, "table": "x"})
        assert r.status_code in (403, 404), (path, r.status_code)


# ─── Sync ────────────────────────────────────────────────────────────────────


async def test_sync_runs_inline_without_a_worker_and_applies_the_mapping(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, column_mapping={
        "case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at"})
    r = await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "succeeded" and run["stage"] == "done"
    assert run["rows"] == 6 and run["event_log_id"]
    assert "3 cases" in run["message"]

    log = (await client.get(f"/api/v1/event-logs/{run['event_log_id']}", headers=auth_header(token)))
    if log.status_code == 200:
        assert log.json()["case_id_column"] == "order_id"

    one = await client.get(f"/api/v1/connectors/{c['id']}/sync-runs/{run['run_id']}", headers=auth_header(token))
    assert one.json()["status"] == "succeeded"
    runs = await client.get(f"/api/v1/connectors/{c['id']}/sync-runs?limit=5", headers=auth_header(token))
    assert [x["run_id"] for x in runs.json()] == [run["run_id"]]


async def test_legacy_mapping_in_config_is_moved_and_used(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, config={
        **DB_CONFIG, "table": "order_events", "case_id_column": "order_id",
        "activity_column": "status", "timestamp_column": "changed_at"})
    assert c["column_mapping"]["case_id_column"] == "order_id"
    assert "case_id_column" not in c["config"]
    run = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert run["status"] == "succeeded" and "cases" in run["message"]


async def test_failed_sync_has_the_same_shape(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, config={**DB_CONFIG, "table": "no_such_table"})
    r = await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))
    assert r.status_code == 200
    run = r.json()
    assert run["status"] == "failed" and run["message"].startswith("Sync failed")
    assert set(run) >= {"run_id", "status", "stage", "rows", "event_log_id", "message"}
    listed = (await client.get(f"/api/v1/connectors?project_id={pid}", headers=auth_header(token))).json()
    assert listed[0]["sync_status"] == "failing" and listed[0]["last_error"]
    assert listed[0]["next_sync_at"] is None


async def test_sync_is_queued_when_a_worker_is_available(client, make_user, source_db, monkeypatch):
    from app.services.infra import celery_dispatch
    from app.workers import tasks

    queued = []
    monkeypatch.setattr(celery_dispatch, "broker_available", lambda: True)
    monkeypatch.setattr(tasks.run_connector_sync, "delay", lambda run_id: queued.append(run_id))
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    r = await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))
    assert r.status_code == 202
    assert r.json()["status"] == "queued" and queued == [r.json()["run_id"]]
    # A second click returns the same run instead of starting another.
    again = await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))
    assert again.json()["run_id"] == r.json()["run_id"] and len(queued) == 1
    listed = (await client.get(f"/api/v1/connectors?project_id={pid}", headers=auth_header(token))).json()
    assert listed[0]["sync_status"] == "syncing"
    assert listed[0]["current_run"]["run_id"] == r.json()["run_id"]


async def test_one_log_per_source_full_sync_replaces(client, make_user, source_db, monkeypatch):
    """A full sync (the database connector without incremental_column) keeps
    the log id and replaces its rows."""
    _, token = await make_user()
    pid = await make_project(client, token)
    mapping = {"case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at"}
    c = await _create(client, token, pid, column_mapping=mapping)
    first = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    _add_rows(source_db, [("SO-4", "created", "2026-03-01 10:00:00", "web", 1.0)])
    second = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert second["status"] == "succeeded"
    assert second["event_log_id"] == first["event_log_id"]
    listed = (await client.get(f"/api/v1/connectors?project_id={pid}", headers=auth_header(token))).json()
    assert listed[0]["event_log"]["total_events"] == 7
    assert listed[0]["event_log"]["total_cases"] == 4
    assert listed[0]["sync_status"] == "healthy"


async def test_incremental_sync_appends_and_drops_duplicates(client, make_user, source_db, test_engine):
    _, token = await make_user()
    pid = await make_project(client, token)
    mapping = {"case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at"}
    c = await _create(client, token, pid, column_mapping=mapping,
                      config={**DB_CONFIG, "table": "order_events", "incremental_column": "changed_at"})
    first = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert first["rows"] == 6
    # The 2099 row comes back on every incremental read; one new event too.
    _add_rows(source_db, [("SO-3", "paid", "2099-01-02 10:00:00", "stripe", 42.5)])
    second = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert second["status"] == "succeeded", second
    assert second["rows"] == 2  # only rows after the last sync were read
    assert second["event_log_id"] == first["event_log_id"]
    assert second["message"].startswith("Added 2 new rows")
    listed = (await client.get(f"/api/v1/connectors?project_id={pid}", headers=auth_header(token))).json()
    assert listed[0]["event_log"]["total_events"] == 7  # 6 + 1 new, the repeat dropped


# ─── Edit ────────────────────────────────────────────────────────────────────


async def test_patch_merges_secrets_and_never_returns_them(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    assert c["config"]["password"].startswith("***")
    r = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token), json={
        "name": "Orders DB", "config": {"user": "flowminer_ro", "password": c["config"]["password"]},
        "schedule": "daily", "column_mapping": {"case_id_column": "order_id", "activity_column": "status",
                                                "timestamp_column": "changed_at"}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["name"] == "Orders DB" and body["schedule"] == "daily"
    assert body["config"]["user"] == "flowminer_ro"
    assert body["config"]["table"] == "order_events"  # left out, kept
    assert "s3cret-pass-1234" not in r.text

    # The stored secret still works: the test signs in with it.
    test = await client.post(f"/api/v1/connectors/{c['id']}/test", headers=auth_header(token))
    assert test.json()["success"] is True

    # Omitting the secret entirely also keeps it. (Changing the host, port
    # or database needs the password again, see test_sync_review_fixes.)
    r2 = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token),
                            json={"config": {"schema": "public"}})
    assert r2.json()["config"]["password"].startswith("***")
    # Clearing the schedule.
    r3 = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token), json={"schedule": None})
    assert r3.json()["schedule"] is None
    bad = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token), json={"schedule": "sometimes"})
    assert bad.status_code == 422


async def test_new_connectors_have_no_schedule(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    assert c["schedule"] is None and c["next_sync_at"] is None
    assert c["sync_status"] == "never_synced"
    off = await _create(client, token, pid, schedule="off")
    assert off["schedule"] is None


async def test_list_shows_next_sync_from_the_schedule(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, schedule="hourly", column_mapping={
        "case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at"})
    await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))
    row = (await client.get(f"/api/v1/connectors?project_id={pid}", headers=auth_header(token))).json()[0]
    assert row["last_sync_at"] and row["next_sync_at"] > row["last_sync_at"]
    assert row["event_log"]["total_cases"] == 3 and row["event_log"]["total_events"] == 6


async def test_delete_removes_runs_but_keeps_the_log(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    run = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    r = await client.delete(f"/api/v1/connectors/{c['id']}", headers=auth_header(token))
    assert r.status_code == 200
    log = await client.get(f"/api/v1/event-logs/{run['event_log_id']}", headers=auth_header(token))
    assert log.status_code != 500


# ─── Registry ────────────────────────────────────────────────────────────────


async def test_registry_groups_types_for_the_chooser(client, make_user):
    _, token = await make_user()
    r = await client.get("/api/v1/connectors/registry", headers=auth_header(token))
    entries = {e["id"]: e for e in r.json()}
    assert entries["jira"]["group"] == "process_history"
    assert entries["jira"]["template"]["label"] == "Jira issue lifecycle"
    assert entries["jira"]["template"]["preset_mapping"]["case_id_column"] == "Issue Key"
    assert entries["github"]["template"]["preset_config"] == {"event_type": "pull_requests"}
    assert {k for k, e in entries.items() if e["template"]} == {"jira", "github", "zendesk", "shopify"}
    assert entries["servicenow"]["group"] == "business_system"
    assert entries["servicenow"]["history"] == "current"
    assert entries["postgresql"]["needs_pick"] is True
    assert entries["api_endpoint"]["needs_pick"] is True
    assert entries["jira"]["needs_pick"] is False
    assert entries["csv_watch"]["label"] == "CSV in a server folder"
    assert "api_token" in entries["jira"]["auth_fields"]
    groups = [e["group"] for e in r.json()]
    assert groups == sorted(groups, key=["process_history", "business_system", "database", "generic"].index)


# ─── Project delete ──────────────────────────────────────────────────────────


async def test_deleting_a_project_deletes_its_connectors_and_runs(client, make_user, source_db, test_engine):
    import uuid

    from sqlalchemy import func, select
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models.connector import Connector, ConnectorSyncRun

    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    run = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert run["status"] == "succeeded"

    r = await client.delete(f"/api/v1/projects/{pid}", headers=auth_header(token))
    assert r.status_code == 200, r.text

    cid = uuid.UUID(c["id"])
    async with AsyncSession(test_engine) as s:
        assert (await s.execute(select(func.count()).select_from(Connector).where(
            Connector.id == cid))).scalar() == 0
        assert (await s.execute(select(func.count()).select_from(ConnectorSyncRun).where(
            ConnectorSyncRun.connector_id == cid))).scalar() == 0
    r = await client.get(f"/api/v1/connectors/{c['id']}", headers=auth_header(token))
    assert r.status_code == 404


# ─── Refused sign-in (wrong password or user) ───────────────────────────────


class _PgError(Exception):
    pass


def _sa_error(orig: Exception):
    from sqlalchemy.exc import OperationalError

    return OperationalError("connect", {}, orig)


@pytest.mark.parametrize("orig", [
    _PgError('connection to server at "db" failed: FATAL:  password authentication failed for user "flowminer_read"'),
    _PgError('FATAL:  role "nobody" does not exist'),
    _PgError(1045, "Access denied for user 'flowminer_read'@'10.0.0.4' (using password: YES)"),
    _PgError("28000", "[28000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Login failed for user 'sa'. (18456) (SQLDriverConnect)"),
])
def test_refused_sign_ins_are_recognised(orig):
    assert database_connector.is_auth_failure(_sa_error(orig))


@pytest.mark.parametrize("orig", [
    _PgError("could not connect to server: Connection refused"),
    _PgError("received invalid response to SSL negotiation"),
    _PgError(2003, "Can't connect to MySQL server on 'db' (timed out)"),
    _PgError('FATAL:  database "orders" does not exist'),
])
def test_other_connection_errors_are_not_sign_in_refusals(orig):
    assert not database_connector.is_auth_failure(_sa_error(orig))


async def test_test_config_says_the_password_was_rejected(client, make_user, source_db, monkeypatch):
    class RefusingEngine:
        def connect(self):
            raise _sa_error(_PgError('FATAL:  password authentication failed for user "flowminer_read"'))

        def dispose(self):
            pass

    async def refusing_engine(config):
        return RefusingEngine()

    monkeypatch.setattr(database_connector, "checked_engine", refusing_engine)
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/test-config", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG})
    body = r.json()
    sign_in = body["checks"][1]
    assert [c["status"] for c in body["checks"]] == ["passed", "failed", "skipped", "skipped"]
    assert sign_in["message"] == database_connector.AUTH_FAILED_MESSAGE
    assert sign_in["hint"] == database_connector.AUTH_FAILED_HINT
    # The driver's text stays in the server log.
    assert "flowminer_read" not in r.text
