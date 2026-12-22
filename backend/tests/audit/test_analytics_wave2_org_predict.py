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
    pm4py = pytest.importorskip("pm4py")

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

    from app.services.pm import log as pm_log

    monkeypatch.setattr(pm_log, "discover_sna", lambda df, nt: {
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


def test_des_baseline_matches_a_real_log(tmp_path):
    """Farm payments: about 17k events with long, varied gaps between steps."""
    from pathlib import Path

    from app.services.mining_engine import mining_engine
    from app.services.simulation_des import DESSimulator

    path = tmp_path / "farm_payments.csv"
    path.write_bytes((Path(__file__).resolve().parents[3] / "docs" / "examples" / "farm_payments.csv").read_bytes())
    sim = DESSimulator()
    params = sim.mine_simulation_parameters(
        mining_engine.load_event_log(str(path), "case_id", "activity", "timestamp", "resource", None)
    )
    res = sim.simulate(params, {}, runs=3, max_cases=1000)
    assert res["baseline"]["avg_case_duration_s"] == pytest.approx(
        res["observed"]["avg_case_duration_s"], rel=0.15
    )
    assert res["delta"]["avg_case_duration_pct"] == 0


def test_des_parameters_with_an_activity_nobody_is_named_on():
    # Some events have a resource, but no event of B does.
    from app.services.simulation_des import DESSimulator

    df, _ = syn.bottleneck_log(30)
    df = _loaded(df)
    df.loc[df["concept:name"] == "B", "org:resource"] = None
    params = DESSimulator().mine_simulation_parameters(df)
    assert params["act_resource_map"]["B"] is None
    assert params["act_resource_map"]["C"]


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


# ─── Predictive monitoring (A-318, A-319, A-322, A-324, A-017) ───────────────


def _bottleneck_with_open_cases() -> pd.DataFrame:
    """The bottleneck log plus four cases that stop after C and two after A."""
    df, _ = syn.bottleneck_log(30)
    frame = _loaded(df)
    extra = []
    for i, stop in enumerate(["C"] * 4 + ["A"] * 2):
        t = T0 + timedelta(days=100 + i)
        steps = [("A", 0), ("B", HOUR), ("C", 5 * DAY + HOUR)]
        for act, off in steps:
            extra.append({CASE_COL: f"open{i}", ACTIVITY_COL: act,
                          TIMESTAMP_COL: t + timedelta(seconds=off), RESOURCE_COL: "x"})
            if act == stop:
                break
    return pd.concat([frame, pd.DataFrame(extra)], ignore_index=True)


def test_predictions_score_each_case_at_its_latest_event():
    from app.services.predictive import END_LABEL, PredictiveService

    df = _bottleneck_with_open_cases()
    svc = PredictiveService()
    rt = {p["case_id"]: p for p in svc.predict_remaining_time(df)["predictions"]}
    for i in range(4):
        assert rt[f"open{i}"]["last_activity"] == "C" and rt[f"open{i}"]["prefix_length"] == 3
        assert rt[f"open{i}"]["predicted_remaining_seconds"] == pytest.approx(HOUR, rel=0.2)
    # Cases with a single event are scored too (they used to be dropped).
    assert rt["open4"]["prefix_length"] == 1 and rt["open4"]["last_activity"] == "A"
    nxt = {p["case_id"]: p for p in svc.predict_next_activity(df)["predictions"]}
    assert nxt["open0"]["top_predictions"][0]["activity"] == "D"
    assert nxt["c000"]["top_predictions"][0]["activity"] == END_LABEL
    suffix = {p["case_id"]: p for p in svc.predict_suffix(df)["predictions"]}
    assert [s["activity"] for s in suffix["open0"]["predicted_suffix"]] == ["D"]
    assert suffix["open0"]["reached_sink"] is True
    assert [s["activity"] for s in suffix["open4"]["predicted_suffix"]] == ["B", "C", "D"]


def test_suffix_counts_a_repeated_activity_as_rework(monkeypatch):
    """A-324: a predicted step that repeats an activity raised the distinct
    count instead of the rework count."""
    from app.services import predictive

    rows = []
    for i in range(30):
        for j, act in enumerate(["A", "B", "A", "C"]):
            rows.append((f"c{i:02d}", act, i * 24 + j, "r"))
    rows += [("open", "A", 2000, "r"), ("open", "B", 2001, "r")]
    df = _events(rows)
    seen: list[pd.DataFrame] = []
    real = predictive._assemble_X
    monkeypatch.setattr(predictive, "_assemble_X", lambda f, a: (seen.append(f.copy()), real(f, a))[1])
    body = predictive.PredictiveService().predict_suffix(df, max_cases=1)
    assert [s["activity"] for s in body["predictions"][0]["predicted_suffix"]] == ["A", "C"]
    after_repeat = [f for f in seen if len(f) == 1 and f.iloc[0]["prefix_length"] == 3]
    assert after_repeat, "the unroll never reached the step after the repeated A"
    assert after_repeat[-1].iloc[0]["unique_activities_so_far"] == 2
    assert after_repeat[-1].iloc[0]["rework_count"] == 1


@pytest.mark.asyncio
async def test_cases_at_risk_measures_time_at_the_cutoff(audit, tmp_path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    body = await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"],
                           as_of=exp["as_of"].isoformat())
    assert body["as_of_source"] == "request"
    assert pd.Timestamp(body["as_of"]) == pd.Timestamp(exp["as_of"])
    assert body["open_cases"] == len(exp["open_cases"])
    assert pd.Timestamp(body["log_end"]) > pd.Timestamp(body["as_of"])
    for c in body["cases_at_risk"]:
        assert c["elapsed_seconds"] == exp["elapsed_at_as_of"][c["case_id"]]
        # The last event before the cutoff is Slow, an hour after the start.
        assert c["waiting_since_last_event_seconds"] == c["elapsed_seconds"] - HOUR
    default = await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"])
    assert default["as_of_source"] == "default" and default["as_of"]
    # The explain card takes the case at the same cutoff.
    c040 = await audit.get(f"/mining/predict/explain/{lid}/c040", sla_threshold=exp["sla_hours"] * HOUR,
                           as_of=exp["as_of"].isoformat())
    assert c040["prefix_length"] == 2 and pd.Timestamp(c040["as_of"]) == pd.Timestamp(exp["as_of"])


def test_explain_uses_the_fold_model_that_scored_the_case():
    from app.services.predictive import PredictiveService

    df, _ = gt.noise_outcome_log()
    frame = _loaded(df)
    svc = PredictiveService()
    listed = {p["case_id"]: p["risk_score"] for p in svc.predict_outcome(frame)["predictions"]}
    for cid in ["n010", "n050", "n100"]:
        if cid not in listed:
            continue
        body = svc.explain_case(frame, cid, top_n=50)
        assert body["model_info"]["explained_model"] == "fold model that held this case out"
        assert body["predicted_value"] == pytest.approx(listed[cid], abs=1e-3)
        total = body["base_value"] + sum(c["contribution"] for c in body["top_contributions"])
        assert total == pytest.approx(body["predicted_value"], abs=1e-4)


def test_large_logs_train_on_a_sample_of_cases(monkeypatch):
    from app.services import predictive

    monkeypatch.setattr(predictive, "MAX_TRAINING_CASES", 12)
    df, _ = gt.outcome_log()
    body = predictive.PredictiveService().predict_outcome(_loaded(df), sla_threshold=5 * DAY)
    info = body["model_info"]
    assert info["training_sampled"] is True
    assert info["training_cases"] == 12 and info["log_cases"] == 60
    # Every case is still scored, not only the sampled ones.
    assert len(body["predictions"]) == 60


# ─── SNA units (A-010, Python side) ──────────────────────────────────────────


def test_subcontracting_counts_every_run():
    """pm4py counts only a resource's first A -> B -> A run in the whole log."""
    from app.services.mining.org_mining import get_sna

    df = _events([
        ("1", "a", 0, "Mike"), ("1", "b", 1, "Sara"), ("1", "c", 2, "Mike"),
        ("1", "d", 3, "Sara"), ("1", "e", 4, "Mike"),
        ("2", "a", 0, "Mike"), ("2", "b", 1, "Sara"), ("2", "c", 2, "Mike"),
        ("3", "a", 0, "Ann"), ("3", "b", 1, "Ann"), ("3", "c", 2, "Ann"),
        ("4", "a", 0, "Ann"),
    ])
    got = get_sna(df, "subcontracting")
    idx = {r: i for i, r in enumerate(got["resources"])}
    m = got["matrix"]
    # Mike -> Sara -> Mike twice in case 1 and once in case 2; Sara -> Mike
    # -> Sara once in case 1. Ann -> Ann -> Ann is not subcontracting.
    assert m[idx["Mike"]][idx["Sara"]] == pytest.approx(3 / 4)
    assert m[idx["Sara"]][idx["Mike"]] == pytest.approx(1 / 4)
    assert "Ann" not in idx


def test_working_together_is_a_share_of_cases():
    from app.services.mining.org_mining import get_sna

    df = _events([
        ("1", "a", 0, "Mike"), ("1", "b", 1, "Sara"), ("1", "c", 2, "Mike"),
        ("2", "a", 0, "Mike"), ("2", "b", 1, "Ann"),
        ("3", "a", 0, "Sara"), ("4", "a", 0, "Ann"),
    ])
    got = get_sna(df, "working_together")
    idx = {r: i for i, r in enumerate(got["resources"])}
    m = got["matrix"]
    assert m[idx["Mike"]][idx["Sara"]] == m[idx["Sara"]][idx["Mike"]] == pytest.approx(1 / 4)
    assert m[idx["Mike"]][idx["Ann"]] == pytest.approx(1 / 4)
    assert m[idx["Sara"]][idx["Ann"]] == 0.0
    assert m[idx["Mike"]][idx["Mike"]] == 0.0


# ─── Decision rules and features (A-312, A-313) ──────────────────────────────


def test_decision_rule_sits_on_the_split():
    from app.services.dmn_export import decision_rules_to_dmn
    from app.services.mining.advanced_discovery import discover_decision_rules

    df, exp = gt.decision_log(rejoin=False)
    frame = _loaded(df)
    body = discover_decision_rules(frame)
    rule = next(r for r in body["rules"] if r["activity"] == exp["decision_point"])
    assert rule["kind"] == "split"
    assert rule["successors"] == ["Approve", "Escalate"]
    assert rule["training_accuracy"] == 1.0
    assert rule["feature_importances"][0]["feature"] == "amount"
    thr = float(rule["rule_text"].split("amount <=")[1].split()[0])
    assert 980 <= thr < 1010
    assert "Next activity after Check" in decision_rules_to_dmn(body)


def test_features_keep_numbers_numeric_and_sum_cost():
    from app.services.mining.advanced_discovery import get_features

    df, exp = syn.cost_log()
    frame = _loaded(df).rename(columns={"cost": "cost:total"})
    body = get_features(frame)
    assert "case:concept:name" not in body["columns"]
    assert sorted(r["cost:total"] for r in body["rows"]) == sorted(exp["case_costs"].values())
    assert all(isinstance(v, float) for r in body["rows"] for v in r.values() if v is not None)


# ─── Counterfactual reference model (A-311) ──────────────────────────────────


def test_counterfactual_reports_its_reference_model():
    from app.services.counterfactual import generate_counterfactual

    df, exp = gt.rare_deviation_log()
    frame = _loaded(df)
    body = generate_counterfactual(frame, exp["deviating_case"])
    assert body["reference_model"]["kind"] == "inductive_miner_infrequent"
    assert body["final_fitness"] >= 0.999 and body["edit_distance"] == 1
    # With nothing filtered out, the mined model accepts the deviation:
    # the old behaviour, still available on request.
    plain = generate_counterfactual(frame, exp["deviating_case"], noise_threshold=0.0)
    assert plain["initial_fitness"] == 1.0 and plain["edit_distance"] == 0


# ─── Root cause (A-315) ──────────────────────────────────────────────────────


def test_root_cause_ranks_the_slow_resource_with_a_p_value():
    from app.services.root_cause import RootCauseService

    df, exp = gt.resource_effect_log()
    body = RootCauseService().analyze_root_causes(_loaded(df))
    # "slowpoke" and "quick" split the cases, so they tie on the gap.
    assert {(f["attribute"], f["value"]) for f in body["factors"][:2]} == {
        (RESOURCE_COL, exp["slow_resource"]), (RESOURCE_COL, "quick"),
    }
    top = next(f for f in body["factors"] if f["value"] == exp["slow_resource"])
    assert top["impact"] == "negative" and top["case_count"] == 10
    assert top["avg_duration_affected"] == 8 * DAY and top["avg_duration_normal"] == DAY
    assert top["p_value"] < 0.001
    # "closer" worked on every case, so there is nothing to compare it with.
    assert not any(f["value"] == "closer" for f in body["factors"])


# ─── Causal map (A-323, U-033) ───────────────────────────────────────────────


def test_causal_dwell_matrix_sums_the_time_to_the_next_event():
    from app.services.causal import _build_duration_matrix

    df = _events([
        ("1", "A", 0, "r"), ("1", "B", 2, "r"), ("1", "A", 3, "r"), ("1", "C", 7, "r"),
        ("2", "A", 0, "r"), ("2", "C", 1, "r"),
    ])
    matrix, acts = _build_duration_matrix(df)
    assert set(acts) == {"A", "B", "C"}
    assert matrix.loc["1", "A"] == 2 * HOUR + 4 * HOUR
    assert matrix.loc["1", "B"] == HOUR and matrix.loc["1", "C"] == 0.0
    assert matrix.loc["2", "A"] == HOUR


def test_causal_dag_samples_large_logs_and_says_so(monkeypatch):
    from app.services import causal

    monkeypatch.setattr(causal, "MAX_CASES", 100)
    df, exp = gt.causal_log(300)
    body = causal.discover_causal_dag(_loaded(df))
    assert body["sampled"] is True and body["total_cases"] == 300 and body["sample_size"] == 100
    assert (body["edges"][0]["source"], body["edges"][0]["target"]) == exp["edge"]


# ─── DBSCAN memory (A-017) ───────────────────────────────────────────────────


def test_dbscan_clusters_distinct_profiles_with_weights(monkeypatch):
    from app.services.mining import advanced_discovery as ad

    df, exp = gt.two_cluster_log()
    frame = _loaded(df)
    body = ad.cluster_log_dbscan(frame)
    assert body["distinct_profiles"] == 2 and body["sampled"] is False
    assert sorted(c["case_count"] for c in body["clusters"]) == [15, 15]
    # Weights matter: a profile shared by 15 cases is dense, so a
    # min_samples of 15 still finds both groups, and 16 finds none.
    assert sorted(c["case_count"] for c in ad.cluster_log_dbscan(frame, min_samples=15)["clusters"]) == [15, 15]
    assert ad.cluster_log_dbscan(frame, min_samples=16)["noise_cases"] == 30
    monkeypatch.setattr(ad, "_MAX_CASES_FOR_ML", 1)
    sampled = ad.cluster_log_dbscan(frame, min_samples=2)
    assert sampled["sampled"] is True and sampled["clustered_cases"] == 1 and sampled["total_cases"] == 30
