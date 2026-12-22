"""Conformance: token-based replay (diagnostics, fitness, precision,
generalization), alignments, footprints, playout.

Owner: conformance track. Rust side lives in ``rust_accel/src/conformance/``.

Every function takes the event log as a DataFrame with the standard
columns (``case:concept:name``, ``concept:name``, ``time:timestamp``) and a
net as ``(net, im, fm)`` from :mod:`app.services.pm.objects`. Cases are
read in case-id order and events in timestamp order, ties kept in frame
order, the order pm4py uses when it converts a frame. Per-case results
come back in that order and carry their ``case_id``.

The numbers follow pm4py 2.7.22.4 (see ``tests/pm_parity/test_conformance.py``
for where and how exactly).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import flowminer_accel as _rs
import numpy as np
import pandas as pd

from app.services.pm import encoding
from app.services.pm.objects import Marking, PetriNet, net_to_rust, tree_to_nested

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

# pm4py's standard alignment costs: a move on log or model only costs
# 10000, a silent model move 1, a synchronous move 0.
MOVE_COST = 10000


# ── log encoding ─────────────────────────────────────────────────────


@dataclass
class EncodedLog:
    offsets: np.ndarray  # int64, n_cases + 1 positions into codes
    codes: np.ndarray  # int32 activity code per event
    labels: list[str]  # activity name per code
    case_ids: list  # case id per case, in case order


def encode_log(
    df: pd.DataFrame,
    case_col: str = CASE_COL,
    activity_col: str = ACTIVITY_COL,
    timestamp_col: str = TIMESTAMP_COL,
) -> EncodedLog:
    """Cases in case-id order, events by timestamp (stable, missing
    timestamps last), as integer codes. Works on codes and one stable
    sort, so a log of millions of events costs little more than its
    columns."""
    return encoding.memo(
        df, ("conformance", case_col, activity_col, timestamp_col),
        lambda: _encode_log(df, case_col, activity_col, timestamp_col),
    )


def _encode_log(df: pd.DataFrame, case_col: str, activity_col: str, timestamp_col: str) -> EncodedLog:
    n = len(df)
    if not n:
        return EncodedLog(np.zeros(1, dtype=np.int64), np.zeros(0, dtype=np.int32), [], [])
    fast = _encode_log_native(df, case_col, activity_col, timestamp_col)
    if fast is not None:
        return fast
    try:
        case_codes, case_uniques = pd.factorize(df[case_col], sort=True)
    except TypeError:  # mixed case-id types
        case_codes, case_uniques = pd.factorize(df[case_col].astype(str), sort=True)
    keys = [case_codes]
    if timestamp_col in df.columns:
        ts = df[timestamp_col]
        if pd.api.types.is_datetime64_any_dtype(ts):
            t = ts.to_numpy(dtype="datetime64[ns]").view(np.int64).copy()
            t[ts.isna().to_numpy()] = np.iinfo(np.int64).max
        else:
            t = pd.factorize(ts, sort=True)[0].astype(np.int64)
            t[t < 0] = np.iinfo(np.int64).max
        keys = [t, case_codes]
    order = np.lexsort(keys)  # stable; last key is the primary one
    # Events without a case id (code -1) sort first; drop them.
    order = order[int((case_codes < 0).sum()):]
    n = len(order)
    if not n:
        return EncodedLog(np.zeros(1, dtype=np.int64), np.zeros(0, dtype=np.int32), [], [])
    act_codes, act_uniques = pd.factorize(df[activity_col], use_na_sentinel=False)
    labels = [str(x) for x in act_uniques]
    if len(set(labels)) < len(labels):  # values that print the same
        remap, act_uniques = pd.factorize(pd.Series(labels))
        act_codes = remap[act_codes]
        labels = [str(x) for x in act_uniques]
    codes = act_codes[order].astype(np.int32)
    cc = case_codes[order]
    starts = np.flatnonzero(np.diff(cc)) + 1
    offsets = np.concatenate([[0], starts, [n]]).astype(np.int64)
    case_ids = case_uniques[cc[offsets[:-1]]].tolist()
    return EncodedLog(offsets, codes, labels, case_ids)


def _encode_log_native(df, case_col, activity_col, timestamp_col) -> EncodedLog | None:
    """:func:`encode_log` for case and activity columns of plain str,
    coded and ordered in Rust. None when a column is anything else."""
    has_ts = timestamp_col in df.columns
    if has_ts and not pd.api.types.is_datetime64_any_dtype(df[timestamp_col]):
        return None
    cc = encoding.column_codes(df, case_col)
    ac = encoding.column_codes(df, activity_col) if cc is not None else None
    if ac is None:
        return None
    if has_ts:
        ts = df[timestamp_col]
        t = ts.to_numpy(dtype="datetime64[ns]").view(np.int64)
        missing = ts.isna().to_numpy()
        if missing.any():
            t = t.copy()
            t[missing] = np.iinfo(np.int64).max
    else:
        t = np.zeros(len(df), dtype=np.int64)
    offsets, codes, case_of = _rs.log_case_order(cc.sorted_codes, ac.codes, np.ascontiguousarray(t))
    return EncodedLog(offsets, codes, ac.uniques.tolist(), cc.sorted_uniques[case_of].tolist())


def _args(df, net, im, fm):
    log = df if isinstance(df, EncodedLog) else encode_log(df)
    return log, net_to_rust(net, im, fm)


# ── token-based replay ───────────────────────────────────────────────


def _replay_variants(log: EncodedLog, d: dict, activated: bool) -> tuple[list[dict], np.ndarray, float]:
    """Replay diagnostics per distinct variant, the variant of each case and
    the log's generalization."""
    res = _rs.conf_token_replay(d, log.offsets, log.codes, log.labels, activated)
    trans, places = d["_trans_objs"], d["_place_objs"]
    # Variants with the same reached marking share one Marking object.
    markings = [Marking({places[p]: n for p, n in m}) for m in res["markings"]]
    prob, prob_off = [trans[i] for i in res["problems"].tolist()], res["problem_offsets"].tolist()
    cols = [res[k].tolist() for k in ("trace_is_fit", "trace_fitness", "missing_tokens", "consumed_tokens",
                                       "remaining_tokens", "produced_tokens", "reached")]
    if activated:
        act, act_off = [trans[i] for i in res["activated"].tolist()], res["activated_offsets"].tolist()
    per_variant = []
    for v, (fit, fitness, m, c, r, p, reached) in enumerate(zip(*cols)):
        row = {
            "trace_is_fit": fit, "trace_fitness": fitness, "missing_tokens": m, "consumed_tokens": c,
            "remaining_tokens": r, "produced_tokens": p,
        }
        if activated:
            row["activated_transitions"] = act[act_off[v]:act_off[v + 1]]
        row["transitions_with_problems"] = prob[prob_off[v]:prob_off[v + 1]]
        row["reached_marking"] = markings[reached]
        per_variant.append(row)
    return per_variant, res["variant_of_case"], float(res["generalization"])


