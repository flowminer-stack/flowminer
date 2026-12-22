"""Shared world for the security audit sweeps (Track 6, December 2026).

The sweeps in ``test_security_tenant_sweep.py`` and ``test_security_roles.py``
call every API operation the app exposes as a user who should not be allowed
to use it, then compare the answer with what the owner gets for the same
request. This module builds the world those calls run against:

- users: ``owner`` (analyst), ``teammate`` (analyst) and ``viewer`` (viewer),
  all in one team; ``outsider`` (analyst, own team) and ``admin``;
- the owner's team project with a small ready event log on disk, an OCEL log,
  and one of every project-scoped resource (dashboard, alert, connector, ...);
- personal resources of the owner (a cross-project dashboard, an API key);
- the outsider's own project and log, for "mixed id" requests that pair an id
  the caller owns with one it doesn't.

Every name, note and activity the owner creates contains ``CANARY``, so a
response that carries the owner's data to another user is easy to spot.

The world lives in a SQLite file. It is seeded once per test session and
copied back before every request, so one operation's side effects (a delete,
a restore) never leak into the next. A DB fingerprint taken before and after
a call tells us whether a refused request still changed something.

Outbound network is blocked while a sweep runs: DNS only resolves localhost
and sockets only connect to loopback.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import create_access_token
from app.database import Base, get_db
from app.main import app as fastapi_app

CANARY = "CANARYOWNER"
ACTIVITIES = [f"{CANARY} Receive", f"{CANARY} Check", f"{CANARY} Approve"]

# Tables that legitimately change on any request (audit trail, usage meter).
VOLATILE_TABLES = {"audit_logs", "usage_events"}

REPO_BACKEND = Path(__file__).resolve().parents[2]
SAMPLE_OCEL = REPO_BACKEND.parent / "docs" / "examples" / "sample-order-management.jsonocel"


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ─── Hermetic network guard ──────────────────────────────────────────────────

_LOCAL_NAMES = {"localhost", "127.0.0.1", "::1", "test"}


@contextlib.contextmanager
def no_outbound_network():
    """Refuse DNS for anything but localhost and connects to non-loopback."""
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def fake_getaddrinfo(host, *args, **kwargs):
        h = host.decode() if isinstance(host, bytes) else host
        if h is None or h in _LOCAL_NAMES or re.fullmatch(r"[\d.]+|[0-9a-fA-F:]+", str(h)):
            return real_getaddrinfo(host, *args, **kwargs)
        raise socket.gaierror(socket.EAI_NONAME, "blocked by security audit sweep")

    def _allowed(sock, address) -> bool:
        if sock.family == getattr(socket, "AF_UNIX", object()):
            return True
        host = address[0] if isinstance(address, tuple) else address
        return host in ("127.0.0.1", "::1", "localhost")

    def fake_connect(sock, address):
        if not _allowed(sock, address):
            raise ConnectionRefusedError(f"blocked by security audit sweep: {address}")
        return real_connect(sock, address)

    def fake_connect_ex(sock, address):
        if not _allowed(sock, address):
            return 111
        return real_connect_ex(sock, address)

    socket.getaddrinfo = fake_getaddrinfo
    socket.socket.connect = fake_connect
    socket.socket.connect_ex = fake_connect_ex
    try:
        yield
    finally:
        socket.getaddrinfo = real_getaddrinfo
        socket.socket.connect = real_connect
        socket.socket.connect_ex = real_connect_ex


# ─── World ───────────────────────────────────────────────────────────────────


@dataclass
class Actor:
    name: str
    id: str
    token: str
    role: str

    @property
    def headers(self) -> dict:
        return bearer(self.token)


@dataclass
class World:
    root: Path
    db_path: Path
    snapshot_path: Path
    upload_dir: Path
    upload_snapshot: Path
    actors: dict[str, Actor] = field(default_factory=dict)
    ids: dict[str, str] = field(default_factory=dict)  # owner's resources
    outsider_ids: dict[str, str] = field(default_factory=dict)  # outsider's own
    personal_ids: dict[str, str] = field(default_factory=dict)  # owner's private
    raw_api_key: str = ""
    seed_errors: list[str] = field(default_factory=list)

    @property
    def async_url(self) -> str:
        return f"sqlite+aiosqlite:///{self.db_path}"

    def restore(self) -> None:
        shutil.copyfile(self.snapshot_path, self.db_path)
        if self.upload_dir.exists():
            shutil.rmtree(self.upload_dir)
        shutil.copytree(self.upload_snapshot, self.upload_dir)

    def fingerprint(self) -> dict[str, str]:
        """sha256 of every table's rows, keyed by table name."""
        con = sqlite3.connect(self.db_path)
        try:
            tables = [r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )]
            out = {}
            for t in sorted(tables):
                if t in VOLATILE_TABLES:
                    continue
                rows = con.execute(f'SELECT * FROM "{t}"').fetchall()
                rows = sorted(repr(r) for r in rows)
                out[t] = hashlib.sha256("\n".join(rows).encode()).hexdigest()
            return out
        finally:
            con.close()

    def changed_tables(self, before: dict[str, str]) -> list[str]:
        after = self.fingerprint()
        return sorted(t for t in set(before) | set(after) if before.get(t) != after.get(t))


