"""Compare two event logs at the process level (U-015).

``POST /mining/compare`` splits one log by an attribute. This compares two
logs: their KPIs, their variants and their directly-follows maps, with every
activity and path marked added, removed, increased, decreased or unchanged.

Two logs usually hold different numbers of cases, so the status of a path
comes from the share of cases that take it, not from raw counts: 300 of 1,000
cases and 30 of 100 cases are the same behaviour. A path is "increased" or
"decreased" when its case share moves by at least ``SHARE_CHANGE_THRESHOLD``.

Event order inside a case is the one the map and the variants use: a stable
sort on the timestamp, so events with the same timestamp keep file order
(A-102). The frames passed in are never changed.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from app.services.dashboard_metrics import ranked_variants
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL

# A path's case share must move by at least this much (0.05 = 5 percentage
# points of the log's cases) to count as increased or decreased.
SHARE_CHANGE_THRESHOLD = 0.05

# Variants listed in the response, ranked by the cases of both logs together.
TOP_VARIANTS = 20


def _ordered(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(case codes, activities, timestamps in ns) with each case's events in
    timestamp order, ties in frame order. Same order as ``ranked_variants``."""
    ordered = df.sort_values(TIMESTAMP_COL, kind="stable")
    codes, _uniques = pd.factorize(ordered[CASE_COL], sort=True)
    order = np.argsort(codes, kind="stable")
    acts = ordered[ACTIVITY_COL].astype(str).to_numpy(dtype=object)[order]
    ts = pd.to_datetime(ordered[TIMESTAMP_COL], utc=True).to_numpy(dtype="datetime64[ns]")[order]
    return codes[order], acts, ts


def _kpis(df: pd.DataFrame, n_variants: int) -> dict:
    if df.empty:
        return {
            "cases": 0, "events": 0, "activities": 0, "variants": 0,
            "avg_case_duration_seconds": 0.0, "median_case_duration_seconds": 0.0,
            "avg_events_per_case": 0.0, "start": None, "end": None,
        }
    ts = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    case_times = ts.groupby(df[CASE_COL]).agg(["min", "max"])
    durations = (case_times["max"] - case_times["min"]).dt.total_seconds()
    cases = int(df[CASE_COL].nunique())
    return {
        "cases": cases,
        "events": int(len(df)),
        "activities": int(df[ACTIVITY_COL].dropna().nunique()),
        "variants": int(n_variants),
        # Same definition as GET /mining/statistics: last event minus first
        # event per case, single-event cases count as 0.
        "avg_case_duration_seconds": round(float(durations.mean()), 2),
        "median_case_duration_seconds": round(float(durations.median()), 2),
        "avg_events_per_case": round(len(df) / cases, 2) if cases else 0.0,
        "start": ts.min().isoformat(),
        "end": ts.max().isoformat(),
    }


def _activity_stats(df: pd.DataFrame) -> pd.DataFrame:
    """Per activity: events and cases containing it."""
    if df.empty:
        return pd.DataFrame(columns=["frequency", "cases"])
    acts = df[ACTIVITY_COL].astype(str)
    return pd.DataFrame({
        "frequency": acts.value_counts(),
        "cases": df[CASE_COL].groupby(acts).nunique(),
    })


def _edge_stats(df: pd.DataFrame) -> pd.DataFrame:
    """Per directly-follows pair: occurrences, cases taking it, and the mean
    seconds between the two events (what the map shows on an edge)."""
    empty = pd.DataFrame(columns=["frequency", "cases", "avg_seconds"])
    if df.empty:
        return empty
    codes, acts, ts = _ordered(df)
    same = codes[1:] == codes[:-1]
    if not same.any():
        return empty
    pairs = pd.DataFrame({
        "case": codes[:-1][same],
        "src": acts[:-1][same],
        "tgt": acts[1:][same],
        "gap": (ts[1:] - ts[:-1])[same] / np.timedelta64(1, "s"),
    })
    return pairs.groupby(["src", "tgt"], sort=False).agg(
        frequency=("case", "size"),
        cases=("case", "nunique"),
        avg_seconds=("gap", "mean"),
    )


def _status(share_a: float, share_b: float, in_a: bool, in_b: bool) -> str:
    if in_b and not in_a:
        return "added"
    if in_a and not in_b:
        return "removed"
    diff = share_b - share_a
    # Round away float noise so a move of exactly 5 points counts.
    if round(diff, 9) >= SHARE_CHANGE_THRESHOLD:
        return "increased"
    if round(diff, 9) <= -SHARE_CHANGE_THRESHOLD:
        return "decreased"
    return "unchanged"


