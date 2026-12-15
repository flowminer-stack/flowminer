"""Regression tests for the connector and ETL security fixes.

Covers what the audit proofs in ``tests/audit/`` don't: the operator allowlist
for private networks, the database connector's generic errors, file paths that
stay inside the project folder, ETL joins by event log id, secret masking and
its round trip, and write-back errors without response bodies.
(X-005, X-018, X-019, X-028, X-029, X-030, X-031, and the /etl part of X-002.)
"""

from __future__ import annotations

import os
import socket
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pandas as pd
import pytest
import respx

from app.services.connectors.net_policy import (
    ALLOWED_NETWORKS_ENV,
    check_host,
    check_url,
)
from app.services.infra.url_guard import UnsafeUrlError
from tests.audit.security_harness import fresh_client, get_world

SECRET_BODY = "INTERNAL-BODY-DO-NOT-ECHO"


class _Internal(BaseHTTPRequestHandler):
    def _reply(self):
        self.server.hits.append(self.path)
        body = SECRET_BODY.encode()
        self.send_response(self.server.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _reply

    def log_message(self, *a):
        pass


@pytest.fixture
def internal():
    srv = HTTPServer(("127.0.0.1", 0), _Internal)
    srv.hits, srv.status = [], 200
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


@pytest.fixture
def no_allowlist(monkeypatch):
    monkeypatch.delenv(ALLOWED_NETWORKS_ENV, raising=False)


def _h(world, actor="outsider"):
    return world.actors[actor].headers


# ─── Network policy ──────────────────────────────────────────────────────────


def test_private_targets_blocked_by_default(no_allowlist):
    for host in ("127.0.0.1", "10.1.2.3", "192.168.0.5", "169.254.169.254", "::1"):
        with pytest.raises(UnsafeUrlError):
            check_host(host)
    with pytest.raises(UnsafeUrlError):
        check_url("http://10.0.0.8:8080/api")


def test_allowlist_opens_listed_ranges_only(monkeypatch):
    monkeypatch.setenv(ALLOWED_NETWORKS_ENV, "10.0.0.0/8, 127.0.0.1, 169.254.0.0/16, 100.64.0.0/10")
    assert check_host("10.2.3.4") == ["10.2.3.4"]
    assert check_host("127.0.0.1") == ["127.0.0.1"]
    check_url("http://10.9.9.9:8000/sap/opu/odata/")
    with pytest.raises(UnsafeUrlError):
        check_host("127.0.0.2")
    with pytest.raises(UnsafeUrlError):
        check_host("192.168.1.1")
    # Metadata and link-local addresses stay blocked even when listed.
    for host in ("169.254.169.254", "169.254.10.10", "100.100.100.200"):
        with pytest.raises(UnsafeUrlError):
            check_host(host)


def test_host_fields_reject_url_and_dsn_syntax(no_allowlist):
    for host in ("db.example.com/x", "user@db.example.com", "db.example.com?host=10.0.0.1",
                 "db.example.com:5432", "a b", "db.example.com,10.0.0.1"):
        with pytest.raises(UnsafeUrlError):
            check_host(host)


def test_unresolvable_host_passes_only_at_create(no_allowlist):
    check_host("no-such-host.invalid", at_create=True)
    with pytest.raises(UnsafeUrlError):
        check_host("no-such-host.invalid")


async def test_guarded_client_refuses_before_sending(internal, no_allowlist):
    from app.services.connectors.http_base import guarded_client

    port = internal.server_address[1]
    async with guarded_client() as c:
        with pytest.raises(UnsafeUrlError):
            await c.get(f"http://127.0.0.1:{port}/latest/meta-data/")
    assert internal.hits == []


async def test_guard_runs_when_an_env_proxy_is_set(internal, no_allowlist, monkeypatch):
    """Proxy mounts replace the client's transport; the guard must not depend on it."""
    from app.services.connectors.http_base import guarded_client

    monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{internal.server_address[1]}")
    monkeypatch.setenv("NO_PROXY", "")
    async with guarded_client() as c:
        with pytest.raises(UnsafeUrlError):
            await c.get("http://10.0.0.7/latest/meta-data/")
    assert internal.hits == []


async def test_salesforce_pagination_link_is_checked(internal, no_allowlist, monkeypatch):
    """A next-page URL from the response body goes through the guard too."""
    from app.services.connectors.salesforce_connector import SalesforceConnector

    port = internal.server_address[1]
    real = socket.getaddrinfo

    def fake(host, *a, **k):  # the org resolves to a public address
        if host == "acme.my.salesforce.com":
            return real("93.184.216.34", *a, **k)
        return real(host, *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://acme.my.salesforce.com/services/data/v59.0/query").mock(
            return_value=httpx.Response(200, json={
                "records": [{"Id": "1"}],
                "nextRecordsUrl": f"@127.0.0.1:{port}/latest/meta-data/"}))
        with pytest.raises(UnsafeUrlError):
            await SalesforceConnector().fetch_data(
                {"instance_url": "https://acme.my.salesforce.com", "access_token": "t",
                 "soql_query": "SELECT Id FROM Case"}, {})
    assert internal.hits == []


# ─── Database connector ──────────────────────────────────────────────────────


@pytest.fixture
def banner():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(8)
    stop = threading.Event()

    def serve():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                continue
            conn.sendall(b"-ERR internal service banner\r\n")
            conn.close()

    threading.Thread(target=serve, daemon=True).start()
    yield srv.getsockname()[1]
    stop.set()
    srv.close()


async def test_allowlisted_database_errors_do_not_tell_ports_apart(banner, monkeypatch):
    from app.services.connectors.database_connector import (
        CONNECT_FAILED_MESSAGE,
        DatabaseConnector,
    )

    monkeypatch.setenv(ALLOWED_NETWORKS_ENV, "127.0.0.1/32")
    messages = []
    for port in (banner, 1):
        res = await DatabaseConnector().test_connection({
            "dialect": "postgresql", "host": "127.0.0.1", "port": port,
            "database": "x", "user": "u", "password": "p"})
        assert res["success"] is False
        messages.append(res["message"])
    assert messages == [CONNECT_FAILED_MESSAGE, CONNECT_FAILED_MESSAGE]


async def test_database_connector_refuses_loopback_without_allowlist(no_allowlist):
    from app.services.connectors.database_connector import DatabaseConnector

    res = await DatabaseConnector().test_connection({
        "dialect": "postgresql", "host": "localhost", "port": 5432, "database": "x"})
    assert res["success"] is False and "non-public" in res["message"]


def test_database_name_cannot_carry_connection_options():
    from app.services.connectors.database_connector import _build_connection_url

    for name in ("x?host=10.0.0.5", "host=10.0.0.5 dbname=x", "postgresql://10.0.0.5/x"):
        with pytest.raises(ValueError):
            _build_connection_url({"host": "db.example.com", "database": name})
    url = _build_connection_url({"host": "db.example.com", "database": "sales", "user": "a@b",
                                 "password": "p@ss/word"})
    assert url.host == "db.example.com" and url.password == "p@ss/word"


async def test_api_refuses_internal_database_host_at_create(no_allowlist):
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/connectors", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "db",
            "connector_type": "postgresql",
            "config": {"dialect": "postgresql", "host": "10.0.0.5", "port": 5432,
                       "database": "x", "user": "u", "password": "p"}})
    assert r.status_code == 422, r.text


