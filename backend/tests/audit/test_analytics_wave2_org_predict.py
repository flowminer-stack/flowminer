"""Regression tests for the wave 2 fixes to organisation, prediction,
simulation and comparison analytics (A-3NN, A-017, U-009, U-034).

The proof tests for each finding live in ``test_analytics_org.py`` and
``test_analytics_predict.py``. The tests here cover edge cases of the fixes
that those proofs don't reach.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL
from tests.audit.ground_truth import org as gt
from tests.audit.ground_truth import synthetic as syn

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
DAY = 86400.0
HOUR = 3600.0


def _events(rows: list[tuple]) -> pd.DataFrame:
    """(case, activity, hours after T0, resource) tuples as a loaded frame."""
    return pd.DataFrame([
        {CASE_COL: c, ACTIVITY_COL: a, TIMESTAMP_COL: T0 + timedelta(hours=h), RESOURCE_COL: r}
        for c, a, h, r in rows
    ])


# ─── Four eyes (A-301, A-204) ────────────────────────────────────────────────


def test_four_eyes_lists_every_shared_resource():
    from app.services.mining.org_mining import check_four_eyes

    df = _events([
        ("1", "Request", 0, "eve"), ("1", "Request", 1, "bob"),
        ("1", "Approve", 2, "eve"), ("1", "Approve", 3, "bob"),
        ("2", "Request", 0, "ann"), ("2", "Approve", 1, "boss"),
        ("3", "Request", 0, None), ("3", "Approve", 1, None),
    ])
    res = check_four_eyes(df, "Request", "Approve")
    assert res["total_cases"] == 3
    assert res["violating_cases"] == 1
    assert res["violations"] == [
        {"case_id": "1", "resource": "bob"}, {"case_id": "1", "resource": "eve"},
    ]


def test_four_eyes_same_activity_needs_two_events_by_one_person():
    from app.services.mining.org_mining import check_four_eyes

    df = _events([
        ("1", "Sign", 0, "eve"), ("1", "Sign", 1, "eve"),
        ("2", "Sign", 0, "eve"), ("2", "Sign", 1, "bob"),
    ])
    res = check_four_eyes(df, "Sign", "Sign")
    assert res["violations"] == [{"case_id": "1", "resource": "eve"}]


def test_four_eyes_without_resource_column():
    from app.services.mining.org_mining import check_four_eyes

    df = _events([("1", "Request", 0, "eve")]).drop(columns=[RESOURCE_COL])
    assert check_four_eyes(df, "Request", "Approve") == {
        "violations": [], "total_cases": 1, "violating_cases": 0,
    }


# ─── Handover definition (A-310) ─────────────────────────────────────────────


def test_sna_handover_keeps_pm4py_shares_off_the_diagonal():
    import pm4py

    from app.services.mining.org_mining import get_sna

    df, _ = gt.self_handover_log()
    frame = df.rename(columns={
        "case": CASE_COL, "activity": ACTIVITY_COL, "timestamp": TIMESTAMP_COL, "resource": RESOURCE_COL,
    })
    frame[TIMESTAMP_COL] = pd.to_datetime(frame[TIMESTAMP_COL], utc=True)
    got = get_sna(frame, "handover")
    ref = pm4py.discover_handover_of_work_network(frame).connections
    idx = {r: i for i, r in enumerate(got["resources"])}
    # pm4py: 5 alice -> alice and 5 alice -> bob steps, so each is half.
    assert ref[("alice", "bob")] == pytest.approx(0.5)
    assert got["matrix"][idx["alice"]][idx["bob"]] == pytest.approx(0.5)
    assert got["matrix"][idx["alice"]][idx["alice"]] == 0.0


def test_sna_handover_clears_the_diagonal_on_the_rust_path(monkeypatch):
    from app.services.mining import org_mining

    monkeypatch.setattr(org_mining, "_rs_sna", lambda df, nt: {
        "resources": ["a", "b"], "matrix": [[0.5, 0.5], [0.0, 0.0]], "network_type": nt,
    })
    df = _events([("1", "A", 0, "a")])
    assert org_mining.get_sna(df, "handover")["matrix"] == [[0.0, 0.5], [0.0, 0.0]]
    # Working together keeps its diagonal: it is not a handover view.
    assert org_mining.get_sna(df, "working_together")["matrix"] == [[0.5, 0.5], [0.0, 0.0]]


# ─── Compare splits cases (A-303) ────────────────────────────────────────────


def test_compare_keeps_whole_cases_for_a_first_event_attribute():
    from app.services.mining_engine import mining_engine

    df, exp = gt.first_event_attribute_log()
    frame = df.rename(columns={
        "case": CASE_COL, "activity": ACTIVITY_COL, "timestamp": TIMESTAMP_COL, "resource": RESOURCE_COL,
    })
    frame[TIMESTAMP_COL] = pd.to_datetime(frame[TIMESTAMP_COL], utc=True)
    res = mining_engine.compare_process(frame, "region", "south", "north")
    n = exp["n_per_group"]
    assert res["stats_a"] == {"total_cases": n, "total_events": 3 * n, "avg_duration": exp["south_seconds"]}
    assert res["stats_b"] == {"total_cases": n, "total_events": 3 * n, "avg_duration": exp["north_seconds"]}
    assert all(e["frequency_a"] == e["frequency_b"] == n for e in res["edges"])
    assert {n_["label"]: (n_["frequency_a"], n_["frequency_b"]) for n_ in res["nodes"]} == {
        "Open": (n, n), "Review": (n, n), "Close": (n, n),
    }
