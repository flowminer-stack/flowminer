"""
Rust-accelerated process mining functions.

Thin wrapper around the ``flowminer_accel`` PyO3 module (``backend/rust_accel``).
Each public function takes an event log frame with the standard
``case:concept:name`` / ``concept:name`` / ``time:timestamp`` columns.

The native module is required. ``RUST_AVAILABLE`` stays a module attribute
because ``tests/audit/analytics_parity.py`` sets it to False to run the
callers' pure-pandas fallbacks and compare them with Rust. With it False,
most wrappers return ``None`` and the caller takes its pandas path; the two
DFG functions run the pandas versions below.
"""

import logging

import numpy as np
import pandas as pd

from app.services.pm import encoding as _enc

logger = logging.getLogger(__name__)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

try:
    import flowminer_accel as _rs  # type: ignore[import-not-found]
except ImportError as e:  # pragma: no cover - depends on the install
    raise ImportError(
        "flowminer_accel, FlowMiner's Rust extension, is not installed. Build it "
        "into this environment with `cd backend/rust_accel && maturin develop --release` "
        "(or `maturin build --release` and pip install the wheel from target/wheels)."
    ) from e

RUST_AVAILABLE = True


# ── internal: categorical encoding ───────────────────────────────────

def _encode(df: pd.DataFrame) -> dict:
    """Categorically encode a DataFrame for the Rust functions.

    Returns a dict with numpy arrays ready to pass straight into the
    Rust module: int32 case/activity codes, the activity label list,
    and int64 nanosecond timestamps.

    An event without a case id or an activity can't be placed in a trace
    and is left out (its category code would be -1, which the native
    functions use as an index). ``rows`` is then the boolean mask of the
    frame rows that were kept, for callers that pass further columns; it is
    None when every row was kept.
    """
    return _enc.memo(df, "rust_accel", lambda: _encode_frame(df))


def _encode_frame(df: pd.DataFrame) -> dict:
    # Normalise timestamps to nanoseconds regardless of pandas version.
    # pandas ≥ 2.0 may use datetime64[us] → .astype(int64) gives µs.
    raw_ts = df[TIMESTAMP_COL].astype(np.int64).values
    dtype_str = str(df[TIMESTAMP_COL].dtype)
    if "us" in dtype_str:
        raw_ts = raw_ts * 1_000
    elif "ms" in dtype_str:
        raw_ts = raw_ts * 1_000_000
    # else: already nanoseconds (pandas < 2.0 default)

    # Columns of plain str are coded in Rust, with the numbering of a
    # category (sorted values) and nothing missing.
    cc = _enc.column_codes(df, CASE_COL)
    ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None:
        return {
            "case_codes": cc.sorted_codes,
            "act_codes": ac.sorted_codes,
            "act_labels": ac.sorted_uniques.tolist(),
            "ts_ns": raw_ts,
            "rows": None,
        }

    case_cat = df[CASE_COL].astype("category")
    act_cat = df[ACTIVITY_COL].astype("category")
    case_codes = case_cat.cat.codes.values.astype(np.int32)
    act_codes = act_cat.cat.codes.values.astype(np.int32)

    rows = None
    if len(case_codes) and (case_codes.min() < 0 or act_codes.min() < 0):
        rows = (case_codes >= 0) & (act_codes >= 0)
        case_codes, act_codes, raw_ts = case_codes[rows], act_codes[rows], raw_ts[rows]

    return {
        "case_codes": case_codes,
        "act_codes": act_codes,
        "act_labels": act_cat.cat.categories.tolist(),
        "ts_ns": raw_ts,
        "rows": rows,
    }


def _case_labels(df: pd.DataFrame, p: dict) -> np.ndarray:
    """The case id of every case code of ``_encode`` (an object array)."""
    cc = _enc.column_codes(df, CASE_COL) if p["rows"] is None else None
    if cc is not None and p["case_codes"] is cc.sorted_codes:
        return cc.sorted_uniques
    return np.asarray(df[CASE_COL].astype("category").cat.categories, dtype=object)


def _side_codes(df: pd.DataFrame, col: str, p: dict) -> tuple[np.ndarray, list]:
    """Category codes (-1 for missing) and labels of another column, for
    the rows ``_encode`` kept."""
    cc = _enc.column_codes(df, col)
    if cc is not None:
        # Plain str in every cell: the Rust coder's sorted numbering is the
        # numbering of the category, and nothing is missing.
        codes, labels = cc.sorted_codes, cc.sorted_uniques.tolist()
    else:
        cat = df[col].astype("category")
        codes, labels = cat.cat.codes.values.astype(np.int32), cat.cat.categories.tolist()
    if p["rows"] is not None:
        codes = codes[p["rows"]]
    return codes, labels


