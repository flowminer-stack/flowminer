"""Per-log settings: SLA target and step roles.

* The settings API validates its body and follows the write rules (owner
  and team analysts may change, other users get 404, viewers and the demo
  403).
* Step roles default to the rules and a person can override them; the
  overrides change rework, bottlenecks, the what-if and Blueprint.
* A settings change recomputes cached results.
* The overview uses the saved SLA target and says who set it.
* The migration adds and drops the column, and skips when it exists.
"""

from __future__ import annotations

import importlib.util
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect

from app.models import UserRole
from app.services import blueprint as bp
from app.services.bottleneck import BottleneckService
from app.services.evidence_rules import STEP_ROLES_ATTR, resolve_step_roles
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.mining.discovery_views import get_rework
from tests.conftest import auth_header
from tests.dashboard_helpers import make_project

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def _ward_rows(n: int = 60) -> list[tuple[str, str, datetime]]:
    """Admit, then a lab test every 13 hours (routine by rule 3), a move to
    another ward that half the cases make twice, treatment and discharge."""
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        steps = [
            ("Admit", t),
            ("Lab", t + timedelta(hours=12)),
            ("Move ward", t + timedelta(hours=13)),
            ("Treat", t + timedelta(hours=14)),
            ("Lab", t + timedelta(hours=26)),
        ]
        if i % 2 == 0:
            steps.append(("Move ward", t + timedelta(hours=27)))
        steps += [("Lab", t + timedelta(hours=40)), ("Discharge", t + timedelta(hours=41))]
        rows += [(f"c{i}", a, ts) for a, ts in steps]
    return rows


def _ward(roles: dict | None = None) -> pd.DataFrame:
    df = pd.DataFrame(_ward_rows(), columns=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL])
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    if roles:
        df.attrs[STEP_ROLES_ATTR] = roles
    return df


# ─── Roles and their effects ─────────────────────────────────────────────────


def test_roles_default_to_the_rules():
    rows = {r["activity"]: r for r in resolve_step_roles(_ward())}
    assert rows["Lab"]["role"] == "routine" and rows["Lab"]["source"] == "rule"
    assert rows["Lab"]["rule_reason"]
    assert rows["Move ward"]["role"] == "work" and rows["Move ward"]["source"] == "default"

    rows = {r["activity"]: r for r in resolve_step_roles(_ward({"Move ward": "transfer", "Lab": "work"}))}
    assert rows["Move ward"] == {**rows["Move ward"], "role": "transfer", "source": "person", "rule_role": "work"}
    assert rows["Lab"]["role"] == "work" and rows["Lab"]["rule_role"] == "routine"


def test_transfer_is_not_rework():
    before = get_rework(_ward())
    assert before["overall_rework_rate"] == pytest.approx(50.0)
    after = get_rework(_ward({"Move ward": "transfer"}))
    assert after["overall_rework_rate"] == 0.0
    assert [t["activity"] for t in after["transfers"]] == ["Move ward"]
    assert after["transfer_label"] == "Moves between units, not rework"
    counted = get_rework(_ward({"Move ward": "transfer"}), include_routine_repeats=True)
    assert counted["overall_rework_rate"] == 100.0


def test_work_forces_normal_treatment():
    res = get_rework(_ward({"Lab": "work"}))
    assert res["overall_rework_rate"] == 100.0
    assert res["routine_repeats"] == []


def test_waits_before_routine_steps_are_not_ranked():
    res = BottleneckService().analyze_bottlenecks(_ward())
    assert "Lab" not in {b["activity"] for b in res["bottlenecks"]}
    assert [b["activity"] for b in res["routine_activities"]] == ["Lab"]
    assert res["routine_activities"][0]["label"] == "Scheduled or routine steps"
    assert res["routine_note"]
    assert all(w["step_role"] == "routine" for w in res["waiting_times"] if w["target"] == "Lab")
    assert "Lab" not in {d["activity"] for d in res["dbsm_scores"]}

    shown = BottleneckService().analyze_bottlenecks(_ward(), include_routine=True)
    lab = next(b for b in shown["bottlenecks"] if b["activity"] == "Lab")
    assert lab["step_role"] == "routine" and lab["is_bottleneck"] is False

    forced = BottleneckService().analyze_bottlenecks(_ward({"Lab": "work"}))
    lab = next(b for b in forced["bottlenecks"] if b["activity"] == "Lab")
    assert lab["is_bottleneck"] is True and forced["routine_activities"] == []


