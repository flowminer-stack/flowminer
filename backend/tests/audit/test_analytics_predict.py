"""Track 1 audit, area C: prediction and simulation analytics.

Every test goes through the REST endpoint with the ``audit`` fixture, on
small planted logs (``ground_truth/synthetic.py`` and ``ground_truth/org.py``)
whose answers are known. Tests marked ``xfail(strict=True)`` document wrong
results (finding ids A-3NN).
"""

from __future__ import annotations

import pytest

from tests.audit.ground_truth import org as gt
from tests.audit.ground_truth import synthetic as syn

pytestmark = pytest.mark.asyncio

DAY = 86400.0
HOUR = 3600.0


@pytest.fixture(autouse=True)
def _model_store_in_tmp(tmp_path, monkeypatch):
    """model_store persists fitted models under settings.UPLOAD_DIR
    (/data/uploads by default). Point it at the test's tmp dir."""
    from app.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))


# ─── What-if simulation (/simulate) ──────────────────────────────────────────


async def test_simulate_without_changes_is_zero_when_log_fits(audit):
    df, exp = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.post("/mining/simulate", {"event_log_id": lid, "num_traces": 500, "modifications": []})
    assert body["original"]["avg_case_duration"] == pytest.approx(exp["case_duration_seconds"])
    assert body["simulated"]["avg_case_duration"] == pytest.approx(exp["case_duration_seconds"])
    assert body["improvement"]["avg_duration_change_pct"] == 0
    assert body["improvement"]["case_count_change"] == 0


async def test_simulate_duration_scale_halves_the_planted_wait(audit):
    # B is followed by a 5-day wait. Halving B's duration (the gap after B)
    # saves 2.5 days of a 5 d 2 h case: -2.5 / (5 + 2/24) = -49.18 %.
    df, exp = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.post("/mining/simulate", {
        "event_log_id": lid, "num_traces": 500,
        "modifications": [{"type": "duration_scale", "activity": "B", "value": 0.5}],
    })
    expected = exp["case_duration_seconds"] - 2.5 * DAY
    assert body["simulated"]["avg_case_duration"] == pytest.approx(expected)
    assert body["improvement"]["avg_duration_change_pct"] == pytest.approx(-49.18, abs=0.01)


@pytest.mark.xfail(strict=True, reason="A-306: /simulate compares a num_traces sample against the full log, so no change still shows a change")
async def test_simulate_without_changes_is_zero_when_sampling(audit):
    df, exp = gt.varied_duration_log(40)
    lid = await audit.add_log(df, name="varied.csv")
    body = await audit.post("/mining/simulate", {"event_log_id": lid, "num_traces": 10, "modifications": []})
    assert body["improvement"]["avg_duration_change_pct"] == 0
    assert body["improvement"]["case_count_change"] == 0


@pytest.mark.xfail(strict=True, reason="A-307: remove_activity drops the gap before the activity, duration_scale scales the gap after it")
async def test_simulate_remove_uses_same_duration_as_scale(audit):
    # duration_scale and the bottleneck view both treat an activity's
    # duration as the gap to the next event. C's is 1 hour, so removing C
    # should save 1 hour. Today it removes the 5-day wait before C.
    df, exp = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    zero = await audit.post("/mining/simulate", {
        "event_log_id": lid, "num_traces": 500,
        "modifications": [{"type": "duration_scale", "activity": "C", "value": 0.0}],
    })
    removed = await audit.post("/mining/simulate", {
        "event_log_id": lid, "num_traces": 500,
        "modifications": [{"type": "remove_activity", "activity": "C", "value": 0}],
    })
    assert zero["simulated"]["avg_case_duration"] == pytest.approx(exp["case_duration_seconds"] - HOUR)
    assert removed["simulated"]["avg_case_duration"] == pytest.approx(zero["simulated"]["avg_case_duration"])


@pytest.mark.xfail(strict=True, reason="A-321: the UI offers up to 10,000 traces but /simulate rejects more than 5,000 with 422")
async def test_simulate_accepts_the_ui_maximum(audit):
    df, _ = syn.bottleneck_log(5)
    lid = await audit.add_log(df, name="bottleneck.csv")
    await audit.post("/mining/simulate", {"event_log_id": lid, "num_traces": 10000, "modifications": []})


# ─── Monte Carlo ─────────────────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="A-308: monte-carlo reads keys run_simulation never returns, so every band is 0")
async def test_monte_carlo_bands_are_populated(audit):
    df, exp = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.post("/mining/simulate/monte-carlo", {
        "event_log_id": lid, "num_traces": 500,
        "modifications": [{"type": "duration_scale", "activity": "B", "value": 0.5}],
    }, iterations=5)
    assert body["iterations_succeeded"] == 5
    band = body["bands"]["avg_case_duration_seconds"]
    # Jitter is +-8 % around 0.5, so the mean lands near 5d2h - 2.5d.
    assert band["mean"] == pytest.approx(exp["case_duration_seconds"] - 2.5 * DAY, rel=0.1)
    assert body["bands"]["case_count"]["mean"] == 30


# ─── Discrete-event simulation ───────────────────────────────────────────────


