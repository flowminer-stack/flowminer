"""The Rust accelerator and the Python fallback give the same answers (A-009).

Production images load ``flowminer_accel``; the plain CI job and source
installs run the Python fallbacks. CI runs this file twice: once without the
module, where the parity tests skip and the planted-answer tests check the
Python path, and once with the wheel built by maturin, where the parity tests
run every engine function on both paths over every planted log.

A known difference would be a strict xfail with the finding id, listed in
``KNOWN``. There are none: wave 2 settled every difference on the planted
logs, and on sepsis (run ``python -m tests.audit.analytics_parity --sepsis``).
"""

from __future__ import annotations

import os
from datetime import timedelta

import pandas as pd
import pm4py
import pytest

from app.services.rust_accel import RUST_AVAILABLE
from tests.audit import analytics_parity as par
from tests.audit.ground_truth import synthetic as syn

requires_rust = pytest.mark.skipif(
    not RUST_AVAILABLE, reason="flowminer_accel is not installed (pip install it with maturin)",
)


# ─── Parity over the planted logs ────────────────────────────────────────────

# (function, log) -> "A-NNN: why the two paths differ". Empty: since wave 2B
# every pair agrees. Add an entry only for a real difference whose fix is
# pending, with the finding id and which side is wrong.
KNOWN: dict[tuple[str, str], str] = {}


def _pairs():
    for fname in par.FUNCS:
        for log in par.LOGS:
            reason = KNOWN.get((fname, log))
            marks = [pytest.mark.xfail(strict=True, reason=reason)] if reason else []
            yield pytest.param(fname, log, id=f"{fname}-{log}", marks=marks)


@pytest.fixture(scope="module")
def planted_logs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("parity_logs")
    cache: dict[str, pd.DataFrame] = {}

    def get(name: str) -> pd.DataFrame:
        if name not in cache:
            cache[name] = par.LOGS[name](tmp)
        return cache[name]

    return get


@requires_rust
@pytest.mark.parametrize("fname,log", list(_pairs()))
def test_rust_and_python_agree(planted_logs, fname, log):
    rust, python = par.run_both(par.FUNCS[fname], planted_logs(log))
    assert par.diff(par.canonical(rust), par.canonical(python)) == []


def test_accelerator_loaded_when_ci_expects_it():
    """The Rust CI job sets FLOWMINER_EXPECT_ACCEL=1. Without this check a
    broken wheel would make every parity test skip and the job pass."""
    if os.environ.get("FLOWMINER_EXPECT_ACCEL") == "1":
        assert RUST_AVAILABLE, "FLOWMINER_EXPECT_ACCEL=1 but flowminer_accel did not import"


def test_known_differences_name_real_pairs():
    for fname, log in KNOWN:
        assert fname in par.FUNCS and log in par.LOGS, (fname, log)


# ─── Planted answers, on whichever path is installed ─────────────────────────


def _engine():
    from app.services.mining_engine import mining_engine

    return mining_engine


def _frame(events: list[tuple[str, str, float, str]]) -> pd.DataFrame:
    """Engine frame from (case, activity, seconds after T0, resource)."""
    return pd.DataFrame({
        "case:concept:name": [e[0] for e in events],
        "concept:name": [e[1] for e in events],
        "time:timestamp": [pd.Timestamp(syn.T0) + timedelta(seconds=e[2]) for e in events],
        "org:resource": [e[3] for e in events],
    }).sort_values(["case:concept:name", "time:timestamp"], kind="stable").reset_index(drop=True)


def test_a012_planted_bottleneck_is_critical(tmp_path):
    """Every case waits 5 days between B and C. Since A-202 a wait belongs
    to the activity that waited for it, so C is the bottleneck. With three
    timed activities, the nearest-rank percentile the Rust path used put
    every threshold on the slow activity itself, so it came out 'low'."""
    df = par.LOGS["bottleneck"](tmp_path)
    body = _engine().run_bottleneck_analysis(df)
    c = next(x for x in body["bottlenecks"] if x["activity"] == "C")
    assert c["is_bottleneck"] is True
    assert c["severity"] == "critical"
    assert c["p95_duration"] == pytest.approx(5 * 86400.0)
    b = next(x for x in body["bottlenecks"] if x["activity"] == "B")
    assert b["is_bottleneck"] is False
    assert all("p95_duration" in x for x in body["bottlenecks"])


def test_a013_batches_only_merge_events_within_the_merge_distance():
    """One resource runs X at 0 s, 5 s, 10,000 s and 20,000 s, each for a
    different case. Only the first two are within 15 minutes of each other:
    one batch of two cases."""
    df = _frame([("c0", "X", 0, "r"), ("c1", "X", 10_000, "r"),
                 ("c2", "X", 20_000, "r"), ("c3", "X", 5, "r")])
    batches = _engine().get_batches(df)["batches"]
    assert [(b["activity"], b["resource"], b["num_cases"]) for b in batches] == [("X", "r", 2)]
    assert batches[0]["batch_type"] == "Concurrent batching"