@dataclass
class ReplayVariants:
    """Token replay of a log, one result per distinct variant.

    ``variants[v]`` has the fields of :func:`token_based_replay` except
    ``activated_transitions`` and ``case_id``; case ``i`` (``case_ids[i]``)
    has variant ``variant_of_case[i]``. On a log of a million cases this is
    a few thousand dicts instead of a million."""

    case_ids: list
    variant_of_case: np.ndarray
    variants: list[dict]
    generalization: float

    def fitness(self) -> dict:
        """The dict of :func:`fitness_from_replay`, same numbers."""
        n = len(self.case_ids)
        if not n:
            return fitness_from_replay([])
        voc = self.variant_of_case
        counts = np.bincount(voc, minlength=len(self.variants)).tolist()
        vs = self.variants
        fit = sum(k for v, k in zip(vs, counts) if v["trace_is_fit"])
        m = sum(v["missing_tokens"] * k for v, k in zip(vs, counts))
        c = sum(v["consumed_tokens"] * k for v, k in zip(vs, counts))
        r = sum(v["remaining_tokens"] * k for v, k in zip(vs, counts))
        p = sum(v["produced_tokens"] * k for v, k in zip(vs, counts))
        # Summed case by case, in case order, like fitness_from_replay: a
        # float sum depends on its order.
        per_case = np.asarray([v["trace_fitness"] for v in vs], dtype=np.float64)[voc].tolist()
        perc = 100.0 * fit / n
        return {
            "perc_fit_traces": perc,
            "average_trace_fitness": sum(per_case) / n,
            "log_fitness": 0.5 * (1 - m / c) + 0.5 * (1 - r / p) if c > 0 and p > 0 else 0.0,
            "percentage_of_fitting_traces": perc,
        }


