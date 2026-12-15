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
