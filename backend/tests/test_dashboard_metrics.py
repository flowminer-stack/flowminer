"""Unit tests for app.services.dashboard_metrics on a hand-checked log.

The log (all UTC, 2024-01-01 is a Monday):

    case 1: A 01-01, B 01-02, C 01-03                 2 days, ends 01-03
    case 2: A 01-02, B 01-04, B 01-05, C 01-06        4 days, rework (B)
    case 3: A 01-05, C 01-15                          10 days
    case 4: A 01-10, B 01-11, A 01-12, B 01-13, C 01-20   10 days, rework (A, B)
    case 5: A 01-18, B 01-19, C 01-21                 3 days, ends 01-21

Span 20 days, so the auto period is 5 days: current (01-16, 01-21] holds
cases 4 and 5, previous (01-11, 01-16] holds case 3.
"""

import pandas as pd
import pytest

from app.api._mining_deps import _apply_filters
from app.schemas.mining import AttributeFilter, ProcessFilter
from app.services.dashboard_metrics import (
    KINDS,
    WIDGET_TYPE_KINDS,
    WidgetParamError,
    case_variant_strings,
    compute_log_summary,
    compute_widget,
    compute_widget_data,
    widget_to_request,
)

DAY = 86400.0

_CASES = {
    "1": [("A", "01-01"), ("B", "01-02"), ("C", "01-03")],
    "2": [("A", "01-02"), ("B", "01-04"), ("B", "01-05"), ("C", "01-06")],
    "3": [("A", "01-05"), ("C", "01-15")],
    "4": [("A", "01-10"), ("B", "01-11"), ("A", "01-12"), ("B", "01-13"), ("C", "01-20")],
    "5": [("A", "01-18"), ("B", "01-19"), ("C", "01-21")],
}


def make_df(cost: bool = True, resource: bool = True) -> pd.DataFrame:
    rows = []
    for case, events in _CASES.items():
        for i, (act, day) in enumerate(events):
            row = {
                "case:concept:name": case,
                "concept:name": act,
                "time:timestamp": pd.Timestamp(f"2024-{day}", tz="UTC"),
                "region": "north" if case in ("1", "2", "4") else "south",
            }
            if resource:
                row["org:resource"] = "sara" if i % 2 == 0 else "mike"
            if cost:
                row["cost:total"] = 10.0
            rows.append(row)
    return pd.DataFrame(rows)


@pytest.fixture
def df():
    return make_df()


@pytest.fixture(autouse=True)
def period_arithmetic(monkeypatch):
    """These tests check the period arithmetic on a 5-case log from 2024.

    In the product, a change between periods with fewer than 30 cases each,
    or on a log that ended more than one period ago, is hidden (A-016, see
    tests/audit/test_analytics_filter_scope.py). Turn that gate off here so
    the arithmetic stays checked.
    """
    from app.services import dashboard_metrics

    monkeypatch.setattr(dashboard_metrics, "MIN_PERIOD_CASES", 0)
    monkeypatch.setattr(dashboard_metrics, "_now", lambda: pd.Timestamp("2024-01-22", tz="UTC"))


def by_t(series):
    return {p["t"][:10]: p["value"] for p in series}


# ─── kpi ─────────────────────────────────────────────────────────────────────


def test_kpi_period_split_and_change(df):
    data = compute_widget_data(df, "kpi", {"metric": "avg_case_duration"})
    assert data["value"] == pytest.approx(5.8 * DAY)
    assert data["current_value"] == pytest.approx(6.5 * DAY)  # cases 4 and 5
    assert data["previous_value"] == pytest.approx(10 * DAY)  # case 3
    assert data["change_pct"] == -35.0
    assert data["lower_is_better"] is True
    assert data["unit"] == "seconds"
    assert data["period"]["days"] == 5
    assert data["period"]["current_end"].startswith("2024-01-21T00:00:00")
    assert data["period"]["current_start"].startswith("2024-01-16")
    assert data["period"]["previous_start"].startswith("2024-01-11")
    assert data["available"] is True and data["reason"] is None
    # 21 day buckets, capped at the last 24 points.
    assert len(data["sparkline"]) == 21
    spark = by_t(data["sparkline"])
    assert spark["2024-01-03"] == pytest.approx(2 * DAY)
    assert spark["2024-01-04"] is None  # no case ended that day