def _write_log_csv(directory: Path, activities: list[str], tag: str) -> str:
    rows = []
    for case in range(1, 7):
        for i, act in enumerate(activities):
            rows.append({
                "case": f"{tag}-{case}",
                "activity": act,
                "timestamp": f"2024-01-{case:02d}T{8 + i:02d}:00:00Z",
                "resource": f"{tag}-res-{i % 2}",
                "cost": 10.0 + i,
                "region": "north" if case % 2 else "south",
            })
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"log-{uuid.uuid4().hex}.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


class _AppBinding:
    """Points the FastAPI app (and the sync engine some handlers use) at a DB file."""

    def __init__(self, world: World):
        self.world = world
        self._saved: dict[str, Any] = {}

    def __enter__(self):
        import app.database as database
        from app.config import settings
        from app.services.infra.rate_limit import limiter

        self.engine = create_async_engine(self.world.async_url, poolclass=NullPool)
        Session = async_sessionmaker(self.engine, expire_on_commit=False, class_=AsyncSession)

        async def _get_test_db():
            async with Session() as session:
                yield session

        self.sync_engine = create_engine(f"sqlite:///{self.world.db_path}", poolclass=NullPool)
        self._saved = {
            "get_db": fastapi_app.dependency_overrides.get(get_db),
            "limiter": limiter.enabled,
            "upload": settings.UPLOAD_DIR,
            "sync_engine": database.sync_engine,
            "SessionLocal": database.SessionLocal,
            "async_session": database.async_session,
        }
        from sqlalchemy.orm import sessionmaker

        fastapi_app.dependency_overrides[get_db] = _get_test_db
        limiter.enabled = False
        settings.UPLOAD_DIR = str(self.world.upload_dir)
        database.sync_engine = self.sync_engine
        database.SessionLocal = sessionmaker(bind=self.sync_engine, expire_on_commit=False)
        database.async_session = Session
        return self

    def __exit__(self, *exc):
        import app.database as database
        from app.config import settings
        from app.services.infra.rate_limit import limiter

        if self._saved["get_db"] is None:
            fastapi_app.dependency_overrides.pop(get_db, None)
        else:
            fastapi_app.dependency_overrides[get_db] = self._saved["get_db"]
        limiter.enabled = self._saved["limiter"]
        settings.UPLOAD_DIR = self._saved["upload"]
        database.sync_engine = self._saved["sync_engine"]
        database.SessionLocal = self._saved["SessionLocal"]
        database.async_session = self._saved["async_session"]
        self.sync_engine.dispose()
        # The async engine uses NullPool: nothing stays open between requests.


