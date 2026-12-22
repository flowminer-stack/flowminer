"""Parity of the misc track (``app.services.pm.log`` and ``pm.advanced``)
with pm4py 2.7.22.4.

Exact where pm4py is deterministic. Deliberate differences:

- ``read_xes``: a timestamp's UTC offset is applied (pm4py drops it); the
  files compared here are UTC, so the frames are equal.
- ``format_dataframe``: no ``@@index``/``@@case_index`` helper columns, and
  the case and activity columns are ``object`` (pm4py: ``string``).
- SNA ``working_together``: a share of cases; pm4py divides by events, so
  ours is pm4py's times events per case. ``subcontracting`` counts every
  A -> B -> A run (pm4py counts a resource's first run in the log only);
  both are checked on planted answers in tests/audit.
- ``extract_features_dataframe``: same columns and values; pm4py's column
  order depends on Python's string hashing (it changes with
  PYTHONHASHSEED), so columns are compared by name.
- Correlation miner: ours is the exact optimum of the miner's
  transportation problem. pm4py's LP solver (cvxopt) can stop at a slightly
  worse assignment, so the farm log is checked for feasibility and a cost
  no higher than pm4py's (the two are equal there).
- ILP miner: pm4py's net does not replay its own log when a trace repeats
  an activity and another variant exists: on ``["bb", "c"]`` it returns
  the places ▶ -> c and c -> ■, which leave a token behind in ``bb`` and
  fire ■ without one. Every place here is a region of the whole log
  (van Zelst et al. 2018), so the net replays every trace. The nets are
  equal on the bundled small logs and on logs without repeated
  activities; the planted logs check the rest.
"""

from __future__ import annotations

import os

import numpy as np
import pandas as pd
import pytest

from tests.pm_parity.logs import SMALL, load
from tests.pm_parity.oracle import KEYS, net_from_pm4py, net_signature, pm4py

from app.services.pm import advanced as A
from app.services.pm import log as L

CASE, ACT, TS, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"
SMALL_AND_FARM = SMALL + ["farm"]


def _with_resource(name: str) -> pd.DataFrame:
    df = load(name)
    if RES not in df.columns and "resource" in df.columns:
        df = df.rename(columns={"resource": RES})
    return df


def _log(traces: list[str]) -> pd.DataFrame:
    rows = []
    for c, t in enumerate(traces):
        for e, a in enumerate(t):
            rows.append({CASE: f"c{c}", ACT: a, TS: pd.Timestamp("2020-01-01", tz="UTC") + pd.Timedelta(minutes=100 * c + e)})
    return pd.DataFrame(rows)


# ── XES and formatting ───────────────────────────────────────────────


@pytest.mark.parametrize("name", ["running-example", "hr1", "farm"])
def test_read_xes_matches_pm4py(name, tmp_path):
    path = os.fspath(tmp_path / f"{name}.xes")
    pm4py.write_xes(load(name), path, case_id_key=CASE)
    ref = pm4py.read_xes(path)
    ours = L.read_xes(path)
    assert list(ours.columns) == list(ref.columns)
    pd.testing.assert_frame_equal(ours, ref, check_dtype=False)
    assert [str(t) for t in ours.dtypes] == [str(t) for t in ref.dtypes]


@pytest.mark.parametrize("name", ["running-example", "hr1", "farm"])
def test_written_xes_reads_back_the_same_in_pm4py(name, tmp_path):
    path = os.fspath(tmp_path / f"{name}.xes")
    L.write_xes(L.format_dataframe(load(name)), path)
    pd.testing.assert_frame_equal(L.read_xes(path), pm4py.read_xes(path), check_dtype=False)


def test_gzipped_xes_is_read(tmp_path):
    path = os.fspath(tmp_path / "log.xes.gz")
    pm4py.write_xes(load("running-example"), path, case_id_key=CASE)
    pd.testing.assert_frame_equal(L.read_xes(path), pm4py.read_xes(path), check_dtype=False)


@pytest.mark.parametrize("name", SMALL_AND_FARM)
def test_format_dataframe_matches_pm4py(name):
    df = load(name)
    ref = pm4py.format_dataframe(df.copy(), case_id=CASE, activity_key=ACT, timestamp_key=TS)
    ref = ref.drop(columns=["@@index", "@@case_index"]).astype({CASE: object, ACT: object}).reset_index(drop=True)
    pd.testing.assert_frame_equal(L.format_dataframe(df), ref)


# ── organisational mining ────────────────────────────────────────────


@pytest.mark.parametrize("name", ["running-example", "tpch", "farm"])
def test_roles_match_pm4py(name):
    df = _with_resource(name)
    ref = pm4py.discover_organizational_roles(df.copy(), resource_key=RES, **KEYS)
    want = sorted(
        (tuple(sorted(map(str, r.activities))), tuple(sorted((str(k), int(v)) for k, v in r.originator_importance.items())))
        for r in ref
    )
    got = sorted((tuple(r["activities"]), tuple(sorted(r["resources"].items()))) for r in L.discover_organizational_roles(df))
    assert got == want


