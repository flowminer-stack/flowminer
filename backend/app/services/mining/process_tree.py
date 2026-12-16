"""Inductive-miner process tree as plain JSON, for the BPMN model view.

The frontend draws its own BPMN-style diagram from the tree: a sequence goes
left to right, a parallel block becomes a + split and join, a choice an x
split and join, and a loop a repeat mark. That needs the tree, not the
flattened BPMN graph the export endpoint returns.

Noise threshold 0 uses the Rust inductive miner when it is built (it matches
pm4py exactly and is much faster). A threshold above 0 runs pm4py's
infrequent inductive miner, which is slow on large logs, so logs with more
than ``MAX_CASES`` cases are mined on a fixed random sample of cases and the
response says so.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

MAX_CASES = 20_000

_OPERATORS = {
    "->": "sequence",
    "X": "xor",
    "+": "parallel",
    "*": "loop",
    "O": "or",
    "<>": "interleaving",
}


def _node(operator: str | None, label: str | None, children: list[dict] | None = None) -> dict:
    return {"operator": operator, "label": label, "children": children or []}


def tree_to_json(tree: Any) -> dict:
    """Convert a pm4py ProcessTree to {operator, label, children}.

    A leaf with no label is a silent step (tau): operator and label are both
    null.
    """
    if tree.operator is None:
        return _node(None, tree.label)
    op = _OPERATORS.get(str(tree.operator), str(tree.operator).lower())
    return _node(op, None, [tree_to_json(c) for c in tree.children])


def _sample(df: pd.DataFrame, max_cases: int) -> tuple[pd.DataFrame, int | None]:
    cases = df[CASE_COL].unique()
    if len(cases) <= max_cases:
        return df, None
    keep = np.random.default_rng(0).choice(cases, max_cases, replace=False)
    return df[df[CASE_COL].isin(set(keep))], max_cases


def discover_tree(df: pd.DataFrame, noise_threshold: float = 0.2, max_cases: int = MAX_CASES):
    """Return (pm4py ProcessTree, sampled case count or None)."""
    import pm4py
    from pm4py.objects.process_tree.utils.generic import fold, tree_sort

    frame = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].dropna().copy()
    frame[CASE_COL] = frame[CASE_COL].astype(str)
    frame[ACTIVITY_COL] = frame[ACTIVITY_COL].astype(str)

    if noise_threshold <= 0:
        from app.services import rust_accel

        raw = rust_accel.discover_inductive_tree(frame)
        if raw is not None:
            from pm4py.objects.process_tree.obj import Operator, ProcessTree

            ops = {"->": Operator.SEQUENCE, "X": Operator.XOR, "+": Operator.PARALLEL, "*": Operator.LOOP}

            def build(n):
                if n is None:
                    return ProcessTree()
                if isinstance(n, str):
                    return ProcessTree(label=n)
                sym, children = n
                t = ProcessTree(operator=ops[sym])
                for c in children:
                    ch = build(c)
                    ch.parent = t
                    t.children.append(ch)
                return t

            tree = fold(build(raw))
            tree_sort(tree)
            return tree, None

    frame, sampled = _sample(frame, max_cases)
    tree = pm4py.discover_process_tree_inductive(
        frame,
        noise_threshold=float(noise_threshold),
        case_id_key=CASE_COL,
        activity_key=ACTIVITY_COL,
        timestamp_key=TIMESTAMP_COL,
    )
    return tree, sampled


def process_tree_result(df: pd.DataFrame, noise_threshold: float = 0.2) -> dict:
    tree, sampled = discover_tree(df, noise_threshold)
    return {
        "algorithm": "inductive",
        "noise_threshold": float(noise_threshold),
        "tree": tree_to_json(tree),
        "sampled_cases": sampled,
        "total_cases": int(df[CASE_COL].nunique()),
    }


def pnml_result(df: pd.DataFrame, noise_threshold: float = 0.2) -> dict:
    """The same model as a Petri net in PNML."""
    import os
    import tempfile

    import pm4py

    tree, sampled = discover_tree(df, noise_threshold)
    net, im, fm = pm4py.convert_to_petri_net(tree)
    tmp = tempfile.NamedTemporaryFile(suffix=".pnml", delete=False)
    tmp.close()
    try:
        pm4py.write_pnml(net, im, fm, tmp.name)
        with open(tmp.name, encoding="utf-8") as f:
            pnml = f.read()
    finally:
        os.unlink(tmp.name)
    return {"algorithm": "inductive", "noise_threshold": float(noise_threshold), "pnml": pnml, "sampled_cases": sampled}
