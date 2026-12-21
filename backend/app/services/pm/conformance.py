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

from app.services.pm.objects import Marking, PetriNet, net_to_rust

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
    """Cases in case-id order, events by timestamp (stable)."""
    keys = [case_col, timestamp_col] if timestamp_col in df.columns else [case_col]
    frame = df[keys + ([activity_col] if activity_col not in keys else [])]
    try:
        frame = frame.sort_values(keys, kind="stable")
    except TypeError:  # mixed case-id types
        frame = frame.assign(**{case_col: frame[case_col].astype(str)}).sort_values(keys, kind="stable")
    case_codes, _ = pd.factorize(frame[case_col], sort=False)
    codes, labels = pd.factorize(frame[activity_col].astype(str), sort=False)
    n = len(frame)
    starts = np.flatnonzero(np.diff(case_codes)) + 1 if n else np.array([], dtype=np.int64)
    offsets = np.concatenate([[0], starts, [n]]).astype(np.int64) if n else np.zeros(1, dtype=np.int64)
    case_ids = frame[case_col].to_numpy()[offsets[:-1]].tolist() if n else []
    return EncodedLog(offsets, codes.astype(np.int32), [str(x) for x in labels], case_ids)


def _args(df, net, im, fm):
    log = df if isinstance(df, EncodedLog) else encode_log(df)
    return log, net_to_rust(net, im, fm)


# ── token-based replay ───────────────────────────────────────────────


def token_based_replay(df, net: PetriNet, im: Marking, fm: Marking) -> list[dict]:
    """Per-case token-based replay diagnostics, the fields of
    ``pm4py.conformance_diagnostics_token_based_replay``: ``trace_is_fit``,
    ``trace_fitness``, ``missing_tokens``, ``consumed_tokens``,
    ``remaining_tokens``, ``produced_tokens``, ``activated_transitions``,
    ``transitions_with_problems`` (transitions of the net) and
    ``reached_marking``, plus ``case_id``.

    Silent transitions are fired along the shortest silent paths toward a
    blocked transition (Berti and van der Aalst, 2019). An activity the net
    doesn't have is skipped. With several transitions of one label, the
    first by name is replayed.
    """
    log, d = _args(df, net, im, fm)
    if not log.case_ids:
        return []
    res = _rs.conf_token_replay(d, log.offsets, log.codes, log.labels)
    trans, places = d["_trans_objs"], d["_place_objs"]
    per_variant = []
    for v in res["variants"]:
        v["activated_transitions"] = [trans[i] for i in v["activated_transitions"]]
        v["transitions_with_problems"] = [trans[i] for i in v["transitions_with_problems"]]
        v["reached_marking"] = Marking({places[p]: n for p, n in v["reached_marking"]})
        per_variant.append(v)
    return [
        {**per_variant[v], "case_id": cid}
        for cid, v in zip(log.case_ids, res["variant_of_case"].tolist())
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
