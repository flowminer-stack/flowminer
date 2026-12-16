"""Track 1 audit, area C: organisational, social and explanatory analytics.

Every test goes through the REST endpoint with the ``audit`` fixture. Planted
logs come from ``ground_truth/synthetic.py`` and ``ground_truth/org.py``;
pm4py is the reference where it has the algorithm. Tests marked
``xfail(strict=True)`` document wrong results (finding ids A-3NN).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pm4py
import pytest

from tests.audit.analytics_support import running_example_df
from tests.audit.ground_truth import org as gt
from tests.audit.ground_truth import synthetic as syn

pytestmark = pytest.mark.asyncio


def _pm4py_frame(df: pd.DataFrame) -> pd.DataFrame:
    """The plain-column frame renamed and ordered the way FlowMiner loads it."""
    d = df.rename(columns={
        "case": "case:concept:name", "activity": "concept:name",
        "timestamp": "time:timestamp", "resource": "org:resource", "cost": "cost:total",
    }).copy()
    d["time:timestamp"] = pd.to_datetime(d["time:timestamp"], utc=True, format="mixed")
    d["case:concept:name"] = d["case:concept:name"].astype(str)
    return d.sort_values(["case:concept:name", "time:timestamp"], kind="stable").reset_index(drop=True)


def _matrix_to_dict(sna: dict) -> dict:
    res = sna["resources"]
    return {
        (res[i], res[j]): v
        for i, row in enumerate(sna["matrix"]) for j, v in enumerate(row) if v
    }


# ─── Social network (handover counts) ────────────────────────────────────────


async def test_social_network_handover_counts_match_plant(audit):
    df, exp = syn.handover_log()
    lid = await audit.add_log(df, name="handover.csv")
    body = await audit.get(f"/mining/social-network/{lid}")
    edges = {(e["source"], e["target"]): e["frequency"] for e in body["edges"]}
    assert edges == exp["handovers"]
    assert body["total_handovers"] == sum(exp["handovers"].values())
    nodes = {n["id"]: n["frequency"] for n in body["nodes"]}
    assert nodes == exp["activity_counts"]


async def test_social_network_without_resource_is_empty(audit):
    df, _ = syn.handover_free_log()
    lid = await audit.add_log(df, name="nores.csv", resource=None)
    body = await audit.get(f"/mining/social-network/{lid}")
    assert body == {"nodes": [], "edges": [], "total_resources": 0, "total_handovers": 0}


async def test_social_network_non_ascii_resources(audit):
    df, exp = syn.non_ascii_log()
    lid = await audit.add_log(df, name="unicode.csv")
    body = await audit.get(f"/mining/social-network/{lid}")
    assert {n["id"] for n in body["nodes"]} == exp["resources"]


# ─── SNA matrices against pm4py ──────────────────────────────────────────────


@pytest.mark.parametrize("network_type,fn", [
    ("handover", pm4py.discover_handover_of_work_network),
    ("working_together", pm4py.discover_working_together_network),
])
async def test_sna_matches_pm4py_on_planted_log(audit, network_type, fn):
    df, _ = syn.handover_log()
    lid = await audit.add_log(df, name="handover.csv")
    body = await audit.get(f"/mining/sna/{lid}", network_type=network_type)
    frame = _pm4py_frame(df)
    ref = fn(frame).connections
    if network_type == "working_together":
        # pm4py divides shared cases by the number of events; FlowMiner
        # reports the share of cases (A-010), so rescale the reference.
        scale = len(frame) / frame["case:concept:name"].nunique()
        ref = {k: v * scale for k, v in ref.items()}
    got = _matrix_to_dict(body)
    assert set(got) == {k for k, v in ref.items() if v}
    for k, v in ref.items():
        assert got.get(k, 0.0) == pytest.approx(v)


async def test_sna_subcontracting_matches_pm4py_on_running_example(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/mining/sna/{lid}", network_type="subcontracting")
    ref = pm4py.discover_subcontracting_network(_pm4py_frame(running_example_df())).connections
    # Hand check: case 6 runs Mike, Ellen, Mike, Sara, Mike, so Mike hands
    # work to Ellen and gets it back, then to Sara and gets it back: two
    # runs, each 1 of 6 cases. pm4py counts only Mike's first run (A-010),
    # so it agrees on Mike -> Ellen and misses Mike -> Sara.
    assert _matrix_to_dict(body) == pytest.approx({("Mike", "Ellen"): 1 / 6, ("Mike", "Sara"): 1 / 6})
    assert {k: v for k, v in ref.items() if v} == pytest.approx({("Mike", "Ellen"): 1 / 6})


async def test_sna_rejects_unknown_network_type(audit):
    df, _ = syn.handover_log()
    lid = await audit.add_log(df, name="handover.csv")
    await audit.get(f"/mining/sna/{lid}", expect=400, network_type="nope")


async def test_handover_definition_is_consistent_between_views(audit):
    df, exp = gt.self_handover_log()
    lid = await audit.add_log(df, name="selfhand.csv")
    net = await audit.get(f"/mining/social-network/{lid}")
    sna = await audit.get(f"/mining/sna/{lid}", network_type="handover")
    net_pairs = {(e["source"], e["target"]) for e in net["edges"]}
    assert net_pairs == set(exp["handovers"])
    # Both views are labelled "handover"; they should agree on which pairs are handovers.
    assert set(_matrix_to_dict(sna)) == net_pairs


# ─── Org roles ───────────────────────────────────────────────────────────────


async def test_org_roles_match_pm4py(audit):
    df, _ = syn.handover_log()
    lid = await audit.add_log(df, name="handover.csv")
    body = await audit.get(f"/mining/org-roles/{lid}")
    ref = pm4py.discover_organizational_roles(_pm4py_frame(df))
    expected = sorted(
        (sorted(r.activities), sorted(r.originator_importance)) for r in ref
    )
    # Planted answer: {A, D} by alice, {B} by bob, {C} by carol.
    assert expected == [(["A", "D"], ["alice"]), (["B"], ["bob"]), (["C"], ["carol"])]
    got = sorted((r["activities"], r["resources"]) for r in body["roles"])
    assert got == expected


# ─── Four eyes ───────────────────────────────────────────────────────────────


async def test_four_eyes_finds_planted_violations(audit):
    df, exp = syn.four_eyes_log()
    lid = await audit.add_log(df, name="foureyes.csv")
    body = await audit.post(f"/mining/four-eyes/{lid}", {"activity1": "Request", "activity2": "Approve"})
    assert body["total_cases"] == exp["n_cases"]
    assert body["violating_cases"] == len(exp["violating_cases"])
    got = {v["case_id"]: v["resource"] for v in body["violations"]}
    assert got == exp["violating_resources"]


async def test_four_eyes_running_example_has_no_violations(audit):
    # Hand check: "register request" is done by Pete, Mike or Ellen and
    # "decide" always by Sara, so nobody does both in any case.
    lid = await audit.add_running_example()
    body = await audit.post(f"/mining/four-eyes/{lid}",
                            {"activity1": "register request", "activity2": "decide"})
    assert body["violating_cases"] == 0
    assert body["violations"] == []


async def test_four_eyes_count_matches_the_list(audit):
    """Before the A-301 fix the count was 7 (the compliant cases) while the
    list was empty. The count must be the number of cases in the list."""
    df, _ = syn.four_eyes_log()
    lid = await audit.add_log(df, name="foureyes.csv")
    body = await audit.post(f"/mining/four-eyes/{lid}", {"activity1": "Request", "activity2": "Approve"})
    assert body["violating_cases"] == len({v["case_id"] for v in body["violations"]}) == 3


# ─── Staff assignment ────────────────────────────────────────────────────────


async def test_staff_assignment_matches_plant(audit):
    df, _ = syn.handover_log()
    lid = await audit.add_log(df, name="handover.csv")
    body = await audit.get(f"/mining/staff-assignment/{lid}")
    got = {(a["activity"], a["resource"]): (a["event_count"], a["confidence"]) for a in body["assignments"]}
    assert got == {("A", "alice"): (10, 1.0), ("B", "bob"): (10, 1.0),
                   ("C", "carol"): (10, 1.0), ("D", "alice"): (4, 1.0)}
    profiles = {p["resource"]: p for p in body["resource_profiles"]}
    assert profiles["alice"]["events"] == 14 and profiles["alice"]["activities_handled"] == 2


async def test_staff_assignment_running_example_confidence(audit):
    # Hand check: "decide" happens 9 times, always by Sara -> confidence 1.0.
    # "examine casually" (6 times) by Mike 3x, Sue/Sean/Ellen 1x each; only
    # pairs with 3+ events are kept, so Mike 3/6 = 0.5 is the only row.
    lid = await audit.add_running_example()
    body = await audit.get(f"/mining/staff-assignment/{lid}")
    got = {(a["activity"], a["resource"]): a["confidence"] for a in body["assignments"]}
    assert got[("decide", "Sara")] == 1.0
    assert got[("examine casually", "Mike")] == 0.5
    assert not any(act == "examine casually" and res != "Mike" for act, res in got)


# ─── Root cause ──────────────────────────────────────────────────────────────


async def test_root_cause_finds_planted_case_attribute(audit):
    df, exp = gt.first_event_attribute_log()
    lid = await audit.add_log(df.drop(columns=["channel"]), name="region.csv")
    body = await audit.get(f"/mining/root-cause/{lid}")
    factors = {(f["attribute"], f["value"]): f for f in body["factors"]}
    south = factors[("region", "south")]
    assert south["impact"] == "negative"
    assert south["avg_duration_affected"] == pytest.approx(exp["south_seconds"])
    assert south["avg_duration_normal"] == pytest.approx(exp["north_seconds"])
    assert south["case_count"] == exp["n_per_group"]


@pytest.mark.xfail(strict=True, reason="A-315: root cause skips the mapped resource column though the page says it correlates resource")
async def test_root_cause_considers_resource(audit):
    df, exp = gt.resource_effect_log()
    lid = await audit.add_log(df, name="resource-effect.csv")
    body = await audit.get(f"/mining/root-cause/{lid}")
    attrs = {f["attribute"] for f in body["factors"]} | {c["attribute"] for c in body["correlations"]}
    assert "org:resource" in attrs


# ─── Causal DAG ──────────────────────────────────────────────────────────────


async def test_causal_dag_recovers_planted_edge(audit):
    df, exp = gt.causal_log()
    lid = await audit.add_log(df, name="causal.csv")
    body = await audit.get(f"/mining/causal-dag/{lid}")
    assert body["method"] == "direct_lingam"
    assert body["edges"], body
    top = body["edges"][0]
    assert (top["source"], top["target"]) == exp["edge"]
    assert top["direction"] == "positive"
    # Nothing touches the independent C dwell.
    assert not any("C" in (e["source"], e["target"]) and abs(e["weight"]) > 0.3 for e in body["edges"])


# ─── Counterfactual ──────────────────────────────────────────────────────────


async def test_counterfactual_on_running_example_never_edits(audit):
    """The reference model is mined from the same log with the plain
    inductive miner, which fits every trace, so no case ever needs an edit."""
    lid = await audit.add_running_example()
    for case in ["1", "2", "3", "4", "5", "6"]:
        body = await audit.get(f"/mining/counterfactual/{lid}", case_id=case)
        assert body["initial_fitness"] == 1.0
        assert body["edit_distance"] == 0


@pytest.mark.xfail(strict=True, reason="A-311: counterfactual is a no-op; the self-discovered reference model accepts every trace")
async def test_counterfactual_repairs_rare_deviation(audit):
    df, exp = gt.rare_deviation_log()
    lid = await audit.add_log(df, name="deviation.csv")
    body = await audit.get(f"/mining/counterfactual/{lid}", case_id=exp["deviating_case"])
    assert body["initial_fitness"] < 1.0
    assert exp["missing"] in body["counterfactual_trace"]


async def test_counterfactual_unknown_case(audit):
    df, _ = gt.rare_deviation_log()
    lid = await audit.add_log(df, name="deviation.csv")
    body = await audit.get(f"/mining/counterfactual/{lid}", case_id="no-such-case")
    assert "error" in body


# ─── Compare ─────────────────────────────────────────────────────────────────


async def test_compare_by_attribute_on_every_event(audit):
    df, exp = gt.first_event_attribute_log()
    lid = await audit.add_log(df, name="region.csv")
    body = await audit.post("/mining/compare", {
        "event_log_id": lid, "split_attribute": "channel",
        "split_value_a": "south", "split_value_b": "north",
    })
    # Edge endpoints come back as lower-cased DFG ids (see A-305), so compare
    # them case-insensitively here; this test is about the split itself.
    lower = {(a.lower(), b.lower()) for a, b in exp["edges"]}
    assert {(e["source"].lower(), e["target"].lower()) for e in body["edges"]} == lower
    assert all(e["frequency_a"] == e["frequency_b"] == exp["n_per_group"] for e in body["edges"])
    assert body["stats_a"]["total_cases"] == body["stats_b"]["total_cases"] == exp["n_per_group"]
    assert body["stats_a"]["avg_duration"] == pytest.approx(exp["south_seconds"])
    assert body["stats_b"]["avg_duration"] == pytest.approx(exp["north_seconds"])


@pytest.mark.xfail(strict=True, reason="A-305: compare edges use lower-cased DFG ids that match no node id or activity name")
async def test_compare_edges_reference_node_ids(audit):
    lid = await audit.add_running_example()
    body = await audit.post("/mining/compare", {
        "event_log_id": lid, "split_attribute": "org:resource",
        "split_value_a": "Sara", "split_value_b": "Mike",
    })
    node_ids = {n["id"] for n in body["nodes"]}
    assert body["edges"], body
    for e in body["edges"]:
        assert e["source"] in node_ids and e["target"] in node_ids, e


async def test_compare_by_case_attribute_on_first_event(audit):
    df, exp = gt.first_event_attribute_log()
    lid = await audit.add_log(df, name="region.csv")
    body = await audit.post("/mining/compare", {
        "event_log_id": lid, "split_attribute": "region",
        "split_value_a": "south", "split_value_b": "north",
    })
    assert body["stats_a"]["total_events"] == 3 * exp["n_per_group"]
    # Edge ids are lower-cased DFG ids until A-305 is fixed (its own test
    # checks them), so compare case-insensitively; this test is the split.
    lower = {(a.lower(), b.lower()) for a, b in exp["edges"]}
    assert {(e["source"].lower(), e["target"].lower()) for e in body["edges"]} == lower
    assert body["stats_a"]["avg_duration"] == pytest.approx(exp["south_seconds"])


async def test_compare_unknown_attribute_is_400(audit):
    df, _ = gt.first_event_attribute_log()
    lid = await audit.add_log(df, name="region.csv")
    await audit.post("/mining/compare", {
        "event_log_id": lid, "split_attribute": "nope",
        "split_value_a": "a", "split_value_b": "b",
    }, expect=400)


# ─── Clustering ──────────────────────────────────────────────────────────────


async def test_kmeans_cluster_separates_planted_groups(audit):
    df, exp = gt.two_cluster_log()
    lid = await audit.add_log(df, name="clusters.csv")
    body = await audit.post(f"/mining/cluster/{lid}", {"n_clusters": 2})
    assert sorted(c["case_count"] for c in body["clusters"]) == [15, 15]
    assert sorted(tuple(c["top_variant"]) for c in body["clusters"]) == sorted(exp["variants"])


async def test_dbscan_cluster_separates_planted_groups(audit):
    df, exp = gt.two_cluster_log()
    lid = await audit.add_log(df, name="clusters.csv")
    body = await audit.post(f"/mining/cluster-dbscan/{lid}")
    assert body["noise_cases"] == 0
    groups = sorted(c["case_count"] for c in body["clusters"])
    assert groups == [15, 15]
    sets = [set(c["sample_cases"]) for c in body["clusters"]]
    assert all(any(s == g for g in exp["groups"]) for s in sets)


# ─── Features ────────────────────────────────────────────────────────────────


async def test_features_match_pm4py(audit):
    df, _ = syn.cost_log()
    lid = await audit.add_log(df, name="cost.csv", cost="cost")
    body = await audit.get(f"/mining/features/{lid}")
    ref = pm4py.extract_features_dataframe(
        _pm4py_frame(df),
        activity_key="concept:name", case_id_key="case:concept:name", timestamp_key="time:timestamp",
    )
    assert body["total_cases"] == 4 == len(ref)
    assert sorted(body["columns"]) == sorted(str(c) for c in ref.columns)
    for got_row, (_, ref_row) in zip(body["rows"], ref.iterrows()):
        for col in ref.columns:
            v = ref_row[col]
            if pd.isna(v):
                assert got_row[str(col)] is None
            elif isinstance(v, (int, float, np.integer, np.floating)):
                # Values arrive as strings today (A-313), so coerce before comparing.
                assert float(got_row[str(col)]) == pytest.approx(float(v)), col


@pytest.mark.xfail(strict=True, reason="A-313: feature export returns numeric features as strings ('5.0')")
async def test_features_are_numbers(audit):
    df, _ = syn.cost_log()
    lid = await audit.add_log(df, name="cost.csv", cost="cost")
    body = await audit.get(f"/mining/features/{lid}")
    assert all(isinstance(v, (int, float)) for row in body["rows"] for v in row.values() if v is not None)


@pytest.mark.xfail(strict=True, reason="A-313: the 'cost:total' feature is the last event's cost, not the case total")
async def test_features_cost_total_is_case_total(audit):
    df, exp = syn.cost_log()
    lid = await audit.add_log(df, name="cost.csv", cost="cost")
    body = await audit.get(f"/mining/features/{lid}")
    got = sorted(float(r["cost:total"]) for r in body["rows"])
    assert got == sorted(exp["case_costs"].values())


# ─── Decision rules ──────────────────────────────────────────────────────────


async def test_decision_rules_find_split_when_branches_rejoin(audit):
    df, exp = gt.decision_log(rejoin=True)
    lid = await audit.add_log(df, name="decision.csv")
    body = await audit.get(f"/mining/decision-rules/{lid}")
    rule = next(r for r in body["rules"] if r["activity"] == "Pay")
    assert sorted(rule["predecessors"]) == ["Approve", "Escalate"]
    assert rule["feature_importances"][0]["feature"] == exp["attribute"]
    assert rule["training_accuracy"] == 1.0
    # The tree's threshold falls between the last Approve (980) and first Escalate (1010).
    thr = float(rule["rule_text"].split("amount <=")[1].split()[0])
    assert 980 <= thr < 1010
    dmn = await audit.get(f"/mining/decision-rules/{lid}/dmn")
    assert dmn.status_code == 200 and "amount" in dmn.text and "<definitions" in dmn.text


@pytest.mark.xfail(strict=True, reason="A-312: decision rules learn which predecessor led to a join, so an XOR split that never rejoins yields no rule")
async def test_decision_rules_find_split_without_rejoin(audit):
    df, exp = gt.decision_log(rejoin=False)
    lid = await audit.add_log(df, name="decision.csv")
    body = await audit.get(f"/mining/decision-rules/{lid}")
    assert body["rules"], body
    assert any(exp["attribute"] in r["rule_text"] for r in body["rules"])


# ─── Digital twin ────────────────────────────────────────────────────────────


async def test_digital_twin_python_path_matches_plant(audit):
    df, exp = syn.bottleneck_log(10)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.get(f"/mining/digital-twin/{lid}")
    dists = {a["activity"]: a for a in body["activity_distributions"]}
    assert dists["B"]["mean_seconds"] == pytest.approx(exp["slowest_edge_seconds"])
    assert dists["A"]["mean_seconds"] == pytest.approx(exp["other_edge_seconds"])
    assert "D" not in dists  # last event of every case has no duration
    assert body["inter_arrival"]["mean_seconds"] == pytest.approx(86400.0)
    assert body["branching"] == []  # no activity has two successors


@pytest.mark.xfail(strict=True, reason="A-304: digital-twin 500s whenever the Rust accelerator is present (sorted_df unbound)")
async def test_digital_twin_with_rust_transitions(audit, monkeypatch):
    """Reproduces the production (Rust) path in a venv without the extension
    by handing digital_twin_parameters a TransitionData built in Python."""
    from app.services import transition_cache as tc

    def fake_transitions(frame):
        order = frame.sort_values(["case:concept:name", "time:timestamp"], kind="stable")
        nxt = order.groupby("case:concept:name")["time:timestamp"].shift(-1)
        dur = (nxt - order["time:timestamp"]).dt.total_seconds().reindex(frame.index)
        is_last = nxt.isna().reindex(frame.index).to_numpy()
        n = len(frame)
        return tc.TransitionData(
            sorted_idx=np.arange(n, dtype=np.int32), next_act_code=np.zeros(n, dtype=np.int32),
            next_ts_ns=np.zeros(n, dtype=np.int64), duration_secs=dur.fillna(0.0).to_numpy(),
            is_last=is_last, act_labels=sorted(frame["concept:name"].unique()),
        )

    monkeypatch.setattr(tc, "get_transitions", fake_transitions)
    df, _ = syn.bottleneck_log(10)
    lid = await audit.add_log(df, name="bottleneck.csv")
    r = await audit.raw("GET", f"/mining/digital-twin/{lid}")
    assert r.status_code == 200, r.text
