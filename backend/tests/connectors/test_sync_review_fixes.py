"""Regression tests for the connector v2 review findings (sync runner,
scheduler, discovery, preview and the unsaved-config endpoints)."""

from __future__ import annotations

import os
import uuid

import pandas as pd
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConnectorType, EventLog
from app.services.connectors import sync_runner
from tests.conftest import auth_header
from tests.connectors.test_connection_flow_api import DB_CONFIG, _add_rows, _create, source_db  # noqa: F401
from tests.dashboard_helpers import make_project

MAPPING = {"case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at"}


async def _log(test_engine, log_id) -> EventLog:
    async with AsyncSession(test_engine) as s:
        return await s.get(EventLog, uuid.UUID(log_id))


def _connector_files(path: str) -> set[str]:
    folder = os.path.dirname(path)
    return {f for f in os.listdir(folder) if f.endswith((".parquet", ".csv"))}


# ─── 1. A failed sync keeps the old log file and removes the new one ─────────


async def test_failed_sync_after_writing_keeps_the_old_file(client, make_user, source_db, test_engine, monkeypatch):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, column_mapping=MAPPING)
    first = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert first["status"] == "succeeded"
    old_path = (await _log(test_engine, first["event_log_id"])).file_path
    assert os.path.exists(old_path)
    before = _connector_files(old_path)

    def boom(*_a, **_k):
        raise RuntimeError("late failure")

    # Fails after the new file is written and the log row points at it,
    # just before the final commit.
    monkeypatch.setattr(sync_runner, "next_sync_state", boom)
    _add_rows(source_db, [("SO-9", "created", "2026-03-01 10:00:00", "web", 1.0)])
    second = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert second["status"] == "failed"

    log = await _log(test_engine, first["event_log_id"])
    assert log.file_path == old_path
    assert os.path.exists(old_path), "the log's file was deleted by a failed sync"
    assert _connector_files(old_path) == before, "the failed sync left its new file behind"


# ─── 2. Incremental merge only drops new rows that repeat old ones ───────────


def test_merge_rows_keeps_distinct_events_and_drops_only_repeats_of_old_rows():
    from app.services.connectors.sync_runner import merge_rows

    mapping = {"case_id_column": "c", "activity_column": "a", "timestamp_column": "t"}
    # Two approvals of the same case at the same second by different people
    # are two events. So are two identical rows already in the old log.
    old = pd.DataFrame({"c": ["1", "1", "1", "1"], "a": ["approve", "approve", "ship", "ship"],
                        "t": ["t1", "t1", "t2", "t2"], "who": ["ann", "bob", "sys", "sys"]})
    new = pd.DataFrame({"c": ["1", "2", "2", "1"], "a": ["ship", "pay", "pay", "approve"],
                        "t": ["t2", "t3", "t3", "t1"], "who": ["sys", "ann", "cat", "dan"]})
    merged = merge_rows(old, new, mapping)
    # Old rows all stay, the exact repeat of an old row is dropped, the two
    # "pay" rows and dan's approval are new events.
    assert len(merged) == 4 + 3
    assert merged["who"].tolist() == ["ann", "bob", "sys", "sys", "ann", "cat", "dan"]
    # Identical rows within one new batch are kept too.
    twice = pd.DataFrame({"c": ["3", "3"], "a": ["x", "x"], "t": ["t9", "t9"], "who": ["a", "a"]})
    assert len(merge_rows(old, twice, mapping)) == 6


# ─── 3. Changing what a connector reads makes the next sync a full one ───────


async def test_changing_the_table_makes_the_next_sync_replace_the_log(client, make_user, source_db, test_engine):
    import sqlite3

    con = sqlite3.connect(source_db)
    con.execute("CREATE TABLE returns (order_id TEXT, status TEXT, changed_at TEXT, changed_by TEXT, total_amount REAL)")
    con.executemany("INSERT INTO returns VALUES (?,?,?,?,?)", [
        ("R-1", "opened", "2026-01-01 10:00:00", "web", 1.0),
        ("R-1", "closed", "2026-01-02 10:00:00", "web", 1.0)])
    con.commit()
    con.close()

    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, column_mapping=MAPPING,
                      config={**DB_CONFIG, "table": "order_events", "incremental_column": "changed_at"})
    first = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert first["status"] == "succeeded"
    r = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token),
                           json={"config": {"table": "returns"}})
    assert r.status_code == 200, r.text
    second = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert second["status"] == "succeeded", second
    assert second["message"].startswith("Synced 2 rows"), second["message"]
    log = await _log(test_engine, second["event_log_id"])
    assert log.total_events == 2 and log.total_cases == 1


