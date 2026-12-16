"""Filters do what the chips say (wave 2 fixes for A-002, A-004, A-006, A-007, A-008).

Planted answers come from ``ground_truth.synthetic.sla_log``: case cNN (N = 1..10)
opens at 2024-01-01 08:00 + 3N days and closes N days later.

For the range [2024-01-14, 2024-01-25]:

- c04 (01-13 08:00 to 01-17 08:00) overlaps it and ends in it,
- c05 (01-16 to 01-21) lies inside it,
- c06 (01-19 to 01-25 08:00) starts in it and ends after it,
- c07 (01-22 to 01-29) starts in it,
- c03 ends at 01-13 and c08 starts at 01-25 08:00, so neither touches it.
"""

from __future__ import annotations

import json

import pandas as pd
import pytest

from app.api._mining_deps import _apply_filters
from app.schemas.discovery import ProcessFilter
from app.services.dashboard_metrics import ranked_variants
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.variant_analysis import VariantAnalysisService, _rank
from tests.audit.ground_truth import synthetic as syn

RANGE = {"time_start": "2024-01-14T00:00", "time_end": "2024-01-25T00:00"}


async def kpi(audit, log_id, metric, filters=None):
    body = {"event_log_id": log_id, "kind": "kpi", "params": {"metric": metric}, "filters": filters}
    r = await audit.post("/dashboard-data/widget", body)
    return r["data"]["value"], r["filtered_cases"]


async def case_ids(audit, log_id, filters):
    r = await audit.post("/dashboard-data/widget", {
        "event_log_id": log_id, "kind": "cases", "params": {"limit": 50}, "filters": filters})
    return sorted(c["case_id"] for c in r["data"]["items"])


@pytest.fixture
async def sla(audit):
    df, exp = syn.sla_log()
    return await audit.add_log(df, name="sla.csv"), df, exp


# ─── Time modes (A-008) ──────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,expected", [
    ("intersecting", ["c04", "c05", "c06", "c07"]),
    ("started", ["c05", "c06", "c07"]),
    ("completed", ["c04", "c05"]),
    ("contained", ["c05"]),
])
async def test_case_level_time_modes_keep_whole_cases(audit, sla, mode, expected):
    log_id, _df, _ = sla
    filters = {**RANGE, "time_mode": mode}
    assert await case_ids(audit, log_id, filters) == expected
    events, cases = await kpi(audit, log_id, "total_events", filters)
    assert (events, cases) == (2 * len(expected), len(expected))  # every case keeps both events


@pytest.mark.asyncio
async def test_trim_is_the_default_and_cuts_cases_short(audit, sla):
    """Without a mode the range keeps the events inside it (the documented
    API default, also what the MCP tools promise)."""
    log_id, _df, _ = sla
    explicit = await kpi(audit, log_id, "total_events", {**RANGE, "time_mode": "trim"})
    default = await kpi(audit, log_id, "total_events", RANGE)
    # c04 Close, c05 Open and Close, c06 Open, c07 Open
    assert explicit == default == (5, 4)


@pytest.mark.asyncio
async def test_unparseable_time_bound_is_rejected(audit, sla):
    log_id, _df, _ = sla
    r = await audit.raw("POST", "/mining/discover", {
        "event_log_id": log_id, "algorithm": "dfg", "filters": {"time_start": "last tuesday"}})
    assert r.status_code == 422, r.text


def test_naive_bound_on_a_naive_column_and_aware_bound_on_a_naive_column():
    """Some loaders keep naive timestamps. Both kinds of bound still apply."""
    df = pd.DataFrame({
        CASE_COL: ["1", "1", "2", "2"],
        ACTIVITY_COL: ["a", "b", "a", "b"],
        TIMESTAMP_COL: pd.to_datetime(["2019-01-01", "2019-01-02", "2021-01-01", "2021-01-02"]),
    })
    assert len(_apply_filters(df, ProcessFilter(time_start="2020-01-01"))) == 2
    assert len(_apply_filters(df, ProcessFilter(time_start="2020-01-01T00:00:00+02:00"))) == 2
    assert len(_apply_filters(df, ProcessFilter(time_end="2020-01-01", time_mode="intersecting"))) == 2


