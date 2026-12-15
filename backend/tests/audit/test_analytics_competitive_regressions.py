"""Regression tests for the wave 2 fixes to the competitive and analytics routers.

The proof tests for each finding live next to the audit (test_analytics_competitive*.py
and test_analytics_eventloop.py). These cover what the fixes added on top: cache
behaviour, the new inputs and fields, and the paths the proofs don't reach.
"""

from __future__ import annotations

import gc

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
