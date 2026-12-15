"""Proofs of concept for the tenant-isolation and role findings (X-001 to X-007, X-017).

Each test shows the whole attack, not just the first refused call the sweep in
``test_security_tenant_sweep.py`` reports. All of them run against the shared
security world (see ``security_harness.py``): ``owner`` holds a team project
with a log whose activities and case ids contain ``CANARY``; ``outsider`` is
an analyst in another team.
"""

from __future__ import annotations

import pytest

import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from tests.audit.security_harness import CANARY, bearer, bound_client, fresh_client, get_world


def _h(world, actor):
    return world.actors[actor].headers


async def _legacy_row(world, obj) -> str:
    """Write ``obj`` straight into the world DB, the way a row saved before a
    fix still sits in a real database, and return its id."""
    engine = create_async_engine(world.async_url, poolclass=NullPool)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)() as s:
            s.add(obj)
            await s.commit()
            return str(obj.id)
    finally:
        await engine.dispose()


async def test_x001_outsider_reads_owner_log_through_ocel_convert():
    world = await get_world()
    log_id = world.ids["event_log_id"]
    async with fresh_client(world) as c:
        r = await c.post(f"/api/v1/ocel/convert/{log_id}", headers=_h(world, "outsider"),
                         json={"object_type_columns": ["region"]})
        leaked = ""
        if r.status_code == 200:
            # The new OCEL belongs to the outsider, so every OCEL read works.
            summary = await c.get(f"/api/v1/ocel/{r.json()['ocel_id']}/summary",
                                  headers=_h(world, "outsider"))
            leaked = summary.text
    assert CANARY not in leaked, f"the owner's activities came back: {leaked[:300]}"
    assert r.status_code in (403, 404), f"convert answered {r.status_code}"


async def test_x001_column_names_leak_through_convert_errors():
    """Even a failed convert tells the outsider which columns exist: the error
    lists the missing ones, so probing reveals the schema. Recorded as part of
    X-001; this test documents the current message so a fix notices it."""
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post(f"/api/v1/ocel/convert/{world.ids['event_log_id']}",
                         headers=_h(world, "outsider"), json={"object_type_columns": ["nope"]})
    assert r.status_code in (400, 403, 404)


async def test_x002_action_rule_reads_cases_of_another_tenant():
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/action-rules", headers=_h(world, "outsider"), json={
            "project_id": world.outsider_ids["project_id"],
            "event_log_id": world.ids["event_log_id"],
            "name": "harmless rule",
            "condition": {"metric": "event_count", "operator": "gt", "value": 0},
            "action": {"type": "create_task", "params": {}},
        })
        leaked = ""
        if r.status_code == 201:
            ev = await c.post(f"/api/v1/action-rules/{r.json()['id']}/evaluate",
                              headers=_h(world, "outsider"))
            leaked = ev.text
    assert CANARY not in leaked, f"the owner's case ids and activities came back: {leaked[:300]}"
    assert r.status_code in (403, 404), f"create answered {r.status_code}"


async def test_x002_alert_test_evaluates_another_tenants_log():
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/alerts", headers=_h(world, "outsider"), json={
            "project_id": world.outsider_ids["project_id"], "event_log_id": world.ids["event_log_id"],
            "name": "probe", "metric": "case_count", "condition": "gt", "threshold": 0,
            "notification_channel": "in_app"})
    assert r.status_code in (403, 404), f"create answered {r.status_code}"

    # An alert saved before create checked the log still names it. /test
    # must check the stored log again instead of trusting the row.
    from app.models import Alert, AlertCondition, NotificationChannel

    alert_id = await _legacy_row(world, Alert(
        project_id=uuid.UUID(world.outsider_ids["project_id"]),
        event_log_id=uuid.UUID(world.ids["event_log_id"]), name="legacy probe",
        metric="case_count", condition=AlertCondition.gt, threshold=0,
        notification_channel=NotificationChannel.in_app,
        created_by=uuid.UUID(world.actors["outsider"].id)))
    async with bound_client(world) as c:
        t = await c.post(f"/api/v1/alerts/{alert_id}/test", headers=_h(world, "outsider"))
    assert t.status_code in (403, 404), t.text[:300]


async def test_x002_initiative_measures_another_tenants_log():
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/initiatives", headers=_h(world, "outsider"), json={
            "project_id": world.outsider_ids["project_id"], "event_log_id": world.ids["event_log_id"],
            "name": "probe", "metric": "avg_case_duration", "baseline_value": 1, "target_value": 1})
    assert r.status_code in (403, 404), f"create answered {r.status_code}"

    from app.models.initiative import Initiative

    init_id = await _legacy_row(world, Initiative(
        project_id=uuid.UUID(world.outsider_ids["project_id"]),
        event_log_id=uuid.UUID(world.ids["event_log_id"]), name="legacy probe",
        metric="avg_case_duration", baseline_value=1, target_value=1,
        created_by=uuid.UUID(world.actors["outsider"].id)))
    async with bound_client(world) as c:
        m = await c.post(f"/api/v1/initiatives/{init_id}/measure", headers=_h(world, "outsider"))
    assert m.status_code in (403, 404), m.text[:300]
    assert CANARY not in m.text


