"""Track 1 audit: drift, insights, the HTML report and the CSV/Excel exports.

All calls go through the REST endpoints with the ``audit`` fixture. Planted
answers come from ``ground_truth/synthetic.py`` and ``ground_truth/performance.py``.
Tests marked xfail(strict=True) document a wrong result; the reason starts
with the finding id in docs/audits/2026-12-15/analytics-scorecard.md.
"""

from __future__ import annotations

import csv
import io

import pandas as pd
import pytest

from tests.audit.analytics_support import EXAMPLES
from tests.audit.ground_truth import performance as perf
from tests.audit.ground_truth import synthetic as syn

pytestmark = pytest.mark.asyncio


# ─── drift ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("window", ["day", "week", "50cases"])
async def test_drift_finds_planted_change_with_day_week_and_case_windows(audit, window):
    df, exp = syn.drift_log()
    lid = await audit.add_log(df, name=f"drift-{window}.csv")
    body = await audit.get(f"/mining/drift/{lid}", window=window)
    assert body["summary"]["total_windows"] >= 2
    top = body["drifts"][0]  # sorted by JSD, most significant first
    ts = pd.Timestamp(top["timestamp"])
    # The detected window must contain the change (case-count windows are
    # 50 days wide, so allow that much slack).
    slack = pd.Timedelta(days=50 if window == "50cases" else 7)
    assert abs(ts - exp["change_ts"]) <= slack
    assert {tuple(e) for e in top["added_edges"]} >= {("A", "X"), ("X", "Y"), ("Y", "C")}


@pytest.mark.xfail(strict=True, reason="A-201: month windows call to_period('ME'), which pandas rejects; drift returns nothing")
@pytest.mark.parametrize("window", ["auto", "month"])
async def test_drift_month_and_auto_windows(audit, window):
    # 240 days: "auto" resolves to month windows.
    df, exp = syn.drift_log()
    lid = await audit.add_log(df, name=f"drift-{window}.csv")
    body = await audit.get(f"/mining/drift/{lid}", window=window)
    assert body["summary"]["total_windows"] >= 8
    assert body["summary"]["total_drifts"] >= 1


@pytest.mark.xfail(strict=True, reason="A-201: drift on the sepsis sample (575 days, auto -> month) returns zero windows")
async def test_drift_auto_on_sepsis_has_windows(audit):
    lid = await audit.add_log(
        None, name="sepsis.csv", csv_path=EXAMPLES / "sepsis.csv",
        case="case_id", activity="activity", timestamp="timestamp", resource="resource",
    )
    body = await audit.get(f"/mining/drift/{lid}")
    assert body["summary"]["total_windows"] > 0


async def test_drift_single_case_has_one_window_and_no_drift(audit):
    df, _ = syn.single_case_log()
    lid = await audit.add_log(df, name="one.csv")
    body = await audit.get(f"/mining/drift/{lid}")
    assert body["summary"] == {"total_windows": 1, "total_drifts": 0, "avg_jsd": 0.0, "max_jsd": 0.0}


# ─── insights ────────────────────────────────────────────────────────────────


def _by_category(body: dict, category: str) -> list[dict]:
    return [i for i in body["insights"] if i["category"] == category]