async def test_changing_the_mapping_or_source_clears_the_sync_cursor(client, make_user, source_db, test_engine):
    from app.models import Connector

    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, column_mapping=MAPPING,
                      config={**DB_CONFIG, "table": "order_events", "incremental_column": "changed_at"})
    await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))

    async def state():
        async with AsyncSession(test_engine) as s:
            row = await s.get(Connector, uuid.UUID(c["id"]))
            return row.sync_state, row.last_sync

    assert (await state())[0]
    # A secret or a rename alone keeps the cursor.
    await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token),
                       json={"name": "Renamed", "config": {"password": "another-pass-9999"}})
    assert (await state())[0]
    await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token),
                       json={"column_mapping": {**MAPPING, "resource_column": "changed_by"}})
    assert await state() == (None, None)


# ─── 4. A schema in the config qualifies the table in preview and fetch ──────


@pytest.fixture
def schema_db(tmp_path, monkeypatch, upload_dir):
    """A SQLite source with a second database attached as schema "sales".
    Both have an ``events`` table with different rows."""
    import sqlite3

    from sqlalchemy import create_engine, event

    from app.services.connectors import database_connector
    from app.services.infra import celery_dispatch

    main, sales = tmp_path / "main.sqlite", tmp_path / "sales.sqlite"
    for path, rows in ((main, [("M-1", "wrong", "2026-01-01 10:00:00")]),
                       (sales, [("S-1", "created", "2026-01-01 10:00:00"),
                                ("S-1", "paid", "2026-01-02 10:00:00")])):
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE events (order_id TEXT, status TEXT, changed_at TEXT)")
        con.executemany("INSERT INTO events VALUES (?,?,?)", rows)
        con.commit()
        con.close()

    async def fake_engine(config):
        engine = create_engine(f"sqlite:///{main}")

        @event.listens_for(engine, "connect")
        def attach(dbapi_conn, _record):
            dbapi_conn.execute(f"ATTACH DATABASE '{sales}' AS sales")

        return engine

    monkeypatch.setattr(database_connector, "checked_engine", fake_engine)
    monkeypatch.setattr(database_connector, "_tcp_probe", lambda ip, port, timeout: 42.0)
    monkeypatch.setattr(celery_dispatch, "broker_available", lambda: False)


