"""Per-operation settings for the security sweeps.

``OVERRIDES`` gives an operation a request the owner's control call accepts,
so a refusal for the outsider proves something. ``CONTROL`` names a different
control actor (admin for admin-only routes). ``FINDINGS`` maps an operation to
the finding id in docs/audits/2026-12-15/security.md that it demonstrates;
the sweep marks those xfail(strict). ``ACCEPTED`` lists operations whose
non-denied outcome was checked by hand and is correct, with the reason.

A route that is not in any table is still swept. If its outcome is anything
but ``denied`` the sweep fails and names the route, so a new route can't slip
in unreviewed.
"""

from __future__ import annotations

from tests.audit.security_harness import ACTIVITIES, CANARY

# ─── Requests the owner's control call accepts ────────────────────────────────

# run_id names a connector sync run elsewhere.
_DISCOVERY_RUN = {"path_key": {"run_id": "discovery_run_id"}}

OVERRIDES: dict[str, dict] = {
    "GET /api/v1/discovery/runs/{run_id}": _DISCOVERY_RUN,
    "POST /api/v1/discovery/runs/{run_id}/cancel": _DISCOVERY_RUN,
    "POST /api/v1/discovery/runs/{run_id}/refine": _DISCOVERY_RUN,
    "POST /api/v1/discovery/runs/{run_id}/again": _DISCOVERY_RUN,
    "POST /api/v1/discovery/runs/{run_id}/build": {**_DISCOVERY_RUN, "json": {"plan": {
        "name": "sweep", "tables": [{"table": "t", "case_id_column": "id",
                                     "events": [{"name": "Step", "time_column": "at"}]}]}}},
    "POST /api/v1/mining/compare": {"json": {
        "split_attribute": "region", "split_value_a": "north", "split_value_b": "south"}},
    "GET /api/v1/mining/export/{event_log_id}/csv": {"params": {"analysis": "variants"}},
    "GET /api/v1/mining/export/{event_log_id}/excel": {"params": {"analysis": "variants"}},
    "POST /api/v1/mining/four-eyes/{event_log_id}": {"json": {
        "activity1": ACTIVITIES[0], "activity2": ACTIVITIES[1]}},
    "POST /api/v1/dashboards/from-template": {"json": {"template_id": "process-overview"}},
    "POST /api/v1/dashboard-data/widget": {"json": {"kind": "kpi", "params": {"metric": "total_cases"}}},
    "POST /api/v1/alerts": {"json": {
        "name": "sweep alert", "metric": "case_count", "condition": "gt", "threshold": 1}},
    "PUT /api/v1/alerts/{alert_id}": {"json": {"name": "renamed"}},
    "POST /api/v1/connectors": {"json": {"connector_type": "api_endpoint",
                                         "config": {"url": "https://events.sweep.example.com/x"}}},
    "PUT /api/v1/connectors/{connector_id}": {"json": {"name": "renamed"}},
    # The setup flow on an unsaved config. connector_id (filled from the id
    # map) makes the route load that saved connector's secrets, so the
    # outsider pairing their own project with it must be refused.
    "POST /api/v1/connectors/test-config": {"json": {"connector_type": "api_endpoint", "config": {}}},
    "POST /api/v1/connectors/discover": {"json": {"connector_type": "api_endpoint", "config": {}}},
    "POST /api/v1/connectors/preview": {"json": {"connector_type": "api_endpoint", "config": {}}},
    "PATCH /api/v1/annotations/{annotation_id}/assign": {},
    "POST /api/v1/ocel/upload": {"files_ocel": True},
    "POST /api/v1/ocel/convert/{event_log_id}": {"json": {"object_type_columns": ["region"]}},
    "POST /api/v1/ocel/{ocel_id}/state-aware": {"params": {"state_column": "ocel:type"}},
    "PUT /api/v1/privacy/{project_id}": {"json_replace": {
        "anonymize_resources": False, "anonymize_case_ids": False, "masked_columns": [],
        "viewer_sees_raw": True, "analyst_sees_raw": True}},
    "POST /api/v1/etl": {"json": {"name": "sweep pipeline", "steps": []}},
    "POST /api/v1/initiatives": {"json": {"name": "sweep", "metric": "avg_case_duration",
                                          "baseline_value": 10, "target_value": 5}},
    "PUT /api/v1/initiatives/{initiative_id}": {"json": {"name": "renamed"}},
    "POST /api/v1/initiatives/measure-preview": {"json": {"metric": "avg_case_duration"}},
    "POST /api/v1/analytics/sql-sandbox": {"json": {"query": "SELECT * FROM log"}},
    "POST /api/v1/analytics/text-to-widget": {"json": {"question": "how many cases"}},
    "POST /api/v1/task-mining/recordings/{recording_id}/events": {"json": {"events": [{
        "timestamp": "2024-01-01T00:00:00Z", "application": "sweep", "action": "click",
        "window_title": "outsider was here"}]}},
    "PUT /api/v1/governance/entries/{entry_id}": {"json": {"name": "renamed by outsider"}},
    "POST /api/v1/governance/entries/{entry_id}/promote": {"json": {"to_status": "review"}},
    "POST /api/v1/governance/capabilities": {"json": {"name": "sweep capability"}},
    "PUT /api/v1/governance/capabilities/{cap_id}": {"json": {"name": "renamed by outsider"}},
    "POST /api/v1/governance/log-versions": {"json": {"name": "sweep version"}},
    "DELETE /api/v1/governance/log-versions/{version_id}": {"path_key": {"version_id": "log_version_id"}},
    "POST /api/v1/tasks": {"json": {"title": "sweep task"}},
    "PATCH /api/v1/tasks/{task_id}": {"json": {"title": "renamed"}},
    "POST /api/v1/ai/explain-variant": {"json": {"variant_activities": ACTIVITIES}},
    "POST /api/v1/competitive/whatif-bottleneck": {"json": {"activity": ACTIVITIES[1], "speedup_pct": 10}},
    "GET /api/v1/competitive/attribute-histogram/{event_log_id}": {"params": {"attribute": "region"}},
    "GET /api/v1/competitive/activity-treemap/{event_log_id}": {"params": {"activity": ACTIVITIES[0]}},
    "GET /api/v1/competitive/compliance-matrix/{event_log_id}": {"params": {"segment_by": "region"}},
    "POST /api/v1/competitive/bpmn-q": {"json": {"pattern": f"{ACTIVITIES[0]} -> {ACTIVITIES[1]}"}},
    "POST /api/v1/competitive/filter-expression": {"json": {"expression": "region == 'north'"}},
    "POST /api/v1/competitive/cohort-significance": {"json": {
        "cohort_a_cases": [f"{CANARY}-1"], "cohort_b_cases": [f"{CANARY}-2"]}},
    "GET /api/v1/log-builder/templates/{recipe_id}": {"path": {"recipe_id": "ecommerce_order_fulfillment"}},
    "POST /api/v1/kpis": {"json": {"name": "sweep kpi", "metric": "case_count"}},
    "PUT /api/v1/kpis/{kpi_id}": {"json": {"name": "renamed"}},
    "POST /api/v1/journeys": {"json": {"name": "sweep journey"}},
    "PUT /api/v1/journeys/{journey_id}": {"json": {"name": "renamed"}},
    "PUT /api/v1/scheduled-reports/{report_id}": {"json": {"name": "renamed"}},
    "POST /api/v1/scheduled-reports": {"json": {"name": "sweep report"}},
    "POST /api/v1/case-tags": {"json": {"tag": "sweep tag"}},
    "POST /api/v1/annotations": {"json": {"content": "sweep note"}},
    "POST /api/v1/annotations/{annotation_id}/replies": {"json": {"content": "outsider reply"}},
    "PUT /api/v1/projects/{project_id}": {"json": {"name": "renamed by outsider"}},
    "PUT /api/v1/dashboards/{dashboard_id}": {"json": {"name": "renamed by outsider"}},
    "POST /api/v1/dashboards": {"json": {"name": "sweep dashboard"}},
    "POST /api/v1/action-rules": {"json": {
        "name": "sweep rule", "condition": {"metric": "event_count", "operator": "gt", "value": 0},
        "action": {"type": "create_task", "params": {}}}},
    "PUT /api/v1/action-rules/{rule_id}": {"json": {"name": "renamed"}},
    "POST /api/v1/change-requests": {"json": {"entity_type": "dashboard", "title": "sweep"}},
    "POST /api/v1/versions/snapshot": {"json_replace": {"name": "outsider snapshot"}},
    "POST /api/v1/streaming/ingest/{event_log_id}": {"json_replace": {
        "case_id": "outsider-1", "activity": "Injected", "timestamp": "2024-02-01T00:00:00Z"}},
    "POST /api/v1/task-mining/cross-link": {"json": {"min_similarity": 0.1}},
    "POST /api/v1/task-mining/mine": {"json": {}},
    "POST /api/v1/scorecards/dp-benchmark": {"json": {"epsilon": 1.0}},
    "POST /api/v1/ai/chat": {"json": {"question": "summarise", "stream": False, "use_tools": False}},
    "POST /api/v1/ai/agent/run": {"json": {"instruction": "summarise"}},
    "POST /api/v1/compliance/timed-declare/{event_log_id}": {"json": {"constraints": []}},
    "POST /api/v1/action-rules/{rule_id}/evaluate": {"params": {"dry_run": "false"}},
    "DELETE /api/v1/case-tags": {"params": {"tag": f"{CANARY} tag"}},
    "PUT /api/v1/etl/{pipeline_id}": {"json": {"name": "renamed"}},
    "POST /api/v1/projects/import": {"json_replace": {"manifest": {
        "manifest_version": "1", "project": {"name": "imported"}}}},
}

# Admin-only routes: the owner (an analyst) is refused too, so the control call
# is made as admin to show the request itself is valid.
CONTROL: dict[str, str] = {}
for _k in (
    "GET /api/v1/users", "DELETE /api/v1/users/{user_id}", "PUT /api/v1/users/{user_id}/role",
    "PUT /api/v1/users/{user_id}/status", "DELETE /api/v1/users/{user_id}/permanent",
    "GET /api/v1/audit-logs", "PUT /api/v1/teams/{team_id}", "DELETE /api/v1/teams/{team_id}",
    "POST /api/v1/teams/{team_id}/members", "DELETE /api/v1/teams/{team_id}/members/{user_id}",
    "GET /api/v1/usage", "PUT /api/v1/privacy/{project_id}", "GET /api/v1/users/{user_id}",
    "PUT /api/v1/users/{user_id}",
    "POST /api/v1/users/invite", "POST /api/v1/users/{user_id}/invite",
    "POST /api/v1/users/{user_id}/reset-link",
):
    CONTROL[_k] = "admin"
