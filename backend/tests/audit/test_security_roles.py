"""Role matrix: what a viewer can change (security audit, X-004).

FlowMiner has three roles: admin, analyst and viewer. The viewer is read-only.
Until X-004 was fixed, ``require_analyst`` guarded only ``POST /templates`` and
every other write route took any active user who could see the project. Now
``app/api/write_guard.py`` gates every non-GET route centrally, with a short
documented allowlist (sign-in, own account, read-only analyses).

For every non-GET operation in the OpenAPI schema this test sends the same
request (the owner's team project and its resources) as the ``viewer`` and as
the ``teammate`` analyst. When the analyst's call changes the database, or the
route is a known disk/memory writer, the operation counts as a write and the
viewer must be refused with nothing changed. Compute-only POSTs (mining,
analytics, AI) stay open to viewers.

Self-service routes (the caller's own profile, password, MFA, API keys) are out
of scope here: a viewer may manage their own account.

``VIEWER_WRITES`` lists every write a viewer could make before the fix. They
were xfail(strict) until X-004 was fixed and are plain regression tests now.
Set FM_SECURITY_SWEEP_OUT to write the full matrix as JSON lines.
"""

from __future__ import annotations

import pytest

from tests.audit.security_harness import (
    DENIED,
    build_request,
    call_fresh,
    get_world,
    operations,
    owner_idmap,
    write_results,
)
from tests.audit.security_sweep_config import OVERRIDES

SELF_SERVICE = {
    "POST /api/v1/auth/register", "POST /api/v1/auth/activate", "POST /api/v1/auth/login",
    "POST /api/v1/auth/login/json", "POST /api/v1/auth/demo", "POST /api/v1/auth/logout",
    "PATCH /api/v1/users/me", "POST /api/v1/users/me/change-password",
    "POST /api/v1/auth/sso/callback", "POST /api/v1/auth/mfa/enroll", "POST /api/v1/auth/mfa/verify",
    "POST /api/v1/auth/mfa/disable", "POST /api/v1/auth/forgot-password",
    "POST /api/v1/auth/reset-password", "POST /api/v1/auth/send-verification",
    "POST /api/v1/search/no-results",
    "POST /api/v1/auth/verify-email", "POST /api/v1/api-keys", "DELETE /api/v1/api-keys/{key_id}",
}

# Writes that touch disk, Redis or process memory rather than a table, so the
# DB fingerprint can't see them.
NON_DB_WRITES = {
    # The sweep has no AI model and no finished run, so the analyst call stops
    # early. Both write, so a viewer must be refused.
    "POST /api/v1/discovery/runs": "starts the discovery agent",
    "POST /api/v1/discovery/runs/{run_id}/refine": "starts the discovery agent again",
    "POST /api/v1/discovery/runs/{run_id}/again": "starts another run",
    "POST /api/v1/discovery/runs/{run_id}/build": "builds an event log",
    "POST /api/v1/event-logs/{event_log_id}/repair-timestamps": "overwrites the log file",
    "POST /api/v1/streaming/ingest/{event_log_id}": "appends events to the live stream",
    "POST /api/v1/log-builder/upload-raw": "writes a staging file",
    "POST /api/v1/task-mining/recordings/{recording_id}/events": "appends recorded events",
    "POST /api/v1/annotations/{annotation_id}/unresolve": "reopens an annotation",
    "PUT /api/v1/mining/reference-model/{event_log_id}": "writes the log's reference model file",
    "DELETE /api/v1/mining/reference-model/{event_log_id}": "removes the log's reference model file",
}

_X004 = "X-004: viewers could write through the REST API (fixed by app/api/write_guard.py)"
VIEWER_WRITES = {
    "POST /api/v1/projects", "PUT /api/v1/projects/{project_id}",
    "DELETE /api/v1/projects/{project_id}", "POST /api/v1/projects/seed-sample",
    "POST /api/v1/projects/import",
    "POST /api/v1/event-logs/upload", "DELETE /api/v1/event-logs/{event_log_id}",
    "POST /api/v1/event-logs/{event_log_id}/column-mapping",
    "POST /api/v1/event-logs/{event_log_id}/repair-timestamps",
    "POST /api/v1/dashboards", "POST /api/v1/dashboards/from-template",
    "PUT /api/v1/dashboards/{dashboard_id}", "DELETE /api/v1/dashboards/{dashboard_id}",
    "POST /api/v1/alerts", "PUT /api/v1/alerts/{alert_id}", "DELETE /api/v1/alerts/{alert_id}",
    "POST /api/v1/connectors", "PUT /api/v1/connectors/{connector_id}",
    "DELETE /api/v1/connectors/{connector_id}", "POST /api/v1/connectors/{connector_id}/test",
    "POST /api/v1/connectors/{connector_id}/sync",
    "POST /api/v1/annotations", "POST /api/v1/annotations/{annotation_id}/replies",
    "POST /api/v1/annotations/{annotation_id}/resolve",
    "POST /api/v1/annotations/{annotation_id}/unresolve",
    "PATCH /api/v1/annotations/{annotation_id}/assign",
    "DELETE /api/v1/annotations/{annotation_id}",
    "POST /api/v1/ocel/upload", "POST /api/v1/ocel/{ocel_id}/flatten/{object_type}",
    "POST /api/v1/scheduled-reports", "PUT /api/v1/scheduled-reports/{report_id}",
    "DELETE /api/v1/scheduled-reports/{report_id}",
    "POST /api/v1/case-tags", "DELETE /api/v1/case-tags", "DELETE /api/v1/case-tags/{tag_id}",
    "POST /api/v1/kpis", "PUT /api/v1/kpis/{kpi_id}", "DELETE /api/v1/kpis/{kpi_id}",
    "POST /api/v1/kpis/{kpi_id}/compute",
    "POST /api/v1/versions/snapshot", "POST /api/v1/versions/restore/{version_id}",
    "POST /api/v1/etl", "PUT /api/v1/etl/{pipeline_id}", "DELETE /api/v1/etl/{pipeline_id}",
    "POST /api/v1/etl/{pipeline_id}/execute",
    "POST /api/v1/streaming/ingest/{event_log_id}",
    "POST /api/v1/initiatives", "PUT /api/v1/initiatives/{initiative_id}",
    "DELETE /api/v1/initiatives/{initiative_id}", "POST /api/v1/initiatives/{initiative_id}/measure",
    "POST /api/v1/action-rules", "PUT /api/v1/action-rules/{rule_id}",
    "DELETE /api/v1/action-rules/{rule_id}", "POST /api/v1/action-rules/{rule_id}/evaluate",
    "POST /api/v1/log-builder/upload-raw",
    "POST /api/v1/task-mining/recordings", "POST /api/v1/task-mining/recordings/{recording_id}/end",
    "POST /api/v1/task-mining/recordings/{recording_id}/events",
    "POST /api/v1/journeys", "PUT /api/v1/journeys/{journey_id}", "DELETE /api/v1/journeys/{journey_id}",
    "POST /api/v1/change-requests", "POST /api/v1/change-requests/{cr_id}/submit",
    "POST /api/v1/change-requests/{cr_id}/reject",
    "POST /api/v1/governance/entries", "PUT /api/v1/governance/entries/{entry_id}",
    "DELETE /api/v1/governance/entries/{entry_id}", "POST /api/v1/governance/entries/{entry_id}/promote",
    "POST /api/v1/governance/capabilities", "PUT /api/v1/governance/capabilities/{cap_id}",
    "DELETE /api/v1/governance/capabilities/{cap_id}",
    "POST /api/v1/governance/log-versions", "DELETE /api/v1/governance/log-versions/{version_id}",
    "POST /api/v1/tasks", "PATCH /api/v1/tasks/{task_id}", "DELETE /api/v1/tasks/{task_id}",
}