# ─── Chip kinds that used to have no ProcessFilter field (A-007) ─────────────


@pytest.mark.asyncio
async def test_variant_paths_keep_cases_with_exactly_that_sequence(audit):
    df, _ = syn.drift_log()
    log_id = await audit.add_log(df, name="drift.csv")
    n, _ = await kpi(audit, log_id, "total_cases", {"variant_paths": [["A", "X", "Y", "C"]]})
    assert n == 120
    n, _ = await kpi(audit, log_id, "total_cases", {"variant_paths": [["A", "X"]]})
    assert n == 0  # a prefix is not the variant


@pytest.mark.asyncio
async def test_case_ids_resources_ranges_and_expressions(audit):
    rows = []
    for i, (who, amount) in enumerate([("ann", 10), ("bob", 50), ("ann", 90), ("cy", 200)]):
        rows += [
            {"case": f"k{i}", "activity": "Start", "timestamp": f"2024-01-0{i + 1}T08:00:00Z",
             "resource": who, "amount": amount},
            {"case": f"k{i}", "activity": "End", "timestamp": f"2024-01-0{i + 1}T0{9 + 0}:00:00Z",
             "resource": "sys", "amount": ""},
        ]
    rows[-1]["timestamp"] = "2024-01-09T08:00:00Z"  # k3 lasts 5 days
    log_id = await audit.add_log(pd.DataFrame(rows), name="mixed.csv")

    assert await case_ids(audit, log_id, {"case_ids": ["k1", "k3", "nope"]}) == ["k1", "k3"]
    assert await case_ids(audit, log_id, {"resources": ["ann"]}) == ["k0", "k2"]
    assert await case_ids(audit, log_id, {"attribute_ranges": [{"column": "amount", "min": 40, "max": 100}]}) == ["k1", "k2"]
    assert await case_ids(audit, log_id, {"expressions": ["case.duration > 1d"]}) == ["k3"]
    # A column the log doesn't have matches nothing instead of being ignored.
    assert await case_ids(audit, log_id, {"attributes": [{"column": "nope", "values": ["x"]}]}) == []


# ─── One variant ranking (A-006) ─────────────────────────────────────────────


def _frame(traces: dict[str, list[str]]) -> pd.DataFrame:
    rows = []
    for c, acts in traces.items():
        for i, a in enumerate(acts):
            rows.append({CASE_COL: c, ACTIVITY_COL: a, TIMESTAMP_COL: pd.Timestamp("2024-01-01", tz="UTC") + pd.Timedelta(hours=i)})
    return pd.DataFrame(rows)


def test_ties_rank_by_activity_sequence_not_by_joined_string():
    """("A", "B") sorts before ("A B", "C") as a sequence, although the joined
    string "A B → C" sorts before "A → B". Both surfaces use the sequence."""
    df = _frame({"1": ["A B", "C"], "2": ["A", "B"], "3": ["Z"], "4": ["Z"]})
    _variants, rows = ranked_variants(df)
    assert [r[2] for r in rows] == [("Z",), ("A", "B"), ("A B", "C")]
    rest = VariantAnalysisService().analyze_variants(df)["variants"]
    assert [tuple(v["activities"]) for v in rest] == [r[2] for r in rows]
    assert [v["id"] for v in rest] == [1, 2, 3]


def test_rust_output_is_reranked_with_the_same_key():
    """The Rust path sorts by frequency only, unstably. The service re-ranks it."""
    shuffled = [
        {"activities": ["B"], "frequency": 2},
        {"activities": ["C"], "frequency": 5},
        {"activities": ["A"], "frequency": 2},
    ]
    assert [v["activities"] for v in _rank(shuffled)] == [["C"], ["A"], ["B"]]


