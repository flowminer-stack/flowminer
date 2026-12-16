"""Advanced / ML-based discovery: trace clustering, ILP miner, decision rules, digital-twin parameters, correlation mining, feature extraction."""

import logging
from typing import Optional

import numpy as np
import pandas as pd

from app.services.ingestion import (
    CASE_COL,
    ACTIVITY_COL,
    TIMESTAMP_COL,
    RESOURCE_COL,
    COST_COL,
)
from app.services.rust_accel import (
    discover_performance_dfg as _rs_perf_dfg,
    compute_efg as _rs_efg,
    compute_temporal_profile as _rs_temporal,
    compute_sna as _rs_sna,
    compute_case_overlap as _rs_case_overlap,
    compute_rework as _rs_rework,
    compute_edge_stats as _rs_edge_stats,
)

logger = logging.getLogger(__name__)

# Above this many distinct cases, the unbounded pm4py/sklearn paths
# (KMeans clustering, ILP miner, correlation mining, feature extraction)
# become prohibitively slow / memory-hungry. Past the cap we run on a
# deterministic sample of this many cases instead of the full log.
# Default behaviour for normal/small logs is completely unchanged.
_MAX_CASES_FOR_ML = 20000


def _sample_cases_if_large(df: pd.DataFrame, fn_name: str) -> tuple[pd.DataFrame, dict]:
    """Return ``(df, sampling)``. ``df`` is unchanged unless it has more than
    ``_MAX_CASES_FOR_ML`` distinct cases, in which case it holds the events of
    the first ``_MAX_CASES_FOR_ML`` cases (by order of first appearance).

    ``sampling`` is merged into the analysis result so the response says
    whether it covers the whole log: ``sampled``, ``cases_used``,
    ``cases_in_log`` and, when sampled, ``sample_note``. Callers used to get
    the sample silently (A-124).

    The sample is deterministic (no RNG) so repeated runs on the same log
    yield identical results.
    """
    # Every caller hands the frame to pm4py, which may add helper columns to
    # it; a shallow copy keeps the caller's frame (often the cached log) as is.
    if CASE_COL not in df.columns:
        return df.copy(deep=False), {"sampled": False, "cases_used": None, "cases_in_log": None}
    n_cases = int(df[CASE_COL].nunique())
    if n_cases <= _MAX_CASES_FOR_ML:
        return df.copy(deep=False), {"sampled": False, "cases_used": n_cases, "cases_in_log": n_cases}
    # Stable order of first appearance — deterministic, no shuffling.
    kept = pd.unique(df[CASE_COL])[:_MAX_CASES_FOR_ML]
    logger.warning(
        "%s: log has %d cases (> %d); running on a deterministic sample of "
        "%d cases. Full-log result is approximate.",
        fn_name, n_cases, _MAX_CASES_FOR_ML, _MAX_CASES_FOR_ML,
    )
    return df[df[CASE_COL].isin(kept)], {
        "sampled": True,
        "cases_used": len(kept),
        "cases_in_log": n_cases,
        "sample_note": (
            f"Ran on the first {len(kept):,} of {n_cases:,} cases (in file order); "
            "the analysis is too slow on the full log."
        ),
    }


def cluster_log(df: pd.DataFrame, n_clusters: int = 3) -> dict:
    """
    Cluster the event log into n_clusters groups using KMeans on pm4py features.

    Returns:
        dict with key: clusters (list of {cluster_id, case_count, avg_duration,
        top_variant})

    Raises:
        ImportError: if scikit-learn is not installed.
    """
    from sklearn.cluster import KMeans
    import pm4py

    df, sampling = _sample_cases_if_large(df, "cluster_log")

    clusterer = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    clustered_logs = pm4py.cluster_log(
        df,
        sklearn_clusterer=clusterer,
        activity_key=ACTIVITY_COL,
        timestamp_key=TIMESTAMP_COL,
        case_id_key=CASE_COL,
    )

    clusters = []
    for idx, cluster_log in enumerate(clustered_logs):
        try:
            cluster_df = pm4py.convert_to_dataframe(cluster_log)
        except Exception:
            cluster_df = cluster_log if isinstance(cluster_log, pd.DataFrame) else pd.DataFrame()

        case_count = int(cluster_df[CASE_COL].nunique()) if not cluster_df.empty else 0

        avg_duration = None
        if not cluster_df.empty and TIMESTAMP_COL in cluster_df.columns:
            try:
                durations = cluster_df.groupby(CASE_COL)[TIMESTAMP_COL].apply(
                    lambda x: (x.max() - x.min()).total_seconds()
                )
                avg_duration = float(durations.mean())
            except Exception:
                pass

        top_variant: list[str] = []
        if not cluster_df.empty:
            try:
                variant_counts: dict[tuple, int] = {}
                for _, grp in cluster_df.groupby(CASE_COL, sort=False):
                    grp = grp.sort_values(TIMESTAMP_COL)
                    variant_tuple = tuple(str(a) for a in grp[ACTIVITY_COL].tolist())
                    variant_counts[variant_tuple] = variant_counts.get(variant_tuple, 0) + 1
                if variant_counts:
                    top_variant = list(max(variant_counts, key=lambda k: variant_counts[k]))
            except Exception:
                pass

        clusters.append({
            "cluster_id": idx,
            "case_count": case_count,
            "avg_duration": avg_duration,
            "top_variant": top_variant,
        })

    return {"clusters": clusters, **sampling}