def test_kpi_throughput_value_is_current_period(df):
    data = compute_widget_data(df, "kpi", {"metric": "throughput"})
    assert data["value"] == 2
    assert data["current_value"] == 2
    assert data["previous_value"] == 1
    assert data["change_pct"] == 100.0
    assert data["lower_is_better"] is False
    spark = by_t(data["sparkline"])
    assert spark["2024-01-04"] == 0  # counts fill gaps with 0


def test_kpi_period_days_param(df):
    data = compute_widget_data(df, "kpi", {"metric": "total_cases", "period_days": 10})
    assert data["value"] == 5
    assert data["current_value"] == 3  # cases 3, 4, 5 end after 01-11
    assert data["previous_value"] == 2
    assert data["period"]["days"] == 10


def test_kpi_counts_and_rates(df):
    assert compute_widget_data(df, "kpi", {"metric": "total_events"})["value"] == 17
    assert compute_widget_data(df, "kpi", {"metric": "total_activities"})["value"] == 3
    assert compute_widget_data(df, "kpi", {"metric": "median_case_duration"})["value"] == 4 * DAY
    assert compute_widget_data(df, "kpi", {"metric": "avg_events_per_case"})["value"] == 3.4
    assert compute_widget_data(df, "kpi", {"metric": "rework_rate"})["value"] == 0.4
    sla = compute_widget_data(df, "kpi", {"metric": "sla_breach_rate"})
    assert sla["value"] == 0.4  # cases 3 and 4 take 10 days
    assert sla["unit"] == "ratio" and sla["lower_is_better"] is True
    strict = compute_widget_data(df, "kpi", {"metric": "sla_breach_rate", "sla_days": 3.5})
    assert strict["value"] == 0.6  # 4 and 10 day cases


def test_kpi_cost_on_and_off(df):
    total = compute_widget_data(df, "kpi", {"metric": "total_cost"})
    assert total["available"] is True
    assert total["value"] == 170.0
    assert total["unit"] == "currency"
    per_case = compute_widget_data(df, "kpi", {"metric": "cost_per_case"})
    assert per_case["value"] == 34.0

    no_cost = make_df(cost=False)
    off = compute_widget_data(no_cost, "kpi", {"metric": "cost_per_case"})
    assert off["available"] is False
    assert off["reason"]
    assert off["value"] is None and off["sparkline"] == []


def test_kpi_requires_known_metric(df):
    with pytest.raises(WidgetParamError):
        compute_widget_data(df, "kpi", {})
    with pytest.raises(WidgetParamError):
        compute_widget_data(df, "kpi", {"metric": "nope"})
    with pytest.raises(WidgetParamError):
        compute_widget_data(df, "kpi", {"metric": "total_cases", "sla_days": -1})


def test_unknown_kind_rejected(df):
    with pytest.raises(WidgetParamError):
        compute_widget_data(df, "pie", {})


# ─── trend ───────────────────────────────────────────────────────────────────


def test_trend_day_buckets_with_gaps(df):
    data = compute_widget_data(df, "trend", {"metric": "cases_completed"})
    assert data["bucket"] == "day"
    assert data["unit"] == "count"
    series = by_t(data["series"])
    assert len(series) == 21
    assert series["2024-01-03"] == 1
    assert series["2024-01-04"] == 0
    assert sum(series.values()) == 5

    avg = by_t(compute_widget_data(df, "trend", {"metric": "avg_cycle_time"})["series"])
    assert avg["2024-01-03"] == 2 * DAY
    assert avg["2024-01-04"] is None


def test_trend_week_buckets_start_monday(df):
    data = compute_widget_data(df, "trend", {"metric": "events", "bucket": "week"})
    assert data["bucket"] == "week"
    series = by_t(data["series"])
    assert list(series) == ["2024-01-01", "2024-01-08", "2024-01-15"]
    assert sum(series.values()) == 17
    started = by_t(compute_widget_data(df, "trend", {"metric": "cases_started", "bucket": "week"})["series"])
    assert started == {"2024-01-01": 3, "2024-01-08": 1, "2024-01-15": 1}


def test_trend_month_bucket(df):
    data = compute_widget_data(df, "trend", {"metric": "throughput", "bucket": "month"})
    assert data["metric"] == "throughput"
    assert by_t(data["series"]) == {"2024-01-01": 5}