@contextlib.contextmanager
def patched_side_effects():
    """Turn Celery dispatch into a no-op and stop result caches from carrying
    one request's answer into the next."""
    from celery.app.task import Task

    class _Dummy:
        id = "sweep-task"

        def get(self, *a, **k):
            return None

    real_delay, real_apply = Task.delay, Task.apply_async
    Task.delay = lambda self, *a, **k: _Dummy()
    Task.apply_async = lambda self, *a, **k: _Dummy()
    try:
        yield
    finally:
        Task.delay, Task.apply_async = real_delay, real_apply


def _forget_revocations() -> None:
    """Undo logouts. The roles sweep calls POST /auth/logout as every actor,
    and since S-019/X-012 a logout is kept in process memory when Redis is
    missing (as here), so the shared actor tokens would stay revoked for
    every later test."""
    from app.services.infra import token_revocation

    token_revocation._local_revoked.clear()
    token_revocation._pending.clear()


def _clear_caches() -> None:
    _forget_revocations()
    try:
        from app.services.infra import result_cache

        data = getattr(result_cache._cache, "_data", None)
        if isinstance(data, dict):
            data.clear()
    except Exception:
        pass
    try:
        from app.api import ocel as ocel_api

        for name in ("_ocel_store", "_ocel_owners", "_cc_cache"):
            obj = getattr(ocel_api, name, None)
            if hasattr(obj, "clear"):
                obj.clear()
    except Exception:
        pass


async def _seed(world: World) -> None:
    from app.models import EventLog, Project, Team, User, UserRole
    from app.models.event_log import EventLogStatus

    engine = create_async_engine(world.async_url, poolclass=NullPool)
    async with engine.begin() as conn:
        import app.models as _all_models  # noqa: F401

        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)

    team_id, other_team_id = uuid.uuid4(), uuid.uuid4()
    roles = {
        "owner": (UserRole.analyst, team_id),
        "teammate": (UserRole.analyst, team_id),
        "viewer": (UserRole.viewer, team_id),
        "outsider": (UserRole.analyst, other_team_id),
        "admin": (UserRole.admin, None),
    }
    async with Session() as s:
        s.add(Team(id=team_id, name=f"{CANARY} team"))
        s.add(Team(id=other_team_id, name="Outsider team"))
        await s.flush()
        for name, (role, tid) in roles.items():
            uid = uuid.uuid4()
            s.add(User(
                id=uid, email=f"{name}@sweep.example.com", password_hash="$2b$12$unused",
                full_name=f"{name} {CANARY if name == 'owner' else ''}".strip(),
                role=role, team_id=tid, is_active=True,
            ))
            world.actors[name] = Actor(name, str(uid), create_access_token({"sub": str(uid)}), role.value)
        await s.flush()

        owner_id = uuid.UUID(world.actors["owner"].id)
        outsider_id = uuid.UUID(world.actors["outsider"].id)
        p_team, p_out = uuid.uuid4(), uuid.uuid4()
        s.add(Project(id=p_team, name=f"{CANARY} project", description=CANARY,
                      created_by=owner_id, team_id=team_id))
        s.add(Project(id=p_out, name="Outsider project", created_by=outsider_id, team_id=other_team_id))
        await s.flush()

        def add_log(project_id, tag, activities, **kw):
            lid = uuid.uuid4()
            s.add(EventLog(
                id=lid, project_id=project_id, name=f"{tag} log.csv",
                file_path=_write_log_csv(world.upload_dir / str(project_id), activities, tag),
                case_id_column="case", activity_column="activity", timestamp_column="timestamp",
                resource_column="resource", cost_column="cost", additional_columns=["region"],
                total_cases=6, total_events=6 * len(activities), total_activities=len(activities),
                activities_list=activities, status=EventLogStatus.ready, **kw,
            ))
            return lid

        l_team = add_log(p_team, CANARY, ACTIVITIES)
        l_team2 = add_log(p_team, f"{CANARY}2", ACTIVITIES)
        l_out = add_log(p_out, "outsider", ["Start", "Middle", "End"])

        ocel_id = uuid.uuid4()
        ocel_dir = world.upload_dir / str(p_team)
        ocel_dir.mkdir(parents=True, exist_ok=True)
        ocel_path = ocel_dir / f"{ocel_id}.jsonocel"
        shutil.copyfile(SAMPLE_OCEL, ocel_path)
        s.add(EventLog(
            id=ocel_id, project_id=p_team, name=f"{CANARY} ocel.jsonocel", file_path=str(ocel_path),
            log_type="ocel", object_types=["order", "item"], status=EventLogStatus.ready,
        ))
        await s.commit()

    world.ids.update(project_id=str(p_team), event_log_id=str(l_team), event_log_id_2=str(l_team2),
                     ocel_id=str(ocel_id), team_id=str(team_id), user_id=world.actors["owner"].id,
                     case_id=f"{CANARY}-1")
    world.outsider_ids.update(project_id=str(p_out), event_log_id=str(l_out), team_id=str(other_team_id))
    await engine.dispose()

    # Everything else goes through the API as the owner, the way a user makes it.
    with _AppBinding(world), patched_side_effects(), no_outbound_network():
        async with AsyncClient(transport=ASGITransport(app=fastapi_app), base_url="http://test") as c:
            await _seed_via_api(c, world)


