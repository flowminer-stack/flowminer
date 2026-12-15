"""Outbound requests the backend makes for a user (security audit, X-028 to X-034).

A small HTTP server on 127.0.0.1 plays the internal service (cloud metadata,
an admin panel, Redis over HTTP, ...). The attacker is the security world's
``outsider``: a self-registered analyst with one project.
"""

from __future__ import annotations

import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from tests.audit.security_harness import fresh_client, get_world

INTERNAL_SECRET = "INTERNAL-ONLY aws_secret_access_key=AKIA-AUDIT-FAKE"


class _Internal(BaseHTTPRequestHandler):
    status = 200

    def _reply(self):
        self.server.hits.append(self.path)
        body = f"{INTERNAL_SECRET} path={self.path}".encode()
        self.send_response(self.server.status)
        self.send_header("Content-Type", "text/plain")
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


def _h(world):
    return world.actors["outsider"].headers


async def _connector(c, world, ctype, config):
    r = await c.post("/api/v1/connectors", headers=_h(world), json={
        "project_id": world.outsider_ids["project_id"], "name": "probe",
        "connector_type": ctype, "config": config})
    return r


# ─── X-028: SAP schema returns the body of any URL ───────────────────────────


async def test_x028_sap_schema_is_read_ssrf(internal):
    world = await get_world()
    port = internal.server_address[1]
    async with fresh_client(world) as c:
        r = await _connector(c, world, "sap", {
            "mode": "odata", "base_url": f"http://127.0.0.1:{port}/latest/meta-data/iam#",
            "username": "u", "password": "p"})
        body = ""
        if r.status_code == 201:
            body = (await c.get(f"/api/v1/connectors/{r.json()['id']}/schema", headers=_h(world))).text
    assert not internal.hits, f"the backend requested {internal.hits}"
    assert INTERNAL_SECRET not in body


# ─── X-029: connectors without the URL guard ─────────────────────────────────


async def test_x029_servicenow_test_connection_reaches_internal_host(internal):
    world = await get_world()
    port = internal.server_address[1]
    async with fresh_client(world) as c:
        r = await _connector(c, world, "servicenow", {
            "instance_url": f"http://127.0.0.1:{port}/admin?x=", "username": "u", "password": "p"})
        if r.status_code == 201:
            await c.post(f"/api/v1/connectors/{r.json()['id']}/test", headers=_h(world))
    assert not internal.hits, f"ServiceNow test_connection requested {internal.hits}"


@pytest.fixture
def banner():
    """A TCP service that sends a banner and hangs up, like Redis or SSH would.
    (An HTTP server is no good here: it waits for a request line the Postgres
    driver never sends, and the synchronous connect then hangs the event loop
    for good, which is the second half of X-029.)"""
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


async def test_x029_database_connector_is_a_port_scanner(banner):
    world = await get_world()
    messages = {}
    async with fresh_client(world) as c:
        for label, port in (("open", banner), ("closed", 1)):
            r = await _connector(c, world, "postgresql", {
                "dialect": "postgresql", "host": "127.0.0.1", "port": port,
                "database": "x", "user": "u", "password": "p"})
            if r.status_code != 201:
                messages[label] = f"refused at create: {r.status_code}"
                continue
            t = await c.post(f"/api/v1/connectors/{r.json()['id']}/test", headers=_h(world))
            messages[label] = t.json().get("message", "")[:160]
    assert messages["open"] == messages["closed"], f"open and closed ports answer differently: {messages}"


# ─── X-030: write-back echoes the internal response ──────────────────────────


async def _plant_connector(world, ctype: str, config: dict) -> str:
    """Insert a connector row directly, the way one saved before the create-time
    check would sit in the database, so the fetch-time guard is tested too."""
    import uuid as _uuid

    from app.database import async_session
    from app.models import Connector, ConnectorStatus, ConnectorType

    cid = _uuid.uuid4()
    async with async_session() as s:
        s.add(Connector(id=cid, project_id=_uuid.UUID(world.outsider_ids["project_id"]),
                        name="legacy", connector_type=ConnectorType(ctype), config=config,
                        column_mapping={}, status=ConnectorStatus.inactive,
                        created_by=_uuid.UUID(world.actors["outsider"].id)))
        await s.commit()
    return str(cid)


