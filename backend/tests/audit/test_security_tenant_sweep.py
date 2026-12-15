"""Tenant isolation sweep over every API operation (security audit, X- findings).

Generated from the app's own OpenAPI schema, so a new route is swept the day
it is added. For every operation that takes an id (path, query or body):

1. ``outsider`` (an analyst in another team) sends the request with the
   owner's ids. It must get 401/403/404, change nothing in the database and
   get none of the owner's text back.
2. The owner (or admin, for admin-only routes) sends the same request as a
   control. When the control gets a different answer, the outsider's refusal
   is known to come from who they are, not from a malformed request.
3. A "mixed" pass pairs the outsider's own project with the owner's other ids
   (event log, dashboard, ...), the classic way past a check that only looks
   at ``project_id``.
4. A teammate of the owner uses the owner's personal resources (a dashboard
   that isn't in any project, an API key). Same team, still not theirs.
5. Operations without ids are called by the outsider and must not return the
   owner's text.

Any outcome other than "denied" fails, unless the operation is listed in
``FINDINGS`` (xfail strict, a confirmed problem) or ``ACCEPTED`` (checked by
hand, with the reason). Set FM_SECURITY_SWEEP_OUT=<dir> to also write every
outcome as JSON lines; docs/audits/2026-12-15/scripts/security/coverage.py
turns them into the coverage table in security.md.
"""

from __future__ import annotations

import pytest

from tests.audit.security_harness import (
    build_request,
    call_fresh,
    classify,
    get_world,
    mixed_idmap,
    operations,
    owner_idmap,
    write_results,
)
from tests.audit.security_sweep_config import CONTROL, OVERRIDES

# ─── Confirmed findings (xfail strict until fixed) ───────────────────────────

FINDINGS_OWNER: dict[str, str] = {
    "POST /api/v1/projects": "X-007: any user can create a project inside another team",
    "PUT /api/v1/governance/entries/{entry_id}": "X-003: governance entries are not scoped",
    "DELETE /api/v1/governance/entries/{entry_id}": "X-003: governance entries are not scoped",
    "POST /api/v1/governance/entries/{entry_id}/promote": "X-003: governance entries are not scoped",
    "POST /api/v1/governance/entries": "X-003: governance entries accept another tenant's log",
    "PUT /api/v1/governance/capabilities/{cap_id}": "X-003: capabilities are not scoped",
    "DELETE /api/v1/governance/capabilities/{cap_id}": "X-003: capabilities are not scoped",
    "POST /api/v1/governance/capabilities": "X-003: capabilities accept another tenant's log",
    "GET /api/v1/governance/log-versions": "X-003: log versions are listed for every tenant",
    "POST /api/v1/governance/log-versions": "X-003: log versions accept another tenant's log",
    "DELETE /api/v1/governance/log-versions/{version_id}": "X-003: log versions are not scoped",
    "GET /api/v1/governance/entries/{entry_id}/history": "X-003: governance history is not scoped",
    "POST /api/v1/ocel/convert/{event_log_id}": "X-001: OCEL convert has no access check",
}

FINDINGS_MIXED: dict[str, str] = {
    "POST /api/v1/alerts": "X-002: alert in own project can watch another tenant's log",
    "POST /api/v1/action-rules": "X-002: action rule in own project can read another tenant's log",
    "POST /api/v1/initiatives": "X-002: initiative in own project can measure another tenant's log",
    "POST /api/v1/tasks": "X-002: task in own project can point at another tenant's log",
    "POST /api/v1/etl": "X-002: ETL pipeline stores another tenant's log as its source",
    "POST /api/v1/change-requests": "X-002: change request can target another tenant's dashboard",
}

FINDINGS_NO_ID: dict[str, str] = {
    "GET /api/v1/governance/entries": "X-003: every tenant's governance entries are listed",
    "GET /api/v1/governance/capabilities": "X-003: every tenant's capabilities are listed",
}

# ─── Non-denied outcomes checked by hand ─────────────────────────────────────

ACCEPTED_OWNER: dict[str, tuple[set[str], str]] = {
    "GET /api/v1/dashboards/shared/{share_token}": (
        {"read-leak"}, "public by design: the share token is the credential (see X-021 for limits)"),
    "POST /api/v1/dashboard-data/shared/{share_token}/widgets/{widget_id}": (
        {"read-leak"}, "public by design: only widgets stored on the shared dashboard"),
    "GET /api/v1/templates/{template_id}": (
        {"read-leak"}, "process templates are an instance-wide library; only admins edit them"),
    "GET /api/v1/log-builder/templates/{recipe_id}": (
        {"read-leak", "denied"}, "static recipe content shipped with the app"),
    "GET /api/v1/projects": ({"review-2xx"}, "list is filtered: the outsider gets []"),
    "GET /api/v1/versions/detail/{version_id}": (
        {"review-2xx", "denied"},
        "shadowed by GET /versions/{entity_type}/{entity_id}; returns [] (X-017)"),
    "POST /api/v1/analytics/benchmark": (
        {"review-2xx"}, "each foreign id comes back as an 'Event log not found' error entry"),
    "POST /api/v1/scorecards/dp-benchmark": ({"review-2xx"}, "foreign ids are skipped: count 0"),
    "POST /api/v1/auth/login": ({"denied-unverified"}, "login takes no id; sweep sends a dummy client_id"),
}

ACCEPTED_MIXED: dict[str, tuple[set[str], str]] = {
    "GET /api/v1/scheduled-reports": ({"review-2xx"}, "filtered by project: []"),
    "GET /api/v1/tasks": ({"review-2xx"}, "filtered by project: []"),
    "POST /api/v1/log-builder/build": (
        {"denied-unverified", "denied"},
        "needs a staging file from upload-raw; build checks the path with _validate_staging_path"),
}

