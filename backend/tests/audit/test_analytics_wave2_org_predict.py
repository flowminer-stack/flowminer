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


# ─── What-if simulation (A-306, A-307, A-308, A-321, U-009) ──────────────────


def _loaded(df: pd.DataFrame) -> pd.DataFrame:
    frame = df.rename(columns={
        "case": CASE_COL, "activity": ACTIVITY_COL, "timestamp": TIMESTAMP_COL, "resource": RESOURCE_COL,
    })
    frame[TIMESTAMP_COL] = pd.to_datetime(frame[TIMESTAMP_COL], utc=True)
    return frame


def test_simulate_reports_the_sample_and_a_zero_interval_for_no_change():
    from app.services.mining.simulation import run_simulation

    df, exp = gt.varied_duration_log(40)
    res = run_simulation(_loaded(df), [], num_traces=10)
    assert res["log_cases"] == 40 and res["simulated_cases"] == 10 and res["sampled"] is True
    imp = res["improvement"]
    assert imp["avg_duration_change_pct"] == imp["avg_duration_change_pct_low"] == imp["avg_duration_change_pct_high"] == 0
    full = run_simulation(_loaded(df), [], num_traces=500)
    assert full["sampled"] is False and full["original"]["avg_case_duration"] == pytest.approx(exp["mean_seconds"])


def test_simulate_interval_brackets_a_real_change():
    from app.services.mining.simulation import run_simulation

    df, _ = gt.varied_duration_log(40)
    res = run_simulation(_loaded(df), [{"type": "duration_scale", "activity": "Start", "value": 0.5}], 500)
    imp = res["improvement"]
    assert imp["avg_duration_change_pct"] == pytest.approx(-50.0)
    assert imp["avg_duration_change_pct_low"] <= imp["avg_duration_change_pct"] <= imp["avg_duration_change_pct_high"]


def test_simulate_activity_duration_is_the_gap_to_the_next_event():
    from app.services.mining.simulation import run_simulation

    df, exp = syn.bottleneck_log(30)
    acts = {a["name"]: a["avg_duration"] for a in run_simulation(_loaded(df), [], 500)["original"]["activities"]}
    assert acts == {"A": HOUR, "B": exp["slowest_edge_seconds"], "C": HOUR, "D": 0.0}


def test_simulate_removing_the_last_activity_ends_the_case_at_the_event_before():
    from app.services.mining.simulation import run_simulation

    df, exp = syn.bottleneck_log(30)
    res = run_simulation(_loaded(df), [{"type": "remove_activity", "activity": "D", "value": 0}], 500)
    # D has no next event; the case now ends at C, one hour earlier.
    assert res["simulated"]["avg_case_duration"] == pytest.approx(exp["case_duration_seconds"] - HOUR)
    assert res["simulated"]["total_events"] == 90


def test_simulate_adjust_frequency_zero_drops_every_case_through_the_activity():
    from app.services.mining.simulation import run_simulation

    df = _events([("1", "A", 0, "r"), ("1", "B", 1, "r"), ("2", "A", 0, "r"), ("2", "C", 5, "r")])
    res = run_simulation(df, [{"type": "adjust_frequency", "activity": "B", "value": 0}], 500)
    assert res["simulated"]["total_cases"] == 1
    assert res["improvement"]["case_count_change"] == -1
    keep_all = run_simulation(df, [{"type": "adjust_frequency", "activity": "B", "value": 100}], 500)
    assert keep_all["improvement"]["case_count_change"] == 0


@pytest.mark.asyncio
async def test_simulate_rejects_bad_modifications(audit):
    df, _ = syn.bottleneck_log(5)
    lid = await audit.add_log(df, name="bottleneck.csv")
    for mod in [{"type": "nope", "activity": "B", "value": 1},
                {"type": "duration_scale", "activity": "B", "value": -1}]:
        await audit.post("/mining/simulate", {"event_log_id": lid, "modifications": [mod]}, expect=400)
    await audit.post("/mining/simulate", {"event_log_id": lid, "num_traces": 10001, "modifications": []}, expect=422)


@pytest.mark.asyncio
async def test_monte_carlo_is_reproducible_and_seeded(audit):
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    req = {"event_log_id": lid, "num_traces": 500,
           "modifications": [{"type": "duration_scale", "activity": "B", "value": 0.5}]}
    a = await audit.post("/mining/simulate/monte-carlo", req, iterations=5)
    b = await audit.post("/mining/simulate/monte-carlo", req, iterations=5)
    assert a == b
    band = a["bands"]["avg_case_duration_seconds"]
    assert band["p05"] < band["mean"] < band["p95"]  # the jitter gives a spread
    assert a["bands"]["variant_count"]["mean"] == 1 and a["bands"]["rework_rate"]["mean"] == 0


# ─── Discrete-event simulation (A-316, A-317) ────────────────────────────────


def test_des_capacity_is_the_observed_concurrency():
    import numpy as np

    from app.services.simulation_des import DESSimulator, _max_concurrency

    # Back-to-back steps don't overlap; nested ones do.
    assert _max_concurrency(np.array([0, 10]), np.array([10, 20])) == 1
    assert _max_concurrency(np.array([0, 5, 6]), np.array([10, 7, 20])) == 3
    df, _ = syn.bottleneck_log(30)
    params = DESSimulator().mine_simulation_parameters(_loaded(df))
    # bob holds each case for the 5-day B -> C gap and a case starts daily.
    assert params["resource_pools"]["bob"]["capacity"] == 5
    assert params["observed"]["avg_case_duration_s"] == pytest.approx(5 * DAY + 2 * HOUR)


def test_des_baseline_matches_a_real_log():
    """Sepsis: about 15k events with long, varied gaps between steps."""
    from pathlib import Path

    from app.services.simulation_des import DESSimulator

    path = Path(__file__).resolve().parents[3] / "docs" / "examples" / "sepsis.csv.1bfdf15cbfaf.norm.parquet"
    if not path.exists():
        pytest.skip("sepsis sample not present")
    sim = DESSimulator()
    params = sim.mine_simulation_parameters(pd.read_parquet(path))
    res = sim.simulate(params, {}, runs=3, max_cases=1000)
    assert res["baseline"]["avg_case_duration_s"] == pytest.approx(
        res["observed"]["avg_case_duration_s"], rel=0.15
    )
    assert res["delta"]["avg_case_duration_pct"] == 0


def test_des_automating_a_step_changes_only_that_step():
    from app.services.simulation_des import DESSimulator

    df, exp = syn.bottleneck_log(30)
    sim = DESSimulator()
    params = sim.mine_simulation_parameters(_loaded(df))
    res = sim.simulate(params, {"activity_automation": {"C": True}}, runs=3, max_cases=200)
    # C's step is the 1-hour gap to D; nothing else moves.
    assert res["summary"]["avg_case_duration_s"] == pytest.approx(exp["case_duration_seconds"] - HOUR)
    lo, hi = res["delta_range"]["avg_case_duration_pct"]
    assert lo == pytest.approx(hi)


def test_des_less_capacity_than_observed_builds_a_queue():
    from app.services.simulation_des import DESSimulator

    df, exp = syn.bottleneck_log(30)
    sim = DESSimulator()
    params = sim.mine_simulation_parameters(_loaded(df))
    res = sim.simulate(params, {"resource_pool_overrides": {"bob": 2}}, runs=2, max_cases=100)
    assert res["delta"]["avg_case_duration_pct"] > 100
    assert res["summary"]["throughput_cases_per_day"] < res["baseline"]["throughput_cases_per_day"]