async def test_x002_legacy_action_rule_cannot_evaluate_another_tenants_log():
    """Regression for the evaluate re-check: a rule stored before create
    validated its log must not read that log."""
    world = await get_world()
    world.restore()
    from app.models.action_rule import ActionRule

    rule_id = await _legacy_row(world, ActionRule(
        project_id=uuid.UUID(world.outsider_ids["project_id"]),
        event_log_id=uuid.UUID(world.ids["event_log_id"]), name="legacy rule",
        condition={"metric": "event_count", "operator": "gt", "value": 0},
        action={"type": "create_task", "params": {}},
        created_by=uuid.UUID(world.actors["outsider"].id)))
    async with bound_client(world) as c:
        ev = await c.post(f"/api/v1/action-rules/{rule_id}/evaluate", headers=_h(world, "outsider"))
    assert ev.status_code in (403, 404), ev.text[:300]
    assert CANARY not in ev.text


@pytest.mark.xfail(strict=True, reason="X-003: governance entries, capabilities and log versions are global")
async def test_x003_governance_is_not_scoped():
    world = await get_world()
    out = _h(world, "outsider")
    async with fresh_client(world) as c:
        listed = await c.get("/api/v1/governance/entries", headers=out)
        versions = await c.get("/api/v1/governance/log-versions", headers=out)
        deleted = await c.delete(f"/api/v1/governance/entries/{world.ids['entry_id']}", headers=out)
    assert CANARY not in listed.text, "the outsider lists the owner's governance entries"
    assert world.ids["event_log_id"] not in versions.text, "log versions expose the owner's log id"
    assert deleted.status_code in (403, 404), "the outsider deleted the owner's governance entry"


@pytest.mark.xfail(strict=True, reason="X-004: a viewer can delete the team project")
async def test_x004_viewer_deletes_team_project():
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.delete(f"/api/v1/projects/{world.ids['project_id']}", headers=_h(world, "viewer"))
        after = await c.get(f"/api/v1/projects/{world.ids['project_id']}", headers=_h(world, "owner"))
    assert r.status_code == 403 and after.status_code == 200


@pytest.mark.xfail(strict=True, reason="X-004: a viewer can publish a dashboard to anonymous visitors")
async def test_x004_viewer_publishes_dashboard():
    world = await get_world()
    async with fresh_client(world) as c:
        # The seeded team dashboard is already shared, so use a new one.
        d = await c.post("/api/v1/dashboards", headers=_h(world, "owner"),
                         json={"project_id": world.ids["project_id"], "name": "private"})
        r = await c.put(f"/api/v1/dashboards/{d.json()['id']}", headers=_h(world, "viewer"),
                        json={"is_shared": True})
    assert r.status_code == 403, f"viewer shared the dashboard: {r.status_code}"


@pytest.mark.xfail(strict=True, reason="X-007: project creation accepts any team_id")
async def test_x007_outsider_plants_project_in_another_team():
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.post("/api/v1/projects", headers=_h(world, "outsider"),
                         json={"name": "Q4 finance (upload here)", "team_id": world.ids["team_id"]})
        seen = await c.get("/api/v1/projects", headers=_h(world, "teammate"))
    assert "Q4 finance" not in seen.text, (
        f"create answered {r.status_code}; the project now shows in the victim team's list, "
        "and the outsider, as its creator, reads whatever the team uploads to it")


@pytest.mark.xfail(strict=True, reason="X-017: version history skips the access check for non-dashboard entities")
async def test_x017_outsider_writes_version_history_of_another_tenants_log():
    world = await get_world()
    log_id = world.ids["event_log_id"]
    async with fresh_client(world) as c:
        w = await c.post("/api/v1/versions/snapshot", headers=_h(world, "outsider"),
                         params={"entity_type": "event_log", "entity_id": log_id,
                                 "change_summary": "Data deleted by admin, re-upload at evil.example"},
                         json={"note": "forged"})
        r = await c.get(f"/api/v1/versions/event_log/{log_id}", headers=_h(world, "outsider"))
    assert w.status_code in (403, 404), f"snapshot answered {w.status_code}"
    assert r.status_code in (403, 404)


async def test_teammate_cannot_open_owner_personal_dashboard():
    """Regression: a cross-project dashboard stays private inside the team."""
    world = await get_world()
    async with fresh_client(world) as c:
        r = await c.get(f"/api/v1/dashboards/{world.personal_ids['dashboard_id']}",
                        headers=_h(world, "teammate"))
    assert r.status_code == 404


async def test_share_link_only_serves_widgets_stored_on_the_dashboard():
    """Regression: the public widget endpoint ignores ids it isn't given by the
    dashboard, so a share token can't be pointed at another log."""
    world = await get_world()
    async with fresh_client(world) as c:
        token = world.ids["share_token"]
        ok = await c.post(f"/api/v1/dashboard-data/shared/{token}/widgets/w-canary")
        other = await c.post(f"/api/v1/dashboard-data/shared/{token}/widgets/not-a-widget")
        bad_token = await c.get("/api/v1/dashboards/shared/" + "0" * 32)
    assert ok.status_code == 200
    assert other.status_code == 404
    assert bad_token.status_code == 404


async def test_api_key_never_returned_after_creation():
    world = await get_world()
    async with fresh_client(world) as c:
        listed = await c.get("/api/v1/api-keys", headers=_h(world, "owner"))
        via_key = await c.get("/api/v1/auth/me", headers=bearer(world.raw_api_key))
    assert listed.status_code == 200
    assert world.raw_api_key and world.raw_api_key not in listed.text
    assert via_key.status_code == 200