def replay_variants(df, net: PetriNet, im: Marking, fm: Marking) -> ReplayVariants:
    """:func:`token_based_replay` without the per-case list: one result per
    variant, plus the generalization the replay gives for free."""
    log, d = _args(df, net, im, fm)
    if not log.case_ids:
        return ReplayVariants([], np.zeros(0, dtype=np.uint32), [], generalization_tbr(log, net, im, fm))
    per_variant, variant_of_case, gen = _replay_variants(log, d, activated=False)
    return ReplayVariants(log.case_ids, variant_of_case, per_variant, gen)


def token_based_replay(df, net: PetriNet, im: Marking, fm: Marking) -> list[dict]:
    """Per-case token-based replay diagnostics, the fields of
    ``pm4py.conformance_diagnostics_token_based_replay``: ``trace_is_fit``,
    ``trace_fitness``, ``missing_tokens``, ``consumed_tokens``,
    ``remaining_tokens``, ``produced_tokens``, ``activated_transitions``,
    ``transitions_with_problems`` (transitions of the net) and
    ``reached_marking``, plus ``case_id``. Cases of one variant share their
    lists and marking objects; don't mutate them.

    Silent transitions are fired along the shortest silent paths toward a
    blocked transition (Berti and van der Aalst, 2019). An activity the net
    doesn't have is skipped. With several transitions of one label, the
    first by name is replayed.
    """
    log, d = _args(df, net, im, fm)
    if not log.case_ids:
        return []
    per_variant, variant_of_case, _ = _replay_variants(log, d, activated=True)
    return [
        {**per_variant[v], "case_id": cid}
        for cid, v in zip(log.case_ids, variant_of_case.tolist())
    ]


def fitness_from_replay(diagnostics: list[dict]) -> dict:
    """Log-level fitness from per-case replay results, the dict
    ``pm4py.fitness_token_based_replay`` returns."""
    n = len(diagnostics)
    if not n:
        return {"perc_fit_traces": 0.0, "average_trace_fitness": 0.0, "log_fitness": 0.0,
                "percentage_of_fitting_traces": 0.0}
    fit = sum(1 for t in diagnostics if t["trace_is_fit"])
    m = sum(t["missing_tokens"] for t in diagnostics)
    c = sum(t["consumed_tokens"] for t in diagnostics)
    r = sum(t["remaining_tokens"] for t in diagnostics)
    p = sum(t["produced_tokens"] for t in diagnostics)
    log_fitness = 0.5 * (1 - m / c) + 0.5 * (1 - r / p) if c > 0 and p > 0 else 0.0
    perc = 100.0 * fit / n
    return {
        "perc_fit_traces": perc,
        "average_trace_fitness": sum(t["trace_fitness"] for t in diagnostics) / n,
        "log_fitness": log_fitness,
        "percentage_of_fitting_traces": perc,
    }


def fitness_token_based_replay(df, net: PetriNet, im: Marking, fm: Marking) -> dict:
    return fitness_from_replay(token_based_replay(df, net, im, fm))