def _share(count: int, total: int) -> float:
    return round(count / total, 6) if total else 0.0


def _int(frame: pd.DataFrame, key, col: str) -> int:
    return int(frame.at[key, col]) if key in frame.index else 0


def compare_logs(df_a: pd.DataFrame, df_b: pd.DataFrame) -> dict:
    """KPIs, activities, paths and variants of two logs, side by side.

    Frames use the standard column names. Returns ``kpis_a``, ``kpis_b``,
    ``nodes``, ``edges``, ``variants``, ``shared_variant_share_a``/``_b``,
    ``variants_only_in_a``/``_b`` and ``share_change_threshold``.
    """
    _, rows_a = ranked_variants(df_a)
    _, rows_b = ranked_variants(df_b)
    kpis_a = _kpis(df_a, len(rows_a))
    kpis_b = _kpis(df_b, len(rows_b))
    total_a, total_b = kpis_a["cases"], kpis_b["cases"]

    # ── Activities ──
    act_a, act_b = _activity_stats(df_a), _activity_stats(df_b)
    nodes = []
    for act in sorted(set(act_a.index) | set(act_b.index)):
        ca, cb = _int(act_a, act, "cases"), _int(act_b, act, "cases")
        sa, sb = _share(ca, total_a), _share(cb, total_b)
        nodes.append({
            "id": act,
            "label": act,
            "frequency_a": _int(act_a, act, "frequency"),
            "frequency_b": _int(act_b, act, "frequency"),
            "cases_a": ca,
            "cases_b": cb,
            "case_share_a": sa,
            "case_share_b": sb,
            "status": _status(sa, sb, ca > 0, cb > 0),
        })

    # ── Directly-follows paths ──
    edge_a, edge_b = _edge_stats(df_a), _edge_stats(df_b)
    edges = []
    for key in sorted(set(edge_a.index) | set(edge_b.index)):
        ca, cb = _int(edge_a, key, "cases"), _int(edge_b, key, "cases")
        sa, sb = _share(ca, total_a), _share(cb, total_b)
        avg_a = float(edge_a.at[key, "avg_seconds"]) if key in edge_a.index else None
        avg_b = float(edge_b.at[key, "avg_seconds"]) if key in edge_b.index else None
        edges.append({
            "source": key[0],
            "target": key[1],
            "frequency_a": _int(edge_a, key, "frequency"),
            "frequency_b": _int(edge_b, key, "frequency"),
            "cases_a": ca,
            "cases_b": cb,
            "case_share_a": sa,
            "case_share_b": sb,
            "share_diff": round(sb - sa, 6),
            "avg_seconds_a": round(avg_a, 2) if avg_a is not None else None,
            "avg_seconds_b": round(avg_b, 2) if avg_b is not None else None,
            "status": _status(sa, sb, ca > 0, cb > 0),
        })

    # ── Variants ──
    count_a = {r[2]: r[1] for r in rows_a}
    count_b = {r[2]: r[1] for r in rows_b}
    combined = sorted(
        set(count_a) | set(count_b),
        key=lambda v: (-(count_a.get(v, 0) + count_b.get(v, 0)), v),
    )
    variants = [
        {
            "activities": list(v),
            "cases_a": count_a.get(v, 0),
            "cases_b": count_b.get(v, 0),
            "share_a": _share(count_a.get(v, 0), total_a),
            "share_b": _share(count_b.get(v, 0), total_b),
        }
        for v in combined[:TOP_VARIANTS]
    ]
    shared = set(count_a) & set(count_b)
    shared_cases_a = sum(c for v, c in count_a.items() if v in shared)
    shared_cases_b = sum(c for v, c in count_b.items() if v in shared)

    return {
        "kpis_a": kpis_a,
        "kpis_b": kpis_b,
        "nodes": nodes,
        "edges": edges,
        "variants": variants,
        "variants_total": len(combined),
        "shared_variant_share_a": _share(shared_cases_a, total_a),
        "shared_variant_share_b": _share(shared_cases_b, total_b),
        "variants_only_in_a": len(set(count_a) - shared),
        "variants_only_in_b": len(set(count_b) - shared),
        "share_change_threshold": SHARE_CHANGE_THRESHOLD,
    }