# ─── GET filters parameter (A-007) ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_bad_filters_parameter_is_a_400(audit, sla):
    log_id, _df, _ = sla
    r = await audit.raw("GET", f"/mining/statistics/{log_id}", filters="{not json")
    assert r.status_code == 400
    r = await audit.raw("GET", f"/mining/statistics/{log_id}", filters=json.dumps({"time_start": "soon"}))
    assert r.status_code == 400


# Every filtered GET must give the same answer as the same endpoint on a log
# that only holds the matching cases. drift_log: 120 cases A -> B -> C, then
# 120 cases A -> X -> Y -> C. The filter keeps the second group.
FILTERED_ENDPOINTS = [
    "/mining/statistics/{id}",
    "/mining/summary/{id}",
    "/mining/variants/{id}",
    "/mining/variant-count/{id}",
    "/mining/bottlenecks/{id}",
    "/mining/rework/{id}",
    "/mining/cases/{id}",
    "/mining/temporal-profile/{id}",
    "/mining/performance-dfg/{id}",
    "/mining/efg/{id}",
    "/mining/dotted-chart/{id}",
    "/mining/social-network/{id}",
    "/mining/timeline/{id}",
    "/mining/performance-spectrum/{id}",
    "/mining/log-skeleton/{id}",
    "/mining/declare/{id}",
    "/mining/root-cause/{id}",
    "/mining/queue-mining/{id}",
    "/mining/batches/{id}",
    "/mining/case-overlap/{id}",
    "/mining/sna/{id}",
    "/mining/activity-detail/{id}/X",
    "/mining/edges/{id}?source=X&target=Y",
    "/mining/insights/{id}",
]


# On drift_log these give the same answer with or without the filter (one
# resource, no batches, no root-cause factors, X only occurs in kept cases).
SAME_ON_BOTH_GROUPS = {"root-cause", "batches", "sna", "social-network", "activity-detail", "edges"}


@pytest.fixture
async def drift_pair(audit):
    df, _ = syn.drift_log()
    full = await audit.add_log(df, name="drift.csv")
    keep = df[df["case"].isin(df.loc[df["activity"] == "X", "case"])]
    subset = await audit.add_log(keep.reset_index(drop=True), name="drift_x.csv")
    return full, subset


def _strip_ids(body, ids):
    text = json.dumps(body, sort_keys=True, default=str)
    for i in ids:
        text = text.replace(i, "<log>")
    return text


@pytest.mark.asyncio
@pytest.mark.parametrize("path", FILTERED_ENDPOINTS)
async def test_filtered_endpoint_equals_the_endpoint_on_the_matching_cases(audit, drift_pair, path):
    full, subset = drift_pair
    route, _, query = path.partition("?")
    params = dict(p.split("=") for p in query.split("&")) if query else {}
    filters = json.dumps({"activities_include": ["X"]})
    filtered = await audit.get(route.format(id=full), filters=filters, **params)
    expected = await audit.get(route.format(id=subset), **params)
    unfiltered = await audit.get(route.format(id=full), **params)
    assert _strip_ids(filtered, [full]) == _strip_ids(expected, [subset])
    if route.split("/")[2] in SAME_ON_BOTH_GROUPS:
        return
    assert _strip_ids(filtered, [full]) != _strip_ids(unfiltered, [full])


@pytest.mark.asyncio
async def test_filters_change_the_cache_key(audit, drift_pair):
    full, _ = drift_pair
    before = await audit.get(f"/mining/statistics/{full}")
    filtered = await audit.get(f"/mining/statistics/{full}", filters=json.dumps({"activities_include": ["X"]}))
    after = await audit.get(f"/mining/statistics/{full}")
    assert before == after and before["total_cases"] == 240 and filtered["total_cases"] == 120