def test_transfer_and_return_roles_in_bottlenecks():
    res = BottleneckService().analyze_bottlenecks(_ward({"Move ward": "transfer", "Treat": "return"}))
    ranked = {b["activity"] for b in res["bottlenecks"]}
    assert "Move ward" not in ranked and "Treat" not in ranked
    assert [b["activity"] for b in res["transfer_activities"]] == ["Move ward"]
    assert res["transfer_activities"][0]["label"] == "Moves between units, not delays"
    assert [b["activity"] for b in res["return_visit_activities"]] == ["Treat"]
    assert any(w["return_visit"] for w in res["waiting_times"] if w["target"] == "Treat")


def test_blueprint_follows_the_roles():
    plain = bp.price(bp.measure(_ward()), event_log_id="x")
    assert any(i["activity"] == "Move ward" and i["kind"] == "rework" for i in plain["items"])
    assert not any(i["activity"] == "Lab" and i["kind"] == "wait" for i in plain["items"])
    assert any(w["activity"] == "Lab" for w in plain["scheduled_waits"])

    roles = bp.price(bp.measure(_ward({"Move ward": "transfer"})), event_log_id="x")
    assert not any(i["activity"] == "Move ward" and i["kind"] == "rework" for i in roles["items"])


def test_whatif_saves_nothing_before_a_routine_step():
    from app.api.process_analytics import _whatif

    out = _whatif(_ward(), "Lab", 50)
    assert out["step_role"] == "routine" and out["saving_per_case_seconds"] == 0.0
    assert _whatif(_ward({"Lab": "work"}), "Lab", 50)["saving_per_case_seconds"] > 0


# ─── The settings API ────────────────────────────────────────────────────────


async def _make_log(db_session, project_id: str, tmp_path) -> str:
    from app.models import EventLog
    from app.models.event_log import EventLogStatus

    path = tmp_path / f"ward-{uuid.uuid4().hex}.csv"
    frame = pd.DataFrame(_ward_rows(), columns=["case", "activity", "timestamp"])
    frame["timestamp"] = frame["timestamp"].map(lambda t: t.isoformat())
    frame.to_csv(path, index=False)
    log_id = uuid.uuid4()
    db_session.add(EventLog(
        id=log_id,
        project_id=uuid.UUID(project_id),
        name="ward.csv",
        file_path=str(path),
        source_type="upload",
        case_id_column="case",
        activity_column="activity",
        timestamp_column="timestamp",
        total_cases=60,
        status=EventLogStatus.ready,
    ))
    await db_session.commit()
    return str(log_id)