def precision_token_based_replay(df, net: PetriNet, im: Marking, fm: Marking) -> float:
    """ETConformance precision (Munoz-Gama and Carmona) on token replay.

    pm4py joins a prefix into one comma-separated string, so an activity
    with a comma in its name is split there; prefixes here are sequences.
    """
    log, d = _args(df, net, im, fm)
    if not log.case_ids:
        return 1.0
    return float(_rs.conf_precision_tbr(d, log.offsets, log.codes, log.labels))


def generalization_tbr(df, net: PetriNet, im: Marking, fm: Marking) -> float:
    """1 - mean over all transitions (silent ones too) of 1/sqrt(times
    fired in token replay); a transition never fired counts 1."""
    log, d = _args(df, net, im, fm)
    return float(_rs.conf_generalization_tbr(d, log.offsets, log.codes, log.labels))


# ── alignments ───────────────────────────────────────────────────────

ALIGN_THREADS_ENV = "FLOWMINER_ALIGN_THREADS"


def align_threads() -> int:
    """Threads the aligner uses when the caller names none: the positive
    whole number in ``FLOWMINER_ALIGN_THREADS``, else 0, which lets the
    Rust side take one per core up to 8."""
    raw = os.environ.get(ALIGN_THREADS_ENV, "").strip()
    if not raw:
        return 0
    try:
        n = int(raw)
    except ValueError:
        return 0
    return n if n > 0 else 0