# Writes the analyst control can't complete in the SQLite test world, so the
# matrix can't tell compute from write by itself. Checked by reading the code.
UNVERIFIED = {
    "POST /api/v1/change-requests/{cr_id}/approve": "needs a submitted request; same check as reject",
    "POST /api/v1/scheduled-reports/{report_id}/send": "dispatches through the Postgres-only engine",
    "POST /api/v1/ocel/{ocel_id}/state-aware": "fails on the sample OCEL for every role",
    "POST /api/v1/log-builder/build": "needs a staging file from upload-raw",
    "POST /api/v1/log-builder/suggest-mapping": "compute only",
    "DELETE /api/v1/users/{user_id}/permanent": "admin only; fails on SQLite for every role",
}

WRITE_OPS = [op for op in operations() if op.method != "GET" and op.key not in SELF_SERVICE]


def _param(op):
    return pytest.param(op, id=op.key)


@pytest.mark.parametrize("op", [_param(op) for op in WRITE_OPS])
async def test_viewer_cannot_change_state(op):
    world = await get_world()
    req = build_request(op, owner_idmap(world), OVERRIDES.get(op.key))
    viewer = await call_fresh(world, "viewer", req)
    analyst = await call_fresh(world, "teammate", req)
    is_write = bool(analyst.changed) or op.key in NON_DB_WRITES
    write_results("roles", [{
        "op": op.key, "viewer": viewer.status, "viewer_changed": viewer.changed,
        "analyst": analyst.status, "analyst_changed": analyst.changed,
        "is_write": is_write, "finding": _X004 if op.key in VIEWER_WRITES else "",
    }])

    assert not viewer.changed, f"{op.key}: the viewer changed {viewer.changed} (status {viewer.status})"
    if is_write:
        assert viewer.status in DENIED, (
            f"{op.key}: the viewer got {viewer.status} on a write; expected 403")
        return
    if op.key in UNVERIFIED:
        return
    # A compute route: fine for a viewer. But if the analyst couldn't run it
    # either, the matrix learned nothing, so say so instead of passing quietly.
    assert 200 <= analyst.status < 300 or analyst.status in DENIED, (
        f"{op.key}: the analyst control got {analyst.status}; add an override or list it in UNVERIFIED")


def test_role_tables_name_real_routes():
    keys = {op.key for op in operations()}
    for table in (SELF_SERVICE, NON_DB_WRITES, VIEWER_WRITES, UNVERIFIED):
        stale = set(table) - keys
        assert not stale, f"entries for routes that no longer exist: {sorted(stale)}"


def test_write_guard_allowlist_matches_the_role_tables():
    """The guard's allowlist must name real routes, cover every self-service
    route, and never let a viewer through to a known write."""
    from app.api.write_guard import SELF_SERVICE as GUARD_SELF, VIEWER_ALLOWED

    keys = {op.key for op in operations()}
    # The Shopify webhook is hidden from the schema but still a real route.
    hidden = {"POST /api/v1/webhooks/shopify/{connector_id}"}
    stale = set(VIEWER_ALLOWED) - keys - hidden
    assert not stale, f"allowlist entries for routes that no longer exist: {sorted(stale)}"
    assert not set(VIEWER_ALLOWED) & VIEWER_WRITES, "a known write is on the viewer allowlist"
    assert not set(VIEWER_ALLOWED) & set(NON_DB_WRITES)
    missing = {k for k in SELF_SERVICE if k not in VIEWER_ALLOWED}
    assert not missing, f"self-service routes the guard would refuse a viewer: {sorted(missing)}"
    assert set(GUARD_SELF) <= SELF_SERVICE