def test_roles_on_a_bpic2019_slice():
    df = _with_resource("bpic2019")
    keep = df[CASE].drop_duplicates().iloc[:3000]
    df = df[df[CASE].isin(keep)].reset_index(drop=True)
    ref = pm4py.discover_organizational_roles(df.copy(), resource_key=RES, **KEYS)
    want = sorted(tuple(sorted(map(str, r.activities))) for r in ref)
    assert sorted(tuple(r["activities"]) for r in L.discover_organizational_roles(df)) == want


def _matrix(result: dict) -> dict:
    idx = result["resources"]
    return {(idx[i], idx[j]): v for i, row in enumerate(result["matrix"]) for j, v in enumerate(row) if v}


@pytest.mark.parametrize("name", ["running-example", "tpch", "farm"])
def test_handover_matches_pm4py(name):
    df = _with_resource(name).dropna(subset=[RES])  # pm4py can't sort missing names
    ref = pm4py.discover_handover_of_work_network(df.copy(), resource_key=RES, case_id_key=CASE, timestamp_key=TS)
    got = _matrix(L.discover_sna(df, "handover"))
    assert set(got) == set(ref.connections)
    for k, v in ref.connections.items():
        assert got[k] == pytest.approx(v)


@pytest.mark.parametrize("name", ["running-example", "farm"])
def test_working_together_is_pm4py_per_case(name):
    df = _with_resource(name).dropna(subset=[RES])  # pm4py can't sort missing names
    ref = pm4py.discover_working_together_network(df.copy(), resource_key=RES, case_id_key=CASE, timestamp_key=TS)
    got = _matrix(L.discover_sna(df, "working_together"))
    per_case = len(df) / df[CASE].nunique()
    assert set(got) == {k for k, v in ref.connections.items() if v}
    for k, v in ref.connections.items():
        assert got[k] == pytest.approx(v * per_case)


@pytest.mark.parametrize("name", SMALL_AND_FARM)
def test_case_overlap_matches_pm4py(name):
    df = load(name)
    assert L.get_case_overlap(df) == [int(x) for x in pm4py.get_case_overlap(df.copy(), **KEYS)]


# ── features and clustering ──────────────────────────────────────────


@pytest.mark.parametrize("name", SMALL_AND_FARM)
def test_features_match_pm4py(name):
    df = load(name)
    ref = pm4py.extract_features_dataframe(df.copy(), include_case_id=True, **KEYS)
    ours = A.extract_features_dataframe(df)
    assert set(ours.columns) == set(ref.columns)
    assert ours[CASE].tolist() == ref[CASE].tolist()
    for col in ref.columns:
        if col != CASE:
            assert ours[col].dtype == np.float32, col
            np.testing.assert_array_equal(ours[col].to_numpy(), ref[col].to_numpy(), err_msg=col)


def test_features_select_attributes_like_pm4py():
    df = _log(["abc"] * 30 + ["acb"] * 30)
    n = len(df)
    df["few"] = [f"v{i % 3}" for i in range(n)]  # 3 values: left out
    df["some"] = [f"v{i % 7}" for i in range(n)]  # 7 values: one-hot
    df["many"] = [f"v{i % 60}" for i in range(n)]  # 60 values: left out
    df["gappy"] = [None if i % 4 == 0 else f"v{i % 9}" for i in range(n)]
    df["num"] = [float(i) if i % 3 else np.nan for i in range(n)]
    df["flag"] = [i % 2 == 0 for i in range(n)]
    df["case:tier"] = df[CASE].map(lambda c: f"t{int(c[1:]) % 6}")
    ref = pm4py.extract_features_dataframe(df.copy(), include_case_id=True, **KEYS)
    ours = A.extract_features_dataframe(df)
    assert set(ours.columns) == set(ref.columns)
    for col in ref.columns:
        if col != CASE:
            np.testing.assert_array_equal(ours[col].to_numpy(), ref[col].to_numpy(), err_msg=col)


@pytest.mark.parametrize("name", SMALL_AND_FARM)
def test_clusters_match_pm4py(name):
    from sklearn.cluster import KMeans

    df = load(name)
    ref = pm4py.cluster_log(df.copy(), sklearn_clusterer=KMeans(n_clusters=3, random_state=42, n_init=10), **KEYS)
    want = [sorted(str(t.attributes["concept:name"]) for t in sub) for sub in ref]
    got = [sorted(sub[CASE].unique()) for sub in A.cluster_log(df, KMeans(n_clusters=3, random_state=42, n_init=10))]
    assert got == want