# ─── File connectors ─────────────────────────────────────────────────────────


def _csv(path, rows=3):
    pd.DataFrame({"case": [f"c{i}" for i in range(rows)], "activity": ["A"] * rows,
                  "timestamp": ["2024-01-01T00:00:00Z"] * rows}).to_csv(path, index=False)


async def test_csv_connector_reads_files_in_its_project_folder():
    world = await get_world()
    async with fresh_client(world) as c:
        project_dir = world.upload_dir / world.outsider_ids["project_id"]
        project_dir.mkdir(parents=True, exist_ok=True)
        _csv(project_dir / "watch.csv")
        r = await c.post("/api/v1/connectors", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "watch",
            "connector_type": "csv_watch", "config": {"file_path": "watch.csv"}})
        assert r.status_code == 201, r.text
        cid = r.json()["id"]
        schema = (await c.get(f"/api/v1/connectors/{cid}/schema", headers=_h(world))).json()
        assert schema["columns"] == ["case", "activity", "timestamp"], schema
        sync = await c.post(f"/api/v1/connectors/{cid}/sync", headers=_h(world))
        assert sync.status_code == 200, sync.text
        assert "file_path" not in sync.json()


async def test_csv_connector_refuses_paths_outside_its_project_folder(tmp_path):
    world = await get_world()
    async with fresh_client(world) as c:
        own = world.upload_dir / world.outsider_ids["project_id"]
        own.mkdir(parents=True, exist_ok=True)
        owner_file = world.upload_dir / world.ids["project_id"] / "owner.csv"
        _csv(owner_file)
        outside = tmp_path / "outside.csv"
        _csv(outside)
        os.symlink(outside, own / "link.csv")
        sibling = world.upload_dir / (world.outsider_ids["project_id"] + "-x")
        sibling.mkdir()
        _csv(sibling / "s.csv")
        for path in (str(owner_file), f"../{world.ids['project_id']}/owner.csv", "link.csv",
                     str(outside), str(sibling / "s.csv"), "/etc/passwd"):
            r = await c.post("/api/v1/connectors", headers=_h(world), json={
                "project_id": world.outsider_ids["project_id"], "name": "x",
                "connector_type": "csv_watch", "config": {"file_path": path}})
            assert r.status_code == 422, (path, r.text)


