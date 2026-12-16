"""Regression tests for the wave 2 fixes to the analytics router
(app/api/analytics.py) and the services behind it.

The proofs for each finding stay in test_analytics_competitive_analytics.py,
test_analytics_eventloop.py and test_security_uploads.py. These cover the
rest: off-loop work for every handler, the cache, the calendar's clock
choices, the benchmark rank and the SQL sandbox limits.
"""

from __future__ import annotations

import threading

import pandas as pd
import pytest

from tests.audit.analytics_support import running_example_df
from tests.audit.ground_truth import synthetic as syn
from tests.audit.test_analytics_competitive_regressions import check_frames_stay_off_the_loop

pytestmark = pytest.mark.asyncio


def _analytics_calls(lid: str) -> list[tuple]:
    return [
        ("POST", "/analytics/sustainability", {"event_log_id": lid}, {}),
        ("GET", f"/analytics/agent-mining/{lid}", None, {}),
        ("POST", "/analytics/benchmark", {"event_log_ids": [lid]}, {}),
        ("POST", "/analytics/sql-sandbox", {"event_log_id": lid, "query": "SELECT COUNT(*) AS n FROM log"}, {}),
        ("GET", f"/analytics/calendar-heatmap/{lid}", None, {}),
        ("POST", "/analytics/text-to-widget", {"event_log_id": lid, "question": "top variants"}, {}),
    ]


async def test_analytics_handlers_compute_off_the_event_loop(audit, monkeypatch):
    from app.api import analytics

    lid = await audit.add_running_example()
    touched = check_frames_stay_off_the_loop(monkeypatch, analytics)
    loop_thread = threading.get_ident()
    for method, path, body, params in _analytics_calls(lid):
        before = len(touched)
        r = await audit.raw(method, path, body, **params)
        assert r.status_code == 200, f"{path}: {r.text[:300]}"
        assert loop_thread not in touched[before:], f"{path}: pandas ran on the event loop"


async def test_analytics_results_are_cached_until_the_log_changes(audit, monkeypatch):
    from app.api import analytics
    from app.api._mining_deps import _clear_cache_for_event_log

    lid = await audit.add_running_example()
    cached_calls = [c for c in _analytics_calls(lid) if "sql-sandbox" not in c[1]]
    first = [(await audit.raw(m, p, b, **q)).json() for m, p, b, q in cached_calls]

    async def no_load(*_a, **_k):
        raise AssertionError("recomputed instead of using the cache")

    monkeypatch.setattr(analytics, "_load_event_log_and_df", no_load)
    for (m, p, b, q), payload in zip(cached_calls, first):
        r = await audit.raw(m, p, b, **q)
        assert r.status_code == 200 and r.json() == payload, p

    _clear_cache_for_event_log(lid)
    with pytest.raises(AssertionError, match="recomputed"):
        await audit.raw("GET", f"/analytics/agent-mining/{lid}")


# ─── Calendar heatmap clock (A-512) ──────────────────────────────────────────


async def test_calendar_heatmap_clock_choices(audit):
    rows = []
    for i in range(5):
        day = f"2024-06-{3 + i:02d}"  # Mon-Fri, CEST
        rows += [
            {"case": f"c{i}", "activity": "Start", "timestamp": f"{day}T09:00:00+02:00", "resource": "r"},
            {"case": f"c{i}", "activity": "End", "timestamp": f"{day}T17:30:00+02:00", "resource": "r"},
        ]
    lid = await audit.add_log(pd.DataFrame(rows))

    def hours(body):
        return {v["hour"] for row in body["matrix"] for v in row["values"] if v["count"]}

    source = await audit.get(f"/analytics/calendar-heatmap/{lid}")
    assert hours(source) == {9, 17}
    assert source["time_basis"] == "source"
    assert source["time_zone_label"] == "as recorded (UTC+02:00)"

    utc = await audit.get(f"/analytics/calendar-heatmap/{lid}", tz="UTC")
    assert hours(utc) == {7, 15} and utc["time_zone_label"] == "UTC"

    ny = await audit.get(f"/analytics/calendar-heatmap/{lid}", tz="America/New_York")
    assert hours(ny) == {3, 11} and ny["time_zone_label"] == "America/New_York"

    r = await audit.raw("GET", f"/analytics/calendar-heatmap/{lid}", tz="Mars/Olympus")
    assert r.status_code == 400


async def test_calendar_heatmap_keeps_each_events_own_offset_across_dst(audit):
    df, _ = syn.dst_log()
    lid = await audit.add_log(df)
    body = await audit.get(f"/analytics/calendar-heatmap/{lid}")
    hours = sorted(v["hour"] for row in body["matrix"] for v in row["values"] for _ in range(v["count"]))
    expected = sorted(int(str(t)[11:13]) for t in df["timestamp"])
    assert hours == expected
    assert body["time_zone_label"] == "as recorded (UTC+01:00, UTC+02:00)"