def test_cluster_profile_leaves_out_incomplete_numbers():
    """A trace attribute missing on some cases is not clustered on."""
    from sklearn.cluster import KMeans

    df = _log(["abc" if c % 2 else "acb" for c in range(40)])
    df["case:x"] = df[CASE].map(lambda c: np.nan if int(c[1:]) % 4 < 2 else (1000.0 if int(c[1:]) % 8 < 4 else 1100.0))
    ref = pm4py.cluster_log(df.copy(), sklearn_clusterer=KMeans(n_clusters=2, random_state=42, n_init=10), **KEYS)
    want = [sorted(str(t.attributes["concept:name"]) for t in sub) for sub in ref]
    got = [sorted(sub[CASE].unique()) for sub in A.cluster_log(df, KMeans(n_clusters=2, random_state=42, n_init=10))]
    assert got == want


# ── correlation miner ────────────────────────────────────────────────


def _pm4py_correlation(df):
    from pm4py.algo.discovery.correlation_mining import algorithm as cm

    return cm.apply(df.copy())


@pytest.mark.parametrize("name", SMALL)
def test_correlation_miner_matches_pm4py(name):
    df = load(name)
    ref_dfg, ref_perf = _pm4py_correlation(df)
    dfg, perf = A.discover_correlation_dfg(df)
    assert dfg == ref_dfg
    for k, v in ref_perf.items():
        assert perf[k] == pytest.approx(v)


def _correlation_costs(df):
    """The miner's cost matrix, from its definition (see corr.rs)."""
    groups = {a: np.sort(g.astype("int64").to_numpy()) / 1e9 for a, g in df.groupby(ACT)[TS]}
    acts = sorted(groups)
    cost = {}
    for a in acts:
        for b in acts:
            x, y = groups[a], groups[b]
            ps = (x[:, None] < y[None, :]).mean() if a != b else 0.0
            if ps == 0:
                cost[a, b] = 1e11
                continue
            fifo, i, j = [], 0, 0
            while i < len(x) and j < len(y):
                if y[j] > x[i]:
                    fifo.append(y[j] - x[i])
                    i += 1
                j += 1
            lifo, i, j = [], len(x) - 1, len(y) - 1
            while i >= 0 and j >= 0:
                if y[j] > x[i]:
                    lifo.append(y[j] - x[i])
                    j -= 1
                i -= 1
            dur = min(np.mean(fifo), np.mean(lifo))
            cost[a, b] = dur / (ps * min(len(x), len(y)))
    return cost, {a: len(g) for a, g in groups.items()}


def test_correlation_miner_costs_no_more_than_pm4py():
    df = load("farm")
    ref_dfg, _ = _pm4py_correlation(df)
    dfg, _ = A.discover_correlation_dfg(df)
    cost, counts = _correlation_costs(df)
    for flow in (dfg, ref_dfg):
        for a, n in counts.items():
            assert sum(v for (x, _), v in flow.items() if x == a) == n
            assert sum(v for (_, y), v in flow.items() if y == a) == n
    ours = sum(cost[k] * v for k, v in dfg.items())
    theirs = sum(cost[k] * v for k, v in ref_dfg.items())
    assert ours <= theirs * (1 + 1e-9)


# ── ILP miner ────────────────────────────────────────────────────────


def _pm4py_ilp(df):
    return net_signature(*net_from_pm4py(*pm4py.discover_petri_net_ilp(df.copy(), **KEYS)))


@pytest.mark.parametrize("name", SMALL)
def test_ilp_matches_pm4py(name):
    df = load(name)
    assert net_signature(*A.discover_petri_net_ilp(df)) == _pm4py_ilp(df)


@pytest.mark.parametrize("traces", [
    ["ab", "cb"], ["ab", "ac"], ["abc", "acb"], ["abc", "bac"], ["abbc", "abc"], ["a", "a"],
    ["aab", "ab"], ["abb", "ab"], ["ab", "c"], ["ba", "c"], ["bab"], ["abab"], ["abcd", "acbd", "aed"],
])
def test_ilp_matches_pm4py_on_planted_logs(traces):
    df = _log(traces)
    assert net_signature(*A.discover_petri_net_ilp(df)) == _pm4py_ilp(df)


@pytest.mark.parametrize("traces", [["bb", "c"], ["aba", "c"], ["c", "bab"], ["abcb", "abcd"]])
def test_ilp_net_replays_the_log_where_pm4py_does_not(traces):
    from app.services.pm import conformance as C

    df = _log(traces)
    net, im, fm = pm4py.discover_petri_net_ilp(df.copy(), **KEYS)
    ref = pm4py.conformance_diagnostics_token_based_replay(df.copy(), net, im, fm, **KEYS)
    assert not all(r["trace_is_fit"] for r in ref)
    ours = C.token_based_replay(df, *A.discover_petri_net_ilp(df))
    assert all(r["trace_is_fit"] for r in ours)
