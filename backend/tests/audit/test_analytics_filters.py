"""Filters: each ProcessFilter field changes results the way it should.

Only three REST paths accept a ProcessFilter: POST /mining/discover (the
process map), POST /dashboard-data/widget (dashboards, shared links, the
dashboard report email) and the MCP get_dashboard tool. Every other analytic
endpoint has no filter parameter (finding A-007). These tests go through the
first two.
"""

from __future__ import annotations

import pytest

from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

DAY = 86400.0


async def kpi(audit, log_id, metric, filters=None, **params):
    body = {"event_log_id": log_id, "kind": "kpi", "params": {"metric": metric, **params}, "filters": filters}
    r = await audit.post("/dashboard-data/widget", body)
    return r["data"]["value"], r["filtered_cases"]


async def map_edges(audit, log_id, filters=None):
    r = await audit.post("/mining/discover", {"event_log_id": log_id, "algorithm": "dfg", "filters": filters})
    label = {n["id"]: n["label"] for n in r["nodes"]}
    return {(label[e["source"]], label[e["target"]]): e["frequency"] for e in r["edges"]}, r


@pytest.fixture
async def sla(audit):
    df, exp = syn.sla_log()
    return await audit.add_log(df, name="sla.csv"), df, exp


# ─── Dates ───────────────────────────────────────────────────────────────────

# sla_log: case cNN starts on 2024-01-01 + 3*NN days and lasts NN days.
# Events inside [2024-01-10, 2024-01-25]: c03 Open (01-10), c03 Close (01-13),
# c04 Open (01-13), c04 Close (01-17), c05 Open (01-16), c05 Close (01-21),
# c06 Open (01-19), c07 Open (01-22). c06 Close and c08 Open fall at 01-25 08:00, after the end.
AWARE = {"time_start": "2024-01-10T00:00:00Z", "time_end": "2024-01-25T00:00:00Z"}
NAIVE = {"time_start": "2024-01-10T00:00:00", "time_end": "2024-01-25T00:00:00"}


@pytest.mark.asyncio
async def test_date_filter_with_utc_offset_keeps_events_in_range(audit, sla):
    log_id, df, _ = sla
    events, cases = await kpi(audit, log_id, "total_events", AWARE)
    assert (events, cases) == (8, 5)


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="A-002: date filters without a UTC offset (what the UI sends) are silently ignored")
async def test_date_filter_as_the_ui_sends_it(audit, sla):
    """The dashboard date picker sends ``YYYY-MM-DDT00:00:00`` and the map's
    datetime-local inputs send ``YYYY-MM-DDTHH:MM``, both without an offset.
    _apply_filters compares them with a UTC column inside try/except: pass,
    so the comparison raises and the filter is dropped."""
    log_id, _df, _ = sla
    events, cases = await kpi(audit, log_id, "total_events", NAIVE)
    assert (events, cases) == (8, 5)
    edges, _ = await map_edges(audit, log_id, {"time_start": "2024-01-10T00:00", "time_end": "2024-01-25T00:00"})
    assert sum(edges.values()) == 3  # c03, c04 and c05 have both events in range


@pytest.mark.asyncio
async def test_date_filter_trims_events_not_cases(audit, sla):
    """Documents the semantics: a case that straddles the range keeps only
    its in-range events, so its duration shrinks and its start activity can
    change. Nothing in the UI says this (finding A-008)."""
    log_id, _df, _ = sla
    durations = await audit.post("/dashboard-data/widget", {
        "event_log_id": log_id, "kind": "cases", "params": {"limit": 20}, "filters": AWARE})
    by_case = {c["case_id"]: c for c in durations["data"]["items"]}
    assert by_case["c06"]["duration"] == 0  # c06 lasts 6 days, only its Open is in range
    assert by_case["c06"]["events"] == 1


# ─── Duration, activities, edges, attributes ─────────────────────────────────


@pytest.mark.asyncio
async def test_duration_filter_is_inclusive_and_case_level(audit, sla):
    log_id, _df, _ = sla
    n, filtered = await kpi(audit, log_id, "total_cases", {"duration_min": 5 * DAY})
    assert n == filtered == 6  # 5..10 days
    n, _ = await kpi(audit, log_id, "total_cases", {"duration_min": 5 * DAY, "duration_max": 7 * DAY})
    assert n == 3  # 5, 6, 7


@pytest.mark.asyncio
async def test_activity_include_means_all_and_exclude_means_any(audit):
    df, _ = syn.rework_log()
    log_id = await audit.add_log(df, name="rework.csv")
    assert (await kpi(audit, log_id, "total_cases", {"activities_include": ["Register", "Approve"]}))[0] == 20
    assert (await kpi(audit, log_id, "total_cases", {"activities_include": ["Register", "Nope"]}))[0] == 0
    assert (await kpi(audit, log_id, "total_cases", {"activities_exclude": ["Approve", "Nope"]}))[0] == 0


@pytest.mark.asyncio
async def test_required_and_forbidden_edges(audit):
    df, exp = syn.rework_log()
    log_id = await audit.add_log(df, name="rework.csv")
    n, _ = await kpi(audit, log_id, "total_cases", {"required_edges": [["Check", "Check"]]})
    assert n == exp["rework_cases"]
    n, _ = await kpi(audit, log_id, "total_cases", {"forbidden_edges": [["Check", "Check"]]})
    assert n == exp["n_cases"] - exp["rework_cases"]


