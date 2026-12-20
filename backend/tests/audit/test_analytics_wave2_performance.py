"""Regression tests for the wave 2 performance, time and insight fixes.

Each test pins a behaviour from docs/audits/2026-12-15/analytics-scorecard.md
(A-1xx, A-2xx) or ux-findings.md (U-0xx) that the strict-xfail proof tests
don't already cover. Expected values come from the planted answers in
``ground_truth/`` or are worked out by hand in the docstring.
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd
import pytest

from tests.audit.analytics_support import DAY, HOUR
from tests.audit.ground_truth import synthetic as syn

pytestmark = pytest.mark.asyncio


# ─── drift (A-201, U-014) ────────────────────────────────────────────────────


def _span_log(days: int) -> pd.DataFrame:
    """One A -> B case per day for ``days`` days."""
    rows = []
    for i in range(days):
        t = syn.T0 + timedelta(days=i)
        rows.append({"case": f"c{i:04d}", "activity": "A", "timestamp": syn._iso(t), "resource": "r"})
        rows.append({"case": f"c{i:04d}", "activity": "B", "timestamp": syn._iso(t + timedelta(hours=1)), "resource": "r"})
    return pd.DataFrame(rows)


@pytest.mark.parametrize(("days", "expected"), [(5, "day"), (20, "day"), (45, "week"), (70, "week"), (400, "month")])
async def test_drift_auto_picks_the_window_closest_to_8_to_30(audit, days, expected):
    """Spans of 31 to 55 days used to resolve to months: one or two windows.

    The 45-day log spans 44 days: 44 daily windows are 1.47x the maximum of
    30, and 6.3 weekly windows are 1.27x short of the minimum of 8, so weeks
    are the closer fit.
    """
    lid = await audit.add_log(_span_log(days), name=f"span{days}.csv")
    body = await audit.get(f"/mining/drift/{lid}")
    assert body["window_used"] == expected


async def test_drift_reports_every_jsd_and_the_window_used(audit):
    df, _ = syn.drift_log()
    lid = await audit.add_log(df, name="drift.csv")
    body = await audit.get(f"/mining/drift/{lid}", window="month")
    n = body["summary"]["total_windows"]
    assert body["window_used"] == "month" and n >= 8
    # One JSD per consecutive pair, so the chart can plot the quiet months too.
    assert len(body["jsd_series"]) == n - 1
    assert max(body["jsd_series"]) == pytest.approx(body["summary"]["max_jsd"])
    for d in body["drifts"]:
        assert body["jsd_series"][d["window_index"] - 1] == pytest.approx(d["jsd"])
    assert body["note"] is None


async def test_drift_accepts_quarter_windows(audit):
    lid = await audit.add_log(_span_log(400), name="span400q.csv")
    body = await audit.get(f"/mining/drift/{lid}", window="quarter")
    assert body["window_used"] == "quarter"
    # 400 days from the start of a quarter or later touch five quarters.
    assert 4 <= body["summary"]["total_windows"] <= 6
    assert len(body["jsd_series"]) == body["summary"]["total_windows"] - 1


async def test_drift_says_why_there_is_nothing_to_compare(audit):
    df, _ = syn.single_case_log()
    lid = await audit.add_log(df, name="one.csv")
    body = await audit.get(f"/mining/drift/{lid}", window="month")
    assert body["summary"]["total_windows"] == 1
    assert "same month" in body["note"]


async def test_drift_rejects_an_unknown_window(audit):
    df, _ = syn.single_case_log()
    lid = await audit.add_log(df, name="one.csv")
    r = await audit.raw("GET", f"/mining/drift/{lid}", window="fortnight")
    assert r.status_code == 400 and "Unknown window" in r.json()["detail"]
    r = await audit.raw("GET", f"/mining/drift/{lid}", window="0cases")
    assert r.status_code == 400


def test_drift_month_windows_work_on_naive_and_aware_timestamps():
    from app.services.drift import DriftDetector
    from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL

    base = pd.Timestamp("2024-01-01")
    rows = [
        {CASE_COL: f"c{i}", ACTIVITY_COL: a, TIMESTAMP_COL: base + pd.Timedelta(days=10 * i, hours=12 + h)}
        for i in range(30) for h, a in enumerate("AB")
    ]
    naive = pd.DataFrame(rows)
    aware = naive.assign(**{TIMESTAMP_COL: naive[TIMESTAMP_COL].dt.tz_localize("Europe/Berlin")})
    for df in (naive, aware):
        out = DriftDetector().detect_drifts(df, window="month")
        assert out["summary"]["total_windows"] == 10  # 300 days from 1 January


# ─── bottlenecks (A-202, U-036) ──────────────────────────────────────────────


async def test_bottleneck_numbers_are_the_same_on_the_accelerated_path(audit, monkeypatch):
    """Production computes the gaps from the Rust transition arrays; the
    numbers must match the pandas path exactly, ties included."""
    from tests.audit.analytics_competitive_fake_accel import enable_fake_accel

    df, _ = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    plain = await audit.get(f"/mining/bottlenecks/{lid}")
    detail = await audit.get(f"/mining/activity-detail/{lid}/C")
    enable_fake_accel(monkeypatch)
    lid2 = await audit.add_log(df, name="bn-accel.csv")
    fast = await audit.get(f"/mining/bottlenecks/{lid2}")
    assert fast["bottlenecks"] == plain["bottlenecks"]
    assert fast["waiting_times"] == plain["waiting_times"]
    detail_fast = await audit.get(f"/mining/activity-detail/{lid2}/C")
    assert detail_fast["avg_duration"] == detail["avg_duration"] == 5 * DAY


async def test_bottleneck_rare_activity_is_listed_but_not_rated(audit):
    """One 112-day gap must not read as a rated 'low' next to a rated 'high'."""
    df, _ = syn.bottleneck_log()
    extra = pd.DataFrame([
        {"case": "c000", "activity": "Release E", "timestamp": "2024-04-30T08:00:00Z", "resource": "x"},
    ])
    lid = await audit.add_log(pd.concat([df, extra], ignore_index=True), name="rare.csv")
    body = await audit.get(f"/mining/bottlenecks/{lid}")
    # "Release E" comes long after the case ended, so it is also time
    # between visits and listed apart from the ranking.
    rows = {b["activity"]: b for b in body["bottlenecks"] + body.get("return_visit_activities", [])}
    assert body["min_events_to_rate"] == 5
    assert rows["Release E"]["too_few_events"] is True and rows["Release E"]["is_bottleneck"] is False
    assert rows["C"]["too_few_events"] is False and rows["C"]["is_bottleneck"] is True


async def test_bottleneck_widget_reports_the_page_count(audit):
    from app.services.dashboard_metrics import compute_widget_data
    from app.services.mining_engine import mining_engine

    df, _ = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    page = await audit.get(f"/mining/bottlenecks/{lid}")
    flagged = sum(b["is_bottleneck"] for b in page["bottlenecks"])
    log = await _engine_frame(lid, audit)
    widget = compute_widget_data(log, "bottlenecks", {"limit": 2})
    assert widget["flagged"] == flagged == 1
    assert widget["total_activities"] == len(page["bottlenecks"]) == 3
    assert [i["is_bottleneck"] for i in widget["items"]] == [b["is_bottleneck"] for b in page["bottlenecks"][:2]]
    assert mining_engine.run_bottleneck_analysis(log)["bottlenecks"][0]["activity"] == "C"


async def _engine_frame(log_id: str, audit) -> pd.DataFrame:
    """The normalized frame the API works on for ``log_id``."""
    import uuid

    from app.models import EventLog
    from app.services.mining_engine import mining_engine

    log = await audit.db_session.get(EventLog, uuid.UUID(log_id))
    return mining_engine.load_event_log(
        file_path=log.file_path, case_id_col=log.case_id_column, activity_col=log.activity_column,
        timestamp_col=log.timestamp_column, resource_col=log.resource_column, cost_col=log.cost_column,
    )


# ─── queue mining (A-203) ────────────────────────────────────────────────────


async def test_queue_mining_without_start_times_reports_a_bound_not_a_split(audit):
    """bottleneck_log: one event a day per activity, cases spend 5 days before C.

    B: lambda = 30 / 818 h, gap 1 h, so rho <= 0.037 and B is provably healthy.
    C: the 5-day gap gives a bound of 4.4, which proves nothing.
    """
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/queue-mining/{lid}")
    acts = {a["activity"]: a for a in body["per_activity"]}
    assert body["summary"]["timing_basis"] == "complete_only" and body["summary"]["note"]
    assert body["summary"]["max_utilization_activity"] is None
    for a in acts.values():
        assert a["utilization_is_upper_bound"] is True
        assert a["wait_decomposition"]["processing_measured"] is False
        assert a["wait_decomposition"]["processing_s"] == 0.0
        assert a["service_rate_per_hour"] is None and a["expected_wait_time_s"] is None
    span_h = (29 * DAY + exp["case_duration_seconds"]) / HOUR
    assert acts["B"]["utilization"] == pytest.approx(30 / span_h * 1.0, rel=1e-3)
    assert acts["B"]["queue_health"] == "healthy"
    assert acts["C"]["queue_health"] == "unknown" and acts["C"]["stability"] is None
    # A starts every case: no gap, so no bound and no claim.
    assert acts["A"]["utilization"] is None and acts["A"]["queue_health"] == "unknown"
    # Ranked by the time cases spend getting to each activity.
    assert body["per_activity"][0]["activity"] == "C"


async def test_queue_mining_with_start_times_splits_wait_and_work(audit):
    """A -> B. B is enabled when A completes, starts 2 h later and takes 1 h.

    Ten cases, one a day, one resource: lambda = 10 / (9 days + 3 h) per hour
    and mu = 1 per hour, so rho = lambda.
    """
    rows = []
    for i in range(10):
        t = syn.T0 + timedelta(days=i)
        rows.append({"case": f"c{i}", "activity": "A", "timestamp": syn._iso(t),
                     "start_timestamp": syn._iso(t), "resource": "ann"})
        rows.append({"case": f"c{i}", "activity": "B", "timestamp": syn._iso(t + timedelta(hours=3)),
                     "start_timestamp": syn._iso(t + timedelta(hours=2)), "resource": "bob"})
    lid = await audit.add_log(pd.DataFrame(rows), name="start.csv")
    body = await audit.get(f"/mining/queue-mining/{lid}")
    assert body["summary"]["timing_basis"] == "start_and_complete" and body["summary"]["note"] is None
    b = {a["activity"]: a for a in body["per_activity"]}["B"]
    assert b["actual_avg_wait_time_s"] == 2 * HOUR
    assert b["wait_decomposition"]["processing_s"] == HOUR
    assert b["wait_decomposition"]["processing_measured"] is True
    assert b["service_rate_per_hour"] == 1.0
    lam = 10 / ((9 * DAY + 3 * HOUR) / HOUR)
    assert b["utilization"] == pytest.approx(lam, rel=1e-3)
    assert b["utilization_is_upper_bound"] is False and b["queue_health"] == "healthy"
    assert body["summary"]["max_utilization_activity"] == "B"


# ─── insights (A-205, A-206, A-207) ──────────────────────────────────────────


def _cases(spec: list[tuple[list[str], float]], gap_days: float = 1.0) -> pd.DataFrame:
    """One case per spec entry, starting ``gap_days`` apart; events evenly spaced."""
    rows = []
    for n, (seq, total) in enumerate(spec):
        start = syn.T0 + timedelta(days=gap_days * n)
        step = total / max(len(seq) - 1, 1)
        for j, act in enumerate(seq):
            rows.append({"case": f"c{n:03d}", "activity": act,
                         "timestamp": syn._iso(start + timedelta(seconds=step * j)), "resource": "r1"})
    return pd.DataFrame(rows)


async def test_insights_still_report_a_real_slowdown(audit):
    """Every case finishes before the extract ends; the later half takes twice as long.

    The split puts the median start (case 50, a 20-day case) in the first
    half: 51 cases averaging 520 / 51 days against 49 cases of 20 days.
    """
    spec = [(["A", "B", "C"], 10 * DAY)] * 50 + [(["A", "B", "C"], 20 * DAY)] * 50
    lid = await audit.add_log(_cases(spec), name="slower.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    drift = [i for i in body["insights"] if i["category"] == "drift"]
    assert [d["title"] for d in drift] == ["Process is getting slower over time"]
    assert drift[0]["metric_value"] == pytest.approx(20 / (520 / 51) - 1)


async def test_insights_duration_spread_ignores_single_event_variants(audit):
    """A one-event variant takes 0 s and is left out: the median of the timed
    variants (10 days, 1 day, 1 hour) is 1 day, not 1 hour."""
    spec = (
        [(["A", "B", "C"], 10 * DAY)] * 10 + [(["A", "C"], DAY)] * 3 + [(["A", "B"], HOUR)] * 3
        + [(["A"], 0)] * 2 + [(["B"], 0)] * 2
    )
    lid = await audit.add_log(_cases(spec), name="spread.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    spread = [i for i in body["insights"] if i["title"] == "Large duration spread between variants"]
    assert spread and spread[0]["metric_value"] == pytest.approx(10.0)


# ─── case overlap (A-208) ────────────────────────────────────────────────────


async def test_case_overlap_average_and_series_are_work_in_progress(audit):
    """bottleneck_log: 30 cases, one a day, each open 5 days 2 hours.

    Time-weighted average = 30 x 5.083 days of open case time over a span of
    29 + 5.083 days = 4.474. The series never exceeds the peak of 6.
    """
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/case-overlap/{lid}")
    case_days = exp["case_duration_seconds"] / DAY
    assert body["avg_overlap"] == pytest.approx(30 * case_days / (29 + case_days), abs=1e-3)
    series = body["concurrency"]
    assert 2 <= len(series) <= 300
    assert max(p["open_cases"] for p in series) <= body["max_overlap"] == 6
    assert series[0]["open_cases"] == 1 and series[-1]["open_cases"] == 1
    assert pd.Timestamp(series[0]["timestamp"]) == syn.T0


async def test_case_overlap_insight_uses_concurrency(audit):
    """Ten short cases on day 0 and one more each day after: peak 11, average
    well under 2, so the workload insight fires with the true numbers."""
    rows = []
    for i in range(10):
        rows += [{"case": f"burst{i}", "activity": a, "timestamp": syn._iso(syn.T0 + timedelta(hours=h)),
                  "resource": "r"} for h, a in ((0, "A"), (1, "B"))]
    for d in range(1, 60):
        t = syn.T0 + timedelta(days=d)
        rows += [{"case": f"day{d}", "activity": a, "timestamp": syn._iso(t + timedelta(hours=h)), "resource": "r"}
                 for h, a in ((0, "A"), (1, "B"))]
    lid = await audit.add_log(pd.DataFrame(rows), name="burst.csv")
    overlap = await audit.get(f"/mining/case-overlap/{lid}")
    assert overlap["max_overlap"] == 10
    body = await audit.get(f"/mining/insights/{lid}")
    load = [i for i in body["insights"] if i["title"].startswith("Peak concurrent load")]
    assert load and load[0]["metric_value"] == 10
    assert f"{overlap['avg_overlap']:.1f} cases are open" in load[0]["description"]


# ─── temporal profile (A-123) ────────────────────────────────────────────────


def test_temporal_profile_python_path_matches_a_brute_force_reference():
    """Every a-before-b pair in every case, gaps from seconds to weeks, timestamps
    near 2024 epoch seconds. The two-pass variance matches a direct computation."""
    import itertools
    import statistics

    from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
    from app.services.mining.performance import get_temporal_profile

    rows = []
    for c in range(60):
        t = pd.Timestamp("2024-02-01T00:00:00Z") + pd.Timedelta(hours=13 * c)
        seq = ["A", "B", "A", "C"] if c % 3 else ["A", "C", "B"]
        for j, act in enumerate(seq):
            t = t + pd.Timedelta(seconds=(17 * c + 5) ** (1 + j % 2) + j)
            rows.append({CASE_COL: f"c{c}", ACTIVITY_COL: act, TIMESTAMP_COL: t})
    df = pd.DataFrame(rows)
    got = {(p["source"], p["target"]): p for p in get_temporal_profile(df)["profiles"]}

    deltas: dict[tuple[str, str], list[float]] = {}
    for _cid, g in df.groupby(CASE_COL, sort=False):
        ev = list(zip(g[ACTIVITY_COL], g[TIMESTAMP_COL]))
        for (a, ta), (b, tb) in itertools.combinations(ev, 2):
            deltas.setdefault((a, b), []).append((tb - ta).total_seconds())
    assert set(got) == set(deltas)
    for pair, xs in deltas.items():
        assert got[pair]["mean"] == pytest.approx(statistics.fmean(xs), rel=1e-12)
        sd = statistics.stdev(xs) if len(xs) > 1 else 0.0
        assert got[pair]["stdev"] == pytest.approx(sd, rel=1e-9, abs=1e-9)


# ─── sampling disclosure (A-124) ─────────────────────────────────────────────


async def test_sampled_analyses_say_so(audit, monkeypatch):
    from app.services.mining import advanced_discovery

    lid = await audit.add_running_example()
    full = await audit.get(f"/mining/features/{lid}")
    assert full["sampled"] is False and full["cases_used"] == full["cases_in_log"] == 6

    monkeypatch.setattr(advanced_discovery, "_MAX_CASES_FOR_ML", 3)
    lid = await audit.add_running_example()  # a fresh id, so nothing is cached
    for path in ("features", "discover-correlation", "discover-ilp"):
        body = await audit.get(f"/mining/{path}/{lid}")
        assert body["sampled"] is True, path
        assert (body["cases_used"], body["cases_in_log"]) == (3, 6), path
        assert "first 3 of 6 cases" in body["sample_note"], path
    feats = await audit.get(f"/mining/features/{lid}")
    assert feats["total_cases"] == len(feats["rows"]) == 3


# ─── data quality (A-215) ────────────────────────────────────────────────────


async def test_quality_reports_dropped_rows_against_rows_read(audit):
    from tests.audit.ground_truth import performance as perf

    df, exp = perf.blank_case_id_log()
    lid = await audit.add_log(df, name="blank.csv")
    body = await audit.get(f"/mining/quality/{lid}")
    assert body["rows_read"] == exp["rows"] and body["total_events"] == exp["rows"] - exp["blank_case_rows"]
    dropped = [i for i in body["issues"] if i["affected_count"] == exp["blank_case_rows"]]
    assert dropped and dropped[0]["affected_percentage"] == 30.0
    assert body["overall_score"] < 100


async def test_quality_counts_every_event_that_comes_after_a_later_one(audit):
    """File order A(t5), B(t1), C(t2): both B and C come after A, which is later."""
    rows = [
        {"case": "c1", "activity": "A", "timestamp": "2024-01-01T05:00:00Z", "resource": "r"},
        {"case": "c1", "activity": "B", "timestamp": "2024-01-01T01:00:00Z", "resource": "r"},
        {"case": "c1", "activity": "C", "timestamp": "2024-01-01T02:00:00Z", "resource": "r"},
        {"case": "c2", "activity": "A", "timestamp": "2024-01-01T01:00:00Z", "resource": "r"},
        {"case": "c2", "activity": "B", "timestamp": "2024-01-01T02:00:00Z", "resource": "r"},
    ]
    lid = await audit.add_log(pd.DataFrame(rows), name="order.csv")
    body = await audit.get(f"/mining/quality/{lid}")
    order = [i for i in body["issues"] if i["category"] == "timestamps"]
    assert order and order[0]["affected_count"] == 2


def test_quality_without_a_file_report_still_runs():
    from app.services.data_quality import compute_data_quality
    from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL

    df = pd.DataFrame({
        CASE_COL: ["a", "a", "b"],
        ACTIVITY_COL: ["X", "Y", "X"],
        TIMESTAMP_COL: pd.to_datetime(["2024-01-02", "2024-01-01", "2024-01-01"], utc=True),
    })
    out = compute_data_quality(df)
    assert out["rows_read"] == 3
    assert any(i["category"] == "timestamps" and i["affected_count"] == 1 for i in out["issues"])


# ─── batches (A-013, Python path) ────────────────────────────────────────────


def _batch_rows(spec: list[tuple[str, str, str, str]]) -> pd.DataFrame:
    """(case, activity, resource, HH:MM on 2024-01-01) rows."""
    return pd.DataFrame([
        {"case": c, "activity": a, "resource": r, "timestamp": f"2024-01-01T{t}:00Z"} for c, a, r, t in spec
    ])


async def test_batches_cluster_by_15_minute_gaps(audit):
    """Planted: ann checks c1-c3 at 09:00, 09:10, 09:20 (one chain: every gap
    is 10 min), then c4 at 13:00 (alone, hours later). bob approves c1 and
    c2 at the same instant, 10:00. ann's 09:00 Approve is alone; an event
    without a resource never counts."""
    spec = [
        ("c1", "Check", "ann", "09:00"), ("c2", "Check", "ann", "09:10"), ("c3", "Check", "ann", "09:20"),
        ("c4", "Check", "ann", "13:00"),
        ("c1", "Approve", "bob", "10:00"), ("c2", "Approve", "bob", "10:00"),
        ("c3", "Approve", "ann", "09:30"), ("c4", "Approve", None, "13:05"),
    ]
    lid = await audit.add_log(_batch_rows(spec), name="batches.csv")
    body = await audit.get(f"/mining/batches/{lid}")
    got = [(b["activity"], b["resource"], b["batch_type"], b["num_cases"],
            pd.Timestamp(b["start_time"]).strftime("%H:%M"), pd.Timestamp(b["end_time"]).strftime("%H:%M"))
           for b in body["batches"]]
    assert got == [
        ("Check", "ann", "Concurrent batching", 3, "09:00", "09:20"),
        ("Approve", "bob", "Simultaneous", 2, "10:00", "10:00"),
    ]


def test_batches_gap_rule_splits_at_more_than_15_minutes_and_sorts():
    from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL
    from app.services.mining.performance import get_batches

    rows = []
    # 16 minutes apart: two separate pairs, not one batch of four.
    for i, minute in enumerate((0, 1, 17, 18)):
        rows.append((f"k{i}", "Pay", "zed", pd.Timestamp("2024-01-02T08:00Z") + pd.Timedelta(minutes=minute)))
    # Exactly 15 minutes apart still chains.
    for i, minute in enumerate((0, 15, 30)):
        rows.append((f"m{i}", "Ship", "amy", pd.Timestamp("2024-01-02T08:00Z") + pd.Timedelta(minutes=minute)))
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL, RESOURCE_COL, TIMESTAMP_COL])
    got = [(b["activity"], b["num_cases"], b["start_time"][11:16]) for b in get_batches(df)["batches"]]
    # Most cases first, then activity, resource, start.
    assert got == [("Ship", 3, "08:00"), ("Pay", 2, "08:00"), ("Pay", 2, "08:17")]