async def test_csv_connector_row_saved_before_the_fix_is_refused_at_sync(tmp_path):
    from tests.audit.test_security_ssrf import _plant_connector

    world = await get_world()
    outside = tmp_path / "environ"
    outside.write_text("SECRET_KEY=planted\n")
    async with fresh_client(world) as c:
        cid = await _plant_connector(world, "csv_watch", {"file_path": str(outside)})
        sync = await c.post(f"/api/v1/connectors/{cid}/sync", headers=_h(world))
        test = await c.post(f"/api/v1/connectors/{cid}/test", headers=_h(world))
        schema = await c.get(f"/api/v1/connectors/{cid}/schema", headers=_h(world))
    assert sync.status_code == 400
    assert test.json()["success"] is False
    for r in (sync, test, schema):
        assert "planted" not in r.text


def test_xes_connector_refuses_paths_outside_the_project(tmp_path, monkeypatch):
    from app.config import settings
    from app.services.connectors.xes_connector import XesConnector

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    outside = tmp_path.parent / f"{uuid.uuid4().hex}.xes"
    outside.write_text("<log/>")
    with pytest.raises(ValueError):
        XesConnector().validate_config({"file_path": str(outside)}, project_id=uuid.uuid4())


def test_bigquery_credentials_must_be_key_contents():
    from app.services.connectors.bigquery_connector import BigQueryConnector

    with pytest.raises(ValueError):
        BigQueryConnector().validate_config(
            {"project_id": "p", "credentials_json": "/proc/self/environ", "query": "SELECT 1"})


# ─── ETL joins ───────────────────────────────────────────────────────────────


async def _raw_table_log(world, project_key: str = "outsider") -> str:
    """A small table (one row per case) registered as an unmapped event log."""
    from app.database import async_session
    from app.models import EventLog
    from app.models.event_log import EventLogStatus

    pid = world.outsider_ids["project_id"] if project_key == "outsider" else world.ids["project_id"]
    d = world.upload_dir / pid
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"orders-{uuid.uuid4().hex}.csv"
    pd.DataFrame({"case_ref": [f"outsider-{i}" for i in range(1, 7)],
                  "order_value": [100 * i for i in range(1, 7)]}).to_csv(path, index=False)
    lid = uuid.uuid4()
    async with async_session() as s:
        s.add(EventLog(id=lid, project_id=uuid.UUID(pid), name="orders table",
                       file_path=str(path), status=EventLogStatus.ready))
        await s.commit()
    return str(lid)


async def test_etl_join_reads_another_log_of_the_project():
    world = await get_world()
    async with fresh_client(world) as c:
        right = await _raw_table_log(world)
        p = await c.post("/api/v1/etl", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "enrich",
            "steps": [{"type": "join_table", "right_event_log_id": right,
                       "left_on": ["case:concept:name"], "right_on": ["case_ref"], "how": "left"}]})
        assert p.status_code == 201, p.text
        prev = await c.post(f"/api/v1/etl/{p.json()['id']}/preview", headers=_h(world),
                            params={"event_log_id": world.outsider_ids["event_log_id"]})
    assert prev.status_code == 200, prev.text
    assert "order_value" in prev.json()["columns"]
    assert prev.json()["transformed_rows"] == prev.json()["original_rows"]