async def _seed_via_api(c: AsyncClient, world: World) -> None:
    owner = world.actors["owner"].headers
    outsider = world.actors["outsider"].headers
    ids, P, L = world.ids, world.ids["project_id"], world.ids["event_log_id"]

    async def make(key, method, url, *, headers=owner, store=None, pick="id", **kw):
        r = await c.request(method, url, headers=headers, **kw)
        if r.status_code >= 300:
            world.seed_errors.append(f"{key}: {method} {url} -> {r.status_code} {r.text[:200]}")
            return None
        body = r.json() if r.content else {}
        val = body.get(pick) if isinstance(body, dict) else None
        if val is not None and store is not None:
            store[key] = str(val)
        return body

    dash = await make("dashboard_id", "POST", "/api/v1/dashboards", store=ids,
                      json={"project_id": P, "name": f"{CANARY} dashboard", "description": CANARY})
    if dash:
        widget = {"id": "w-canary", "type": "variant_list", "title": f"{CANARY} widget",
                  "config": {"eventLogId": L, "kind": "variants", "params": {}},
                  "position": {"x": 0, "y": 0, "w": 3, "h": 2}}
        upd = await make("share", "PUT", f"/api/v1/dashboards/{ids['dashboard_id']}",
                         json={"widgets": [widget], "is_shared": True})
        if upd and upd.get("share_token"):
            ids["share_token"] = upd["share_token"]
        ids["widget_id"] = "w-canary"
    await make("dashboard_id", "POST", "/api/v1/dashboards", store=world.personal_ids,
               json={"project_id": None, "name": f"{CANARY} personal dashboard"})
    await make("alert_id", "POST", "/api/v1/alerts", store=ids, json={
        "project_id": P, "event_log_id": L, "name": f"{CANARY} alert", "metric": "case_count",
        "condition": "gt", "threshold": 1, "notification_channel": "in_app"})
    await make("connector_id", "POST", "/api/v1/connectors", store=ids, json={
        "project_id": P, "name": f"{CANARY} connector", "connector_type": "api_endpoint",
        "config": {"url": "https://events.sweep.example.com/events", "note": CANARY}})
    if ids.get("connector_id"):
        # A finished sync run of the connector, for the sync-runs routes. A
        # real sync can't run here (no network), so the row goes in directly.
        from app.models import ConnectorSyncRun

        engine = create_async_engine(world.async_url, poolclass=NullPool)
        run_id = uuid.uuid4()
        async with AsyncSession(engine, expire_on_commit=False) as s:
            s.add(ConnectorSyncRun(id=run_id, connector_id=uuid.UUID(ids["connector_id"]),
                                   status="failed", trigger="manual", rows_fetched=0,
                                   message=f"{CANARY} run"))
            await s.commit()
        await engine.dispose()
        ids["run_id"] = str(run_id)
    # A finished run of the discovery agent, which needs an AI model to start.
    from app.models.discovery_run import DiscoveryRun

    engine = create_async_engine(world.async_url, poolclass=NullPool)
    discovery_id = uuid.uuid4()
    async with AsyncSession(engine, expire_on_commit=False) as s:
        s.add(DiscoveryRun(id=discovery_id, project_id=uuid.UUID(P), created_by=uuid.UUID(world.actors["owner"].id),
                           status="ready", files=[], goal=f"{CANARY} goal", steps=[]))
        await s.commit()
    await engine.dispose()
    ids["discovery_run_id"] = str(discovery_id)
    await make("annotation_id", "POST", "/api/v1/annotations", store=ids, json={
        "project_id": P, "event_log_id": L, "activity_name": ACTIVITIES[0], "content": f"{CANARY} note"})
    await make("report_id", "POST", "/api/v1/scheduled-reports", store=ids, json={
        "project_id": P, "event_log_id": L, "name": f"{CANARY} report",
        "email_recipients": ["owner@sweep.example.com"]})
    await make("tag_id", "POST", "/api/v1/case-tags", store=ids, json={
        "event_log_id": L, "case_id": ids["case_id"], "tag": f"{CANARY} tag", "note": CANARY})
    await make("kpi_id", "POST", "/api/v1/kpis", store=ids, json={
        "project_id": P, "name": f"{CANARY} kpi", "metric": "case_count"})
    if "dashboard_id" in ids:
        await make("version_id", "POST", "/api/v1/versions/snapshot", store=ids,
                   params={"entity_type": "dashboard", "entity_id": ids["dashboard_id"],
                           "change_summary": CANARY},
                   json={"name": f"{CANARY} snapshot"})
    await make("pipeline_id", "POST", "/api/v1/etl", store=ids, json={
        "project_id": P, "name": f"{CANARY} pipeline", "source_event_log_id": L, "steps": []})
    await make("initiative_id", "POST", "/api/v1/initiatives", store=ids, json={
        "project_id": P, "event_log_id": L, "name": f"{CANARY} initiative",
        "metric": "avg_case_duration", "baseline_value": 10, "target_value": 5})
    await make("rule_id", "POST", "/api/v1/action-rules", store=ids, json={
        "project_id": P, "event_log_id": L, "name": f"{CANARY} rule",
        "condition": {"metric": "event_count", "operator": "gt", "value": 0},
        "action": {"type": "create_task", "params": {"title": CANARY}}})
    await make("journey_id", "POST", "/api/v1/journeys", store=ids, json={
        "project_id": P, "name": f"{CANARY} journey"})
    await make("task_id", "POST", "/api/v1/tasks", store=ids, json={
        "project_id": P, "event_log_id": L, "title": f"{CANARY} task", "description": CANARY})
    await make("entry_id", "POST", "/api/v1/governance/entries", store=ids, json={
        "name": f"{CANARY} governance entry", "event_log_id": L, "notes": CANARY})
    await make("cap_id", "POST", "/api/v1/governance/capabilities", store=ids, json={
        "name": f"{CANARY} capability", "linked_event_log_ids": [L]})
    await make("log_version_id", "POST", "/api/v1/governance/log-versions", store=ids, json={
        "event_log_id": L, "name": f"{CANARY} log version"})
    await make("recording_id", "POST", "/api/v1/task-mining/recordings", store=ids, json={
        "project_id": P, "notes": CANARY, "hostname": CANARY})
    if "dashboard_id" in ids:
        await make("cr_id", "POST", "/api/v1/change-requests", store=ids, json={
            "project_id": P, "entity_type": "dashboard", "entity_id": ids["dashboard_id"],
            "title": f"{CANARY} change request"})
    key = await make("key_id", "POST", "/api/v1/api-keys", store=world.personal_ids,
                     json={"name": f"{CANARY} key"})
    if key:
        world.raw_api_key = key.get("key") or key.get("api_key") or ""
    await make("privacy", "PUT", f"/api/v1/privacy/{P}", headers=world.actors["admin"].headers, json={
        "anonymize_resources": True, "anonymize_case_ids": False, "masked_columns": ["region"],
        "viewer_sees_raw": False, "analyst_sees_raw": True})
    await make("template_id", "POST", "/api/v1/templates", store=ids, json={
        "name": f"{CANARY} template", "category": "custom", "description": CANARY})

    # Outsider's own dashboard and annotation (for "mixed" requests).
    await make("dashboard_id", "POST", "/api/v1/dashboards", headers=outsider, store=world.outsider_ids,
               json={"project_id": world.outsider_ids["project_id"], "name": "Outsider dashboard"})