def test_trend_wip(df):
    series = by_t(compute_widget_data(df, "trend", {"metric": "wip"})["series"])
    # End of 01-01: only case 1 is open. End of 01-02: cases 1 and 2.
    assert series["2024-01-01"] == 1
    assert series["2024-01-02"] == 2
    # End of 01-12: cases 3 and 4 are open.
    assert series["2024-01-12"] == 2
    # Nothing is open after the last event of the log.
    assert series["2024-01-21"] == 0


def test_trend_rates(df):
    rework = by_t(compute_widget_data(df, "trend", {"metric": "rework_rate"})["series"])
    assert rework["2024-01-06"] == 1.0
    assert rework["2024-01-03"] == 0.0
    assert rework["2024-01-05"] is None
    sla = by_t(compute_widget_data(df, "trend", {"metric": "sla_breach_rate"})["series"])
    assert sla["2024-01-15"] == 1.0


# ─── distribution and table kinds ────────────────────────────────────────────


def test_activity_frequency(df):
    data = compute_widget_data(df, "activity_frequency", {"limit": 2})
    assert data["by"] == "events"
    assert data["items"] == [{"label": "A", "value": 6}, {"label": "B", "value": 6}]
    assert data["other"] == 5
    cases = compute_widget_data(df, "activity_frequency", {"by": "cases"})
    assert cases["items"] == [
        {"label": "A", "value": 5},
        {"label": "C", "value": 5},
        {"label": "B", "value": 4},
    ]
    assert cases["other"] == 0


def test_resource_workload(df):
    data = compute_widget_data(df, "resource_workload", {})
    assert data["available"] is True
    sara, mike = data["items"]
    assert sara["label"] == "sara" and sara["events"] == 10 and sara["cases"] == 5
    assert mike["events"] == 7
    assert sara["share"] == pytest.approx(10 / 17)

    off = compute_widget_data(make_df(resource=False), "resource_workload", {})
    assert off["available"] is False and off["reason"] and off["items"] == []


def test_case_duration_histogram(df):
    data = compute_widget_data(df, "case_duration_histogram", {"bins": 4})
    assert len(data["bins"]) == 4
    assert data["bins"][0]["start"] == 2 * DAY
    assert data["bins"][-1]["end"] == 10 * DAY
    assert sum(b["count"] for b in data["bins"]) == 5
    assert data["median"] == 4 * DAY
    assert data["mean"] == pytest.approx(5.8 * DAY)
    assert data["p90"] == pytest.approx(10 * DAY)


def test_rework(df):
    data = compute_widget_data(df, "rework", {})
    assert data["rework_rate"] == 0.4
    assert data["rework_cases"] == 2
    assert data["total_cases"] == 5
    assert data["items"] == [
        {"activity": "B", "cases": 2, "repeats": 2},
        {"activity": "A", "cases": 1, "repeats": 1},
    ]


def test_bottlenecks_match_engine(df):
    from app.services.mining_engine import mining_engine

    data = compute_widget_data(df, "bottlenecks", {"limit": 2})
    engine = mining_engine.run_bottleneck_analysis(df)["bottlenecks"]
    assert [i["activity"] for i in data["items"]] == [b["activity"] for b in engine[:2]]
    first = data["items"][0]
    assert first["avg_duration"] == engine[0]["avg_duration"]
    assert first["severity"] in {"low", "medium", "high", "critical"}


def test_variants_and_drilldown(df):
    data = compute_widget_data(df, "variants", {"limit": 10})
    assert data["total_cases"] == 5
    assert data["total_variants"] == 4
    top = data["items"][0]
    assert top == {"index": 0, "activities": ["A", "B", "C"], "count": 2, "share": 0.4}
    # Every index drills into exactly that variant through _apply_filters.
    for item in data["items"]:
        picked = _apply_filters(df, ProcessFilter(variants=[item["index"]]))
        assert picked["case:concept:name"].nunique() == item["count"]
        seqs = picked.sort_values("time:timestamp").groupby("case:concept:name")["concept:name"].apply(list)
        assert all(seq == item["activities"] for seq in seqs)