async def test_etl_refuses_logs_from_other_tenants_and_projects():
    world = await get_world()
    async with fresh_client(world) as c:
        base = {"project_id": world.outsider_ids["project_id"], "name": "x"}
        # Another tenant's log as the join table or the source: same 404 as a missing log.
        r1 = await c.post("/api/v1/etl", headers=_h(world), json={**base, "steps": [
            {"type": "join_table", "right_event_log_id": world.ids["event_log_id"],
             "left_on": ["case:concept:name"]}]})
        r2 = await c.post("/api/v1/etl", headers=_h(world), json={
            **base, "source_event_log_id": world.ids["event_log_id"]})
        # A log the caller can read, but from another of their projects.
        other = await c.post("/api/v1/projects", headers=_h(world), json={"name": "second"})
        assert other.status_code in (200, 201), other.text
        r3 = await c.post("/api/v1/etl", headers=_h(world), json={
            "project_id": other.json()["id"], "name": "x",
            "source_event_log_id": world.outsider_ids["event_log_id"]})
        r5 = await c.post("/api/v1/etl", headers=_h(world), json={
            "project_id": other.json()["id"], "name": "x", "steps": [
                {"type": "join_table", "right_event_log_id": world.outsider_ids["event_log_id"],
                 "left_on": ["case:concept:name"]}]})
        r4 = await c.post("/api/v1/etl", headers=_h(world), json={**base, "steps": [
            {"type": "join_table", "right_event_log_id": "not-a-uuid", "left_on": ["k"]}]})
    assert r1.status_code == 404, r1.text
    assert r2.status_code == 404, r2.text
    assert r3.status_code == 422, r3.text
    assert r4.status_code == 422, r4.text
    assert r5.status_code == 422, r5.text


async def test_etl_update_checks_join_logs():
    world = await get_world()
    async with fresh_client(world) as c:
        p = await c.post("/api/v1/etl", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "x", "steps": []})
        u = await c.put(f"/api/v1/etl/{p.json()['id']}", headers=_h(world), json={"steps": [
            {"type": "join_table", "right_event_log_id": world.ids["event_log_id"],
             "left_on": ["case:concept:name"]}]})
    assert u.status_code == 404, u.text


async def test_etl_legacy_right_source_never_reaches_pandas(internal, tmp_path, monkeypatch):
    import app.services.etl_executor as ex

    def boom(*a, **k):
        raise AssertionError("pandas reader called with a step value")

    for name in ("read_csv", "read_parquet", "read_excel"):
        monkeypatch.setattr(ex.pd, name, boom)
    world = await get_world()
    port = internal.server_address[1]
    async with fresh_client(world) as c:
        p = await c.post("/api/v1/etl", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "legacy",
            "steps": [{"type": "join_table", "right_source": f"http://127.0.0.1:{port}/x.csv",
                       "left_on": ["case:concept:name"]}]})
        run = await c.post(f"/api/v1/etl/{p.json()['id']}/execute", headers=_h(world),
                           params={"event_log_id": world.outsider_ids["event_log_id"]})
    assert run.status_code == 422 and "right_event_log_id" in run.text
    assert internal.hits == []


# ─── Secrets ─────────────────────────────────────────────────────────────────


def _stored_config(world, connector_id: str) -> str:
    import sqlite3

    con = sqlite3.connect(world.db_path)
    try:
        row = con.execute("SELECT config FROM connectors WHERE id = ?",
                          (connector_id.replace("-", ""),)).fetchone()
        if row is None:
            row = con.execute("SELECT config FROM connectors WHERE id = ?", (connector_id,)).fetchone()
    finally:
        con.close()
    return row[0]


async def test_masked_secret_round_trip_keeps_the_stored_value():
    from app.services.infra.secret_box import decrypt_connector_config

    world = await get_world()
    token = f"jira-token-{uuid.uuid4().hex}"
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/connectors", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "jira", "connector_type": "jira",
            "config": {"url": "https://acme.atlassian.net", "email": "a@b.c",
                       "api_token": token, "project_key": "OPS"}})
        assert r.status_code == 201, r.text
        shown = r.json()["config"]
        assert shown["api_token"] == "***" + token[-4:]
        # The UI sends back what it was shown, with one field changed.
        u = await c.put(f"/api/v1/connectors/{r.json()['id']}", headers=_h(world),
                        json={"config": {**shown, "project_key": "NEW"}})
        assert u.status_code == 200, u.text
        assert token not in u.text
    import json

    stored = json.loads(_stored_config(world, r.json()["id"]))
    assert token not in json.dumps(stored)
    plain = decrypt_connector_config(stored, "jira")
    assert plain["api_token"] == token and plain["project_key"] == "NEW"