_WORLD: World | None = None
_WORLD_LOCK = asyncio.Lock


async def get_world() -> World:
    """Seed the world once per test session (lazily, inside a running loop)."""
    global _WORLD
    if _WORLD is not None:
        return _WORLD
    root = Path(tempfile.mkdtemp(prefix="fm-security-sweep-"))
    world = World(
        root=root, db_path=root / "world.db", snapshot_path=root / "snapshot.db",
        upload_dir=root / "uploads", upload_snapshot=root / "uploads-snapshot",
    )
    world.upload_dir.mkdir()
    _clear_caches()
    await _seed(world)
    shutil.copyfile(world.db_path, world.snapshot_path)
    shutil.copytree(world.upload_dir, world.upload_snapshot)
    _WORLD = world
    return world


@dataclass
class CallResult:
    status: int
    text: str
    changed: list[str]

    @property
    def canary(self) -> bool:
        return CANARY in self.text


@contextlib.contextmanager
def _no_redis():
    """There is no Redis in the test world. Say so up front instead of letting
    every request retry the connection and log a warning."""
    from app.services.infra import token_revocation

    real = token_revocation._get_redis
    token_revocation._get_redis = lambda: None
    _forget_revocations()
    try:
        yield
    finally:
        token_revocation._get_redis = real