def cluster_log_dbscan(df: pd.DataFrame, eps: float = 0.5, min_samples: int = 5) -> dict:
    """Density-based trace clustering (DBSCAN on PCA-reduced features).

    Unlike KMeans which partitions into a fixed number of groups,
    DBSCAN finds naturally-shaped clusters and flags outliers as
    noise. Better for irregular behavioural distributions.

    Memory (A-017): cases with the same activity profile are the same
    point, so DBSCAN runs on the distinct points with each one weighted by
    how many cases share it. That gives the same labels as clustering every
    case, without the neighbour lists that took an 8 GiB backend down on
    BPIC2019 (251k cases, a few thousand distinct profiles). When there are
    more than ``_MAX_CASES_FOR_ML`` distinct points, a seeded sample of
    cases is clustered and the response says so.
    """
    import numpy as np
    from sklearn.cluster import DBSCAN
    from sklearn.decomposition import PCA

    cases_all = pd.unique(df[CASE_COL])
    activities = sorted(df[ACTIVITY_COL].unique().tolist())
    if len(cases_all) == 0 or len(activities) < 2:
        return {"clusters": [], "noise_cases": 0, "method": "dbscan"}

    # (case x activity) occurrence counts, one row per case, rows normalised
    # so long cases don't dominate.
    counts = (
        df.groupby([CASE_COL, ACTIVITY_COL]).size()
        .unstack(fill_value=0)
        .reindex(index=cases_all, columns=activities, fill_value=0)
    )
    X = counts.to_numpy(dtype=float)
    row_sums = X.sum(axis=1, keepdims=True)
    row_sums[row_sums == 0] = 1
    X = X / row_sums

    # Deduplicate the profiles before PCA: PCA adds float noise in the
    # near-zero components, so identical cases would no longer match after.
    cases = cases_all
    unique_x, inverse, weights = np.unique(X, axis=0, return_inverse=True, return_counts=True)
    sampled = False
    if len(unique_x) > _MAX_CASES_FOR_ML:
        rng = np.random.default_rng(42)
        pick = np.sort(rng.choice(len(cases_all), size=_MAX_CASES_FOR_ML, replace=False))
        cases = cases_all[pick]
        unique_x, inverse, weights = np.unique(X[pick], axis=0, return_inverse=True, return_counts=True)
        sampled = True
    inverse = np.asarray(inverse).reshape(-1)

    # PCA is fitted on every case, so the projection is the one the full
    # log gives; only the distinct profiles are projected and clustered.
    n_components = min(10, X.shape[1], X.shape[0])
    if n_components < 2:
        unique_pts = unique_x
    else:
        unique_pts = PCA(n_components=n_components, random_state=0).fit(X).transform(unique_x)

    point_labels = DBSCAN(eps=eps, min_samples=min_samples).fit_predict(unique_pts, sample_weight=weights)
    labels = point_labels[inverse]

    clusters_by_label: dict[int, list[str]] = {}
    for case_id, label in zip(cases, labels):
        clusters_by_label.setdefault(int(label), []).append(str(case_id))

    clusters = []
    noise_count = 0
    for label, case_ids in clusters_by_label.items():
        if label == -1:
            noise_count = len(case_ids)
            continue
        clusters.append({
            "cluster_id": label,
            "case_count": len(case_ids),
            "sample_cases": case_ids[:20],
        })

    return {
        "clusters": clusters,
        "noise_cases": noise_count,
        "total_cases": int(len(cases_all)),
        "clustered_cases": int(len(cases)),
        "distinct_profiles": int(len(unique_pts)),
        "sampled": sampled,
        "method": "dbscan",
        "parameters": {"eps": eps, "min_samples": min_samples},
    }


