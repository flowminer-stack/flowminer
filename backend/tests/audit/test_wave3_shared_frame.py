"""Wave 3: analyses must not change the frame they are given.

``mining_engine.load_event_log`` keeps the parsed log in an in-process cache
and hands out shallow copies of it. One request often runs several analyses
on the same copy (insights, the report, MCP and AI tools). pm4py's Alpha,
heuristics and performance-DFG code adds a ``start_timestamp`` column to the
frame it gets; after an Alpha map the Heuristic map took the start-time path
and labelled every edge "choice" (fixed for discovery in 2B-4). This test
runs many analyses on one frame, in turn, and checks after each that the
frame and the cached log still hold the same columns and values.
"""

from __future__ import annotations

import shutil

import pandas as pd
import pytest

from app.services import mining_engine as engine_module
from app.services.mining_engine import mining_engine
from tests.audit.analytics_support import EXAMPLES


def _diff(now: pd.DataFrame, before: pd.DataFrame) -> str | None:
    if list(now.columns) != list(before.columns):
        return f"columns changed: {sorted(set(now.columns) ^ set(before.columns))}"
    if not now.index.equals(before.index):
        return "index changed"
    for col in before.columns:
        if now[col].dtype != before[col].dtype:
            return f"dtype of {col} changed"
        if not now[col].equals(before[col]):
            return f"values of {col} changed"
    return None


def _analyses():
    from app.services.causal import discover_causal_dag
    from app.services.counterfactual import generate_counterfactual
    from app.services.data_quality import compute_data_quality
    from app.services.mining.simulation import run_monte_carlo
    from app.services.predictive import predictive_service

    me = mining_engine
    return [
        ("alpha map", lambda df: me.run_discovery(df, "alpha")),
        ("heuristic map", lambda df: me.run_discovery(df, "heuristic")),
        ("split miner map", lambda df: me.run_discovery(df, "split_miner")),
        ("inductive map", lambda df: me.run_discovery(df, "inductive")),
        ("dfg map", lambda df: me.run_discovery(df, "dfg")),
        ("performance dfg", me.get_performance_dfg),
        ("activity detail", lambda df: me.get_activity_detail(df, "decide")),
        ("edge stats", lambda df: me.get_edge_stats(df, "register request", "examine casually")),
        ("conformance auto", lambda df: me.run_conformance(df, method="auto")),
        ("conformance token replay", lambda df: me.run_conformance(df, method="token_replay")),
        ("conformance footprints", lambda df: me.run_conformance(df, method="footprints")),
        ("conformance jsd", lambda df: me.run_conformance(df, method="jsd")),
        ("stochastic conformance", me.compute_stochastic_conformance),
        ("org roles", me.get_org_roles),
        ("handover network", lambda df: me.get_sna(df, "handover")),
        ("social network", me.get_social_network),
        ("case overlap", me.get_case_overlap),
        ("batches", me.get_batches),
        ("features", me.get_features),
        ("clustering", lambda df: me.cluster_log(df, 2)),
        ("ilp", me.run_discovery_ilp),
        ("correlation mining", me.run_correlation_mining),
        ("digital twin", me.digital_twin_parameters),
        ("decision rules", me.discover_decision_rules),
        ("des parameters", me.mine_des_parameters),
        ("des run", lambda df: me.run_des_simulation(df, {}, runs=1, max_cases=20)),
        ("what-if replay", lambda df: me.run_simulation(df, [])),
        ("monte carlo", lambda df: run_monte_carlo(df, [], num_traces=6, iterations=3)),
        ("statistics", me.compute_statistics),
        ("bottlenecks", me.run_bottleneck_analysis),
        ("queue mining", me.analyze_queue),
        ("variants", me.run_variant_analysis),
        ("rework", me.get_rework),
        ("temporal profile", me.get_temporal_profile),
        ("declare", me.get_declare),
        ("log skeleton", me.get_log_skeleton),
        ("efg", me.get_efg),
        ("performance spectrum", me.get_performance_spectrum),
        ("drift", me.detect_drifts),
        ("insights", me.generate_insights),
        ("root cause", me.run_root_cause_analysis),
        ("compare split", lambda df: me.compare_process(df, "org:resource", "Pete", "Mike")),
        ("data quality", compute_data_quality),
        ("causal map", lambda df: discover_causal_dag(df, 20, 0.1)),
        ("counterfactual", lambda df: generate_counterfactual(df, "3", None, 5, 8, 42, 0.2)),
        ("remaining time", predictive_service.predict_remaining_time),
        ("outcome", lambda df: predictive_service.predict_outcome(df, None)),
        ("next activity", predictive_service.predict_next_activity),
    ]


def test_analyses_leave_the_shared_frame_unchanged(tmp_path):
    path = tmp_path / "running-example.csv"
    shutil.copy(EXAMPLES / "running-example.csv", path)
    load = dict(
        file_path=str(path), case_id_col="case:concept:name", activity_col="Activity",
        timestamp_col="time:timestamp", resource_col="Resource", cost_col="Costs",
    )
    df = mining_engine.load_event_log(**load)
    before = df.copy(deep=True)
    key = next(k for k in engine_module._DF_CACHE if k[0] == str(path))
    cached_before = engine_module._DF_CACHE[key].copy(deep=True)

    for name, run in _analyses():
        try:
            run(df)
        except Exception as e:  # noqa: BLE001 — an analysis may refuse a 6-case log
            print(f"{name} raised {type(e).__name__}: {e}")
        assert _diff(df, before) is None, f"{name}: {_diff(df, before)}"
        assert _diff(engine_module._DF_CACHE[key], cached_before) is None, (
            f"{name} changed the cached log: {_diff(engine_module._DF_CACHE[key], cached_before)}"
        )

    # The Heuristic map after everything else is the Heuristic map from a fresh frame.
    fresh = mining_engine.run_discovery(mining_engine.load_event_log(**load).copy(deep=True), "heuristic")
    again = mining_engine.run_discovery(df, "heuristic")
    assert again["statistics"]["algorithm"] == fresh["statistics"]["algorithm"]
    assert again["edges"] == fresh["edges"]


@pytest.mark.parametrize("name", ["performance dfg", "activity detail"])
def test_python_fallbacks_that_used_to_add_start_timestamp(name, tmp_path):
    """The two analyses that changed the frame before the fix (pm4py's
    performance DFG adds start_timestamp on the Python path)."""
    path = tmp_path / "re.csv"
    shutil.copy(EXAMPLES / "running-example.csv", path)
    df = mining_engine.load_event_log(
        file_path=str(path), case_id_col="case:concept:name", activity_col="Activity",
        timestamp_col="time:timestamp", resource_col="Resource",
    )
    columns = list(df.columns)
    dict(_analyses())[name](df)
    assert "start_timestamp" not in df.columns and list(df.columns) == columns