async def test_insights_planted_rework_batch_and_wait(audit):
    df, exp = syn.rework_log()
    lid = await audit.add_log(df, name="rw.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    rw = _by_category(body, "rework")
    assert any(i["title"] == "25% of cases involve rework" for i in rw)
    assert any("5 out of 20 cases" in i["description"] for i in rw)

    df, exp = syn.batching_log()
    lid = await audit.add_log(df, name="batch.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    batch = _by_category(body, "batch")
    assert batch and batch[0]["metric_value"] == exp["batch_size"]

    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    wait = _by_category(body, "waiting_time")
    assert wait[0]["title"] == 'Cases wait longest between "B" and "C"'
    assert wait[0]["metric_value"] == exp["slowest_edge_seconds"]


@pytest.mark.xfail(strict=True, reason="A-204: four-eyes insight counts compliant cases as violations (pm4py filter keeps compliant cases)")
async def test_insights_four_eyes_counts_violations(audit):
    df, exp = syn.four_eyes_log()
    lid = await audit.add_log(df, name="4e.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    comp = _by_category(body, "compliance")
    assert comp and comp[0]["metric_value"] == len(exp["violating_cases"])


@pytest.mark.xfail(strict=True, reason="A-204: insights reports 24 of 24 four-eyes violations on a log with none")
async def test_insights_no_four_eyes_claim_without_violations(audit):
    df, _ = syn.batching_log()  # Submit by "clerk", Approve by "batcher" or "solo"
    lid = await audit.add_log(df, name="batch.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    assert _by_category(body, "compliance") == []


@pytest.mark.xfail(strict=True, reason="A-205: 'fastest variant' in the duration-spread insight is the most frequent one")
async def test_insights_duration_spread_uses_fastest_variant(audit):
    df, exp = perf.variant_duration_log()
    lid = await audit.add_log(df, name="vd.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    spread = [i for i in _by_category(body, "duration") if i["title"] == "Large duration spread between variants"]
    assert spread and spread[0]["metric_value"] == pytest.approx(exp["true_ratio"])


@pytest.mark.xfail(strict=True, reason="A-206: split-half 'process is getting faster' fires on a stationary log cut off by the extract date")
async def test_insights_no_drift_claim_from_incomplete_trailing_cases(audit):
    df, exp = perf.truncated_stationary_log()
    lid = await audit.add_log(df, name="trunc.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    assert _by_category(body, "drift") == []


@pytest.mark.xfail(strict=True, reason="A-207: insights on an empty log claim critical 'Low process conformance (0%)'")
async def test_insights_empty_log_has_no_conformance_alarm(audit):
    df, _ = syn.single_case_log()
    df["case"] = ""
    lid = await audit.add_log(df, name="empty.csv")
    body = await audit.get(f"/mining/insights/{lid}")
    assert not [i for i in body["insights"] if i["severity"] == "critical"]


# ─── report ──────────────────────────────────────────────────────────────────


async def test_report_numbers_match_statistics(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/mining/report/{lid}")
    html = body["html"]
    assert "<td>Total Cases</td><td><strong>6</strong>" in html
    assert "<td>Total Events</td><td><strong>42</strong>" in html
    assert "<td>Median Case Duration</td><td><strong>9.4d</strong>" in html  # 815,940 s
    assert body["event_log_name"] == "running-example.csv"


@pytest.mark.xfail(strict=True, reason="A-214: report HTML inserts activity and log names without escaping")
async def test_report_escapes_activity_names(audit):
    df, exp = perf.special_chars_log()
    lid = await audit.add_log(df, name="special.csv")
    html = (await audit.get(f"/mining/report/{lid}"))["html"]
    assert "<b>Pay</b>" not in html and "R&D <review>" not in html
    assert "&lt;b&gt;Pay&lt;/b&gt;" in html


# ─── exports ─────────────────────────────────────────────────────────────────


def _csv_rows(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


async def test_csv_export_cases_and_statistics_match_rest(audit):
    lid = await audit.add_running_example()
    r = await audit.raw("GET", f"/mining/export/{lid}/csv", analysis="cases")
    assert r.status_code == 200
    rows = {row["case_id"]: row for row in _csv_rows(r.text)}
    cases = {c["case_id"]: c for c in (await audit.get(f"/mining/cases/{lid}"))["cases"]}
    assert rows.keys() == cases.keys()
    for cid, c in cases.items():
        assert float(rows[cid]["duration_seconds"]) == c["duration_seconds"]
        assert rows[cid]["variant"] == c["variant"]
    r = await audit.raw("GET", f"/mining/export/{lid}/csv", analysis="statistics")
    stats = {row["metric"]: row["value"] for row in _csv_rows(r.text)}
    rest = await audit.get(f"/mining/statistics/{lid}")
    assert float(stats["median_case_duration"]) == rest["median_case_duration"]
    r = await audit.raw("GET", f"/mining/export/{lid}/excel", analysis="variants")
    assert r.status_code == 200
    xl = pd.read_excel(io.BytesIO(r.content))
    assert len(xl) == 6 and xl["activities"].str.contains("register request").all()
    r = await audit.raw("GET", f"/mining/export/{lid}/csv", analysis="nope")
    assert r.status_code == 400


@pytest.mark.xfail(strict=True, reason="A-212: CSV export of variants writes an empty 'activities' column")
async def test_csv_export_variants_includes_the_path(audit):
    lid = await audit.add_running_example()
    r = await audit.raw("GET", f"/mining/export/{lid}/csv", analysis="variants")
    rows = _csv_rows(r.text)
    assert len(rows) == 6
    assert all("register request" in row["activities"] for row in rows)


@pytest.mark.xfail(strict=True, raises=AttributeError,
                   reason="A-213: export with analysis=features calls a missing engine method (500)")
async def test_export_features(audit):
    lid = await audit.add_running_example()
    r = await audit.raw("GET", f"/mining/export/{lid}/csv", analysis="features")
    assert r.status_code == 200


# ─── A-022: share of case duration above 100% (added by the parent track) ────


@pytest.mark.asyncio
@pytest.mark.xfail(strict=True, reason="A-022: handoff insight divides one edge's wait by the mean duration of all cases")
async def test_handoff_share_of_case_duration_is_at_most_100_percent(audit):
    """Nine cases go A -> C in 1 hour; one case goes A -> X -> C and waits
    10 days between X and C. The X -> C wait is about 95% of that case's
    duration, but the insight divides it by the mean duration of all ten
    cases (about 1 day) and reports roughly 900%."""
    import re
    from datetime import datetime, timedelta, timezone

    import pandas as pd

    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(9):
        start = t0 + timedelta(days=i)
        rows += [{"case": f"c{i}", "activity": "A", "timestamp": start, "resource": "r"},
                 {"case": f"c{i}", "activity": "C", "timestamp": start + timedelta(hours=1), "resource": "r"}]
    start = t0 + timedelta(days=20)
    rows += [{"case": "slow", "activity": "A", "timestamp": start, "resource": "r"},
             {"case": "slow", "activity": "X", "timestamp": start + timedelta(hours=12), "resource": "r"},
             {"case": "slow", "activity": "C", "timestamp": start + timedelta(days=10, hours=12), "resource": "r"}]
    df = pd.DataFrame(rows)
    df["timestamp"] = df["timestamp"].map(lambda t: t.strftime("%Y-%m-%dT%H:%M:%SZ"))
    log_id = await audit.add_log(df, name="handoff.csv")
    body = await audit.get(f"/mining/insights/{log_id}")
    shares = [
        float(m.group(1))
        for ins in body["insights"] if ins.get("category") == "waiting_time"
        for m in [re.search(r"(\d+)% of total case duration", ins.get("description", ""))] if m
    ]
    assert shares, body["insights"]
    assert max(shares) <= 100, shares
