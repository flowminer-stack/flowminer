"""Track 1 audit, fork A: process discovery and the graph views.

Covers POST /mining/discover (dfg, alpha, heuristic, inductive, filters),
/mining/variants, /mining/filter-options, /mining/edges,
/mining/performance-dfg, /mining/efg, /mining/temporal-profile,
/mining/export-bpmn, /mining/discover-ilp, /mining/discover-correlation and
POST /competitive/bpmn-q.

Ground truth comes from the running example (docs/examples), the planted
logs in ground_truth/synthetic.py, the plain-pandas reference in
ground_truth/reference.py and direct pm4py 2.7.22.4 calls. Every call goes
through the REST endpoint. These run on the pure-Python path (the venv has
no flowminer_accel), so they say nothing about the Rust accelerator.

Tests marked xfail(strict) document wrong behaviour; the reason starts with
the finding id in docs/audits/2026-12-15/analytics-scorecard.md.
"""

from __future__ import annotations

from collections import Counter
from datetime import timedelta

import pandas as pd
import pm4py
import pytest

from tests.audit.analytics_discovery_helpers import (
    call,
    discovered_dfg,
    get_json,
    pm4py_frame,
)
from tests.audit.analytics_support import running_example_df
from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

PM4PY_KEYS = dict(case_id_key="case:concept:name", activity_key="concept:name",
                  timestamp_key="time:timestamp")


async def discover(audit, log_id, algorithm="dfg", filters=None, parameters=None, expect=200):
    body = {"event_log_id": log_id, "algorithm": algorithm}
    if filters is not None:
        body["filters"] = filters
    if parameters is not None:
        body["parameters"] = parameters
    r = await call(audit, "POST", "/mining/discover", body=body)
    assert r.status_code == expect, r.text[:400]
    return r.json()