def run_discovery_ilp(df: pd.DataFrame) -> dict:
    """Discover a Petri net using ILP Miner (integer linear programming).

    ILP Miner produces more precise Petri nets than Inductive Miner on
    logs with complex concurrency, at the cost of higher runtime.
    """
    import pm4py

    df, sampling = _sample_cases_if_large(df, "run_discovery_ilp")

    try:
        net, im, fm = pm4py.discover_petri_net_ilp(
            df,
            activity_key=ACTIVITY_COL,
            timestamp_key=TIMESTAMP_COL,
            case_id_key=CASE_COL,
        )
    except Exception as e:
        logger.error("ILP miner failed: %s", e)
        raise

    return {
        "places": [p.name for p in net.places],
        "transitions": [
            {"name": t.name, "label": t.label}
            for t in net.transitions
        ],
        "arcs": [
            {"source": str(a.source.name), "target": str(a.target.name)}
            for a in net.arcs
        ],
        "initial_marking": [str(p.name) for p in im],
        "final_marking": [str(p.name) for p in fm],
        "algorithm": "ilp",
        **sampling,
    }


_CASE_ENDS = "(case ends)"


def _fit_rule(X_frame: pd.DataFrame, y: np.ndarray, attr_cols: list[str]):
    """A depth-3 decision tree on the attributes, as text plus its scores."""
    from sklearn.tree import DecisionTreeClassifier, export_text

    X_frame = X_frame.copy()
    for col in X_frame.columns:
        if not pd.api.types.is_numeric_dtype(X_frame[col]):
            X_frame[col] = X_frame[col].astype(str).astype("category").cat.codes
    X = X_frame.fillna(-1).to_numpy()
    tree = DecisionTreeClassifier(max_depth=3, min_samples_leaf=max(5, len(y) // 20), random_state=0)
    tree.fit(X, y)
    text = export_text(tree, feature_names=attr_cols, max_depth=3)
    importances = [
        {"feature": attr_cols[i], "importance": round(float(v), 3)}
        for i, v in sorted(enumerate(tree.feature_importances_), key=lambda p: -p[1]) if v > 0
    ][:5]
    return text, float(tree.score(X, y)), importances


def discover_decision_rules(df: pd.DataFrame) -> dict:
    """Decision mining: which attributes predict the path a case takes.

    Two kinds of rule:
    - ``split``: at an activity followed by more than one next activity (or
      by the end of the case), a tree on the attributes of that event
      predicts which branch is taken. This is the decision itself. Before,
      only joins were mined, so an XOR split whose branches never met again
      gave no rule (A-312).
    - ``join``: at an activity reached from more than one predecessor, a
      tree predicts which predecessor the case came from.
    Rules are serialised as readable text blocks.
    """
    sorted_df = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable").copy()
    by_case = sorted_df.groupby(CASE_COL, sort=False)[ACTIVITY_COL]
    sorted_df["prev_activity"] = by_case.shift(1)
    sorted_df["next_activity"] = by_case.shift(-1)

    skip_cols = {CASE_COL, ACTIVITY_COL, TIMESTAMP_COL, "prev_activity", "next_activity"}
    attr_cols = [c for c in df.columns if c not in skip_cols and df[c].nunique() > 1]
    if not attr_cols:
        return {"rules": [], "reason": "no usable case attributes"}

    rules: list[dict] = []

    for activity, grp in sorted_df.groupby(ACTIVITY_COL):
        outcomes = grp["next_activity"].fillna(_CASE_ENDS).astype(str)
        branches = outcomes.unique()
        if len(branches) < 2 or len(grp) < 20:
            continue
        try:
            text, acc, importances = _fit_rule(grp[attr_cols], outcomes.to_numpy(), attr_cols)
        except Exception:
            continue
        rules.append({
            "kind": "split",
            "activity": str(activity),
            "successors": sorted(str(b) for b in branches),
            "predecessors": [],
            "rule_text": text,
            "training_accuracy": round(acc, 3),
            "feature_importances": importances,
            "sample_count": int(len(grp)),
        })

    for activity, grp in sorted_df.dropna(subset=["prev_activity"]).groupby(ACTIVITY_COL):
        preds = grp["prev_activity"].unique()
        if len(preds) < 2 or len(grp) < 20:
            continue
        try:
            text, acc, importances = _fit_rule(grp[attr_cols], grp["prev_activity"].astype(str).to_numpy(), attr_cols)
        except Exception:
            continue
        rules.append({
            "kind": "join",
            "activity": str(activity),
            "predecessors": [str(p) for p in preds],
            "rule_text": text,
            "training_accuracy": round(acc, 3),
            "feature_importances": importances,
            "sample_count": int(len(grp)),
        })

    rules.sort(key=lambda r: -r["training_accuracy"])
    return {"rules": rules[:50], "activity_count": len(rules)}


def digital_twin_parameters(df: pd.DataFrame) -> dict:
    """Auto-discover resource-aware simulation parameters from a log.

    Extracts:
      - per-activity duration distribution (mean + stdev of wait time
        to next event)
      - inter-arrival distribution (mean + stdev of time between case
        starts)
      - resource availability calendar (which hour-of-day each
        resource is active and at what rate)
      - per-activity branching probabilities (for the decision tree
        in simulation)

    This is what IBM calls "Digital Twin of an Organization" — a
    richer simulation input than the usual "fixed duration per
    activity" approach.
    """
    import statistics

    # Activity duration distributions
    from app.services.transition_cache import get_transitions
    _t = get_transitions(df)
    if _t is not None:
        # Rust path: the transition arrays are in df's row order, so df gets
        # the same three columns the pandas path computes. The inter-arrival
        # and branching steps below read them from ``sorted_df`` on both paths
        # (A-304: this branch used to leave ``sorted_df`` unset, a 500).
        # The columns go on a shallow copy: the caller's frame (often the
        # cached log) must not grow columns.
        df = df.copy(deep=False)
        df["dur"] = _t.duration_secs
        df.loc[_t.is_last, "dur"] = np.nan
        df["next_activity"] = pd.Series(
            np.asarray(_t.act_labels, dtype=object)[_t.next_act_code.clip(0)],
            index=df.index,
        )
        df.loc[_t.is_last, "next_activity"] = np.nan
        sorted_df = df.iloc[_t.sorted_idx]
    else:
        sorted_df = df.sort_values([CASE_COL, TIMESTAMP_COL]).copy()
        sorted_df["next_ts"] = sorted_df.groupby(CASE_COL)[TIMESTAMP_COL].shift(-1)
        sorted_df["dur"] = (sorted_df["next_ts"] - sorted_df[TIMESTAMP_COL]).dt.total_seconds()
        sorted_df["next_activity"] = sorted_df.groupby(CASE_COL)[ACTIVITY_COL].shift(-1)
        df = sorted_df

    activity_stats = []
    for activity, grp in df.dropna(subset=["dur"]).groupby(ACTIVITY_COL):
        durs = grp["dur"].tolist()
        if not durs:
            continue
        try:
            mean = statistics.mean(durs)
            stdev = statistics.stdev(durs) if len(durs) > 1 else 0
        except Exception:
            mean = 0
            stdev = 0
        activity_stats.append({
            "activity": str(activity),
            "mean_seconds": round(mean, 1),
            "stdev_seconds": round(stdev, 1),
            "sample_size": len(durs),
        })
    activity_stats.sort(key=lambda a: -a["sample_size"])

    # Inter-arrival of case starts
    starts = sorted_df.groupby(CASE_COL)[TIMESTAMP_COL].min().sort_values()
    if len(starts) > 1:
        diffs = starts.diff().dt.total_seconds().dropna().tolist()
        inter_arrival = {
            "mean_seconds": round(statistics.mean(diffs), 1) if diffs else 0,
            "stdev_seconds": round(statistics.stdev(diffs), 1) if len(diffs) > 1 else 0,
            "sample_size": len(diffs),
        }
    else:
        inter_arrival = {"mean_seconds": 0, "stdev_seconds": 0, "sample_size": 0}

    # Resource calendar: rate per (resource, hour-of-day)
    resource_calendar = []
    if RESOURCE_COL in df.columns:
        df2 = df.copy()
        df2["hour"] = df2[TIMESTAMP_COL].dt.hour
        calendar_counts = df2.groupby([RESOURCE_COL, "hour"]).size().reset_index(name="count")
        for resource, grp in calendar_counts.groupby(RESOURCE_COL):
            by_hour = {int(row["hour"]): int(row["count"]) for _, row in grp.iterrows()}
            resource_calendar.append({
                "resource": str(resource),
                "hourly_counts": by_hour,
                "peak_hour": int(grp.loc[grp["count"].idxmax(), "hour"]) if len(grp) > 0 else None,
                "total_events": int(grp["count"].sum()),
            })
        resource_calendar.sort(key=lambda r: -r["total_events"])

    # Branching probabilities per activity
    branches: list[dict] = []
    for activity, grp in sorted_df.dropna(subset=["next_activity"]).groupby(ACTIVITY_COL):
        counts = grp["next_activity"].value_counts()
        total = int(counts.sum())
        if len(counts) < 2:
            continue
        branches.append({
            "activity": str(activity),
            "next": [
                {"target": str(t), "probability": round(int(c) / total, 3)}
                for t, c in counts.items()
            ],
        })

    return {
        "activity_distributions": activity_stats[:100],
        "inter_arrival": inter_arrival,
        "resource_calendar": resource_calendar[:50],
        "branching": branches[:100],
    }


def run_correlation_mining(df: pd.DataFrame) -> dict:
    """Correlation-miner discovery for logs without explicit case IDs.

    Attempts to reconstruct cases from timestamps and attributes using
    pm4py's correlation-mining plugin. Useful for raw logs where the
    case column is unreliable or missing.
    """
    import pm4py

    # Only samples when an explicit case column is present and exceeds the
    # cap; for genuinely case-less logs the helper returns df unchanged.
    df, sampling = _sample_cases_if_large(df, "run_correlation_mining")

    try:
        # The correlation miner is a separate pm4py submodule
        from pm4py.algo.discovery.correlation_mining import algorithm as cm
        dfg, perf = cm.apply(df)
        nodes = sorted({n for pair in dfg for n in pair})
        edges = [
            {"source": s, "target": t, "frequency": int(v)}
            for (s, t), v in dfg.items()
        ]
        return {
            "nodes": nodes,
            "edges": edges,
            "total_edges": len(edges),
            "algorithm": "correlation_mining",
            **sampling,
        }
    except Exception as e:
        logger.warning("correlation mining unavailable: %s", e)
        return {
            "nodes": [],
            "edges": [],
            "algorithm": "correlation_mining",
            "error": str(e),
            **sampling,
        }


def get_features(df: pd.DataFrame) -> dict:
    """
    Extract a feature DataFrame from the event log (one row per case).

    Returns:
        dict with keys: columns (list[str]), rows (list[dict]), total_cases (int)
    """
    import pm4py

    df, sampling = _sample_cases_if_large(df, "get_features")

    features_df = pm4py.extract_features_dataframe(
        df,
        activity_key=ACTIVITY_COL,
        case_id_key=CASE_COL,
        timestamp_key=TIMESTAMP_COL,
        include_case_id=True,
    )
    case_ids = features_df.pop(CASE_COL) if CASE_COL in features_df.columns else None

    # pm4py keeps the LAST event's value of a numeric event attribute, so
    # "cost:total" was the last event's cost. Name and meaning should agree:
    # it is now the case's total (A-313).
    if COST_COL in features_df.columns and COST_COL in df.columns and case_ids is not None:
        totals = pd.to_numeric(df[COST_COL], errors="coerce").groupby(df[CASE_COL].astype(str)).sum(min_count=1)
        features_df[COST_COL] = case_ids.astype(str).map(totals).to_numpy()

    columns = features_df.columns.tolist()
    total_cases = len(features_df)

    # Convert to JSON-serialisable dicts; replace NaN with None. numpy
    # scalars (pm4py returns float32) are numbers, not strings (A-313).
    rows = []
    for row in features_df.itertuples(index=False, name=None):
        row_dict = {}
        for col, val in zip(columns, row):
            if pd.isna(val):
                row_dict[str(col)] = None
            elif isinstance(val, (bool, np.bool_)):
                row_dict[str(col)] = bool(val)
            elif isinstance(val, (int, float, np.number)):
                row_dict[str(col)] = float(val)
            else:
                row_dict[str(col)] = str(val)
        rows.append(row_dict)

    return {
        "columns": [str(c) for c in columns],
        "rows": rows,
        "total_cases": total_cases,
        **sampling,
    }