@pytest.mark.asyncio
async def test_analysis_filtered_to_zero_cases_says_so(audit, drift_pair):
    full, _ = drift_pair
    r = await audit.raw("GET", f"/mining/statistics/{full}", filters=json.dumps({"activities_include": ["nope"]}))
    assert r.status_code == 422
    assert r.json()["detail"].startswith("No cases match the active filters")


@pytest.mark.asyncio
async def test_csv_export_follows_the_filter(audit, drift_pair):
    full, _ = drift_pair
    r = await audit.raw("GET", f"/mining/export/{full}/csv", analysis="cases",
                        filters=json.dumps({"activities_include": ["X"]}))
    assert r.status_code == 200
    assert r.text.count("\n") - 1 == 120


# ─── Exports, truncation and node ids (A-209, A-216, A-107) ──────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("analysis", ["statistics", "insights", "features", "variants"])
async def test_excel_export_takes_the_same_analyses_as_csv(audit, analysis):
    lid = await audit.add_running_example()
    for fmt in ("csv", "excel"):
        r = await audit.raw("GET", f"/mining/export/{lid}/{fmt}", analysis=analysis)
        assert r.status_code == 200, (fmt, r.text[:200])


@pytest.mark.asyncio
async def test_truncated_views_span_the_whole_log(audit):
    from tests.audit.ground_truth import performance as perf

    df, exp = perf.many_cases_log(2600)  # 10,400 events
    lid = await audit.add_log(df, name="big.csv")
    first, last = pd.to_datetime(df["timestamp"], utc=True).min(), pd.to_datetime(df["timestamp"], utc=True).max()
    span = last - first

    dots = await audit.get(f"/mining/dotted-chart/{lid}")
    assert dots["truncated"] and dots["total_events"] == exp["n_events"] and len(dots["events"]) <= 10_000
    shown = pd.to_datetime([e["timestamp"] for e in dots["events"]], utc=True)
    assert shown.max() - shown.min() > 0.9 * span  # a spread sample, not the first 10,000 events

    spec = await audit.get(f"/mining/performance-spectrum/{lid}")
    assert spec["truncated"] and spec["total_cases"] == exp["n_cases"] and len(spec["cases"]) == 100
    starts = pd.to_datetime([c["events"][0]["timestamp"] for c in spec["cases"]], utc=True)
    assert starts.max() - starts.min() > 0.9 * span

    tl = await audit.get(f"/mining/timeline/{lid}")
    assert tl["truncated"] and tl["total_events"] == exp["n_events"]


@pytest.mark.asyncio
async def test_edge_stats_accept_names_and_map_ids_without_merging_case_variants(audit):
    from app.services.discovery import _sanitize_id

    rows = []
    for i in range(3):
        for j, act in enumerate(["Start", "Approve", "approve", "End"]):
            rows.append({"case": f"c{i}", "activity": act, "resource": "r1",
                         "timestamp": f"2024-01-0{i + 1}T0{j + 1}:00:00Z"})
    lid = await audit.add_log(pd.DataFrame(rows), name="ids.csv")
    by_name = await audit.get(f"/mining/edges/{lid}", source="Start", target="Approve")
    by_id = await audit.get(f"/mining/edges/{lid}", source=_sanitize_id("Start"), target=_sanitize_id("Approve"))
    assert by_name["frequency"] == by_id["frequency"] == 3
    missing = await audit.get(f"/mining/edges/{lid}", source="Start", target="approve")
    assert missing["frequency"] == 0 or missing.get("is_eventually_follows")


# ─── Period changes are only shown when they are a trend (A-016) ─────────────