# ── public API ───────────────────────────────────────────────────────

def _dfg_pandas(df: pd.DataFrame, performance: bool):
    """The DFG in pandas, the same answer and order as the native functions.

    Events are ordered by case code, then timestamp, then row. Edge keys come
    out in activity-code order. Start and end activities come out in order
    of first appearance for the frequency DFG and in code order for the
    performance DFG, as in Rust.
    """
    if df.empty:
        return {}, {}, {}
    p = _encode(df)
    labels = p["act_labels"]
    order = np.lexsort((np.arange(len(df)), p["ts_ns"], p["case_codes"]))
    case, act, ts = p["case_codes"][order], p["act_codes"][order], p["ts_ns"][order]
    same = case[1:] == case[:-1]
    first = np.r_[True, ~same]
    last = np.r_[~same, True]
    edges = pd.DataFrame({"s": act[:-1][same], "t": act[1:][same]})
    if performance:
        edges["d"] = (ts[1:] - ts[:-1])[same] / 1_000_000_000.0
        means = edges.groupby(["s", "t"], sort=True)["d"].mean()
        dfg = {(labels[a], labels[b]): {"mean": float(m)} for (a, b), m in means.items()}
    else:
        counts = edges.groupby(["s", "t"], sort=True).size()
        dfg = {(labels[a], labels[b]): int(c) for (a, b), c in counts.items()}

    def tally(codes):
        counts = pd.Series(codes).value_counts(sort=False)
        keys = sorted(counts.index) if performance else pd.unique(codes)
        return {labels[c]: int(counts[c]) for c in keys}

    return dfg, tally(act[first]), tally(act[last])


