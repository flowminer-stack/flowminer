"""Regression tests for the wave 2 fixes to the competitive and analytics routers.

The proof tests for each finding live next to the audit (test_analytics_competitive*.py
and test_analytics_eventloop.py). These cover what the fixes added on top: cache
behaviour, the new inputs and fields, and the paths the proofs don't reach.
"""

from __future__ import annotations

import gc
import threading

import numpy as np
import pandas as pd
import pytest

from tests.audit.analytics_competitive_fake_accel import enable_fake_accel

HOUR = 3600.0


def _frame(gap_hours: float, n_cases: int = 3) -> pd.DataFrame:
    rows = []
    for i in range(n_cases):
        for j, a in enumerate("ABC"):
            rows.append({"case:concept:name": f"c{i}", "concept:name": a,
                         "time:timestamp": pd.Timestamp("2024-01-01", tz="UTC")
                         + pd.Timedelta(hours=gap_hours * j + i)})
    return pd.DataFrame(rows)


# ─── Transition cache (A-501) ────────────────────────────────────────────────


def test_transition_cache_hits_for_the_same_frame(monkeypatch):
    from app.services import transition_cache

    enable_fake_accel(monkeypatch)
    df = _frame(1)
    first = transition_cache.get_transitions(df)
    assert transition_cache.get_transitions(df) is first
    # A copy is another frame: it gets its own entry, with the same numbers.
    other = transition_cache.get_transitions(df.copy())
    assert other is not first
    assert np.allclose(other.duration_secs, first.duration_secs)


def test_transition_cache_does_not_keep_frames_alive(monkeypatch):
    import weakref

    from app.services import transition_cache

    enable_fake_accel(monkeypatch)
    df = _frame(1)
    transition_cache.get_transitions(df)
    ref = weakref.ref(df)
    del df
    gc.collect()
    assert ref() is None


def test_transition_cache_drops_an_entry_whose_frame_changed_length(monkeypatch):
    from app.services import transition_cache

    enable_fake_accel(monkeypatch)
    df = _frame(1)
    transition_cache.get_transitions(df)
    df.drop(index=df.index[-1], inplace=True)
    td = transition_cache.get_transitions(df)
    assert len(td.duration_secs) == len(df)


# ─── Filter expression contains (A-507) ──────────────────────────────────────


@pytest.mark.asyncio
async def test_filter_expression_resource_contains_and_equality(audit):
    from tests.audit.analytics_support import running_example_df
    from tests.audit.ground_truth import reference as ref

    lid = await audit.add_running_example()
    norm = ref.normalise(running_example_df())

    async def run(expr):
        body = await audit.post("/competitive/filter-expression", {"event_log_id": lid, "expression": expr})
        return set(body["case_ids"]), body["warnings"]

    with_sue = {c for c, g in norm.groupby("case") if "Sue" in set(g["resource"])}
    assert await run('resource contains "Su"') == (with_sue, [])
    # Equality still means the whole name.
    assert await run('resource = "Su"') == (set(), [])
    assert await run('activity = "examine"') == (set(), [])


# ─── Competitive handlers: off the event loop and cached (A-001, A-018) ─────


def _competitive_calls(lid: str, case_ids: list[str], activity: str = "Check") -> list[tuple]:
    return [
        ("POST", "/competitive/whatif-bottleneck", {"event_log_id": lid, "activity": activity, "speedup_pct": 30}, {}),
        ("GET", f"/competitive/automation-candidates/{lid}", None, {}),
        ("GET", f"/competitive/variant-evolution/{lid}", None, {"granularity": "week"}),
        ("GET", f"/competitive/attribute-histogram/{lid}", None, {"attribute": "org:resource"}),
        ("GET", f"/competitive/activity-treemap/{lid}", None, {"activity": activity}),
        ("GET", f"/competitive/case-gantt/{lid}", None, {}),
        ("POST", "/competitive/cohort-significance",
         {"event_log_id": lid, "cohort_a_cases": case_ids[:500], "cohort_b_cases": case_ids[500:1000]}, {}),
        ("GET", f"/competitive/compliance-matrix/{lid}", None, {"segment_by": "org:resource"}),
        ("GET", f"/competitive/inter-app-graph/{lid}", None, {"app_column": "org:resource"}),
        ("GET", f"/competitive/app-team-heatmap/{lid}", None, {"app_column": "concept:name"}),
        ("POST", "/competitive/filter-expression", {"event_log_id": lid, "expression": "case.duration > 1h"}, {}),
        ("POST", "/competitive/bpmn-q", {"event_log_id": lid, "pattern": f"{activity} -> ?"}, {}),
        ("POST", "/competitive/hierarchy", {"event_log_id": lid, "rules": [{"pattern": "^(Check|Approve)", "bucket": "Review"}]}, {}),
    ]


