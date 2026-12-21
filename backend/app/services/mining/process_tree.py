"""Inductive-miner process tree as plain JSON, for the BPMN model view.

The frontend draws its own BPMN-style diagram from the tree: a sequence goes
left to right, a parallel block becomes a + split and join, a choice an x
split and join, and a loop a repeat mark. That needs the tree, not the
flattened BPMN graph the export endpoint returns.

Noise threshold 0 runs the inductive miner (IM), a threshold above 0 the
infrequent inductive miner (IMf); both are the Rust miners in
``app.services.pm.discovery`` and give pm4py's trees. IMf runs on a fixed
random sample of ``MAX_CASES`` cases when the log has more, and the response
says so.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from app.services.pm import encoding

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

# IMf on 1.5M cases (bpic2019 x6) takes about 3s natively; the cap only
# bounds truly huge logs.
MAX_CASES = 2_000_000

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
    """Convert a ProcessTree to {operator, label, children}.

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
    """Return (ProcessTree, sampled case count or None)."""
    from app.services.pm.discovery import discover_process_tree_inductive

    cc = encoding.column_codes(df, CASE_COL)
    if (
        cc is not None
        and encoding.column_codes(df, ACTIVITY_COL) is not None
        and not df[TIMESTAMP_COL].isna().any()
    ):
        # Case and activity are plain str and nothing is missing: the frame
        # needs no cleaning, and its codes are already there.
        sampled = None
        if noise_threshold > 0 and len(cc) > max_cases:
            keep = np.random.default_rng(0).choice(cc.uniques, max_cases, replace=False)
            df, sampled = df[df[CASE_COL].isin(set(keep))], max_cases
        return discover_process_tree_inductive(df, float(max(noise_threshold, 0.0))), sampled

    frame = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].dropna().copy()
    frame[CASE_COL] = frame[CASE_COL].astype(str)
    frame[ACTIVITY_COL] = frame[ACTIVITY_COL].astype(str)

    sampled = None
    if noise_threshold > 0:
        frame, sampled = _sample(frame, max_cases)
    return discover_process_tree_inductive(frame, float(max(noise_threshold, 0.0))), sampled


def process_tree_result(df: pd.DataFrame, noise_threshold: float = 0.2) -> dict:
    with encoding.shared(df):
        tree, sampled = discover_tree(df, noise_threshold)
        cc = encoding.column_codes(df, CASE_COL)
        total = len(cc) if cc is not None else int(df[CASE_COL].nunique())
    return {
        "algorithm": "inductive",
        "noise_threshold": float(noise_threshold),
        "tree": tree_to_json(tree),
        "sampled_cases": sampled,
        "total_cases": total,
    }


def pnml_result(df: pd.DataFrame, noise_threshold: float = 0.2) -> dict:
    """The same model as a Petri net in PNML."""
    from app.services.pm.bpmn import to_pnml
    from app.services.pm.discovery import convert_tree_to_petri_net

    tree, sampled = discover_tree(df, noise_threshold)
    net, im, fm = convert_tree_to_petri_net(tree)
    return {
        "algorithm": "inductive",
        "noise_threshold": float(noise_threshold),
        "pnml": to_pnml(net, im, fm, net_id="flowminer_inductive"),
        "sampled_cases": sampled,
    }