async def test_schema_from_config_qualifies_preview_and_fetch(client, make_user, schema_db, test_engine):
    _, token = await make_user()
    pid = await make_project(client, token)
    cfg = {**DB_CONFIG, "schema": "sales"}
    found = (await client.post("/api/v1/connectors/discover", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": cfg})).json()
    assert [t["name"] for t in found["tables"]] == ["events"]

    preview = (await client.post("/api/v1/connectors/preview", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": cfg, "table": "events"})).json()
    assert preview["error"] is None
    assert [r[0] for r in preview["rows"]] == ["S-1", "S-1"]

    c = await _create(client, token, pid, column_mapping=MAPPING, config={**cfg, "table": "events"})
    run = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert run["status"] == "succeeded", run
    log = await _log(test_engine, run["event_log_id"])
    assert log.total_events == 2 and log.total_cases == 1


# ─── 5. The pick is saved under the key each type reads ──────────────────────


async def test_registry_names_the_config_key_a_pick_is_saved_under(client, make_user):
    _, token = await make_user()
    entries = {e["id"]: e for e in (await client.get("/api/v1/connectors/registry", headers=auth_header(token))).json()}
    assert entries["postgresql"]["object_field"] == "table"
    assert entries["snowflake"]["object_field"] == "table"
    assert entries["bigquery"]["object_field"] == "table"
    assert entries["servicenow"]["object_field"] == "table"
    assert entries["salesforce"]["object_field"] == "object_type"
    # The REST connector has no table: its pick step only previews.
    assert entries["api_endpoint"]["object_field"] is None
    # A warehouse asks for its query or table on the pick step, not at sign-in.
    assert "query" not in entries["snowflake"]["auth_fields"]
    assert "query" not in entries["bigquery"]["auth_fields"]


def test_warehouses_read_a_picked_table():
    from app.services.connectors.bigquery_connector import table_sql as bq_sql
    from app.services.connectors.snowflake_connector import table_sql as sf_sql

    assert sf_sql({"database": "SHOP", "schema": "PUBLIC"}, "ORDER_EVENTS") == 'SELECT * FROM "ORDER_EVENTS"'
    assert sf_sql({}, "SALES.ORDER_EVENTS") == 'SELECT * FROM "SALES"."ORDER_EVENTS"'
    assert bq_sql({"project_id": "acme-1", "dataset": "shop"}, "order_events") == "SELECT * FROM `acme-1.shop.order_events`"
    for bad in ('x"; DROP TABLE y; --', "a`b"):
        with pytest.raises(ValueError):
            sf_sql({}, bad)
        with pytest.raises(ValueError):
            bq_sql({"project_id": "p", "dataset": "d"}, bad)


# ─── 6. An empty incremental fetch is a successful run with nothing new ──────


async def test_shopify_raises_the_empty_result_error(monkeypatch):
    from datetime import datetime, timezone

    from app.services.connectors.base import EmptyResultError
    from app.services.connectors.shopify_connector import ShopifyConnector

    async def no_orders(self, *a, **k):
        return []

    monkeypatch.setattr(ShopifyConnector, "_fetch_orders", no_orders)
    with pytest.raises(EmptyResultError):
        await ShopifyConnector().fetch_data(
            {"shop_domain": "acme.myshopify.com", "access_token": "shpat_x"}, {},
            since=datetime(2026, 12, 1, tzinfo=timezone.utc))


@pytest.mark.parametrize("error", [
    "No orders found for Shopify store 'acme.myshopify.com' (since 2026-12-16T06:00:00+00:00).",
    "EMPTY",
])
async def test_empty_incremental_sync_succeeds_and_keeps_the_log(client, make_user, source_db, test_engine,
                                                                 monkeypatch, error):
    from app.services.connectors import database_connector
    from app.services.connectors.base import EmptyResultError

    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, column_mapping=MAPPING, schedule="hourly",
                      config={**DB_CONFIG, "table": "order_events", "incremental_column": "changed_at"})
    first = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert first["status"] == "succeeded"

    async def nothing_new(self, config, column_mapping, since=None):
        raise EmptyResultError("Nothing new.") if error == "EMPTY" else ValueError(error)

    monkeypatch.setattr(database_connector.DatabaseConnector, "fetch_data", nothing_new)
    second = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert second["status"] == "succeeded", second
    assert second["rows"] == 0 and second["message"].startswith("Added 0 new rows")
    row = (await client.get(f"/api/v1/connectors/{c['id']}", headers=auth_header(token))).json()
    assert row["sync_status"] == "healthy" and row["next_sync_at"]
    assert (await _log(test_engine, first["event_log_id"])).total_events == 6


# ─── 7. Scheduled syncs retry blips and keep trying after a failure ──────────

from tests.connectors.test_sync_runner import worker_db  # noqa: E402,F401


def _flaky_csv(monkeypatch, failures: list[Exception]):
    from app.services.connectors.csv_connector import CsvConnector

    real = CsvConnector.fetch_data
    calls = []

    async def fetch(self, config, column_mapping, **kw):
        calls.append(1)
        if failures:
            raise failures.pop(0)
        return await real(self, config, column_mapping, **kw)

    monkeypatch.setattr(CsvConnector, "fetch_data", fetch)
    monkeypatch.setattr(sync_runner, "TRANSIENT_RETRY_DELAYS", (0.0, 0.0))
    return calls


def test_scheduled_sync_retries_a_network_blip(worker_db, monkeypatch):
    import httpx

    from app.models import Connector, ConnectorStatus
    from app.workers.tasks import sync_connector

    Session, connector_id = worker_db
    request = httpx.Request("GET", "https://api.example.com")
    calls = _flaky_csv(monkeypatch, [
        httpx.ConnectError("reset", request=request),
        httpx.HTTPStatusError("bad gateway", request=request, response=httpx.Response(502, request=request)),
    ])
    result = sync_connector(str(connector_id))
    assert result["status"] == "succeeded", result
    assert len(calls) == 3
    with Session() as s:
        assert s.get(Connector, connector_id).status == ConnectorStatus.active


def test_scheduled_sync_gives_up_after_two_retries_and_skips_real_errors(worker_db, monkeypatch):
    from app.workers.tasks import sync_connector

    Session, connector_id = worker_db
    calls = _flaky_csv(monkeypatch, [TimeoutError(), TimeoutError(), TimeoutError()])
    assert sync_connector(str(connector_id))["status"] == "failed"
    assert len(calls) == 3
    calls = _flaky_csv(monkeypatch, [ValueError("Column 'x' not found")])
    assert sync_connector(str(connector_id))["status"] == "failed"
    assert len(calls) == 1  # a config error is not retried


def test_scan_retries_failing_connectors_once_per_interval(worker_db, monkeypatch):
    from datetime import datetime, timedelta, timezone

    from app.models import Connector, ConnectorStatus, ConnectorSyncRun
    from app.workers import tasks

    Session, connector_id = worker_db
    sent = []
    monkeypatch.setattr(tasks.sync_connector, "delay", lambda cid: sent.append(cid))
    now = datetime.now(timezone.utc)
    with Session() as s:
        base = s.get(Connector, connector_id)
        base.status = ConnectorStatus.error
        base.last_sync = now - timedelta(days=1)
        s.add(ConnectorSyncRun(connector_id=connector_id, status="failed", trigger="scheduled",
                               created_at=now - timedelta(hours=2), finished_at=now - timedelta(hours=2)))
        recent = Connector(project_id=base.project_id, name="recent", connector_type=ConnectorType.csv_watch,
                           config={}, column_mapping={}, schedule="hourly", status=ConnectorStatus.error,
                           created_by=base.created_by, last_sync=now - timedelta(days=1))
        s.add(recent)
        s.flush()
        s.add(ConnectorSyncRun(connector_id=recent.id, status="failed", trigger="scheduled",
                               created_at=now - timedelta(minutes=10), finished_at=now - timedelta(minutes=10)))
        # Never synced and failed its test: waits for a person.
        s.add(Connector(project_id=base.project_id, name="untested", connector_type=ConnectorType.csv_watch,
                        config={}, column_mapping={}, schedule="hourly", status=ConnectorStatus.error,
                        created_by=base.created_by))
        s.add(Connector(project_id=base.project_id, name="off", connector_type=ConnectorType.csv_watch,
                        config={}, column_mapping={}, schedule="hourly", status=ConnectorStatus.inactive,
                        created_by=base.created_by))
        s.commit()
    tasks.scan_connector_schedules()
    assert sent == [str(connector_id)]


async def test_failing_scheduled_connector_shows_its_next_retry(client, make_user, source_db):
    from datetime import datetime, timedelta

    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, schedule="hourly", config={**DB_CONFIG, "table": "no_such_table"})
    run = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert run["status"] == "failed"
    row = (await client.get(f"/api/v1/connectors/{c['id']}", headers=auth_header(token))).json()
    assert row["sync_status"] == "failing"
    created = datetime.fromisoformat(run["created_at"])
    nxt = datetime.fromisoformat(row["next_sync_at"].replace("Z", "+00:00"))
    if nxt.tzinfo and not created.tzinfo:
        created = created.replace(tzinfo=nxt.tzinfo)
    assert abs((nxt - created) - timedelta(hours=1)) < timedelta(seconds=5)


# ─── 8. Schedules more often than every 5 minutes are refused ────────────────


@pytest.mark.parametrize("spec", ["0", "0s", "0m", "0h", "60", "299s", "4m", "* * * * *", "*/2 * * * *", "0-4 * * * *"])
def test_schedules_under_five_minutes_are_refused(spec):
    from app.services.connectors.schedule import InvalidSchedule, normalize_schedule

    with pytest.raises(InvalidSchedule, match="5 minutes"):
        normalize_schedule(spec)


@pytest.mark.parametrize("spec", ["5m", "300", "300s", "1h", "hourly", "*/5 * * * *", "0 6 * * *"])
def test_schedules_of_five_minutes_or_more_are_kept(spec):
    from app.services.connectors.schedule import normalize_schedule

    assert normalize_schedule(spec) == spec


async def test_api_refuses_a_zero_interval(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    r = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token), json={"schedule": "0m"})
    assert r.status_code == 422 and "5 minutes" in r.json()["detail"]


# ─── 10. Deleting the connector during a sync fails the run cleanly ──────────


def test_connector_deleted_mid_sync_returns_a_failed_run(worker_db, monkeypatch):
    import asyncio

    from sqlalchemy import delete

    from app.models import Connector, ConnectorSyncRun
    from app.services.connectors.csv_connector import CsvConnector
    from app.workers import tasks

    Session, connector_id = worker_db
    real = CsvConnector.fetch_data

    async def fetch_then_delete(self, config, column_mapping, **kw):
        path = await real(self, config, column_mapping, **kw)
        # What DELETE /connectors/{id} does, from another request.
        with Session() as s:
            s.execute(delete(ConnectorSyncRun).where(ConnectorSyncRun.connector_id == connector_id))
            s.execute(delete(Connector).where(Connector.id == connector_id))
            s.commit()
        return path

    monkeypatch.setattr(CsvConnector, "fetch_data", fetch_then_delete)
    result = asyncio.run(tasks._run_sync_in_task(connector_id=str(connector_id), trigger="manual"))
    assert result["status"] == "failed"
    assert "deleted" in result["message"]


# ─── 11. Duplicate column names (SELECT * with a JOIN) ───────────────────────

JOIN_QUERY = ("SELECT o.order_id, o.status, o.changed_at, c.customer_id AS order_id "
              "FROM order_events o JOIN customers c ON 1 = 1")


async def test_preview_and_sync_handle_duplicate_column_names(client, make_user, source_db, test_engine):
    _, token = await make_user()
    pid = await make_project(client, token)
    r = await client.post("/api/v1/connectors/preview", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "config": DB_CONFIG, "query": JOIN_QUERY})
    assert r.status_code == 200, r.text
    names = [c["name"] for c in r.json()["columns"]]
    assert r.json()["error"] is None and len(set(names)) == 4

    c = await _create(client, token, pid, column_mapping=MAPPING, config={**DB_CONFIG, "query": JOIN_QUERY})
    run = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert run["status"] == "succeeded", run
    assert (await _log(test_engine, run["event_log_id"])).total_events == 6