@contextlib.asynccontextmanager
async def bound_client(world: World):
    """Yield an AsyncClient bound to the world (no restore)."""
    with _AppBinding(world), patched_side_effects(), no_outbound_network(), _no_redis():
        async with AsyncClient(transport=ASGITransport(app=fastapi_app), base_url="http://test") as c:
            yield c


async def call_fresh(world: World, actor: str, req: dict, timeout: float = 60.0) -> CallResult:
    """Restore the world, make one request as ``actor`` and report what changed."""
    world.restore()
    _clear_caches()
    before = world.fingerprint()
    headers = dict(req.get("headers") or {})
    if actor:
        headers.update(world.actors[actor].headers)
    async with bound_client(world) as c:
        try:
            r = await asyncio.wait_for(c.request(
                req["method"], req["url"], params=req.get("params"), json=req.get("json"),
                data=req.get("data"), files=req.get("files"), headers=headers,
            ), timeout=timeout)
            status, text = r.status_code, r.text
        except asyncio.TimeoutError:
            status, text = -1, "timeout"
        except Exception as e:  # an exception that escaped the app
            status, text = -2, f"{type(e).__name__}: {e}"[:500]
    return CallResult(status, text, world.changed_tables(before))


# ─── Operations from the OpenAPI schema ──────────────────────────────────────

METHODS = ("get", "post", "put", "patch", "delete")


@dataclass
class Operation:
    method: str
    path: str
    op: dict

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def path_params(self) -> list[str]:
        return [p["name"] for p in self.op.get("parameters", []) if p["in"] == "path"]

    @property
    def query_params(self) -> list[dict]:
        return [p for p in self.op.get("parameters", []) if p["in"] == "query"]

    def body_schema(self) -> tuple[str | None, dict]:
        content = (self.op.get("requestBody") or {}).get("content") or {}
        for ct, c in content.items():
            return ct, resolve(c.get("schema") or {})
        return None, {}

    @property
    def id_fields(self) -> list[str]:
        """Every id-like input: path params, query params and body fields."""
        names = list(self.path_params)
        names += [p["name"] for p in self.query_params if is_id_name(p["name"])]
        _, schema = self.body_schema()
        names += [k for k in (schema.get("properties") or {}) if is_id_name(k)]
        return names


