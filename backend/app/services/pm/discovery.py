"""Model discovery: Inductive Miner (IM and IMf), tree-to-net conversion,
Alpha, Heuristics, start/end activities.

Owner: discovery track. Rust side lives in ``rust_accel/src/discovery/``.
The miners match pm4py 2.7.22.4; ``tests/pm_parity/test_discovery.py``
compares them.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd
import flowminer_accel as _rs

from app.services.pm import encoding
from app.services.pm.objects import (
    Marking,
    Operator,
    PetriNet,
    ProcessTree,
    net_from_rust,
    tree_from_nested,
    tree_to_nested,
)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"


def _encode(df: pd.DataFrame) -> dict:
    """Integer codes for the Rust miners. Activity codes follow the sorted
    activity names, which the miners use to break ties; case codes only
    group events, so they are numbered in order of appearance (factorize
    without sorting is several times faster than a category on millions of
    case ids)."""
    return encoding.memo(df, "discovery", lambda: _encode_frame(df))


def _encode_frame(df: pd.DataFrame) -> dict:
    ts = df[TIMESTAMP_COL]
    if not pd.api.types.is_datetime64_any_dtype(ts):
        ts = pd.to_datetime(ts, utc=True, format="mixed")
    # Columns of plain str have nothing missing and are coded in Rust.
    cc = encoding.column_codes(df, CASE_COL)
    ac = encoding.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None and not ts.isna().any():
        return {
            "case_codes": cc.codes,
            "act_codes": ac.sorted_codes,
            "act_labels": ac.sorted_uniques.tolist(),
            "ts_ns": ts.dt.as_unit("ns").astype("int64").to_numpy(np.int64),
        }
    cols = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]]
    if cols.isna().any(axis=None):  # an event without case, activity or time can't be placed
        df = df[cols.notna().all(axis=1)]
    case_codes, _ = pd.factorize(df[CASE_COL], sort=False)
    act_codes, act_uniques = pd.factorize(df[ACTIVITY_COL].astype(str), sort=True)
    ts = df[TIMESTAMP_COL]
    if not pd.api.types.is_datetime64_any_dtype(ts):
        ts = pd.to_datetime(ts, utc=True, format="mixed")
    return {
        "case_codes": case_codes.astype(np.int32),
        "act_codes": act_codes.astype(np.int32),
        "act_labels": [str(a) for a in act_uniques],
        "ts_ns": ts.dt.as_unit("ns").astype("int64").to_numpy(np.int64),
    }


# ── process tree normal form ─────────────────────────────────────────


def fold(tree: ProcessTree) -> ProcessTree:
    """Simplify a tree without changing its language: an operator with one
    child becomes the child, nested sequences, choices and parallel blocks
    merge into their parent, silent steps inside a sequence or parallel
    block go, a choice keeps at most one silent branch and a loop of silent
    steps is a silent step. Same result as
    pm4py's ``fold``."""
    if tree.operator is None:
        return ProcessTree(label=tree.label)
    kids = [fold(c) for c in tree.children]
    op = tree.operator
    if op in (Operator.SEQUENCE, Operator.XOR, Operator.PARALLEL):
        flat = []
        for c in kids:
            if c.operator is op:
                flat.extend(c.children)
            else:
                flat.append(c)
        kids = flat
    if op in (Operator.SEQUENCE, Operator.PARALLEL):
        kids = [c for c in kids if not (c.operator is None and c.label is None)]
    elif op is Operator.XOR:
        seen_tau = False
        out = []
        for c in kids:
            if c.operator is None and c.label is None:
                if seen_tau:
                    continue
                seen_tau = True
            out.append(c)
        kids = out
    if not kids or (op is Operator.LOOP and all(c.operator is None and c.label is None for c in kids)):
        return ProcessTree()
    if len(kids) == 1 and op is not Operator.LOOP:
        kids[0].parent = None
        return kids[0]
    node = ProcessTree(operator=op)
    for c in kids:
        c.parent = node
    node.children = kids
    return node


def _sort_key(tree: ProcessTree) -> int:
    if tree.operator is None:
        if tree.label is None:
            return 0
        return int(hashlib.md5(str(tree.label).encode("utf-8")).hexdigest(), 16)
    return sum(_sort_key(c) for c in tree.children)