def conformance_diagnostics_alignments(
    df,
    net: PetriNet,
    im: Marking,
    fm: Marking,
    max_align_time_trace: float = 10.0,
    max_align_time: float = 600.0,
    threads: int = 0,
    max_states: int = 2_000_000,
) -> list[dict | None]:
    """Optimal alignment of every case, the dicts of
    ``pm4py.conformance_diagnostics_alignments``: ``alignment`` as
    ``(log, model)`` pairs with ``">>"`` for no move and ``None`` as the
    model side of a silent move, ``cost``, ``visited_states``,
    ``queued_states``, ``fitness``, ``bwc``, plus ``case_id`` and
    ``model_transitions`` (the transition of each move, None for a log
    move).

    The cost is optimal with pm4py's standard costs. When several
    alignments are optimal the one returned may differ from pm4py's.

    Each distinct variant is aligned once, on ``threads`` threads. 0 means
    the number in ``FLOWMINER_ALIGN_THREADS`` if that is set, else one per
    core up to 8. Every thread runs one search, and a search can hold a few
    hundred MB before it reaches ``max_states``, so more threads trade
    memory for time. ``max_align_time_trace`` bounds one variant and ``max_align_time``
    the whole call, in seconds; a case whose variant ran out of time, went
    over ``max_states`` search states or cannot reach the final marking is
    ``None``, as in pm4py.
    """
    log, d = _args(df, net, im, fm)
    if not log.case_ids:
        return []
    res = _rs.conf_align(
        d, log.offsets, log.codes, log.labels,
        float(max_align_time_trace), float(max_align_time), int(threads) or align_threads(), int(max_states),
    )
    trans = d["_trans_objs"]
    model_cost = res["model_cost"]
    offsets = res["offsets"]
    variant_of_case = res["variant_of_case"]
    if model_cost is None:
        return [None] * len(log.case_ids)

    # One tuple per distinct (activity, transition) move, shared by every
    # alignment that makes it: on a log of 400k unique variants this keeps
    # millions of moves from each being its own Python object.
    n_t = len(trans) + 1
    move_ids = (res["move_log"] + 1) * n_t + (res["move_trans"] + 1)
    uniq, inverse = np.unique(move_ids, return_inverse=True)
    pairs, fired = [], []
    for mid in uniq.tolist():
        a, t = divmod(mid, n_t)
        a, t = a - 1, t - 1
        pairs.append((log.labels[a] if a >= 0 else ">>", trans[t].label if t >= 0 else ">>"))
        fired.append(trans[t] if t >= 0 else None)
    inverse = inverse.tolist()

    # Trace length of each variant, from its first case.
    _, first_case = np.unique(variant_of_case, return_index=True)
    lengths = np.diff(log.offsets)[first_case]

    per_variant = []
    for v, (cost, s0, s1, n) in enumerate(zip(res["cost"].tolist(), offsets[:-1].tolist(),
                                               offsets[1:].tolist(), lengths.tolist())):
        if cost < 0:
            per_variant.append(None)
            continue
        ids = inverse[s0:s1]
        bwc = n * MOVE_COST + model_cost
        per_variant.append({
            "alignment": [pairs[i] for i in ids],
            "cost": cost,
            "visited_states": int(res["visited_states"][v]),
            "queued_states": int(res["queued_states"][v]),
            "fitness": 1 - (cost // MOVE_COST) / (bwc // MOVE_COST) if bwc // MOVE_COST else 1.0,
            "bwc": bwc,
            "model_transitions": [fired[i] for i in ids],
        })
    out = []
    for cid, v in zip(log.case_ids, variant_of_case.tolist()):
        a = per_variant[v]
        out.append(None if a is None else {**a, "case_id": cid})
    return out


def fitness_from_alignments(aligned: list[dict | None]) -> dict:
    """Log fitness from alignments, the dict pm4py's
    ``replay_fitness`` alignment variant returns. Cases without an
    alignment (``None``) are left out."""
    done = [a for a in aligned if a is not None]
    if not done:
        return {"percFitTraces": 0.0, "averageFitness": 0.0, "percentage_of_fitting_traces": 0.0,
                "average_trace_fitness": 0.0, "log_fitness": 0.0}
    fit = sum(1 for a in done if a["fitness"] == 1.0)
    avg = sum(a["fitness"] for a in done) / len(done)
    cost = sum(a["cost"] for a in done)
    bwc = sum(a["bwc"] for a in done)
    perc = 100.0 * fit / len(done)
    return {
        "percFitTraces": perc,
        "averageFitness": avg,
        "percentage_of_fitting_traces": perc,
        "average_trace_fitness": avg,
        "log_fitness": 1 - cost / bwc if bwc else 0.0,
    }


# ── footprints ───────────────────────────────────────────────────────

# Reachable markings explored for a net's footprints before giving up
# (an unbounded net has infinitely many; pm4py would never return).
FOOTPRINT_MAX_STATES = 200_000


def footprints_from_net(net: PetriNet, im: Marking, fm: Marking, max_states: int = FOOTPRINT_MAX_STATES) -> dict:
    """``sequence``, ``parallel``, ``activities`` and ``start_activities``
    of the net, as pm4py's ``PETRI_REACH_GRAPH`` footprints. Raises
    ValueError when the net has more than ``max_states`` reachable
    markings."""
    return _rs.conf_footprints_net(net_to_rust(net, im, fm), int(max_states))


def footprints_from_log(df) -> list[dict]:
    """Per-case footprints, as pm4py's ``TRACE_BY_TRACE``: ``dfg``,
    ``sequence``, ``parallel``, ``activities``, ``start_activities``,
    ``end_activities``, ``min_trace_length``, plus ``case_id``."""
    log = df if isinstance(df, EncodedLog) else encode_log(df)
    if not log.case_ids:
        return []
    res = _rs.conf_footprints_log(log.offsets, log.codes, log.labels)
    per_variant = []
    for v in res["variants"]:
        dfg = v["dfg"]
        pairs = set(dfg)
        parallel = {(a, b) for a, b in pairs if (b, a) in pairs}
        acts = {a for p in pairs for a in p} | {v["start"]}
        per_variant.append({
            "dfg": dfg,
            "sequence": pairs - parallel,
            "parallel": parallel,
            "activities": acts,
            "start_activities": {v["start"]},
            "end_activities": {v["end"]},
            "min_trace_length": v["length"],
        })
    return [{**per_variant[v], "case_id": cid} for cid, v in zip(log.case_ids, res["variant_of_case"].tolist())]


def footprints_conformance(
    df, net: PetriNet, im: Marking, fm: Marking, max_states: int = FOOTPRINT_MAX_STATES,
) -> tuple[list[dict], dict]:
    """Footprints conformance of each case against the net, pm4py's
    ``TRACE_EXTENSIVE`` fields (``footprints``: directly-follows pairs the
    model doesn't have, ``start_activities``: a start the model can't make,
    ``end_activities``, ``min_length_fit``, ``is_footprints_fit``) plus
    ``case_id``, and the log fitness dict of pm4py's footprints
    evaluation (``perc_fit_traces``, ``log_fitness``)."""
    vs, voc, case_ids, fitness = footprints_conformance_variants(df, net, im, fm, max_states=max_states)
    return [{**vs[v], "case_id": cid} for cid, v in zip(case_ids, voc.tolist())], fitness


def footprints_conformance_variants(
    df, net: PetriNet | None = None, im: Marking | None = None, fm: Marking | None = None, *,
    tree=None, max_states: int = FOOTPRINT_MAX_STATES,
) -> tuple[list[dict], np.ndarray, list, dict]:
    """:func:`footprints_conformance` (or, with ``tree``,
    :func:`footprints_conformance_tree`) per distinct variant: ``(variants,
    variant_of_case, case_ids, fitness)``. ``variants[v]`` has the per-case
    fields without ``case_id``; case ``i`` has variant
    ``variant_of_case[i]``."""
    if tree is not None:
        log = df if isinstance(df, EncodedLog) else encode_log(df)
    else:
        log, d = _args(df, net, im, fm)
    if not log.case_ids:
        return [], np.zeros(0, dtype=np.uint32), [], {"perc_fit_traces": 0.0, "log_fitness": 1.0}
    if tree is not None:
        res = _rs.conf_footprints_conformance_tree(tree_to_nested(tree), log.offsets, log.codes, log.labels)
    else:
        res = _rs.conf_footprints_conformance(d, log.offsets, log.codes, log.labels, int(max_states))
    fitness = {"perc_fit_traces": res["perc_fit_traces"], "log_fitness": res["log_fitness"]}
    return res["variants"], res["variant_of_case"], log.case_ids, fitness


def footprints_from_tree(tree) -> dict:
    """Footprints of a process tree, the same fields as
    :func:`footprints_from_net`, computed from the tree's structure. No
    reachability graph, so no state limit."""
    return _rs.conf_footprints_tree(tree_to_nested(tree))


def footprints_conformance_tree(df, tree) -> tuple[list[dict], dict]:
    """:func:`footprints_conformance` against a process tree. Use it for
    Inductive Miner models: the net of a tree with wide parallel blocks can
    have more reachable markings than ``FOOTPRINT_MAX_STATES`` (bpic2019 IM
    does), while the tree gives the same relation directly."""
    vs, voc, case_ids, fitness = footprints_conformance_variants(df, tree=tree)
    return [{**vs[v], "case_id": cid} for cid, v in zip(case_ids, voc.tolist())], fitness


# ── playout ──────────────────────────────────────────────────────────


def playout(
    net: PetriNet, im: Marking, fm: Marking,
    no_traces: int = 1000, max_trace_length: int = 1000, seed: int | None = None,
) -> list[tuple[str, ...]]:
    """Random runs of the net as tuples of labels, pm4py's basic playout:
    each step picks uniformly among the enabled transitions, plus stopping
    when the marking is the final one; a run also ends when nothing is
    enabled or after ``max_trace_length`` visible steps. A run that ends
    away from the final marking is kept. ``seed`` makes it repeatable."""
    traces = _rs.conf_playout(net_to_rust(net, im, fm), int(no_traces), int(max_trace_length), seed)
    return [tuple(t) for t in traces]