def test_self_loops_stay_inside_a_case():
    """c1 ends with X and c2 starts with X: no case repeats X back to back.
    The Rust path counted that as an X self-loop across the two cases."""
    df = _frame([("c1", "A", 0, "r"), ("c1", "X", 60, "r"),
                 ("c2", "X", 120, "r"), ("c2", "B", 180, "r"),
                 ("c3", "B", 0, "r"), ("c3", "B", 60, "r")])
    body = _engine().get_rework(df)
    assert body["self_loops"] == [{"activity": "B", "count": 1}]


def test_a014_case_overlap_counts_touching_cases_like_pm4py():
    """c1 ends when c2 starts, c3 has a single event inside c2, c4 stands
    alone. pm4py counts touching and zero-length cases, the case included."""
    df = _frame([("c1", "A", 0, "r"), ("c1", "B", 3600, "r"),
                 ("c2", "A", 3600, "r"), ("c2", "B", 7200, "r"),
                 ("c3", "A", 5000, "r"),
                 ("c4", "A", 20_000, "r"), ("c4", "B", 21_000, "r")])
    expected = [int(x) for x in pm4py.get_case_overlap(
        df, activity_key="concept:name", timestamp_key="time:timestamp",
        case_id_key="case:concept:name")]
    assert expected == [2, 3, 2, 1]
    body = _engine().get_case_overlap(df)
    assert body["overlaps"] == expected
    assert body["max_case_overlap"] == 3
    assert body["avg_case_overlap"] == 2.0
    # Since A-208, max_overlap is the most cases open at the same moment:
    # c2 and c3 at 5,000 s (c1 only touches c2 at 3,600 s).
    assert body["max_overlap"] == 2


def test_a010_working_together_is_a_share_of_cases(tmp_path):
    """A cell is the share of cases in which both resources worked. pm4py
    divides the shared-case count by the number of events instead (5/42 for
    Ellen and Mike), a unit nobody reads correctly."""
    df = par.LOGS["running_example"](tmp_path)
    body = _engine().get_sna(df, network_type="working_together")
    got = {(body["resources"][i], body["resources"][j]): v
           for i, row in enumerate(body["matrix"]) for j, v in enumerate(row) if v}
    per_case = df.groupby("case:concept:name")["org:resource"].agg(set)
    n_cases = len(per_case)
    expected = {}
    for res in per_case:
        for a in res:
            for b in res:
                if a != b:
                    expected[(a, b)] = expected.get((a, b), 0) + 1 / n_cases
    assert got == pytest.approx(expected)
    # Ellen and Mike share 5 of the 6 cases.
    assert got[("Ellen", "Mike")] == pytest.approx(5 / 6)


def test_a010_subcontracting_counts_every_run(tmp_path):
    """Case 6 runs Mike, Ellen, Mike, Sara, Mike: two runs, out of 6 cases.
    A resource that works three steps in a row subcontracts to nobody."""
    df = par.LOGS["running_example"](tmp_path)
    body = _engine().get_sna(df, network_type="subcontracting")
    got = {(body["resources"][i], body["resources"][j]): v
           for i, row in enumerate(body["matrix"]) for j, v in enumerate(row) if v}
    assert got == pytest.approx({("Mike", "Ellen"): 1 / 6, ("Mike", "Sara"): 1 / 6})
    rework = _engine().get_sna(par.LOGS["rework"](tmp_path), network_type="subcontracting")
    assert rework["matrix"] == [] or not any(v for row in rework["matrix"] for v in row)


def _reference_net(df):
    from app.services.rust_accel import discover_inductive_net

    net = discover_inductive_net(df)
    return net if net is not None else pm4py.discover_petri_net_inductive(
        df, case_id_key="case:concept:name", activity_key="concept:name",
        timestamp_key="time:timestamp")


@pytest.mark.parametrize("log", ["running_example", "rework", "handover", "cost"])
def test_a015_token_replay_scores_match_pm4py(tmp_path, log):
    """Fitness and generalization against pm4py's own functions. The Rust
    path used to leave silent transitions and the final marking out of its
    token counts."""
    from app.services.conformance import ConformanceService

    df = par.LOGS[log](tmp_path)
    net, im, fm = _reference_net(df)
    keys = dict(case_id_key="case:concept:name", activity_key="concept:name",
                timestamp_key="time:timestamp")
    body = ConformanceService()._token_replay_conformance(df, net, im, fm)
    assert body["fitness"] == pytest.approx(
        pm4py.fitness_token_based_replay(df, net, im, fm, **keys)["average_trace_fitness"])
    assert body["generalization"] == pytest.approx(pm4py.generalization_tbr(df, net, im, fm, **keys))


def test_a015_precision_with_a_comma_in_an_activity_name(tmp_path):
    """One variant, replayed on the model mined from it: every enabled
    activity is the one that follows, so ETC precision is 1. pm4py, the old
    Python fallback, split "Genehmigung, final" at the comma and gave 0.667."""
    from app.services.conformance import ConformanceService

    df = par.LOGS["non_ascii"](tmp_path)
    net, im, fm = _reference_net(df)
    body = ConformanceService()._token_replay_conformance(df, net, im, fm)
    assert body["precision"] == pytest.approx(1.0)