def discover_dfg(df: pd.DataFrame):
    """Discover a Directly-Follows Graph.

    Returns ``(dfg_dict, start_activities, end_activities)``, the shape
    ``pm4py.discover_dfg()`` returns.
    """
    if not RUST_AVAILABLE:
        return _dfg_pandas(df, performance=False)
    p = _encode(df)
    return _rs.discover_dfg(p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"])


def discover_performance_dfg(df: pd.DataFrame):
    """Performance DFG with per-edge mean durations in seconds.

    Returns ``(perf_dfg, start_activities, end_activities)``, each edge
    mapped to ``{"mean": seconds}``.
    """
    if not RUST_AVAILABLE:
        return _dfg_pandas(df, performance=True)
    p = _encode(df)
    return _rs.discover_performance_dfg(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
    )


def analyze_variants(df: pd.DataFrame) -> list:
    """Group traces into variants with frequency/duration stats.

    Returns a list of dicts sorted by descending frequency.  Each dict
    has: activities, frequency, percentage, avg_duration, min_duration,
    max_duration, id.
    """
    if not RUST_AVAILABLE:
        return None  # caller should use the Python implementation
    p = _encode(df)
    variants = list(_rs.analyze_variants(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
    ))
    for v in variants:
        # Same rounding as the pandas path (Python's round, 2 places).
        v["percentage"] = round(float(v["percentage"]), 2)
    return variants


def compute_edge_durations(df: pd.DataFrame) -> dict:
    """Per-edge avg + median durations (seconds).

    Returns ``dict[(str,str) → {"avg": float, "median": float}]``.
    """
    if not RUST_AVAILABLE:
        return None  # caller should use the Python implementation
    p = _encode(df)
    return dict(_rs.compute_edge_durations(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
    ))


def compute_efg(df: pd.DataFrame) -> dict:
    """Eventually-Follows Graph with pair counts.

    Returns ``dict[(str,str) → int]``.
    """
    if not RUST_AVAILABLE:
        return None  # caller should use the Python implementation
    p = _encode(df)
    return dict(_rs.compute_efg(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
    ))


def compute_activity_durations(df: pd.DataFrame) -> dict | None:
    """Per-activity avg + median seconds from the previous event in the case.

    Returns ``dict[str → {"avg": float, "median": float}]`` or ``None``
    if Rust is unavailable.
    """
    if not RUST_AVAILABLE:
        return None
    p = _encode(df)
    return dict(_rs.compute_activity_durations(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
    ))


def compute_temporal_profile(df: pd.DataFrame, keep: int | None = None) -> dict | None:
    """Temporal profile: mean/stdev per eventually-follows pair + deviations.

    Returns dict with "profiles" and "deviations" lists, or ``None``
    if Rust is unavailable.

    With ``keep``, when there are more deviations than that, only the
    ``keep`` with the largest ``|actual - expected|`` are returned (ties in
    their original order, as a stable sort leaves them) and
    ``"deviations_total"`` holds how many there were. A caller that shows
    500 does not pay for half a million dicts.
    """
    if not RUST_AVAILABLE:
        return None
    p = _encode(df)
    result = _rs.compute_temporal_profile(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"], keep,
    )
    # The native function knows cases by category code; report the case id,
    # as the pandas path does.
    # One gather for all of them: indexing the category index once per
    # deviation was 1.4 s for the 458,000 deviations of BPIC 2018.
    raw = result["deviations"]
    total = result.get("deviations_total", len(raw))  # set when Rust picked the `keep` already
    if keep is not None and len(raw) > keep:
        severity = np.fromiter((abs(float(d["actual"]) - float(d["expected"])) for d in raw), dtype=np.float64, count=total)
        if not np.isnan(severity).any():
            top = np.argsort(-severity, kind="stable")[:keep].tolist()
            raw = [raw[i] for i in top]
    case_ids = _case_labels(df, p)[np.fromiter((d["case_code"] for d in raw), dtype=np.int64, count=len(raw))].tolist()
    deviations = [
        {
            "case_id": str(case_id),
            "activity_pair": list(d["activity_pair"]),
            "expected": d["expected"],
            "actual": d["actual"],
            "is_deviation": d["is_deviation"],
        }
        for d, case_id in zip(raw, case_ids)
    ]
    out = {"profiles": list(result["profiles"]), "deviations": deviations}
    if len(raw) != total:
        out["deviations_total"] = total
    return out


def compute_rework(df: pd.DataFrame) -> dict | None:
    """Detect rework (repeated activities) and self-loops.

    Returns dict with activities, self_loops, overall_rework_rate, etc.
    or ``None`` if Rust is unavailable.
    """
    if not RUST_AVAILABLE:
        return None
    p = _encode(df)
    result = _rs.compute_rework(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
    )
    return {"activities": list(result["activities"]),
            "self_loops": list(result["self_loops"]),
            "overall_rework_rate": float(result["overall_rework_rate"]),
            "cases_with_rework": int(result["cases_with_rework"]),
            "total_cases": int(result["total_cases"])}


def compute_edge_stats(
    df: pd.DataFrame, source: str, target: str, bins: int = 20,
) -> dict | None:
    """Edge transition stats with histogram and EF fallback.

    Returns the same shape as ``MiningEngine.get_edge_stats()`` or
    ``None`` if Rust is unavailable.
    """
    if not RUST_AVAILABLE:
        return None
    p = _encode(df)
    return dict(_rs.compute_edge_stats(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
        source, target, bins,
    ))


def compute_handover_network(df: pd.DataFrame) -> dict | None:
    """Resource handover-of-work network with raw counts.

    Returns the same shape as ``org_mining.get_social_network()`` —
    ``{"nodes", "edges", "total_resources", "total_handovers"}`` — or
    ``None`` if Rust is unavailable or no resource column is present.
    """
    if not RUST_AVAILABLE:
        return None
    resource_col = "org:resource"
    if resource_col not in df.columns:
        return None
    # NaT timestamps encode to a sentinel that mis-orders events; the pandas
    # path sorts NaT last. Defer to it so handover ordering stays consistent.
    if df[TIMESTAMP_COL].isna().any():
        return None
    p = _encode(df)
    res_codes, res_labels = _side_codes(df, resource_col, p)  # -1 for NaN
    result = _rs.compute_handover_network(
        p["case_codes"], res_codes, res_labels, p["ts_ns"],
    )
    return {
        "nodes": list(result["nodes"]),
        "edges": list(result["edges"]),
        "total_resources": int(result["total_resources"]),
        "total_handovers": int(result["total_handovers"]),
    }


def compute_log_statistics(df: pd.DataFrame) -> dict | None:
    """Single-pass whole-log statistics primitives.

    Returns the heavy per-case reductions (start/end activity counts,
    activity frequencies, case-duration stats, per-case start timestamps)
    that ``StatisticsService`` shapes into the final response, or ``None``
    if Rust is unavailable.
    """
    if not RUST_AVAILABLE:
        return None
    # Null activities encode to category code -1, which would index out of
    # bounds in the native function; NaT timestamps encode to a sentinel that
    # overflows the duration math. The pandas path handles both (dropna /
    # groupby skips NaT), so defer to it rather than guess — these are rare.
    if df[TIMESTAMP_COL].isna().any():
        return None
    p = _encode(df)
    if (p["act_codes"] < 0).any():
        return None
    result = _rs.compute_log_statistics(
        p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"],
    )
    return {
        "start_activities": dict(result["start_activities"]),
        "end_activities": dict(result["end_activities"]),
        "activity_frequencies": dict(result["activity_frequencies"]),
        "case_count": int(result["case_count"]),
        "event_count": int(result["event_count"]),
        "duration_avg": float(result["duration_avg"]),
        "duration_median": float(result["duration_median"]),
        "duration_min": float(result["duration_min"]),
        "duration_max": float(result["duration_max"]),
        "avg_events_per_case": float(result["avg_events_per_case"]),
        "case_start_ts": list(result["case_start_ts"]),
    }


def compute_prefix_features(df: pd.DataFrame):
    """Per-(case, prefix-length) feature rows for predictive monitoring.

    Drop-in for ``predictive._extract_prefix_features``: returns
    ``(feats_df, sorted_activities)`` with the same columns, or ``None`` if
    Rust is unavailable. One native pass replaces the Python triple loop +
    ~1.3M-dict materialisation; the DataFrame is built from columnar numpy
    arrays so there are no per-row Python objects.
    """
    if not RUST_AVAILABLE:
        return None
    case_cat = df[CASE_COL].astype("category")
    p = _encode(df)
    r = _rs.compute_prefix_features(p["case_codes"], p["act_codes"], p["ts_ns"])
    act_index = pd.Index(p["act_labels"])
    feats = pd.DataFrame({
        "case_id": pd.Categorical.from_codes(
            np.asarray(r["case_code"]), categories=case_cat.cat.categories
        ).astype(str),
        "prefix_length": np.asarray(r["prefix_length"]),
        "elapsed_seconds": np.asarray(r["elapsed_seconds"]),
        "remaining_seconds": np.asarray(r["remaining_seconds"]),
        "total_seconds": np.asarray(r["total_seconds"]),
        "unique_activities_so_far": np.asarray(r["unique_activities_so_far"]),
        "rework_count": np.asarray(r["rework_count"]),
        "hour_of_day": np.asarray(r["hour_of_day"]),
        "day_of_week": np.asarray(r["day_of_week"]),
        "last_activity": pd.Categorical.from_codes(
            np.asarray(r["last_act_code"]), categories=act_index
        ).astype(str),
        "is_last_prefix": np.asarray(r["is_last_prefix"]),
    })
    activities = sorted(str(p["act_labels"][c]) for c in r["present_acts"])
    return feats, activities


def compute_batches(df: pd.DataFrame, merge_distance: int = 15 * 60,
                    min_batch_size: int = 2, with_cases: bool = True):
    """Batch detection (Martin et al. 2015) in Rust, for single-timestamp logs.

    Returns a list of batch dicts (activity, resource, batch_type, num_cases,
    num_events, case_codes, start_ns, end_ns) or ``None`` if Rust is
    unavailable / no resource column. Faithful to pm4py's ``discover_batches``
    detection for logs where start == complete timestamp (the FlowMiner case).
    """
    if not RUST_AVAILABLE:
        return None
    resource_col = "org:resource"
    if resource_col not in df.columns:
        return None
    p = _encode(df)
    res_codes, res_labels = _side_codes(df, resource_col, p)  # -1 for NaN
    batches = list(_rs.compute_batches(
        p["case_codes"], p["act_codes"], p["act_labels"],
        res_codes, res_labels, p["ts_ns"],
        float(merge_distance), int(min_batch_size), bool(with_cases),
    ))
    if not with_cases:
        # The caller shows the batches and does not ask which cases are in
        # them: no list of case ids per batch.
        return batches
    # Map case codes back to labels: one gather per batch. (Indexing the
    # category index once per case of every batch was 1.4M calls on BPIC
    # 2019, after turning the case column into a category a second time.)
    labels = _case_labels(df, p)
    for b in batches:
        b["case_ids"] = [str(c) for c in labels[np.asarray(b.pop("case_codes"), dtype=np.int64)].tolist()]
    return batches