def test_variant_index_matches_filter_with_attribute_filters(df):
    """The variant filter ranks variants after every other filter, like the widget."""
    base = ProcessFilter(attributes=[AttributeFilter(column="region", values=["north"])])
    filtered = _apply_filters(df, base)
    data = compute_widget_data(filtered, "variants", {"limit": 10})
    for item in data["items"]:
        drill = base.model_copy(update={"variants": [item["index"]]})
        picked = _apply_filters(df, drill)
        assert picked["case:concept:name"].nunique() == item["count"]
        seq = picked.sort_values("time:timestamp")["concept:name"].tolist()
        assert seq[: len(item["activities"])] == item["activities"]


def test_case_variant_strings_matches_previous_definition(df):
    expected = df.sort_values("time:timestamp").groupby("case:concept:name")["concept:name"].apply(
        lambda x: " → ".join(x)
    )
    assert case_variant_strings(df).equals(expected)


def test_cases_sorting(df):
    longest = compute_widget_data(df, "cases", {})
    assert longest["total"] == 5
    assert [i["case_id"] for i in longest["items"]] == ["3", "4", "2", "5", "1"]
    four = longest["items"][1]
    assert four["events"] == 5
    assert four["duration"] == 10 * DAY
    assert four["last_activity"] == "C"
    assert four["start"].startswith("2024-01-10") and four["end"].startswith("2024-01-20")

    recent = compute_widget_data(df, "cases", {"sort": "recent", "limit": 2})
    assert [i["case_id"] for i in recent["items"]] == ["5", "4"]
    busiest = compute_widget_data(df, "cases", {"sort": "events_desc"})
    assert [i["case_id"] for i in busiest["items"]] == ["4", "2", "5", "1", "3"]


def test_process_map(df):
    data = compute_widget_data(df, "process_map", {})
    nodes = {n["id"]: n for n in data["nodes"]}
    assert nodes["A"]["count"] == 6 and nodes["A"]["is_start"] and not nodes["A"]["is_end"]
    assert nodes["C"]["is_end"] and not nodes["C"]["is_start"]
    edges = {(e["source"], e["target"]): e for e in data["edges"]}
    assert edges[("A", "B")]["count"] == 5
    assert edges[("B", "C")]["count"] == 4
    assert edges[("A", "C")]["avg_duration"] == 10 * DAY
    assert data["truncated"] is False

    small = compute_widget_data(df, "process_map", {"max_nodes": 2, "max_edges": 1})
    assert [n["id"] for n in small["nodes"]] == ["A", "B"]
    assert len(small["edges"]) == 1
    edge = small["edges"][0]
    assert (edge["source"], edge["target"], edge["count"]) == ("A", "B", 5)
    assert edge["avg_duration"] == pytest.approx(1.2 * DAY)  # gaps 1, 2, 1, 1, 1 days
    assert small["truncated"] is True


def test_conformance_describes_model(df):
    data = compute_widget_data(df, "conformance", {})
    assert 0.0 <= data["fitness"] <= 1.0
    assert "Inductive Miner" in data["model"]
    assert data["method"]
    if data["precision"] is None:
        assert data["precision_reason"]
    ref = compute_widget_data(df.iloc[0:0], "conformance", {}, reference_model={"places": []})
    assert ref["fitness"] is None and "Reference model" in ref["model"]


# ─── empty after filters ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "kind, params",
    [
        ("kpi", {"metric": "avg_case_duration"}),
        ("kpi", {"metric": "total_cases"}),
        ("trend", {"metric": "wip"}),
        ("activity_frequency", {}),
        ("resource_workload", {}),
        ("case_duration_histogram", {}),
        ("rework", {}),
        ("bottlenecks", {}),
        ("variants", {}),
        ("cases", {}),
        ("conformance", {}),
        ("process_map", {}),
    ],
)
def test_empty_after_filter(df, kind, params):
    empty = _apply_filters(df, ProcessFilter(activities_include=["does-not-exist"]))
    assert empty.empty
    result = compute_widget(empty, kind, params)
    assert result["filtered_cases"] == 0
    assert result["time_range"] is None
    assert isinstance(result["data"], dict)


def test_empty_payload_shapes(df):
    empty = df.iloc[0:0]
    kpi = compute_widget_data(empty, "kpi", {"metric": "total_cases"})
    assert kpi["value"] == 0 and kpi["period"] is None and kpi["sparkline"] == []
    assert compute_widget_data(empty, "rework", {})["rework_rate"] == 0.0
    assert compute_widget_data(empty, "trend", {"metric": "events"})["series"] == []
    assert compute_widget_data(empty, "variants", {})["items"] == []