async def test_des_params_match_plant(audit):
    df, exp = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.get(f"/mining/simulate/des-params/{lid}")
    durs = body["activity_durations"]
    assert durs["B"]["mean"] == pytest.approx(exp["slowest_edge_seconds"])
    assert durs["A"]["mean"] == pytest.approx(HOUR) and durs["C"]["mean"] == pytest.approx(HOUR)
    assert body["gateway_probabilities"] == {"A": {"B": 1.0}, "B": {"C": 1.0}, "C": {"D": 1.0}}
    assert body["arrival_distribution"]["mean_inter_arrival_s"] == pytest.approx(DAY)
    assert body["start_activities"] == ["A"] and body["sink_activities"] == ["D"]
    assert body["total_cases_observed"] == 30


async def test_des_is_reproducible(audit):
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    a = await audit.post(f"/mining/simulate/des/{lid}", {}, runs=2, max_cases=100)
    b = await audit.post(f"/mining/simulate/des/{lid}", {}, runs=2, max_cases=100)
    assert a["summary"] == b["summary"] and a["baseline"] == b["baseline"]


@pytest.mark.xfail(strict=True, reason="A-316: the DES baseline treats waiting time as service time; it runs 20x slower than the log")
async def test_des_baseline_reproduces_observed_cycle_time(audit):
    df, exp = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.post(f"/mining/simulate/des/{lid}", {}, runs=3, max_cases=200)
    # The log has one case a day, each taking 5 d 2 h, and nobody waits for
    # anybody: a calibrated baseline should land near 5 d 2 h.
    assert body["baseline"]["avg_case_duration_s"] == pytest.approx(exp["case_duration_seconds"], rel=0.25)
    assert body["baseline"]["throughput_cases_per_day"] == pytest.approx(1.0, rel=0.25)


@pytest.mark.xfail(strict=True, reason="A-317: DES baseline and scenario use different seeds, so an empty scenario reports a change")
async def test_des_empty_scenario_has_no_delta(audit):
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.post(f"/mining/simulate/des/{lid}", {}, runs=3, max_cases=200)
    assert body["delta"]["avg_case_duration_pct"] == pytest.approx(0.0, abs=0.5)


# ─── Predictive monitoring ───────────────────────────────────────────────────


async def test_next_activity_on_deterministic_log(audit):
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.get(f"/mining/predict/next-activity/{lid}")
    info = body["model_info"]
    assert info["validation_accuracy"] == 1.0
    assert info["validation_samples"] > 0  # measured on a held-out split, not training rows
    for p in body["predictions"]:
        assert p["current_activity"] == "C"
        assert p["top_predictions"][0]["activity"] == "D"
        assert p["top_predictions"][0]["probability"] >= 0.9


async def test_suffix_on_deterministic_log(audit):
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.get(f"/mining/predict/suffix/{lid}")
    for p in body["predictions"]:
        assert [s["activity"] for s in p["predicted_suffix"]] == ["D"]
        assert p["reached_sink"] is True
    assert body["model_info"]["sink_activities"] == ["D"]


async def test_remaining_time_on_deterministic_log(audit):
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.get(f"/mining/predict/remaining-time/{lid}")
    info = body["model_info"]
    assert info["oof"] is True and info["cv_splits"] >= 2  # out-of-fold MAE, not in-sample
    for p in body["predictions"]:
        # Scored after C, one hour (the C -> D gap) remains.
        assert p["predicted_remaining_seconds"] == pytest.approx(HOUR, rel=0.1)


@pytest.mark.xfail(strict=True, reason="A-318: predictions score each case at its second-to-last event, never its current state")
async def test_remaining_time_scores_current_state(audit):
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.get(f"/mining/predict/remaining-time/{lid}")
    # Every case has done A, B, C and D; its current state is the 4-event prefix.
    assert all(p["prefix_length"] == 4 and p["last_activity"] == "D" for p in body["predictions"])


async def test_outcome_on_planted_split(audit):
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    body = await audit.get(f"/mining/predict/outcome/{lid}", sla_threshold=exp["sla_hours"] * HOUR)
    assert body["threshold_seconds"] == exp["sla_hours"] * HOUR
    assert body["overall_slow_rate"] == 50.0
    assert body["model_info"]["oof"] is True
    for p in body["predictions"]:
        assert (p["risk_score"] > 0.5) == p["is_slow"], p


async def test_outcome_auc_is_honest_on_unpredictable_log(audit):
    """Slowness is a coin flip after the last observed prefix; the reported
    out-of-fold AUC must not claim skill the model can't have."""
    df, exp = gt.noise_outcome_log()
    lid = await audit.add_log(df, name="noise.csv")
    body = await audit.get(f"/mining/predict/outcome/{lid}")
    assert body["model_info"]["validation_auc"] <= exp["honest_auc_max"]


# ─── Cases at risk ───────────────────────────────────────────────────────────


async def test_cases_at_risk_selects_cases_open_at_as_of(audit):
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    body = await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"],
                           risk_threshold=0.0, as_of=exp["as_of"].isoformat())
    assert sorted(c["case_id"] for c in body["cases_at_risk"]) == exp["open_cases"]