def is_id_name(name: str) -> bool:
    return name.endswith("_id") or name.endswith("_ids") or name in {"share_token", "ocel_id"}


_SCHEMA: dict | None = None


def openapi() -> dict:
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = fastapi_app.openapi()
    return _SCHEMA


def resolve(schema: dict) -> dict:
    if "$ref" in schema:
        return resolve(openapi()["components"]["schemas"][schema["$ref"].split("/")[-1]])
    if "allOf" in schema and len(schema["allOf"]) == 1:
        return resolve(schema["allOf"][0])
    return schema


def operations() -> list[Operation]:
    ops = []
    for path, item in openapi()["paths"].items():
        for m in METHODS:
            if m in item:
                ops.append(Operation(m.upper(), path, item[m]))
    return ops


_SKIP_IDS = {"parent_id", "source_rule_id", "client_id"}


def _example(schema: dict, name: str, idmap: dict[str, str]) -> Any:
    schema = resolve(schema)
    if name in _SKIP_IDS:
        return None
    if "anyOf" in schema:
        non_null = [s for s in schema["anyOf"] if s.get("type") != "null"]
        return _example(non_null[0], name, idmap) if non_null else None
    if name in idmap:
        v = idmap[name]
        return [v] if schema.get("type") == "array" else v
    if name.endswith("_ids"):
        base = name[:-1]
        return [idmap[base]] if base in idmap else []
    if "default" in schema:
        return schema["default"]
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type")
    if t == "string":
        return f"{name}-x"
    if t == "integer":
        return 1
    if t == "number":
        return 1.0
    if t == "boolean":
        return False
    if t == "array":
        return []
    if t == "object":
        props = schema.get("properties") or {}
        return {k: _example(v, k, idmap) for k, v in props.items() if k in (schema.get("required") or [])}
    return None


def build_request(op: Operation, idmap: dict[str, str], override: dict | None = None) -> dict:
    """A request for ``op`` with every id input taken from ``idmap``."""
    override = override or {}
    path = op.path
    for name in op.path_params:
        key = override.get("path_key", {}).get(name, name)
        value = override.get("path", {}).get(name, idmap.get(key, f"{name}-x"))
        path = path.replace("{" + name + "}", str(value))
    params = {}
    for p in op.query_params:
        n = p["name"]
        if n in idmap and (is_id_name(n) or p.get("required")):
            params[n] = idmap[n]
        elif p.get("required"):
            params[n] = _example(p.get("schema") or {}, n, idmap)
    params.update(override.get("params", {}))
    req: dict[str, Any] = {"method": op.method, "url": path, "params": params or None}
    ct, schema = op.body_schema()
    if ct == "application/json":
        props = schema.get("properties") or {}
        required = set(schema.get("required") or [])
        body = {}
        for k, v in props.items():
            if k in required or is_id_name(k):
                val = _example(v, k, idmap)
                if val is not None or k in required:
                    body[k] = val
        if not props and schema.get("type") == "object":
            body = {}
        body.update(override.get("json", {}))
        req["json"] = body
    elif ct in ("multipart/form-data", "application/x-www-form-urlencoded"):
        props = schema.get("properties") or {}
        data, files = {}, {}
        for k, v in props.items():
            v = resolve(v)
            if v.get("format") == "binary" or (v.get("type") == "string" and v.get("contentMediaType")):
                files[k] = ("sweep.csv", b"case,activity,timestamp\n1,A,2024-01-01\n", "text/csv")
            elif k in idmap:
                data[k] = idmap[k]
            elif k in (schema.get("required") or []):
                data[k] = str(_example(v, k, idmap))
        data.update(override.get("data", {}))
        if override.get("files_ocel") and files:
            name = next(iter(files))
            files[name] = ("sweep.jsonocel", SAMPLE_OCEL.read_bytes(), "application/json")
        req["data"] = data or None
        req["files"] = files or None
    if "json_replace" in override:
        req["json"] = override["json_replace"]
    return req