def test_preview_payload_makes_duplicate_names_unique():
    from app.api import connectors as api

    df = pd.DataFrame([["SO-1", "created", "2026-01-01 10:00", "C-1"],
                       ["SO-1", "paid", "2026-01-02 10:00", "C-1"]],
                      columns=["order_id", "status", "changed_at", "order_id"])
    out = api._preview_payload(df)
    assert [c["name"] for c in out["columns"]] == ["order_id", "status", "changed_at", "order_id_2"]
    assert out["roles"]["activity"]["column"] == "status"


def test_unique_columns_suffixes_repeats_without_clashing():
    from app.services.connectors.column_roles import unique_columns

    df = pd.DataFrame([[1, 2, 3, 4]], columns=["id", "id", "id_2", "id"])
    assert list(unique_columns(df).columns) == ["id", "id_3", "id_2", "id_4"]


def test_preview_payload_degrades_to_no_guesses(monkeypatch):
    from app.api import connectors as api
    from app.services.connectors import column_roles

    def broken(df):
        raise RuntimeError("inference bug")

    monkeypatch.setattr(column_roles, "infer_column_roles", broken)
    out = api._preview_payload(pd.DataFrame({"a": [1], "b": ["x"]}))
    assert out["rows"] == [[1, "x"]] and out["roles"] == {} and out["suggested_mapping"] == {}