@pytest.mark.asyncio
async def test_settings_validation(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    log_id = await _make_log(db_session, await make_project(client, token, "Ward"), tmp_path)
    url = f"/api/v1/event-logs/{log_id}/settings"
    h = auth_header(token)

    r = await client.get(url, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sla_target_days"] is None and body["activity_roles"] == {}
    assert {row["activity"]: row["role"] for row in body["step_roles"]}["Lab"] == "routine"

    for bad in (
        {"sla_target_days": 0},
        {"sla_target_days": -2},
        {"activity_roles": {"Lab": "lunch"}},
        {"colour": "blue"},
    ):
        r = await client.patch(url, json=bad, headers=h)
        assert r.status_code == 422, (bad, r.text)

    r = await client.patch(url, json={"activity_roles": {"Nope": "transfer"}}, headers=h)
    assert r.status_code == 422
    assert "not in this log: Nope" in r.json()["detail"]

    r = await client.patch(url, json={"sla_target_days": 9, "activity_roles": {"Move ward": "transfer"}}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sla_target_days"] == 9 and body["sla_target_set_by"] == "Test User"
    row = next(x for x in body["step_roles"] if x["activity"] == "Move ward")
    assert row["role"] == "transfer" and row["source"] == "person" and row["set_by"] == "Test User"

    log = (await client.get(f"/api/v1/event-logs/{log_id}", headers=h)).json()
    assert log["settings"]["activity_roles"] == {"Move ward": "transfer"}

    r = await client.patch(url, json={"sla_target_days": None, "activity_roles": {"Move ward": None}}, headers=h)
    assert r.status_code == 200
    assert r.json()["sla_target_days"] is None and r.json()["activity_roles"] == {}


@pytest.mark.asyncio
async def test_settings_access(client, db_session, make_user, tmp_path):
    from app.middleware.demo_guard import is_demo_request_allowed

    _owner, owner_token = await make_user()
    log_id = await _make_log(db_session, await make_project(client, owner_token, "Private ward"), tmp_path)
    url = f"/api/v1/event-logs/{log_id}/settings"

    _other, other_token = await make_user()
    assert (await client.get(url, headers=auth_header(other_token))).status_code == 404
    r = await client.patch(url, json={"sla_target_days": 3}, headers=auth_header(other_token))
    assert r.status_code == 404

    _viewer, viewer_token = await make_user(role=UserRole.viewer)
    r = await client.patch(url, json={"sla_target_days": 3}, headers=auth_header(viewer_token))
    assert r.status_code == 403

    # The demo guard refuses the write; reading stays open.
    assert not is_demo_request_allowed("PATCH", f"/api/v1/event-logs/{log_id}/settings")
    assert is_demo_request_allowed("GET", f"/api/v1/event-logs/{log_id}/settings")


@pytest.mark.asyncio
async def test_settings_change_recomputes_cached_results(client, db_session, make_user, tmp_path):
    from app.api._mining_deps import _scope_params
    from app.services import log_settings

    _user, token = await make_user()
    log_id = await _make_log(db_session, await make_project(client, token, "Ward cache"), tmp_path)
    h = auth_header(token)

    rework = (await client.get(f"/api/v1/mining/rework/{log_id}", headers=h)).json()
    assert rework["overall_rework_rate"] == pytest.approx(50.0)
    assert "_roles" not in _scope_params(None, log_id)

    r = await client.patch(
        f"/api/v1/event-logs/{log_id}/settings", json={"activity_roles": {"Move ward": "transfer"}}, headers=h,
    )
    assert r.status_code == 200
    assert _scope_params(None, log_id)["_roles"] == log_settings.hash_for(log_id)

    rework = (await client.get(f"/api/v1/mining/rework/{log_id}", headers=h)).json()
    assert rework["overall_rework_rate"] == 0.0
    bn = (await client.get(f"/api/v1/mining/bottlenecks/{log_id}", headers=h)).json()
    assert [b["activity"] for b in bn["transfer_activities"]] == ["Move ward"]
    assert [b["activity"] for b in bn["routine_activities"]] == ["Lab"]


@pytest.mark.asyncio
async def test_overview_uses_the_saved_sla_target(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    log_id = await _make_log(db_session, await make_project(client, token, "Ward SLA"), tmp_path)
    h = auth_header(token)

    def entry(body):
        return next(e for e in body["logs"] if e["event_log_id"] == log_id)

    first = entry((await client.get("/api/v1/overview/metrics", headers=h)).json())
    assert first["sla_source"] == "derived"

    await client.patch(f"/api/v1/event-logs/{log_id}/settings", json={"sla_target_days": 1}, headers=h)
    saved = entry((await client.get("/api/v1/overview/metrics", headers=h)).json())
    assert saved["sla_days"] == 1 and saved["sla_source"] == "custom"
    assert saved["sla_label"] == "Target: 1 day (set by Test User)"
    assert saved["sla_breach_rate"] == 1.0  # every case takes 41 hours

    # The Overview switch still wins.
    over = entry((await client.get("/api/v1/overview/metrics", params={"sla_days": 7}, headers=h)).json())
    assert over["sla_source"] == "override"


# ─── Migration ───────────────────────────────────────────────────────────────


def test_migration_adds_and_drops_the_column():
    import app.models  # noqa: F401
    from app.database import Base

    path = next((Path(__file__).resolve().parents[1] / "alembic" / "versions").glob("a9c0d1e2f3a4_*.py"))
    spec = importlib.util.spec_from_file_location("log_settings_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    def run(step):
        with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
            step()

    def cols():
        return {c["name"] for c in inspect(engine).get_columns("event_logs")}

    run(migration.upgrade)  # the baseline already has it: no error
    assert "settings" in cols()
    run(migration.downgrade)
    assert "settings" not in cols()
    run(migration.downgrade)  # already gone: no error
    run(migration.upgrade)
    assert "settings" in cols()
    engine.dispose()
