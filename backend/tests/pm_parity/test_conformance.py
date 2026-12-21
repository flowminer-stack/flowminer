"""Parity of app.services.pm.conformance with pm4py 2.7.22.4.

Models: pm4py's IM, IMf and heuristics nets on the parity logs, an IM net
mined from a quarter of the cases (so the rest deviates), and hand-built
nets with silent transitions, a silent loop and duplicate labels.

Where pm4py can't be matched exactly, the test says why and checks what
the app shows instead:

- Token replay picks among equally short silent paths. We break ties by
  name; pm4py by the iteration order of its sets, which follows memory
  addresses and Python's string hash. On heuristics nets pm4py's own
  fitness changes with PYTHONHASHSEED (sepsis: 0.8828, 0.8861, 0.8852
  over three seeds), and on IM nets the random uuid names of visible
  transitions move a handful of ties. Those models are compared case by
  case with a small allowance and on log fitness.
- Precision. pm4py's search for visible transitions enabled after silent
  steps misses some on nets with wide silent concurrency (sepsis), which
  overstates precision; we search all markings reachable through silent
  transitions. Exact on the small logs, never higher on sepsis.
- Footprints of a net. pm4py's reachability-graph footprints miss
  directly-follows pairs that need long silent paths through concurrent
  branches (sepsis IMf); ours are the exact relation. Exact elsewhere.
  pm4py's footprints log fitness is not reproduced; the per-case
  conformance is.
- Alignments: the optimal cost (and so fitness and bwc) must match; the
  alignment itself may be a different optimal one, so it is checked for
  being a valid alignment with that cost.
- Playout is random: compared by distribution.
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache

import pandas as pd
import pytest

from tests.pm_parity import logs
from tests.pm_parity.oracle import KEYS, net_from_pm4py, net_to_pm4py, pm4py

from app.services.pm import conformance as C
from app.services.pm.objects import Marking, PetriNet, add_arc_from_to

TBR_KEYS = ("trace_is_fit", "missing_tokens", "consumed_tokens", "remaining_tokens", "produced_tokens")


# ── models ───────────────────────────────────────────────────────────


def _hand_net(spec, im, fm):
    net = PetriNet("hand")
    places = {}

    def place(n):
        if n not in places:
            places[n] = PetriNet.Place(n)
            net.places.add(places[n])
        return places[n]

    for name, label, ins, outs in spec:
        t = PetriNet.Transition(name, label)
        net.transitions.add(t)
        for p in ins:
            add_arc_from_to(place(p), t, net)
        for p in outs:
            add_arc_from_to(t, place(p), net)
    return net, Marking({place(p): 1 for p in im}), Marking({place(p): 1 for p in fm})


HAND = {
    # a, then b or skip it, then c; a silent loop goes back before b.
    "silent_loop": (
        [("ta", "a", ["p0"], ["p1"]), ("tb", "b", ["p1"], ["p2"]), ("skip", None, ["p1"], ["p2"]),
         ("back", None, ["p2"], ["p1"]), ("tc", "c", ["p2"], ["p3"])],
        ["p0"], ["p3"],
    ),
    # Silent split into x and y in parallel, silent join, then z.
    "parallel": (
        [("start", "s", ["i"], ["q"]), ("split", None, ["q"], ["x0", "y0"]),
         ("tx", "x", ["x0"], ["x1"]), ("ty", "y", ["y0"], ["y1"]), ("skipy", None, ["y0"], ["y1"]),
         ("join", None, ["x1", "y1"], ["r"]), ("tz", "z", ["r"], ["o"])],
        ["i"], ["o"],
    ),
    # Two transitions labelled a. pm4py replays the one it made first and
    # we the first by name, so the names follow creation order here.
    "duplicates": (
        [("t1", "a", ["p0"], ["p1"]), ("t2", "a", ["p0"], ["p3"]), ("tb", "b", ["p1"], ["pe"]),
         ("tc", "c", ["p3"], ["pe"])],
        ["p0"], ["pe"],
    ),
}

HAND_TRACES = {
    "silent_loop": [["a", "c"], ["a", "b", "c"], ["a", "b", "b", "c"], ["a", "b", "x", "c"], ["c", "a"],
                    ["b"], ["a", "a", "c"], ["a", "c", "c"], []],
    "parallel": [["s", "x", "y", "z"], ["s", "y", "x", "z"], ["s", "x", "z"], ["s", "z"], ["x", "s", "z"],
                 ["s", "y", "z"], ["s", "x", "y", "y", "z"]],
    "duplicates": [["a", "b"], ["a", "c"], ["a"], ["b"], ["a", "b", "c"]],
}


def _frame(traces) -> pd.DataFrame:
    rows = []
    for i, tr in enumerate(traces):
        for j, a in enumerate(tr):
            rows.append((f"c{i:03d}", a, pd.Timestamp("2024-01-01", tz="UTC") + pd.Timedelta(minutes=j)))
    return pd.DataFrame(rows, columns=list(KEYS.values()))


@lru_cache(maxsize=None)
def _pm_model(name: str, kind: str):
    df = logs.load(name)
    if kind == "im":
        return pm4py.discover_petri_net_inductive(df, **KEYS)
    if kind == "imf":
        return pm4py.discover_petri_net_inductive(df, noise_threshold=0.2, **KEYS)
    if kind == "heu":
        return pm4py.discover_petri_net_heuristics(df, **KEYS)
    if kind == "im_sub":
        cases = sorted(df["case:concept:name"].unique())
        keep = set(cases[: max(2, len(cases) // 4)])
        return pm4py.discover_petri_net_inductive(df[df["case:concept:name"].isin(keep)], **KEYS)
    raise ValueError(kind)


def _case(name: str, kind: str):
    """(frame, our net, pm4py net) for a log/model pair or a hand net."""
    if name in HAND:
        # Build pm4py's net in spec order: with duplicate labels pm4py
        # replays the transition it created first.
        pm_net = net_to_pm4py(*_hand_net(*HAND[kind]))
        from pm4py.objects.petri_net.obj import Marking as PM, PetriNet as PN
        from pm4py.objects.petri_net.utils.petri_utils import add_arc_from_to as pm_arc

        spec, im, fm = HAND[kind]
        out = PN("hand")
        places = {}
        for _, _, ins, outs in spec:
            for p in ins + outs:
                if p not in places:
                    places[p] = PN.Place(p)
                    out.places.add(places[p])
        for p in im + fm:
            if p not in places:
                places[p] = PN.Place(p)
                out.places.add(places[p])
        for tname, label, ins, outs in spec:
            t = PN.Transition(tname, label)
            out.transitions.add(t)
            for p in ins:
                pm_arc(places[p], t, out)
            for p in outs:
                pm_arc(t, places[p], out)
        pm_net = (out, PM({places[p]: 1 for p in im}), PM({places[p]: 1 for p in fm}))
        return _frame(HAND_TRACES[name]), net_from_pm4py(*pm_net), pm_net
    pm_net = _pm_model(name, kind)
    return logs.load(name), net_from_pm4py(*pm_net), pm_net


EXACT = [(n, k) for n in logs.SMALL for k in ("im", "im_sub")] + [(h, h) for h in HAND]
EXACT_NO_RE_HEU = [(n, "heu") for n in logs.SMALL if n != "running-example"]
# Ties decided differently (see the module docstring).
CLOSE = [("running-example", "heu"), ("sepsis", "imf"), ("sepsis", "im_sub"), ("sepsis", "heu")]


# ── token-based replay ───────────────────────────────────────────────


def _pm_tbr(df, pm_net):
    return pm4py.conformance_diagnostics_token_based_replay(df.copy(), *pm_net, **KEYS)


@pytest.mark.parametrize("name,kind", EXACT + EXACT_NO_RE_HEU)
def test_token_replay_matches(name, kind):
    df, ours, pm_net = _case(name, kind)
    expected = _pm_tbr(df, pm_net)
    got = C.token_based_replay(df, *ours)
    assert [r["case_id"] for r in got] == sorted(df["case:concept:name"].unique())
    for a, b in zip(expected, got):
        assert tuple(a[k] for k in TBR_KEYS) == tuple(b[k] for k in TBR_KEYS)
        assert a["trace_fitness"] == pytest.approx(b["trace_fitness"], abs=1e-12)
        assert [t.name for t in a["activated_transitions"]] == [t.name for t in b["activated_transitions"]]
        assert [t.name for t in a["transitions_with_problems"]] == [t.name for t in b["transitions_with_problems"]]
        assert {p.name: n for p, n in a["reached_marking"].items()} == {p.name: n for p, n in b["reached_marking"].items()}
    fit = pm4py.fitness_token_based_replay(df.copy(), *pm_net, **KEYS)
    ours = C.fitness_from_replay(got)
    for k in ("perc_fit_traces", "average_trace_fitness", "log_fitness"):
        assert ours[k] == pytest.approx(fit[k], abs=1e-12)


@pytest.mark.parametrize("name,kind", CLOSE)
def test_token_replay_close_where_pm4py_breaks_ties_by_memory_order(name, kind):
    # pm4py breaks ties between equally short silent paths by memory address,
    # which is fixed within a process but changes between processes. Across
    # processes pm4py agrees with our (deterministic) result on 86.3% to about
    # 92% of sepsis heuristics cases, so the floor sits below that range; a
    # 90% floor failed about one run in three. Average fitness is the number
    # the app shows and stays within 0.01.
    df, ours, pm_net = _case(name, kind)
    expected = _pm_tbr(df, pm_net)
    got = C.token_based_replay(df, *ours)
    same = sum(tuple(a[k] for k in TBR_KEYS) == tuple(b[k] for k in TBR_KEYS) for a, b in zip(expected, got))
    assert same >= 0.8 * len(expected)
    avg = lambda rs: sum(r["trace_fitness"] for r in rs) / len(rs)  # noqa: E731
    assert avg(got) == pytest.approx(avg(expected), abs=0.01)


@pytest.mark.parametrize("name,kind", EXACT + EXACT_NO_RE_HEU)
def test_generalization_matches(name, kind):
    df, ours, pm_net = _case(name, kind)
    assert C.generalization_tbr(df, *ours) == pytest.approx(
        pm4py.generalization_tbr(df.copy(), *pm_net, **KEYS), abs=1e-12)


@pytest.mark.parametrize("name,kind", EXACT + [(n, "heu") for n in logs.SMALL])
def test_precision_matches(name, kind):
    df, ours, pm_net = _case(name, kind)
    assert C.precision_token_based_replay(df, *ours) == pytest.approx(
        pm4py.precision_token_based_replay(df.copy(), *pm_net, **KEYS), abs=1e-12)


@pytest.mark.parametrize("kind", ["im", "imf"])
def test_precision_sepsis_not_above_pm4py(kind):
    # pm4py misses visible transitions behind wide silent concurrency, so
    # it finds fewer escaping edges; ours can only be lower.
    df, ours, pm_net = _case("sepsis", kind)
    mine = C.precision_token_based_replay(df, *ours)
    theirs = pm4py.precision_token_based_replay(df.copy(), *pm_net, **KEYS)
    assert 0.0 <= mine <= theirs + 1e-12


# ── alignments ───────────────────────────────────────────────────────


def _check_alignment(a, trace, net, im, fm):
    """The moves replay the trace on the log side, fire the net from im to
    fm on the model side, and add up to the reported cost."""
    marking = Counter(im)
    log_side = [l for l, _ in a["alignment"] if l != ">>"]
    assert log_side == trace
    cost = 0
    for (log_move, model_move), t in zip(a["alignment"], a["model_transitions"]):
        if model_move == ">>":
            assert t is None
            cost += C.MOVE_COST
            continue
        assert t.label == model_move
        assert all(marking[x.source] >= x.weight for x in t.in_arcs), (log_move, model_move)
        for x in t.in_arcs:
            marking[x.source] -= x.weight
        for x in t.out_arcs:
            marking[x.target] += x.weight
        if log_move == ">>":
            cost += 1 if model_move is None else C.MOVE_COST
        else:
            assert log_move == model_move
    assert +marking == +Counter(fm)
    assert cost == a["cost"]


ALIGN = [(n, k) for n in logs.SMALL for k in ("im", "im_sub", "heu")] + [(h, h) for h in HAND] + [("sepsis", "imf")]


@pytest.mark.parametrize("name,kind", ALIGN)
def test_alignment_costs_match(name, kind):
    df, ours, pm_net = _case(name, kind)
    log = pm4py.convert_to_event_log(df.copy(), case_id_key=KEYS["case_id_key"])
    expected = pm4py.conformance_diagnostics_alignments(log, *pm_net, max_align_time_trace=30, max_align_time=120)
    got = C.conformance_diagnostics_alignments(df, *ours, max_align_time_trace=30, max_align_time=120)
    traces = df.groupby("case:concept:name", sort=True)["concept:name"].apply(list).tolist()
    assert len(got) == len(expected) == len(traces)
    seen = set()
    for a, b, tr in zip(expected, got, traces):
        if a is None:  # pm4py ran out of time
            continue
        assert b is not None
        assert (a["cost"], a["bwc"]) == (b["cost"], b["bwc"])
        assert a["fitness"] == pytest.approx(b["fitness"], abs=1e-12)
        if tuple(tr) not in seen:
            seen.add(tuple(tr))
            _check_alignment(b, tr, *ours)
    from pm4py.algo.evaluation.replay_fitness.variants import alignment_based

    done = [a for a in expected if a is not None]
    ev = alignment_based.evaluate(done)
    mine = C.fitness_from_alignments([b for a, b in zip(expected, got) if a is not None])
    for k in ("average_trace_fitness", "log_fitness", "percentage_of_fitting_traces"):
        assert mine[k] == pytest.approx(ev[k], abs=1e-9)


def test_alignment_time_limit_gives_none():
    df, ours, _ = _case("sepsis", "im_sub")
    got = C.conformance_diagnostics_alignments(df, *ours, max_align_time_trace=0.0, max_align_time=0.0)
    assert len(got) == df["case:concept:name"].nunique()
    assert all(a is None for a in got)


def test_alignment_unreachable_final_marking_is_none():
    net, im, fm = _hand_net([("ta", "a", ["p0"], ["p1"])], ["p0"], ["p9"])
    assert C.conformance_diagnostics_alignments(_frame([["a"]]), net, im, fm) == [None]


# ── footprints ───────────────────────────────────────────────────────

from pm4py.algo.conformance.footprints import algorithm as fp_conf  # noqa: E402
from pm4py.algo.discovery.footprints import algorithm as fp_disc  # noqa: E402

FP_KEYS = ("footprints", "start_activities", "end_activities", "min_length_fit", "is_footprints_fit")


@pytest.mark.parametrize("name", logs.SMALL + ["sepsis"])
def test_log_footprints_match(name):
    df = logs.load(name)
    log = pm4py.convert_to_event_log(df.copy(), case_id_key=KEYS["case_id_key"])
    expected = fp_disc.apply(log, variant=fp_disc.Variants.TRACE_BY_TRACE)
    got = C.footprints_from_log(df)
    for a, b in zip(expected, got):
        for k in ("dfg", "sequence", "parallel", "activities", "start_activities", "end_activities", "min_trace_length"):
            assert a[k] == b[k], k


FP_NETS = [(n, k) for n in logs.SMALL for k in ("im", "im_sub")] + [(h, h) for h in HAND]


@pytest.mark.parametrize("name,kind", FP_NETS)
def test_net_footprints_and_conformance_match(name, kind):
    df, ours, pm_net = _case(name, kind)
    expected = fp_disc.apply(*pm_net, variant=fp_disc.Variants.PETRI_REACH_GRAPH)
    got = C.footprints_from_net(*ours)
    for k in ("sequence", "parallel", "activities", "start_activities"):
        assert expected[k] == got[k], k
    log = pm4py.convert_to_event_log(df.copy(), case_id_key=KEYS["case_id_key"])
    per_trace = fp_conf.apply(fp_disc.apply(log, variant=fp_disc.Variants.TRACE_BY_TRACE), expected,
                              variant=fp_conf.Variants.TRACE_EXTENSIVE)
    mine, fitness = C.footprints_conformance(df, *ours)
    for a, b in zip(per_trace, mine):
        assert tuple(a[k] for k in FP_KEYS) == tuple(b[k] for k in FP_KEYS)
    assert 0.0 <= fitness["log_fitness"] <= 1.0


def test_net_footprints_sepsis_imf_superset_of_pm4py():
    _, ours, pm_net = _case("sepsis", "imf")
    expected = fp_disc.apply(*pm_net, variant=fp_disc.Variants.PETRI_REACH_GRAPH)
    got = C.footprints_from_net(*ours)
    assert expected["sequence"] | expected["parallel"] <= got["sequence"] | got["parallel"]
    assert expected["start_activities"] == got["start_activities"]


def test_footprints_refuse_unbounded_net():
    net, im, fm = _hand_net([("gen", "a", ["p0"], ["p0", "p1"])], ["p0"], ["p1"])
    with pytest.raises(ValueError):
        C.footprints_from_net(net, im, fm, max_states=1000)


# ── playout ──────────────────────────────────────────────────────────


def _tv(a: Counter, b: Counter) -> float:
    na, nb = sum(a.values()), sum(b.values())
    return 0.5 * sum(abs(a[x] / na - b[x] / nb) for x in set(a) | set(b))


@pytest.mark.parametrize("kind", ["im", "heu"])
def test_playout_distribution_matches(kind):
    from pm4py.algo.simulation.playout.petri_net import algorithm as playout

    v = playout.Variants.BASIC_PLAYOUT
    params = {v.value.Parameters.NO_TRACES: 5000, v.value.Parameters.MAX_TRACE_LENGTH: 30}
    pm_net = _pm_model("running-example", kind)
    sample = lambda: Counter(tuple(e["concept:name"] for e in t) for t in playout.apply(*pm_net, variant=v, parameters=params))  # noqa: E731
    a, a2 = sample(), sample()
    b = Counter(C.playout(*net_from_pm4py(*pm_net), no_traces=5000, max_trace_length=30, seed=7))
    assert _tv(a, b) <= _tv(a, a2) + 0.05


def test_playout_semantics_and_seed():
    # At the final marking, stopping is one more choice: from p1 the run
    # stops or fires b with even odds.
    net, im, fm = _hand_net([("ta", "a", ["p0"], ["p1"]), ("tb", "b", ["p1"], ["p2"])], ["p0"], ["p1"])
    runs = Counter(C.playout(net, im, fm, no_traces=20000, max_trace_length=10, seed=3))
    assert set(runs) == {("a",), ("a", "b")}
    assert runs[("a",)] / 20000 == pytest.approx(0.5, abs=0.02)
    assert C.playout(net, im, fm, no_traces=50, seed=11) == C.playout(net, im, fm, no_traces=50, seed=11)
    loop, lim, lfm = _hand_net(HAND["silent_loop"][0], ["p0"], ["p3"])
    assert max(len(t) for t in C.playout(loop, lim, lfm, no_traces=2000, max_trace_length=4, seed=5)) <= 4