def tree_sort(tree: ProcessTree) -> None:
    """Put the children of every choice and parallel block in a fixed order,
    in place. The key is the sum of the MD5 values of the leaf labels below a
    node (silent leaves count 0), which is the order pm4py's ``tree_sort``
    gives, so trees print the same."""
    for c in tree.children:
        tree_sort(c)
    if tree.operator in (Operator.XOR, Operator.PARALLEL):
        tree.children.sort(key=_sort_key)


def _normalise(nested) -> ProcessTree:
    tree = fold(tree_from_nested(nested))
    tree_sort(tree)
    return tree


# ── Inductive Miner ──────────────────────────────────────────────────


def discover_process_tree_inductive(df: pd.DataFrame, noise_threshold: float = 0.0) -> ProcessTree:
    """IM (``noise_threshold == 0``) or IMf process tree, folded and sorted
    like pm4py's ``discover_process_tree_inductive``."""
    if df.empty:
        return ProcessTree()
    p = _encode(df)
    if noise_threshold > 0:
        raw = _rs.discover_inductive_tree_imf(
            p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"], float(noise_threshold),
        )
    else:
        raw = _rs.discover_inductive_tree(p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"])
    return _normalise(raw)


def convert_tree_to_petri_net(tree: ProcessTree) -> tuple[PetriNet, Marking, Marking]:
    """Petri net of a process tree, the same shape as pm4py's
    ``convert_to_petri_net``: places ``source``/``sink`` hold the initial and
    final marking, silent transitions have ``label=None``."""
    return net_from_rust(_rs.process_tree_to_petri_net(tree_to_nested(tree)), "tree_net")


def discover_petri_net_inductive(
    df: pd.DataFrame, noise_threshold: float = 0.0,
) -> tuple[PetriNet, Marking, Marking]:
    """IM (``noise_threshold == 0``) or IMf net, same language as pm4py 2.7.22.4."""
    return convert_tree_to_petri_net(discover_process_tree_inductive(df, noise_threshold))


# ── Alpha ────────────────────────────────────────────────────────────


def discover_petri_net_alpha(df: pd.DataFrame) -> tuple[PetriNet, Marking, Marking]:
    """Classic Alpha miner net. Transitions are named by their activity;
    places by their ``(A, B)`` activity sets, plus ``start`` and ``end``."""
    p = _encode(df)
    return net_from_rust(
        _rs.discover_petri_net_alpha(p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"]),
        "alpha",
    )


# ── Heuristics ───────────────────────────────────────────────────────


def discover_petri_net_heuristics(
    df: pd.DataFrame,
    dependency_threshold: float = 0.5,
    and_threshold: float = 0.65,
    loop_two_threshold: float = 0.5,
) -> tuple[PetriNet, Marking, Marking]:
    """Heuristics Miner net with pm4py's defaults and net layout: places
    ``source0``/``sink0``, silent transitions ``hid_*`` for splits and joins."""
    p = _encode(df)
    return net_from_rust(
        _rs.discover_petri_net_heuristics_classic(
            p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
            float(dependency_threshold), float(and_threshold), float(loop_two_threshold),
        ),
        "heuristics",
    )


# ── start and end activities ─────────────────────────────────────────


def _boundary_activities(df: pd.DataFrame, which: str) -> dict[str, int]:
    if df.empty:
        return {}
    cc = encoding.column_codes(df, CASE_COL)
    ac = encoding.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None:
        # The first (or last) row of every case, cases in order of appearance.
        if which == "first":
            rows = cc.first
        else:
            rows = np.empty(len(cc), dtype=np.int64)
            rows[cc.codes] = np.arange(len(cc.codes), dtype=np.int64)  # the last write per case stays
        return encoding.tally(ac.codes[rows], ac.uniques)
    firsts = getattr(df.groupby(CASE_COL, sort=False)[ACTIVITY_COL], which)()
    counts = firsts.value_counts(sort=False)
    return {str(a): int(n) for a, n in counts.items()}


def get_start_activities(df: pd.DataFrame) -> dict[str, int]:
    """Cases per first activity. Like pm4py, the frame's row order decides
    which event is first, and keys follow first appearance."""
    return _boundary_activities(df, "first")


def get_end_activities(df: pd.DataFrame) -> dict[str, int]:
    """Cases per last activity, in the frame's row order (as pm4py)."""
    return _boundary_activities(df, "last")
