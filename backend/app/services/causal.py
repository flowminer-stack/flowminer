"""Causal execution-dependency discovery for event logs.

Implements the approach from Fournier, Limonad, Skarbovsky & David (KI
journal 2025, arXiv:2310.14975): DirectLiNGAM over per-case activity
durations gives a DAG of likely dependencies between activities. If the
time spent after activity A tends to drive the time spent after B, that
edge surfaces even when it doesn't appear in the discovered control-flow.

The edges are hypotheses, not proof. DirectLiNGAM assumes the
dependencies are linear, the noise is non-Gaussian and no hidden factor
drives two activities at once (A-323). The implementation depends on
the ``lingam`` Python library (pip installable, MIT licensed).

Above ``MAX_CASES`` cases a seeded sample of cases is used, and the
response says so: DirectLiNGAM's cost grows with every case.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

# Cases used for the fit; above this a seeded sample is drawn.
MAX_CASES = 5000


def _build_duration_matrix(df: pd.DataFrame, top_k: int = 20) -> tuple[pd.DataFrame, list[str]]:
    """Build a case × activity matrix of per-activity dwell times.

    Each cell is the total seconds the case spent in that activity
    (summed across visits). Absent activities get 0. We cap the activity
    set to the ``top_k`` most frequent to keep LiNGAM tractable — causal
    discovery is O(n³) in the number of variables.
    """
    if df.empty:
        return pd.DataFrame(), []

    # Pick the top-k activities by frequency
    activity_counts = df[ACTIVITY_COL].value_counts()
    top_activities = [str(a) for a in activity_counts.head(top_k).index.tolist()]
    top_set = set(top_activities)

    # For each case, the time from each event of an activity to the next
    # event, summed over visits. The last event of a case adds 0.
    d = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values(
        [CASE_COL, TIMESTAMP_COL], kind="mergesort"
    )
    nxt = d.groupby(CASE_COL, sort=False)[TIMESTAMP_COL].shift(-1)
    dwell = (nxt - d[TIMESTAMP_COL]).dt.total_seconds().fillna(0.0).clip(lower=0.0)
    d = d.assign(_dwell=dwell.to_numpy(), _act=d[ACTIVITY_COL].astype(str))
    d = d[d["_act"].isin(top_set)]
    matrix = d.pivot_table(index=CASE_COL, columns="_act", values="_dwell", aggfunc="sum", fill_value=0.0)
    matrix.index = matrix.index.astype(str)
    matrix.columns.name = None

    # Ensure a stable column order (matches `top_activities`)
    matrix = matrix.reindex(columns=top_activities, fill_value=0.0)
    return matrix, top_activities


def discover_causal_dag(df: pd.DataFrame, top_k: int = 20, threshold: float = 0.1) -> dict[str, Any]:
    """Discover a causal DAG of activity dwell-time dependencies.

    Returns a dict with ``nodes``, ``edges``, and ``method``. Each edge
    has ``source``, ``target``, and ``weight`` (the standardized LiNGAM
    coefficient — positive = source increases target duration).

    Falls back to a simple Pearson-correlation graph if ``lingam`` is
    not installed, so the feature still works without the optional dep.
    """
    total_cases = int(df[CASE_COL].nunique()) if CASE_COL in df.columns else 0
    sampled = total_cases > MAX_CASES
    if sampled:
        rng = np.random.default_rng(42)
        keep = rng.choice(df[CASE_COL].unique(), size=MAX_CASES, replace=False)
        df = df[df[CASE_COL].isin(keep)]
    matrix, activities = _build_duration_matrix(df, top_k=top_k)
    if matrix.empty or len(activities) < 2:
        return {"nodes": [], "edges": [], "method": "empty"}
    sample_info = {"total_cases": total_cases, "sampled": sampled}

    # Standardize columns — LiNGAM is scale-sensitive
    stddev = matrix.std(ddof=0).replace(0.0, 1.0)
    standardized = (matrix - matrix.mean()) / stddev

    # Drop columns that are all-zero after standardization (constants
    # break DirectLiNGAM's FastICA step).
    nonzero_cols = standardized.columns[standardized.std(ddof=0) > 1e-9].tolist()
    if len(nonzero_cols) < 2:
        return {"nodes": activities, "edges": [], "method": "insufficient_variance"}
    standardized = standardized[nonzero_cols]

    try:
        from lingam import DirectLiNGAM  # type: ignore
    except Exception as e:
        logger.warning(
            "lingam not available (%s), falling back to Pearson correlation graph",
            e,
        )
        return {**_correlation_fallback(standardized, threshold), **sample_info}

    try:
        model = DirectLiNGAM()
        model.fit(standardized.values)
        adjacency = model.adjacency_matrix_  # shape (n, n), adj[i][j] = effect of j on i
    except Exception as e:
        logger.warning("DirectLiNGAM fit failed (%s), falling back to correlation", e)
        return {**_correlation_fallback(standardized, threshold), **sample_info}

    edges = []
    cols = standardized.columns.tolist()
    for i, target in enumerate(cols):
        for j, source in enumerate(cols):
            if i == j:
                continue
            weight = float(adjacency[i][j])
            if abs(weight) < threshold:
                continue
            edges.append({
                "source": source,
                "target": target,
                "weight": round(weight, 4),
                "direction": "positive" if weight > 0 else "negative",
            })

    # Sort by absolute effect so the UI can surface the strongest ones first
    edges.sort(key=lambda e: -abs(e["weight"]))

    return {
        "nodes": activities,
        "edges": edges[:200],
        "method": "direct_lingam",
        "sample_size": int(len(matrix)),
        **sample_info,
    }


def _correlation_fallback(standardized: pd.DataFrame, threshold: float) -> dict[str, Any]:
    """Correlation-based fallback when LiNGAM is unavailable.

    Returns an undirected-ish graph as a list of directed edges (a↔b
    becomes two entries) so the frontend renderer stays the same. This
    is strictly weaker than a real causal DAG — it cannot distinguish
    "A causes B" from "B causes A" — but it keeps the endpoint useful
    in environments that can't install the lingam dep.
    """
    corr = standardized.corr(method="pearson").fillna(0.0)
    edges = []
    cols = corr.columns.tolist()
    for i, a in enumerate(cols):
        for j, b in enumerate(cols):
            if i >= j:
                continue
            r = float(corr.iloc[i, j])
            if abs(r) < threshold:
                continue
            edges.append({
                "source": a,
                "target": b,
                "weight": round(r, 4),
                "direction": "positive" if r > 0 else "negative",
            })
    edges.sort(key=lambda e: -abs(e["weight"]))
    return {
        "nodes": cols,
        "edges": edges[:200],
        "method": "pearson_correlation",
        "sample_size": int(len(standardized)),
    }