def test_compute_widget_envelope_parts(df):
    result = compute_widget(df, "kpi", {"metric": "total_cases"})
    assert result["filtered_cases"] == 5
    assert result["time_range"]["start"].startswith("2024-01-01")
    assert result["time_range"]["end"].startswith("2024-01-21")


# ─── log summary ─────────────────────────────────────────────────────────────


def test_compute_log_summary(df):
    s = compute_log_summary(df, sla_days=7)
    assert s["cases"] == 5
    assert s["median_cycle_time_s"] == 4 * DAY
    assert s["avg_cycle_time_s"] == pytest.approx(5.8 * DAY)
    assert s["throughput_current"] == 2 and s["throughput_previous"] == 1
    assert s["throughput_change_pct"] == 100.0
    assert s["median_cycle_time_current_s"] == 6.5 * DAY  # cases 4 and 5
    assert s["median_cycle_time_previous_s"] == 10 * DAY  # case 3
    assert s["cycle_time_change_pct"] == -35.0
    assert s["period_days"] == 5
    assert s["sla_breach_rate"] == 0.4 and s["rework_rate"] == 0.4
    assert s["total_cost"] == 170.0 and s["cost_per_case"] == 34.0
    # 100 x (0.5 x 0.6 + 0.3 x 0.6 + 0.2 x 1.0)
    assert s["health_score"] == 68.0
    assert len(s["sparkline"]) == 21
    assert sum(p["value"] for p in s["sparkline"]) == 5
    assert all(isinstance(p["value"], int) for p in s["sparkline"])

    empty = compute_log_summary(df.iloc[0:0])
    assert empty["cases"] == 0 and empty["health_score"] is None and empty["sparkline"] == []
    assert compute_log_summary(make_df(cost=False))["total_cost"] is None


# ─── widget_to_request ───────────────────────────────────────────────────────


def test_widget_to_request_legacy_defaults():
    assert widget_to_request({"type": "line_chart", "config": {"eventLogId": "x"}}) == (
        "trend", {"metric": "events"},
    )
    assert widget_to_request({"type": "area_chart", "config": {}}) == ("trend", {"metric": "wip"})
    assert widget_to_request({"type": "kpi", "config": {"metric": "avg_case_duration"}}) == (
        "kpi", {"metric": "avg_case_duration"},
    )
    assert widget_to_request({"type": "kpi", "config": {}}) == ("kpi", {"metric": "total_cases"})
    assert widget_to_request({"type": "bar_chart", "config": {}}) == ("activity_frequency", {})
    assert widget_to_request({"type": "pie_chart"}) == ("activity_frequency", {})
    assert widget_to_request({"type": "bottleneck_table", "config": {}}) == ("bottlenecks", {})
    assert widget_to_request({"type": "variant_list", "config": {}}) == ("variants", {})
    assert widget_to_request({"type": "conformance_gauge", "config": {}}) == ("conformance", {})
    assert widget_to_request({"type": "process_map", "config": {}}) == ("process_map", {})


def test_widget_to_request_new_widgets():
    w = {
        "type": "line_chart",
        "config": {"kind": "trend", "params": {"metric": "rework_rate", "bucket": "week"}},
    }
    assert widget_to_request(w) == ("trend", {"metric": "rework_rate", "bucket": "week"})
    assert widget_to_request(
        {"type": "duration_histogram", "config": {"kind": "case_duration_histogram", "params": {"bins": 6}}}
    ) == ("case_duration_histogram", {"bins": 6})
    assert widget_to_request({"type": "case_list", "config": {}}) == ("cases", {})
    assert widget_to_request({"type": "text_note", "config": {"text": "hi"}}) is None
    assert widget_to_request({"type": "alerts_feed", "config": {}}) is None
    assert widget_to_request({"type": "mystery", "config": {}}) is None
    assert widget_to_request("not a widget") is None


def test_every_widget_type_maps_to_a_kind():
    assert set(WIDGET_TYPE_KINDS.values()) <= KINDS
    assert set(WIDGET_TYPE_KINDS.values()) == KINDS