async def test_x030_jira_writeback_ssrf_echoes_body(internal):
    world = await get_world()
    internal.status = 403
    port = internal.server_address[1]
    config = {"url": f"http://127.0.0.1:{port}/internal-admin?", "email": "a@b.c",
              "api_token": "t", "project_key": "X"}
    async with fresh_client(world) as c:
        conn = await _connector(c, world, "jira", config)
        if conn.status_code == 201:
            connector_id = conn.json()["id"]
        else:
            # Refused at create. A row saved before that check existed must
            # still be stopped when the write-back runs.
            assert conn.status_code == 422, conn.text
            connector_id = await _plant_connector(world, "jira", config)
        rule = await c.post("/api/v1/action-rules", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"],
            "event_log_id": world.outsider_ids["event_log_id"], "name": "wb",
            "condition": {"metric": "event_count", "operator": "gte", "value": 1},
            "action": {"type": "create_external_record", "params": {"connector_id": connector_id}}})
        ev = await c.post(f"/api/v1/action-rules/{rule.json()['id']}/evaluate",
                          headers=_h(world), params={"dry_run": "false"})
    assert not internal.hits, f"write-back requested {internal.hits[:2]}"
    assert INTERNAL_SECRET not in ev.text


# ─── X-031: ETL join fetches URLs ────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-031: ETL join_table downloads any http(s) URL as a table")
async def test_x031_etl_join_fetches_internal_url(internal):
    world = await get_world()
    port = internal.server_address[1]
    async with fresh_client(world) as c:
        p = await c.post("/api/v1/etl", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"], "name": "enrich",
            "steps": [{"type": "join_table", "right_source": f"http://127.0.0.1:{port}/latest/meta-data/#.csv",
                       "left_on": ["case:concept:name"], "right_on": ["x"], "how": "left"}]})
        await c.post(f"/api/v1/etl/{p.json()['id']}/preview", headers=_h(world),
                     params={"event_log_id": world.outsider_ids["event_log_id"]})
    assert not internal.hits, f"ETL preview requested {internal.hits}"


# ─── X-032: webhook URLs and the URL guard ───────────────────────────────────


@pytest.mark.xfail(strict=True, reason="X-032: alert webhook URLs are accepted at create time without the URL guard")
async def test_x032_alert_accepts_internal_webhook_url():
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/alerts", headers=_h(world), json={
            "project_id": world.outsider_ids["project_id"],
            "event_log_id": world.outsider_ids["event_log_id"], "name": "hook",
            "metric": "case_count", "condition": "gt", "threshold": 0,
            "notification_channel": "webhook", "webhook_url": "http://169.254.169.254/latest/meta-data/"})
    assert r.status_code == 422, f"create answered {r.status_code}"


@pytest.mark.xfail(strict=True, reason="X-032: the URL guard resolves once; the HTTP client resolves again (DNS rebinding)")
def test_x032_dns_rebinding_window(internal, monkeypatch):
    from app.services.infra.notifier import Notifier

    port = internal.server_address[1]
    real = socket.getaddrinfo
    answers = iter(["93.184.216.34"])  # first lookup: public; later lookups: loopback

    def rebinding(host, *a, **k):
        if host == "rebind.audit.test":
            ip = next(answers, "127.0.0.1")
            return real(ip, *a, **k)
        return real(host, *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", rebinding)
    alert = SimpleNamespace(id="a1", name="n", metric="case_count", condition="gt", threshold=1,
                            notification_channel="webhook",
                            webhook_url=f"http://rebind.audit.test:{port}/internal")
    Notifier()._send_webhook(alert, {"triggered": True, "current_value": 1, "message": "m"})
    assert not internal.hits, f"the webhook reached the loopback service: {internal.hits}"


@pytest.mark.xfail(strict=True, reason="X-032: the URL guard lets carrier-grade NAT 100.64.0.0/10 through")
def test_x032_url_guard_allows_cgnat():
    from app.services.infra.url_guard import UnsafeUrlError, validate_public_url

    with pytest.raises(UnsafeUrlError):
        validate_public_url("http://100.100.100.200/latest/meta-data/")


def test_url_guard_blocks_the_usual_internal_forms():
    from app.services.infra.url_guard import UnsafeUrlError, validate_public_url

    for url in ("http://127.0.0.1/", "http://localhost./", "http://[::1]/", "http://10.0.0.1/",
                "http://169.254.169.254/", "http://[::ffff:127.0.0.1]/", "http://2130706433/",
                "http://0x7f000001/", "http://0/", "ftp://example.com/"):
        with pytest.raises(UnsafeUrlError):
            validate_public_url(url)