def _trace_log(traces: dict[str, str]) -> pd.DataFrame:
    """One-letter activity traces, one case per day, events an hour apart."""
    rows = []
    for i, (case, trace) in enumerate(traces.items()):
        for j, act in enumerate(trace):
            rows.append({"case": case, "activity": act,
                         "timestamp": (syn.T0 + timedelta(days=i, hours=j)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "resource": "r1"})
    return pd.DataFrame(rows)


# ─── DFG ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_dfg_matches_reference_and_pm4py_on_running_example(audit):
    log_id = await audit.add_running_example()
    body = await discover(audit, log_id, "dfg")
    df = running_example_df()

    got = discovered_dfg(body)
    assert got == ref.dfg(df)
    pm_dfg, pm_sa, pm_ea = pm4py.discover_dfg(pm4py_frame(df), **PM4PY_KEYS)
    assert got == Counter(dict(pm_dfg))

    freq = {n["label"]: n["frequency"] for n in body["nodes"]}
    assert freq == dict(ref.activity_counts(df))
    starts, ends = ref.start_end(df)
    assert set(body["statistics"]["start_activities"]) == set(starts)
    assert set(body["statistics"]["end_activities"]) == set(ends)
    assert {n["label"] for n in body["nodes"] if n["is_start"]} == set(starts)
    assert {n["label"] for n in body["nodes"] if n["is_end"]} == set(ends)
    stats = body["statistics"]
    assert (stats["total_cases"], stats["total_events"], stats["total_activities"]) == (6, 42, 8)
    assert stats["total_edges"] == len(body["edges"]) == 16


@pytest.mark.asyncio
async def test_dfg_edge_durations_match_reference_on_bottleneck_log(audit):
    df, exp = syn.bottleneck_log(10)
    log_id = await audit.add_log(df, name="bottleneck.csv")
    body = await discover(audit, log_id, "dfg")
    labels = {n["id"]: n["label"] for n in body["nodes"]}
    durations = {(labels[e["source"]], labels[e["target"]]): e["avg_duration"] for e in body["edges"]}
    assert durations[exp["slowest_edge"]] == pytest.approx(exp["slowest_edge_seconds"])
    assert durations[("A", "B")] == pytest.approx(exp["other_edge_seconds"])
    slowest = max(body["edges"], key=lambda e: e["avg_duration"])
    assert (labels[slowest["source"]], labels[slowest["target"]]) == exp["slowest_edge"]


@pytest.mark.asyncio
async def test_dfg_handles_edge_case_logs(audit):
    """Single case, mixed offsets, DST and non-ASCII names all map cleanly."""
    for gen in (syn.single_case_log, syn.mixed_timezone_log, syn.dst_log, syn.non_ascii_log):
        df, _exp = gen()
        log_id = await audit.add_log(df, name=f"{gen.__name__}.csv")
        body = await discover(audit, log_id, "dfg")
        assert discovered_dfg(body) == ref.dfg(df), gen.__name__


@pytest.mark.asyncio
async def test_dfg_non_ascii_labels_round_trip(audit):
    df, exp = syn.non_ascii_log()
    log_id = await audit.add_log(df, name="non_ascii.csv")
    body = await discover(audit, log_id, "dfg")
    assert sorted(n["label"] for n in body["nodes"]) == sorted(exp["activities"])


@pytest.mark.xfail(strict=True, reason="A-107: node ids collide for names that differ only by case, space, '_' or '/'")
@pytest.mark.asyncio
async def test_dfg_node_ids_are_unique(audit):
    rows = []
    for i in range(3):
        for j, act in enumerate(["Start", "Approve", "approve", "End"]):
            rows.append({"case": f"c{i}", "activity": act,
                         "timestamp": (syn.T0 + timedelta(days=i, hours=j)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "resource": "r1"})
    log_id = await audit.add_log(pd.DataFrame(rows), name="case_collision.csv")
    body = await discover(audit, log_id, "dfg")
    ids = [n["id"] for n in body["nodes"]]
    assert len(ids) == len(set(ids)) == 4
    # "Approve" -> "approve" is a real transition, not a self-loop.
    assert not any(e["source"] == e["target"] for e in body["edges"])


# ─── Filters on /discover ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_discover_activity_filter_matches_reference(audit):
    log_id = await audit.add_running_example()
    df = running_example_df()
    body = await discover(audit, log_id, "dfg", filters={"activities_include": ["reject request"]})
    keep = {c for c, t in ref.traces(df).items() if "reject request" in t}
    sub = df[df["case"].isin(keep)]
    assert body["statistics"]["total_cases"] == len(keep) == 3
    assert discovered_dfg(body) == ref.dfg(sub)


@pytest.mark.asyncio
async def test_discover_filtered_to_zero_cases_is_clean(audit):
    log_id = await audit.add_running_example()
    body = await discover(audit, log_id, "dfg", filters={"activities_include": ["no such activity"]})
    assert body["nodes"] == [] and body["edges"] == []


@pytest.mark.asyncio
async def test_discover_time_filter_with_utc_suffix_works(audit):
    df, _ = syn.sla_log()
    log_id = await audit.add_log(df, name="sla.csv")
    body = await discover(audit, log_id, "dfg", filters={"time_start": "2024-01-20T00:00:00Z"})
    kept = df[pd.to_datetime(df["timestamp"], utc=True) >= pd.Timestamp("2024-01-20", tz="UTC")]
    assert body["statistics"]["total_events"] == len(kept)


@pytest.mark.xfail(strict=True, reason="A-101: a time filter without a UTC offset (what the UI sends) is silently ignored")
@pytest.mark.asyncio
async def test_discover_time_filter_without_offset_is_applied(audit):
    """FilterPanel's datetime-local input sends '2024-01-20T00:00' and the
    dashboard DatePanel sends '2024-01-20T00:00:00'. Comparing a naive
    Timestamp with the UTC column raises TypeError, which _apply_filters
    swallows, so the map shows the whole log."""
    df, _ = syn.sla_log()
    log_id = await audit.add_log(df, name="sla.csv")
    full = await discover(audit, log_id, "dfg")
    body = await discover(audit, log_id, "dfg", filters={"time_start": "2024-01-20T00:00"})
    assert body["statistics"]["total_events"] < full["statistics"]["total_events"]


@pytest.mark.xfail(strict=True, reason="A-102: end-activity filter uses an unstable sort, so tied timestamps drop cases at random")
@pytest.mark.asyncio
async def test_discover_end_activity_filter_with_tied_timestamps(audit):
    df, _ = syn.duplicate_timestamp_log(50)
    log_id = await audit.add_log(df, name="dup_ts.csv")
    # Every case is A, B, C in file order; B and C share a timestamp.
    body = await discover(audit, log_id, "dfg", filters={"end_activities": ["C"]})
    assert body["statistics"]["total_cases"] == 50


# ─── Petri-net based algorithms ──────────────────────────────────────────────


@pytest.mark.asyncio
async def test_alpha_and_inductive_nets_match_pm4py(audit):
    log_id = await audit.add_running_example()
    frame = pm4py_frame(running_example_df())
    for alg, fn in (("alpha", pm4py.discover_petri_net_alpha), ("inductive", pm4py.discover_petri_net_inductive)):
        body = await discover(audit, log_id, alg)
        net, _im, _fm = fn(frame, **PM4PY_KEYS)
        assert body["statistics"]["petri_net_places"] == len(net.places), alg
        assert body["statistics"]["petri_net_transitions"] == len(net.transitions), alg
        # Every edge shown must be a real directly-follows pair with its true count.
        real = ref.dfg(running_example_df())
        for (a, b), f in discovered_dfg(body).items():
            assert real[(a, b)] == f, (alg, a, b)


@pytest.mark.xfail(strict=True, reason="A-105: model-based maps draw edges the log never contains, with frequency 1")
@pytest.mark.asyncio
async def test_inductive_map_does_not_invent_frequencies(audit):
    # A, then optional B, then optional C, then D. The model allows A -> D,
    # which never happens in the log.
    df = _trace_log({"c1": "ABCD", "c2": "ACD", "c3": "ABD", "c4": "ABCD", "c5": "ACD", "c6": "ABD"})
    log_id = await audit.add_log(df, name="skips.csv")
    body = await discover(audit, log_id, "inductive")
    real = ref.dfg(df)
    shown = discovered_dfg(body)
    invented = {k: v for k, v in shown.items() if real[k] == 0}
    assert invented == {}


@pytest.mark.xfail(strict=True, reason="A-106: model-based maps drop the most frequent concurrent transition without marking parallelism")
@pytest.mark.asyncio
async def test_inductive_map_keeps_or_marks_concurrent_transitions(audit):
    log_id = await audit.add_running_example()
    body = await discover(audit, log_id, "inductive")
    shown = discovered_dfg(body)
    # examine casually -> check ticket happens 4 times, the second most
    # frequent transition in the log. The inductive model puts the two in
    # parallel. The map should show the edge or mark the pair as concurrent.
    has_edge = ("examine casually", "check ticket") in shown
    nodes = {n["label"]: n for n in body["nodes"]}
    marked = "check_ticket" in (nodes["examine casually"].get("concurrent_with") or [])
    assert has_edge or marked


@pytest.mark.asyncio
async def test_heuristic_with_explicit_zero_noise_keeps_every_activity(audit):
    log_id = await audit.add_running_example()
    body = await discover(audit, log_id, "heuristic", parameters={"threshold": 0.0})
    net, _im, _fm = pm4py.discover_petri_net_heuristics(pm4py_frame(running_example_df()), **PM4PY_KEYS)
    assert {n["label"] for n in body["nodes"]} == {t.label for t in net.transitions if t.label}


@pytest.mark.xfail(strict=True, reason="A-103: 'Heuristic Miner' at noise 0% still applies a hidden 20% edge cutoff")
@pytest.mark.asyncio
async def test_heuristic_default_matches_noise_zero(audit):
    """The UI sends no parameters when its noise slider shows 0%. The backend
    then defaults the threshold to 0.2 and drops every edge below 20% of the
    busiest edge, which removes 'examine thoroughly' (in 3 of 6 cases)."""
    log_id = await audit.add_running_example()
    body = await discover(audit, log_id, "heuristic")
    labels = {n["label"] for n in body["nodes"]}
    assert "examine thoroughly" in labels


@pytest.mark.xfail(strict=True, reason="A-104: heuristic statistics count edges and activities before the noise cutoff")
@pytest.mark.asyncio
async def test_heuristic_statistics_match_returned_graph(audit):
    log_id = await audit.add_running_example()
    body = await discover(audit, log_id, "heuristic")
    assert body["statistics"]["total_edges"] == len(body["edges"])
    assert body["statistics"]["total_activities"] == len(body["nodes"])


# ─── Variants ────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_variants_match_reference_and_pm4py_on_running_example(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/variants/{log_id}")
    df = running_example_df()
    got = Counter({tuple(v["activities"]): v["frequency"] for v in body["variants"]})
    assert got == ref.variants(df)
    pm_variants = pm4py.get_variants(pm4py_frame(df), **PM4PY_KEYS)
    assert got == Counter({tuple(k): v for k, v in pm_variants.items()})
    assert body["total_cases"] == 6 and body["total_variants"] == 6
    assert sum(v["percentage"] for v in body["variants"]) == pytest.approx(100.0, abs=0.1)
    durations = ref.case_durations(df)
    traces = ref.traces(df)
    for v in body["variants"]:
        case = next(c for c, t in traces.items() if t == tuple(v["activities"]))
        assert v["avg_duration"] == pytest.approx(durations[case])


@pytest.mark.asyncio
async def test_variants_on_planted_logs(audit):
    df, exp = syn.rework_log()
    log_id = await audit.add_log(df, name="rework.csv")
    body = await audit.get(f"/mining/variants/{log_id}")
    got = Counter({tuple(v["activities"]): v["frequency"] for v in body["variants"]})
    assert got == ref.variants(df)
    assert body["variants"][0]["frequency"] == 15  # the no-rework variant leads
    assert [v["id"] for v in body["variants"]] == list(range(1, len(body["variants"]) + 1))


@pytest.mark.asyncio
async def test_variants_tied_timestamps_and_time_zones(audit):
    df, exp = syn.duplicate_timestamp_log(50)
    log_id = await audit.add_log(df, name="dup.csv")
    body = await audit.get(f"/mining/variants/{log_id}")
    assert [(tuple(v["activities"]), v["frequency"]) for v in body["variants"]] == [(exp["variant"], 50)]

    df, exp = syn.mixed_timezone_log()
    log_id = await audit.add_log(df, name="tz.csv")
    body = await audit.get(f"/mining/variants/{log_id}")
    v = body["variants"][0]
    assert tuple(v["activities"]) == exp["variant"]
    assert v["min_duration"] == pytest.approx(min(exp["durations_seconds"].values()))
    assert v["max_duration"] == pytest.approx(max(exp["durations_seconds"].values()))

    df, exp = syn.dst_log()
    log_id = await audit.add_log(df, name="dst.csv")
    body = await audit.get(f"/mining/variants/{log_id}")
    assert body["variants"][0]["avg_duration"] == pytest.approx(3600.0)


# ─── Filter options ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_filter_options_on_running_example(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/filter-options/{log_id}")
    df = running_example_df()
    starts, ends = ref.start_end(df)
    assert body["activities"] == sorted(ref.activity_counts(df))
    assert body["start_activities"] == sorted(starts)
    assert body["end_activities"] == sorted(ends)
    durations = ref.case_durations(df)
    assert body["duration_min"] == pytest.approx(durations.min())
    assert body["duration_max"] == pytest.approx(durations.max())


@pytest.mark.xfail(strict=True, reason="A-102: filter-options start/end activities use an unstable sort on tied timestamps")
@pytest.mark.asyncio
async def test_filter_options_end_activities_with_tied_timestamps(audit):
    df, _ = syn.duplicate_timestamp_log(50)
    log_id = await audit.add_log(df, name="dup.csv")
    body = await audit.get(f"/mining/filter-options/{log_id}")
    variants = await audit.get(f"/mining/variants/{log_id}")
    assert variants["variants"][0]["activities"][-1] == "C"
    assert body["end_activities"] == ["C"]


# ─── Edge statistics ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_edge_stats_match_reference(audit):
    log_id = await audit.add_running_example()
    df = running_example_df()
    body = await get_json(audit, f"/mining/edges/{log_id}",
                          {"source": "register request", "target": "examine casually"})
    durs = ref.edge_durations(df)[("register request", "examine casually")]
    assert body["frequency"] == len(durs) == 3
    assert body["is_eventually_follows"] is False
    assert body["avg_duration"] == pytest.approx(sum(durs) / len(durs))
    assert body["median_duration"] == pytest.approx(pd.Series(durs).median())
    assert (body["case_count_with"], body["case_count_without"]) == (3, 3)
    assert body["coverage_pct"] == pytest.approx(50.0)
    assert sum(b["count"] for b in body["histogram"]) == 3


@pytest.mark.asyncio
async def test_edge_stats_planted_bottleneck_and_eventually_follows(audit):
    df, exp = syn.bottleneck_log(10)
    log_id = await audit.add_log(df, name="bn.csv")
    body = await get_json(audit, f"/mining/edges/{log_id}", {"source": "B", "target": "C"})
    assert body["frequency"] == 10
    assert body["avg_duration"] == pytest.approx(exp["slowest_edge_seconds"])
    # A is never directly followed by D: the endpoint falls back to
    # eventually-follows and says so.
    body = await get_json(audit, f"/mining/edges/{log_id}", {"source": "A", "target": "D"})
    assert body["is_eventually_follows"] is True
    assert body["avg_duration"] == pytest.approx(exp["case_duration_seconds"])


# ─── Performance DFG, EFG, temporal profile ─────────────────────────────────


@pytest.mark.asyncio
async def test_performance_dfg_matches_pm4py(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/performance-dfg/{log_id}")
    pm, _sa, _ea = pm4py.discover_performance_dfg(pm4py_frame(running_example_df()), **PM4PY_KEYS)
    got = {(e["source"], e["target"]): e["avg_duration"] for e in body["edges"]}
    assert set(got) == set(pm)
    for k, v in pm.items():
        assert got[k] == pytest.approx(v["mean"])


@pytest.mark.asyncio
async def test_efg_matches_pm4py(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/efg/{log_id}")
    pm = pm4py.discover_eventually_follows_graph(pm4py_frame(running_example_df()), **PM4PY_KEYS)
    assert {(p["source"], p["target"]): p["frequency"] for p in body["pairs"]} == dict(pm)


@pytest.mark.asyncio
async def test_temporal_profile_matches_pm4py(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/temporal-profile/{log_id}")
    pm = pm4py.discover_temporal_profile(pm4py_frame(running_example_df()), **PM4PY_KEYS)
    got = {(p["source"], p["target"]): (p["mean"], p["stdev"]) for p in body["profiles"]}
    assert set(got) == set(pm)
    for k, (mean, sd) in pm.items():
        assert got[k][0] == pytest.approx(mean)
        assert got[k][1] == pytest.approx(sd, rel=1e-6)


@pytest.mark.xfail(strict=True, reason="A-123: temporal profile stdev loses precision (sum of squares of epoch seconds)")
@pytest.mark.asyncio
async def test_temporal_profile_constant_gap_has_zero_stdev(audit):
    rows = []
    for i in range(200):
        t = pd.Timestamp("2024-03-01T08:00:00Z") + pd.Timedelta(hours=7 * i)
        for act, off in (("A", 0), ("B", 60), ("C", 90)):
            rows.append({"case": f"c{i}", "activity": act, "resource": "r1",
                         "timestamp": (t + pd.Timedelta(seconds=off)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    log_id = await audit.add_log(pd.DataFrame(rows), name="constant_gaps.csv")
    body = await audit.get(f"/mining/temporal-profile/{log_id}")
    got = {(p["source"], p["target"]): p for p in body["profiles"]}
    # Every B -> C gap is exactly 30 seconds.
    assert got[("B", "C")]["mean"] == pytest.approx(30.0)
    assert got[("B", "C")]["stdev"] == pytest.approx(0.0, abs=1e-6)


# ─── BPMN export, ILP, correlation ───────────────────────────────────────────


@pytest.mark.asyncio
async def test_export_bpmn_contains_every_activity(audit, monkeypatch):
    """Graphviz lays the model out. The venv has no `dot` binary (the Docker
    image does), so the layout step is replaced by a no-op here."""
    from pm4py.objects.bpmn.layout import layouter

    monkeypatch.setattr(layouter, "apply", lambda model, *a, **k: model)
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/export-bpmn/{log_id}")
    xml = body["bpmn_xml"]
    assert body["algorithm"] == "inductive"
    for act in ref.activity_counts(running_example_df()):
        assert f'name="{act}"' in xml, act


@pytest.mark.asyncio
async def test_discover_ilp_matches_pm4py(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/discover-ilp/{log_id}")
    net, im, fm = pm4py.discover_petri_net_ilp(pm4py_frame(running_example_df()), **PM4PY_KEYS)
    assert len(body["places"]) == len(net.places)
    assert sorted(str(t["label"]) for t in body["transitions"]) == sorted(str(t.label) for t in net.transitions)
    assert len(body["arcs"]) == len(net.arcs)


@pytest.mark.xfail(strict=True, reason="A-124: ILP, correlation and features silently run on the first 20,000 cases")
@pytest.mark.asyncio
async def test_discover_ilp_says_when_it_sampled(audit, monkeypatch):
    from app.services.mining import advanced_discovery

    monkeypatch.setattr(advanced_discovery, "_MAX_CASES_FOR_ML", 3)
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/discover-ilp/{log_id}")
    assert body.get("sampled") or body.get("cases_used") == 3


@pytest.mark.asyncio
async def test_discover_correlation_matches_pm4py(audit):
    from pm4py.algo.discovery.correlation_mining import algorithm as cm

    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/discover-correlation/{log_id}")
    dfg, _perf = cm.apply(pm4py_frame(running_example_df()))
    assert {(e["source"], e["target"]): e["frequency"] for e in body["edges"]} == {k: int(v) for k, v in dfg.items()}


# ─── BPMN-Q ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_bpmn_q_direct_and_any_successor(audit):
    log_id = await audit.add_running_example()
    real = ref.dfg(running_example_df())
    body = await audit.post("/competitive/bpmn-q", {"event_log_id": log_id, "pattern": "check ticket -> decide"})
    assert body["matches"] == [{"source": "check ticket", "target": "decide", "count": real[("check ticket", "decide")]}]
    body = await audit.post("/competitive/bpmn-q", {"event_log_id": log_id, "pattern": "decide -> ?"})
    assert {(m["source"], m["target"]): m["count"] for m in body["matches"]} == {
        k: v for k, v in real.items() if k[0] == "decide"
    }


@pytest.mark.xfail(strict=True, reason="A-120: 'A -> <end>' matches A -> X where X ends some other case")
@pytest.mark.asyncio
async def test_bpmn_q_end_pattern(audit):
    # A is never the last activity, and in no case is A's successor the last
    # activity of that case. B and C each end one case.
    df = _trace_log({"c1": "ABC", "c2": "ACB"})
    log_id = await audit.add_log(df, name="ends.csv")
    body = await audit.post("/competitive/bpmn-q", {"event_log_id": log_id, "pattern": "A -> <end>"})
    assert body["matches"] == []