@pytest.mark.xfail(strict=True, reason="A-318: cases-at-risk scores each open case without its latest event, so certain breaches score ~0.5")
async def test_cases_at_risk_flags_certain_breaches(audit):
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    body = await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"],
                           as_of=exp["as_of"].isoformat())  # default risk_threshold 0.7
    flagged = {c["case_id"]: c for c in body["cases_at_risk"]}
    # Every open case has already taken the Slow branch, which always breaches.
    assert sorted(flagged) == exp["open_cases"]
    for cid, c in flagged.items():
        assert c["last_activity"] == "Slow"
        assert c["prefix_length"] == 2
        assert c["breach_probability"] >= 0.9


# ─── Explanations and model health ───────────────────────────────────────────


async def test_explain_shap_is_additive(audit):
    df, _ = gt.noise_outcome_log()
    lid = await audit.add_log(df, name="noise.csv")
    body = await audit.get(f"/mining/predict/explain/{lid}/n000", top_n=50)
    assert body["available"] is True
    total = body["base_value"] + sum(c["contribution"] for c in body["top_contributions"])
    assert total == pytest.approx(body["predicted_value"], abs=1e-4)


async def test_explain_unknown_case(audit):
    df, _ = gt.noise_outcome_log()
    lid = await audit.add_log(df, name="noise.csv")
    body = await audit.get(f"/mining/predict/explain/{lid}/nope")
    assert body["available"] is False


@pytest.mark.xfail(strict=True, reason="A-319: the SHAP card explains the in-sample model, the list shows out-of-fold scores; the numbers differ")
async def test_explain_matches_listed_risk(audit):
    df, _ = gt.noise_outcome_log()
    lid = await audit.add_log(df, name="noise.csv")
    listed = await audit.get(f"/mining/predict/outcome/{lid}")
    risk = {p["case_id"]: p["risk_score"] for p in listed["predictions"]}
    for cid in ["n000", "n001", "n002", "n003"]:
        body = await audit.get(f"/mining/predict/explain/{lid}/{cid}")
        assert body["predicted_value"] == pytest.approx(risk[cid], abs=0.02), cid


@pytest.mark.xfail(strict=True, reason="A-319: explain ignores as_of and explains a later prefix than the one cases-at-risk scored")
async def test_explain_matches_cases_at_risk_prefix(audit):
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    sla_s = exp["sla_hours"] * HOUR
    risk = await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"],
                           risk_threshold=0.0, as_of=exp["as_of"].isoformat())
    row = next(c for c in risk["cases_at_risk"] if c["case_id"] == "c040")
    body = await audit.get(f"/mining/predict/explain/{lid}/c040", sla_threshold=sla_s)
    assert body["prefix_length"] == row["prefix_length"]
    assert body["current_activity"] == row["last_activity"]
    assert body["predicted_value"] == pytest.approx(row["breach_probability"], abs=0.02)


@pytest.mark.xfail(strict=True, reason="A-320: model-health returns validation_auc / validation_mae_seconds; the page reads auc / mae and shows 'no AUC'")
async def test_model_health_metric_keys_match_ui(audit):
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"], risk_threshold=0.0,
                    as_of=exp["as_of"].isoformat())
    body = await audit.get(f"/mining/predict/model-health/{lid}")
    trained = {m["kind"]: m for m in body["models"] if m["trained"]}
    assert any(k.startswith("outcome") for k in trained), body
    outcome = next(m for k, m in trained.items() if k.startswith("outcome"))
    # CasesAtRiskPage.metricLabel reads metrics.auc / metrics.mae / metrics.accuracy.
    assert "auc" in outcome["metrics"]
    assert "mae" in trained["remaining_time"]["metrics"]


async def test_model_health_reports_models_after_scoring(audit):
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    before = await audit.get(f"/mining/predict/model-health/{lid}")
    assert not any(m["trained"] for m in before["models"])
    await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"], risk_threshold=0.0,
                    as_of=exp["as_of"].isoformat())
    after = await audit.get(f"/mining/predict/model-health/{lid}")
    kinds = {m["kind"] for m in after["models"] if m["trained"]}
    assert {"remaining_time", "next_activity"} <= kinds
    assert any(k.startswith("outcome__") for k in kinds)
    outcome = next(m for m in after["models"] if m["kind"].startswith("outcome__"))
    assert outcome["n_cases"] == 60
    assert 0.5 <= outcome["metrics"]["validation_auc"] <= 1.0


@pytest.mark.xfail(strict=True, reason="A-322: cases-at-risk picks a hidden past cutoff on historical logs and never returns it")
async def test_cases_at_risk_reports_the_cutoff_it_used(audit):
    df, exp = gt.outcome_log()
    lid = await audit.add_log(df, name="outcome.csv")
    body = await audit.get(f"/mining/predict/cases-at-risk/{lid}", sla_hours=exp["sla_hours"], risk_threshold=0.0)
    # No as_of given: the service defaults to the 0.6 quantile of case end
    # times, a moment in the log's past. The caller needs to see that moment.
    assert body.get("as_of")