# ─── 12. Warehouse previews read 20 rows, never the whole result ─────────────


async def test_snowflake_preview_wraps_the_query_in_a_limit(monkeypatch):
    import sys
    import types

    from app.services.connectors import snowflake_connector as sf

    class Conn:
        def close(self):
            pass

    fake = types.ModuleType("snowflake.connector")
    fake.connect = lambda **kw: Conn()
    pkg = types.ModuleType("snowflake")
    pkg.connector = fake
    monkeypatch.setitem(sys.modules, "snowflake", pkg)
    monkeypatch.setitem(sys.modules, "snowflake.connector", fake)

    async def ok(config):
        return None

    monkeypatch.setattr(sf, "_check_account_host", ok)
    seen = []

    def read_sql(sql, conn, *a, **k):
        seen.append(sql)
        return pd.DataFrame({"a": [1]})

    monkeypatch.setattr(sf.pd, "read_sql", read_sql)

    async def no_fetch(*a, **k):
        raise AssertionError("preview ran the full fetch")

    monkeypatch.setattr(sf.SnowflakeConnector, "fetch_data", no_fetch)
    cfg = {"account": "xy12345", "user": "u", "password": "p", "warehouse": "w", "database": "d"}
    svc = sf.SnowflakeConnector()
    await svc.preview(cfg, query="SELECT * FROM EVENTS;", limit=20)
    await svc.preview({**cfg, "table": "ORDER_EVENTS"}, limit=20)
    assert seen == ["SELECT * FROM (SELECT * FROM EVENTS) AS fm_preview LIMIT 20",
                    'SELECT * FROM (SELECT * FROM "ORDER_EVENTS") AS fm_preview LIMIT 20']