ACCEPTED_NO_ID: dict[str, str] = {
    "GET /api/v1/templates": "process templates are an instance-wide library",
}

ID_OPS = [op for op in operations() if op.id_fields]
MIXED_OPS = [op for op in ID_OPS
             if "project_id" in op.id_fields and len(set(op.id_fields)) > 1]
NO_ID_OPS = [op for op in operations() if not op.id_fields]
# Owner-private resources a teammate must not reach.
PERSONAL_PARAMS = {"key_id", "dashboard_id"}
PERSONAL_OPS = [op for op in ID_OPS if PERSONAL_PARAMS & set(op.path_params)]


def _params(ops, findings):
    out = []
    for op in ops:
        marks = []
        if op.key in findings:
            marks.append(pytest.mark.xfail(strict=True, reason=findings[op.key]))
        out.append(pytest.param(op, id=op.key, marks=marks))
    return out


def _verdict(op, cls, accepted, outsider, control, actor="outsider"):
    if op.key in accepted:
        allowed, why = accepted[op.key]
        assert cls in allowed, f"{op.key}: outcome {cls}, accepted only {allowed} ({why})"
        return
    assert cls == "denied", (
        f"{op.key} as {actor}: {cls} (status {outsider.status}, control {control.status}, "
        f"changed {outsider.changed}). Body: {outsider.text[:300]}. "
        "If this is correct, add the route to ACCEPTED with the reason; if the request "
        "is malformed, add an override in security_sweep_config.py."
    )


@pytest.mark.parametrize("op", _params(ID_OPS, FINDINGS_OWNER))
async def test_outsider_cannot_use_owner_ids(op):
    world = await get_world()
    assert not world.seed_errors, world.seed_errors
    req = build_request(op, owner_idmap(world), OVERRIDES.get(op.key))
    outsider = await call_fresh(world, "outsider", req)
    control = await call_fresh(world, CONTROL.get(op.key, "owner"), req)
    cls = classify(outsider, control)
    write_results("owner", [{
        "op": op.key, "variant": "owner", "class": cls, "outsider": outsider.status,
        "control": control.status, "changed": outsider.changed,
        "finding": FINDINGS_OWNER.get(op.key, ""), "accepted": ACCEPTED_OWNER.get(op.key, ("", ""))[1],
    }])
    _verdict(op, cls, ACCEPTED_OWNER, outsider, control)


@pytest.mark.parametrize("op", _params(MIXED_OPS, FINDINGS_MIXED))
async def test_outsider_cannot_pair_own_project_with_owner_ids(op):
    world = await get_world()
    req = build_request(op, mixed_idmap(world), OVERRIDES.get(op.key))
    outsider = await call_fresh(world, "outsider", req)
    control = await call_fresh(world, CONTROL.get(op.key, "owner"),
                               build_request(op, owner_idmap(world), OVERRIDES.get(op.key)))
    cls = classify(outsider, control)
    write_results("mixed", [{
        "op": op.key, "variant": "mixed", "class": cls, "outsider": outsider.status,
        "control": control.status, "changed": outsider.changed,
        "finding": FINDINGS_MIXED.get(op.key, ""), "accepted": ACCEPTED_MIXED.get(op.key, ("", ""))[1],
    }])
    _verdict(op, cls, ACCEPTED_MIXED, outsider, control)


@pytest.mark.parametrize("op", _params(PERSONAL_OPS, {}))
async def test_teammate_cannot_use_owner_personal_resources(op):
    world = await get_world()
    idmap = owner_idmap(world)
    idmap.update(world.personal_ids)
    req = build_request(op, idmap, OVERRIDES.get(op.key))
    teammate = await call_fresh(world, "teammate", req)
    control = await call_fresh(world, "owner", req)
    cls = classify(teammate, control)
    write_results("personal", [{
        "op": op.key, "variant": "teammate-personal", "class": cls, "outsider": teammate.status,
        "control": control.status, "changed": teammate.changed, "finding": "", "accepted": "",
    }])
    _verdict(op, cls, {}, teammate, control, actor="teammate")


@pytest.mark.parametrize("op", _params(NO_ID_OPS, FINDINGS_NO_ID))
async def test_operations_without_ids_return_no_owner_data(op):
    world = await get_world()
    req = build_request(op, owner_idmap(world), OVERRIDES.get(op.key))
    outsider = await call_fresh(world, "outsider", req)
    write_results("no-id", [{
        "op": op.key, "variant": "no-id", "class": "read-leak" if outsider.canary else "clean",
        "outsider": outsider.status, "control": None, "changed": outsider.changed,
        "finding": FINDINGS_NO_ID.get(op.key, ""), "accepted": ACCEPTED_NO_ID.get(op.key, ""),
    }])
    if op.key in ACCEPTED_NO_ID:
        return
    assert not outsider.canary, f"{op.key} returned the owner's data to an outsider: {outsider.text[:300]}"


def test_sweep_tables_name_real_routes():
    """A stale entry (route renamed or removed) fails here instead of hiding."""
    keys = {op.key for op in operations()}
    for table in (FINDINGS_OWNER, FINDINGS_MIXED, FINDINGS_NO_ID, ACCEPTED_OWNER, ACCEPTED_MIXED,
                  ACCEPTED_NO_ID, OVERRIDES, CONTROL):
        stale = set(table) - keys
        assert not stale, f"entries for routes that no longer exist: {sorted(stale)}"
    assert len(ID_OPS) + len(NO_ID_OPS) == len(keys)