@pytest.mark.asyncio
async def test_start_and_end_activity_filters(audit):
    df, _ = syn.drift_log()
    log_id = await audit.add_log(df, name="drift.csv")
    n, _ = await kpi(audit, log_id, "total_cases", {"start_activities": ["A"], "end_activities": ["C"]})
    assert n == 240
    edges, _ = await map_edges(audit, log_id, {"activities_include": ["X"]})
    assert set(edges) == {("A", "X"), ("X", "Y"), ("Y", "C")}


@pytest.mark.asyncio
async def test_attribute_filter_on_a_case_attribute_set_on_the_first_event_only(audit):
    """Like sepsis 'diagnose': the value is on the first row of each case.
    The filter must keep whole cases, not just the rows that carry it."""
    df, _ = syn.bottleneck_log(10)
    df["segment"] = ""
    first = df.groupby("case").head(1).index
    df.loc[first, "segment"] = ["gold" if i < 4 else "basic" for i in range(10)]
    log_id = await audit.add_log(df, name="segments.csv")
    n, _ = await kpi(audit, log_id, "total_events", {"attributes": [{"column": "segment", "values": ["gold"]}]})
    assert n == 16  # 4 whole cases x 4 events
    n, _ = await kpi(audit, log_id, "total_cases",
                     {"attributes": [{"column": "segment", "values": ["gold"], "exclude": True}]})
    assert n == 6


@pytest.mark.asyncio
async def test_variant_filter_matches_the_variant_widget_index(audit):
    df, _ = syn.drift_log()
    log_id = await audit.add_log(df, name="drift.csv")
    v = await audit.post("/dashboard-data/widget", {"event_log_id": log_id, "kind": "variants", "params": {"limit": 5}})
    items = v["data"]["items"]
    for item in items:
        n, _ = await kpi(audit, log_id, "total_cases", {"variants": [item["index"]]})
        assert n == item["count"]


# ─── Filtered to zero ────────────────────────────────────────────────────────

ZERO = {"activities_include": ["no such activity"]}
WIDGET_KINDS = [
    ("kpi", {"metric": "avg_case_duration"}),
    ("kpi", {"metric": "total_cost"}),
    ("trend", {"metric": "median_cycle_time"}),
    ("activity_frequency", None),
    ("resource_workload", None),
    ("case_duration_histogram", None),
    ("rework", None),
    ("bottlenecks", None),
    ("variants", None),
    ("cases", None),
    ("conformance", None),
    ("process_map", None),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,params", WIDGET_KINDS, ids=[f"{k}-{(p or {}).get('metric', '')}" for k, p in WIDGET_KINDS])
async def test_every_widget_kind_handles_zero_cases(audit, kind, params):
    df, _ = syn.cost_log()
    log_id = await audit.add_log(df, name="cost.csv", cost="cost")
    r = await audit.post("/dashboard-data/widget", {"event_log_id": log_id, "kind": kind, "params": params, "filters": ZERO})
    assert r["filtered_cases"] == 0 and r["total_cases"] == 4
    assert r["time_range"] is None


@pytest.mark.asyncio
async def test_process_map_filtered_to_zero_cases(audit):
    df, _ = syn.cost_log()
    log_id = await audit.add_log(df, name="cost.csv", cost="cost")
    r = await audit.raw("POST", "/mining/discover", {"event_log_id": log_id, "algorithm": "dfg", "filters": ZERO})
    assert r.status_code in (200, 400, 422), r.text[:300]
    if r.status_code == 200:
        assert r.json()["nodes"] == [] and r.json()["edges"] == []
    else:
        assert "case" in r.json()["detail"].lower() or "filter" in r.json()["detail"].lower()


@pytest.mark.asyncio
@pytest.mark.parametrize("algorithm", ["alpha", "heuristic", "inductive"])
async def test_model_discovery_filtered_to_zero_cases(audit, algorithm):
    df, _ = syn.cost_log()
    log_id = await audit.add_log(df, name="cost.csv", cost="cost")
    r = await audit.raw("POST", "/mining/discover", {"event_log_id": log_id, "algorithm": algorithm, "filters": ZERO})
    assert r.status_code < 500, r.text[:300]


@pytest.mark.asyncio
async def test_kpi_values_on_zero_cases_are_empty_not_zero(audit):
    """A rate over zero cases is unknown, not 0%. Counts are 0."""
    df, _ = syn.cost_log()
    log_id = await audit.add_log(df, name="cost.csv", cost="cost")
    assert (await kpi(audit, log_id, "total_cases", ZERO))[0] == 0
    assert (await kpi(audit, log_id, "avg_case_duration", ZERO))[0] is None
    assert (await kpi(audit, log_id, "rework_rate", ZERO))[0] is None


# ─── Filtered results agree with a pandas reference ──────────────────────────


@pytest.mark.asyncio
async def test_filtered_map_matches_reference_dfg(audit):
    df, _ = syn.rework_log()
    log_id = await audit.add_log(df, name="rework.csv")
    keep = df[df["case"].isin([f"c{i:03d}" for i in range(5)])]
    edges, _ = await map_edges(audit, log_id, {"required_edges": [["Check", "Check"]]})
    assert edges == dict(ref.dfg(keep))