class _ThreadCheckedFrame(pd.DataFrame):
    """A frame that records which threads touch it. Frames derived from it
    are plain DataFrames, so only the handler's first steps are seen, which
    is where inline work would start."""

    touched: list = []

    @property
    def _constructor(self):
        return pd.DataFrame

    def _seen(self):
        type(self).touched.append(threading.get_ident())

    def __getitem__(self, key):
        self._seen()
        return super().__getitem__(key)

    def groupby(self, *a, **k):
        self._seen()
        return super().groupby(*a, **k)

    def sort_values(self, *a, **k):
        self._seen()
        return super().sort_values(*a, **k)

    def copy(self, *a, **k):
        self._seen()
        return super().copy(*a, **k)

    def dropna(self, *a, **k):
        self._seen()
        return super().dropna(*a, **k)


def check_frames_stay_off_the_loop(monkeypatch, router_module) -> list:
    """Hand the router thread-checked frames; return the list of thread ids."""
    original = router_module._load_event_log_and_df
    _ThreadCheckedFrame.touched = []

    async def load(*a, **k):
        event_log, df = await original(*a, **k)
        return event_log, _ThreadCheckedFrame(df)

    monkeypatch.setattr(router_module, "_load_event_log_and_df", load)
    return _ThreadCheckedFrame.touched


@pytest.mark.asyncio
async def test_competitive_handlers_compute_off_the_event_loop(audit, monkeypatch):
    from app.api import process_analytics
    from tests.audit.analytics_support import running_example_df

    lid = await audit.add_running_example()
    case_ids = sorted(running_example_df()["case"].unique())
    touched = check_frames_stay_off_the_loop(monkeypatch, process_analytics)
    loop_thread = threading.get_ident()
    for method, path, body, params in _competitive_calls(lid, case_ids, activity="decide"):
        before = len(touched)
        r = await audit.raw(method, path, body, **params)
        assert r.status_code == 200, f"{path}: {r.text[:300]}"
        assert len(touched) > before, f"{path}: the check saw no work"
        assert loop_thread not in touched[before:], f"{path}: pandas ran on the event loop"


@pytest.mark.asyncio
async def test_competitive_handlers_keep_the_event_loop_responsive(audit):
    from tests.audit.test_analytics_eventloop import STALL_BUDGET_S, _max_stall, _warm_df, _wide_log

    df = _wide_log()
    lid = await audit.add_log(df, name="wide.csv")
    await _warm_df(audit, lid)
    case_ids = sorted(df["case"].unique())
    for method, path, body, params in _competitive_calls(lid, case_ids):
        stall, r = await _max_stall(audit.raw(method, path, body, **params))
        assert r.status_code == 200, f"{path}: {r.text[:300]}"
        assert stall < STALL_BUDGET_S, f"{path}: event loop blocked for {stall:.3f}s"


@pytest.mark.asyncio
async def test_competitive_results_are_cached_until_the_log_changes(audit, monkeypatch):
    from app.api import process_analytics
    from app.api._mining_deps import _clear_cache_for_event_log
    from tests.audit.analytics_support import running_example_df

    lid = await audit.add_running_example()
    case_ids = sorted(running_example_df()["case"].unique())
    calls = _competitive_calls(lid, case_ids, activity="decide")
    first = []
    for method, path, body, params in calls:
        r = await audit.raw(method, path, body, **params)
        first.append((r.status_code, r.json()))

    async def no_load(*_a, **_k):
        raise AssertionError("recomputed instead of using the cache")

    monkeypatch.setattr(process_analytics, "_load_event_log_and_df", no_load)
    for (method, path, body, params), (status, payload) in zip(calls, first):
        r = await audit.raw(method, path, body, **params)
        assert (r.status_code, r.json()) == (status, payload), path

    # A mapping change or a new file clears the log's results.
    _clear_cache_for_event_log(lid)
    with pytest.raises(AssertionError, match="recomputed"):
        await audit.raw("GET", f"/competitive/case-gantt/{lid}")


# ─── Automation ROI prices work time only (A-503, A-515) ────────────────────