async def test_headers_and_credentials_are_encrypted_and_masked():
    world = await get_world()
    bearer = f"Bearer {uuid.uuid4().hex}"
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/connectors", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "api",
            "connector_type": "api_endpoint",
            "config": {"url": "https://api.example.com/events", "headers": {"Authorization": bearer},
                       "auth_type": "bearer", "token": "tok-123456789012"}})
        assert r.status_code == 201, r.text
        listed = await c.get("/api/v1/connectors", headers=_h(world),
                             params={"project_id": world.outsider_ids["project_id"]})
    assert bearer not in listed.text and "tok-123456789012" not in listed.text
    assert bearer not in _stored_config(world, r.json()["id"])


async def test_plaintext_secret_from_before_the_fix_is_encrypted_on_read():
    from tests.audit.test_security_ssrf import _plant_connector

    world = await get_world()
    token = f"legacy-{uuid.uuid4().hex}"
    async with fresh_client(world) as c:
        cid = await _plant_connector(world, "zendesk", {
            "subdomain": "acme", "email": "a@b.c", "api_token": token})
        assert token in _stored_config(world, cid)
        got = await c.get(f"/api/v1/connectors/{cid}", headers=_h(world))
    assert got.status_code == 200 and token not in got.text
    assert token not in _stored_config(world, cid)


async def test_ciphertext_cannot_be_planted_in_a_config():
    from app.services.infra.secret_box import encrypt_value

    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/connectors", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "x",
            "connector_type": "jira",
            "config": {"url": "https://acme.atlassian.net", "email": "a@b.c",
                       "api_token": encrypt_value("someone-elses-token"), "project_key": "X"}})
    assert r.status_code == 422, r.text


# ─── Write-back and schema bodies ────────────────────────────────────────────


async def test_zendesk_write_back_validates_the_subdomain(internal, no_allowlist):
    from app.services.connectors.zendesk_connector import ZendeskConnector

    port = internal.server_address[1]
    for sub in (f"127.0.0.1:{port}/x#", "evil.com/", "a.b"):
        with pytest.raises(ValueError):
            await ZendeskConnector().create_record(
                {"subdomain": sub, "email": "a@b.c", "api_token": "t"},
                {"title": "t", "description": "d"})
    assert internal.hits == []


@pytest.mark.parametrize("ctype", ["servicenow", "salesforce", "jira", "zendesk", "github"])
async def test_write_back_errors_carry_status_not_body(ctype, monkeypatch):
    from app.services.connectors import get_connector

    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, *a, **k: real("93.184.216.34", *a, **k))
    configs = {
        "servicenow": {"instance_url": "https://acme.service-now.com", "username": "u", "password": "p"},
        "salesforce": {"instance_url": "https://acme.my.salesforce.com", "access_token": "t"},
        "jira": {"url": "https://acme.atlassian.net", "email": "a@b.c", "api_token": "t",
                 "project_key": "X"},
        "zendesk": {"subdomain": "acme", "email": "a@b.c", "api_token": "t"},
        "github": {"token": "t", "owner": "o", "repo": "r"},
    }
    with respx.mock(assert_all_called=False) as mock:
        mock.post(url__regex=r".*").mock(return_value=httpx.Response(403, text=SECRET_BODY))
        with pytest.raises(RuntimeError) as exc:
            await get_connector(ctype).create_record(
                configs[ctype], {"title": "t", "description": "d", "fields": {}})
    assert "403" in str(exc.value) and SECRET_BODY not in str(exc.value)


async def test_sap_schema_returns_entity_set_names_only(monkeypatch):
    from app.services.connectors.sap_connector import SAPConnector

    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda host, *a, **k: real("93.184.216.34", *a, **k))
    metadata = (f'<edmx:Edmx><!-- {SECRET_BODY} --><EntityContainer>'
                '<EntitySet Name="PurchaseOrderSet" EntityType="x"/>'
                '<EntitySet Name="CDHDRSet" EntityType="y"/></EntityContainer></edmx:Edmx>')
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://sap.acme.com/sap/opu/odata/X/$metadata").mock(
            return_value=httpx.Response(200, text=metadata))
        out = await SAPConnector().get_schema({
            "mode": "odata", "base_url": "https://sap.acme.com/sap/opu/odata/X",
            "username": "u", "password": "p"})
    assert out["resources"] == ["PurchaseOrderSet", "CDHDRSet"]
    assert "raw_metadata" not in out and SECRET_BODY not in str(out)