def _daily_log(n_cases: int, last_end: pd.Timestamp) -> pd.DataFrame:
    """One case ends per day, the last one at ``last_end``. Cases take 2 hours."""
    rows = []
    for i in range(n_cases):
        end = last_end - pd.Timedelta(days=n_cases - 1 - i)
        rows.append({CASE_COL: f"c{i}", ACTIVITY_COL: "Open", TIMESTAMP_COL: end - pd.Timedelta(hours=2)})
        rows.append({CASE_COL: f"c{i}", ACTIVITY_COL: "Close", TIMESTAMP_COL: end})
    return pd.DataFrame(rows)


def test_change_is_shown_for_a_current_log_with_enough_cases():
    from app.services.dashboard_metrics import compute_log_summary, compute_widget_data

    df = _daily_log(200, pd.Timestamp.now(tz="UTC").floor("h") - pd.Timedelta(days=1))
    s = compute_log_summary(df)
    assert s["trend_note"] is None and s["throughput_change_pct"] == 0.0
    k = compute_widget_data(df, "kpi", {"metric": "throughput"})
    assert k["change_note"] is None and k["change_pct"] == 0.0
    assert k["period"]["current_cases"] == k["period"]["previous_cases"] == 50


def test_change_is_hidden_on_a_finished_extract():
    from app.services.dashboard_metrics import compute_log_summary, compute_widget_data

    df = _daily_log(200, pd.Timestamp("2015-06-01", tz="UTC"))
    s = compute_log_summary(df)
    assert s["throughput_change_pct"] is None and s["cycle_time_change_pct"] is None
    assert "2015-06-01" in s["trend_note"]
    assert s["throughput_current"] == s["throughput_previous"] == 50  # the counts stay
    k = compute_widget_data(df, "kpi", {"metric": "avg_case_duration"})
    assert k["change_pct"] is None and "finished extract" in k["change_note"]


def test_change_is_hidden_below_thirty_cases_per_period():
    from app.services.dashboard_metrics import compute_log_summary

    df = _daily_log(40, pd.Timestamp.now(tz="UTC").floor("h"))
    s = compute_log_summary(df)
    assert s["throughput_change_pct"] is None and "at least 30" in s["trend_note"]


# ─── Rework units are labelled per surface (A-020) ───────────────────────────


@pytest.mark.asyncio
async def test_rework_rate_units_are_labelled(audit):
    df, exp = syn.rework_log()
    lid = await audit.add_log(df, name="rework.csv")
    rest = await audit.get(f"/mining/rework/{lid}")
    widget = await audit.post("/dashboard-data/widget", {"event_log_id": lid, "kind": "rework", "params": {}})
    assert widget["data"]["unit"] == "ratio"
    assert rest["overall_rework_rate"] == pytest.approx(100 * widget["data"]["rework_rate"])
    schema = (await audit.client.get("/openapi.json")).json()["components"]["schemas"]["ReworkResponse"]
    assert "PERCENT" in schema["properties"]["overall_rework_rate"]["description"]


# ─── Python fallbacks keep file order on ties (A-211) ────────────────────────


def test_edge_stats_and_rework_fallbacks_keep_file_order_on_ties():
    """20 events share one timestamp. Every consecutive pair in file order is
    a direct transition, and no pair out of file order is."""
    from app.services.ingestion import RESOURCE_COL
    from app.services.mining.discovery_views import get_edge_stats, get_rework
    from tests.audit.ground_truth import performance as perf

    raw, exp = perf.tied_timestamps_log()
    df = raw.rename(columns={"case": CASE_COL, "activity": ACTIVITY_COL,
                             "timestamp": TIMESTAMP_COL, "resource": RESOURCE_COL})
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    order = exp["order"]
    for a, b in zip(order, order[1:]):
        stats = get_edge_stats(df, a, b)
        assert stats["frequency"] == 1 and not stats.get("is_eventually_follows"), (a, b)
    assert get_edge_stats(df, order[2], order[1])["frequency"] == 0
    rework = get_rework(df)
    assert rework["cases_with_rework"] == 0 and rework["self_loops"] == []