def _work_log(with_lifecycle: bool) -> pd.DataFrame:
    """A takes 10 min of work, B 30 min. B waits 2 days before C starts.
    C has no start time in the start-column variant."""
    t0 = pd.Timestamp("2024-03-04T09:00:00Z")
    rows = []
    for i in range(6):
        base = t0 + pd.Timedelta(days=i)
        steps = [("A", 0, 10), ("B", 60, 30), ("C", 60 + 2 * 24 * 60, 15)]
        for act, start_min, work_min in steps:
            start = base + pd.Timedelta(minutes=start_min)
            end = start + pd.Timedelta(minutes=work_min)
            if with_lifecycle:
                rows.append({"case": f"c{i}", "activity": act, "lifecycle:transition": "start",
                             "timestamp": start.isoformat(), "resource": "r"})
                rows.append({"case": f"c{i}", "activity": act, "lifecycle:transition": "complete",
                             "timestamp": end.isoformat(), "resource": "r"})
            else:
                rows.append({"case": f"c{i}", "activity": act, "timestamp": end.isoformat(),
                             "start_timestamp": start.isoformat() if act != "C" else "",
                             "resource": "r"})
    return pd.DataFrame(rows)


@pytest.mark.asyncio
async def test_automation_prices_measured_work_from_start_timestamps(audit):
    lid = await audit.add_log(_work_log(with_lifecycle=False))
    body = await audit.get(f"/competitive/automation-candidates/{lid}",
                           hourly_cost=60, automation_rate=0.5)
    assert body["work_time_source"] == "start_timestamps"
    c = {x["activity"]: x for x in body["candidates"]}
    assert c["B"]["work_time_basis"] == "measured"
    assert c["B"]["work_seconds_per_run"] == pytest.approx(30 * 60)
    assert c["B"]["estimated_hours_saved"] == pytest.approx(6 * 0.5 * 0.5)
    assert c["B"]["estimated_cost_saved"] == pytest.approx(6 * 0.5 * 0.5 * 60)
    # The 2-day wait after B is reported, not priced.
    assert c["B"]["avg_gap_to_next_seconds"] == pytest.approx(2 * 86400 - 30 * 60 + 15 * 60)
    # C has no start time: unpriced until the caller says how long a run takes.
    assert c["C"]["work_time_basis"] is None and c["C"]["estimated_cost_saved"] is None
    assert [x["activity"] for x in body["candidates"]] == ["B", "A", "C"]

    with_minutes = await audit.get(f"/competitive/automation-candidates/{lid}",
                                   hourly_cost=60, automation_rate=0.5, minutes_per_run=20)
    c = {x["activity"]: x for x in with_minutes["candidates"]}
    assert c["C"]["work_time_basis"] == "assumed"
    assert c["C"]["total_work_seconds"] == pytest.approx(6 * 20 * 60)
    # Measured activities keep their measured time.
    assert c["B"]["work_seconds_per_run"] == pytest.approx(30 * 60)


@pytest.mark.asyncio
async def test_automation_pairs_lifecycle_start_and_complete(audit):
    lid = await audit.add_log(_work_log(with_lifecycle=True))
    body = await audit.get(f"/competitive/automation-candidates/{lid}")
    assert body["work_time_source"] == "lifecycle"
    c = {x["activity"]: x for x in body["candidates"]}
    # One run per start/complete pair, not one per event.
    assert {a: x["frequency"] for a, x in c.items()} == {"A": 6, "B": 6, "C": 6}
    assert c["A"]["work_seconds_per_run"] == pytest.approx(10 * 60)
    assert c["C"]["work_seconds_per_run"] == pytest.approx(15 * 60)
    assert c["A"]["measured_runs"] == 6


@pytest.mark.asyncio
async def test_automation_states_its_assumptions_and_span(audit):
    from tests.audit.ground_truth import synthetic as syn

    df, _ = syn.bottleneck_log(10)
    lid = await audit.add_log(df)
    body = await audit.get(f"/competitive/automation-candidates/{lid}",
                           hourly_cost=40, automation_rate=0.25)
    text = " ".join(body["assumptions"])
    assert "one timestamp per event" in text
    assert "not one year" in text
    assert "25%" in text and "40 per hour" in text
    assert body["log_span_days"] == pytest.approx((9 * 86400 + 5 * 86400 + 2 * 3600) / 86400)
    r = await audit.raw("GET", f"/competitive/automation-candidates/{lid}", automation_rate=1.5)
    assert r.status_code == 422