async def test_bigquery_preview_limits_queries_and_lists_table_rows(monkeypatch):
    from app.services.connectors import bigquery_connector as bq

    calls = []

    class Result:
        def to_dataframe(self):
            return pd.DataFrame({"a": [1]})

    class Client:
        def query(self, sql):
            calls.append(("query", sql))
            return Result()

        def list_rows(self, ref, max_results=None):
            calls.append(("list_rows", ref, max_results))
            return Result()

    monkeypatch.setattr(bq, "_client", lambda config: Client())

    async def no_fetch(*a, **k):
        raise AssertionError("preview ran the full fetch")

    monkeypatch.setattr(bq.BigQueryConnector, "fetch_data", no_fetch)
    cfg = {"project_id": "acme-1", "dataset": "shop", "credentials_json": "{}"}
    svc = bq.BigQueryConnector()
    await svc.preview(cfg, query="SELECT * FROM shop.events", limit=20)
    await svc.preview(cfg, table="order_events", limit=20)
    assert calls == [("query", "SELECT * FROM (SELECT * FROM shop.events) AS fm_preview LIMIT 20"),
                     ("list_rows", "acme-1.shop.order_events", 20)]


# ─── 13. Stored secrets only go back to the server they were saved for ───────


async def test_stored_password_is_not_sent_to_a_changed_host(client, make_user, source_db, monkeypatch):
    from app.services.connectors import database_connector

    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    seen: list[dict] = []
    real = database_connector.checked_engine

    async def spy(config):
        seen.append(dict(config))
        return await real(config)

    monkeypatch.setattr(database_connector, "checked_engine", spy)
    masked = c["config"]["password"]
    for path, extra in (("test-config", {}), ("discover", {}), ("preview", {"table": "order_events"})):
        for change in ({"host": "attacker.example.com"}, {"port": 6543}, {"database": "other"}):
            for password in (masked, None):
                cfg = {**DB_CONFIG, **change, "password": password}
                if password is None:
                    cfg.pop("password")
                r = await client.post(f"/api/v1/connectors/{path}", headers=auth_header(token), json={
                    "project_id": pid, "connector_type": "postgresql", "connector_id": c["id"],
                    "config": cfg, **extra})
                assert r.status_code == 422, (path, change, r.status_code, r.text)
                assert "password again" in r.json()["detail"]
    assert not any(cfg.get("password") == DB_CONFIG["password"] for cfg in seen), seen

    # Same server: the stored password fills in, as before.
    r = await client.post("/api/v1/connectors/test-config", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "connector_id": c["id"],
        "config": {**DB_CONFIG, "password": masked}})
    assert r.status_code == 200 and r.json()["success"] is True
    assert seen and seen[-1]["password"] == DB_CONFIG["password"]
    # A new server with the password typed in works too.
    r = await client.post("/api/v1/connectors/test-config", headers=auth_header(token), json={
        "project_id": pid, "connector_type": "postgresql", "connector_id": c["id"],
        "config": {**DB_CONFIG, "host": "other.example.com", "password": "typed-again"}})
    assert r.status_code == 200


async def test_patch_to_a_new_host_needs_the_password_again(client, make_user, source_db):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid)
    r = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token),
                           json={"config": {"host": "attacker.example.com"}})
    assert r.status_code == 422 and "password again" in r.json()["detail"]
    r = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token),
                           json={"config": {"host": "attacker.example.com", "password": c["config"]["password"]}})
    assert r.status_code == 422
    r = await client.patch(f"/api/v1/connectors/{c['id']}", headers=auth_header(token),
                           json={"config": {"host": "new.example.com", "password": "typed-again"}})
    assert r.status_code == 200, r.text