def owner_idmap(world: World) -> dict[str, str]:
    m = dict(world.ids)
    m.setdefault("entity_type", "dashboard")
    if "dashboard_id" in m:
        m.setdefault("entity_id", m["dashboard_id"])
    m.setdefault("object_type", "order")
    m.setdefault("activity_name", ACTIVITIES[0])
    m.setdefault("recipe_id", "p2p")
    m.setdefault("event_log_ids", m["event_log_id"])
    m.setdefault("source_event_log_id", m["event_log_id"])
    m.setdefault("linked_event_log_ids", m["event_log_id"])
    # POST /mining/compare-logs names its two logs event_log_id_a and _b.
    m.setdefault("event_log_id_a", m["event_log_id"])
    m.setdefault("event_log_id_b", m.get("event_log_id_2", m["event_log_id"]))
    m.setdefault("assignee_id", world.actors["owner"].id)
    m.setdefault("owner_id", world.actors["owner"].id)
    m.setdefault("key_id", world.personal_ids.get("key_id", ""))
    if "log_version_id" in m:
        # /governance/log-versions/{version_id} names a log version, while
        # /versions/... names a dashboard version. Overrides pick per route.
        pass
    return m


def mixed_idmap(world: World) -> dict[str, str]:
    """The outsider's own project with the owner's other ids."""
    m = owner_idmap(world)
    m["project_id"] = world.outsider_ids["project_id"]
    return m


def write_results(name: str, rows: list[dict]) -> None:
    out = os.environ.get("FM_SECURITY_SWEEP_OUT")
    if not out:
        return
    Path(out).mkdir(parents=True, exist_ok=True)
    with open(Path(out) / f"{name}.jsonl", "a") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


# ─── Classification ──────────────────────────────────────────────────────────

DENIED = {401, 403, 404}


def _norm(text: str) -> str:
    """Strip volatile values (timestamps, request ids) before comparing bodies."""
    text = re.sub(r"\d{4}-\d{2}-\d{2}[T ][\d:.]+(\+00:00|Z)?", "<ts>", text)
    text = re.sub(r'"(request_id|generated_at|computed_at|duration_ms|elapsed_ms)":\s*"?[^,}]*"?', "", text)
    return text


def classify(outsider: CallResult, owner: CallResult | None) -> str:
    """One word for what the outsider's call did.

    - ``write-leak``: a table changed (whatever the status code);
    - ``read-leak``: the owner's canary text came back, or a 2xx body equal to
      the owner's;
    - ``denied``: 401/403/404, nothing changed or leaked, and the control
      call (owner or admin) got a different answer, so the refusal came from
      the caller's identity;
    - ``denied-unverified``: 401/403/404, but the control call got the same
      answer, so the request may be refused for another reason;
    - ``review-2xx``: a 2xx that carries none of the owner's text;
    - ``inconclusive``: some other status, and the control call failed too;
    - ``refused-other``: some other status while the control call succeeded.
    """
    if outsider.changed:
        return "write-leak"
    if outsider.canary:
        return "read-leak"
    if outsider.status in DENIED:
        if owner is None:
            return "denied-unverified"
        if owner.status != outsider.status or _norm(owner.text) != _norm(outsider.text):
            return "denied"
        return "denied-unverified"
    if 200 <= outsider.status < 300:
        if owner is not None and 200 <= owner.status < 300 and len(owner.text) > 40 \
                and _norm(owner.text) == _norm(outsider.text):
            return "read-leak"
        return "review-2xx"
    if owner is None or not (200 <= owner.status < 300):
        return "inconclusive"
    return "refused-other"


@contextlib.asynccontextmanager
async def fresh_client(world: World):
    """Restore the world once and yield a client for a multi-step PoC."""
    world.restore()
    _clear_caches()
    async with bound_client(world) as c:
        yield c