async def test_calendar_heatmap_naive_times_count_as_written(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/analytics/calendar-heatmap/{lid}")
    assert body["time_basis"] == "source"
    assert body["total_events"] == 42


# ─── Benchmark rank (A-516) ──────────────────────────────────────────────────


async def test_benchmark_duration_percentile_spans_zero_to_one(audit):
    fast = await audit.add_running_example()
    df, _ = syn.sla_log()
    slow = await audit.add_log(df)
    body = await audit.post("/analytics/benchmark", {"event_log_ids": [fast, slow]})
    ranks = {p["event_log_id"]: p["kpis"]["duration_percentile"] for p in body["processes"]}
    avg = {p["event_log_id"]: p["kpis"]["avg_case_duration_sec"] for p in body["processes"]}
    slowest = max(avg, key=avg.get)
    fastest = min(avg, key=avg.get)
    assert ranks[slowest] == 1.0 and ranks[fastest] == 0.0

    single = await audit.post("/analytics/benchmark", {"event_log_ids": [fast]})
    assert single["processes"][0]["kpis"]["duration_percentile"] is None


def test_percentile_rank_ties_count_half():
    from app.api.analytics import _percentile_rank

    assert _percentile_rank([1.0, 2.0, 2.0, 3.0], 2.0) == pytest.approx(0.5)
    assert _percentile_rank([5.0, 5.0], 5.0) == pytest.approx(0.5)


# ─── SQL sandbox time zone and limits (A-514, X-022) ────────────────────────


async def test_sql_sandbox_times_are_utc_whatever_the_host_zone(audit, monkeypatch):
    import time

    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    try:
        lid = await audit.add_running_example()
        body = await audit.post("/analytics/sql-sandbox", {
            "event_log_id": lid, "limit": 1,
            "query": 'SELECT "time:timestamp" AS t, hour("time:timestamp") AS h FROM log ORDER BY t',
        })
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()
    assert body["rows"][0]["t"] == "2010-12-30 10:02:00+00:00"
    assert body["rows"][0]["h"] == 10


async def test_sql_sandbox_stops_a_runaway_query(audit, monkeypatch):
    from app.api import analytics

    monkeypatch.setattr(analytics, "_SQL_TIMEOUT_S", 0.5)
    lid = await audit.add_running_example()
    r = await audit.raw("POST", "/analytics/sql-sandbox", {
        "event_log_id": lid,
        "query": "SELECT sum((a.range * 31 + b.range) % 7) AS n FROM range(200000) a, range(200000) b",
    })
    assert r.status_code == 400
    assert "stopped after" in r.json()["detail"]


# ─── Agent mining ────────────────────────────────────────────────────────────


async def test_agent_mining_reports_its_method_and_unmeasured_resources(audit):
    df, _ = syn.bottleneck_log(10)
    lid = await audit.add_log(df)
    body = await audit.get(f"/analytics/agent-mining/{lid}")
    dan = next(r for r in body["resources"] if r["resource"] == "dan")
    # dan only does the last step, so there is no gap to measure.
    assert dan["measured_events"] == 0 and dan["median_duration_sec"] is None
    assert "last event" in body["method"]


async def test_agent_mining_bot_name_alone_is_only_likely(audit):
    """A bot-like name with human-looking timing (slow, uneven gaps) is a
    likely bot, not a bot. Name plus even gaps is a bot."""
    t0 = pd.Timestamp("2024-01-01T08:00:00Z")
    rows = []
    for i, wait_h in enumerate([1, 5, 2, 9, 3, 7]):
        start = t0 + pd.Timedelta(days=i)
        for act, res, at in (("A", "ann", 0), ("B", "rpa_runner", 1), ("C", "cora", 1 + wait_h)):
            rows.append({"case": f"c{i}", "activity": act, "resource": res,
                         "timestamp": (start + pd.Timedelta(hours=at)).isoformat()})
    lid = await audit.add_log(pd.DataFrame(rows))
    body = await audit.get(f"/analytics/agent-mining/{lid}")
    kinds = {r["resource"]: r["kind"] for r in body["resources"]}
    assert kinds["rpa_runner"] == "likely_bot"
    # ann hands to rpa_runner and rpa_runner to cora in every case.
    assert {h["transition"]: h["count"] for h in body["handoffs"]} == {
        "human→likely_bot": 6, "likely_bot→human": 6,
    }


async def test_text_to_widget_echoes_the_question_without_touching_the_cache(audit):
    lid = await audit.add_running_example()
    a = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": "top variants please"})
    b = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": "which path is common"})
    assert a["question"] == "top variants please" and b["question"] == "which path is common"
    assert a["y"] == b["y"] and sum(a["y"]) == running_example_df()["case"].nunique()


# ─── Legacy scheduled-report email (A-019) ──────────────────────────────────


async def test_legacy_scheduled_report_applies_the_privacy_config(monkeypatch):
    import re
    from types import SimpleNamespace

    from tests.audit.analytics_support import EXAMPLES
    from tests.audit.test_analytics_consistency import _import_render_report

    _import_render_report(monkeypatch)
    from app.workers import tasks

    event_log = SimpleNamespace(
        file_path=str(EXAMPLES / "running-example.csv"), case_id_column="case:concept:name",
        activity_column="Activity", timestamp_column="time:timestamp", resource_column="Resource",
        cost_column="Costs", project_id="p1",
    )

    def session_with(privacy):
        return SimpleNamespace(execute=lambda _stmt: SimpleNamespace(scalar_one_or_none=lambda: privacy))

    real_names = set(running_example_df()["resource"])
    raw = tasks._legacy_report_frame(session_with(None), event_log)
    assert set(raw["org:resource"]) == real_names

    hidden = SimpleNamespace(viewer_sees_raw=True, anonymize_resources=True,
                             anonymize_case_ids=False, masked_columns=[])
    frame = tasks._legacy_report_frame(session_with(hidden), event_log)
    assert not set(frame["org:resource"]) & real_names
    html = tasks._render_report(frame, SimpleNamespace(name="Weekly"))["html"]
    assert not any(re.search(rf"\b{re.escape(n)}\b", html) for n in real_names)
    assert "this period" not in html
