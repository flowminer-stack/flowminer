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
from app.services.pm import encoding as _encoding
from app.services.pm import exactstats as _exact

logger = logging.getLogger(__name__)

# Above this many distinct cases, the unbounded sklearn and mining paths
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
    # A shallow copy keeps the caller's frame (often the cached log) as is
    # if a caller adds helper columns.
    if CASE_COL not in df.columns:
        return df.copy(deep=False), {"sampled": False, "cases_used": None, "cases_in_log": None}
    codes = _encoding.column_codes(df, CASE_COL)
    n_cases = len(codes) if codes is not None else int(df[CASE_COL].nunique())
    if n_cases <= _MAX_CASES_FOR_ML:
        return df.copy(deep=False), {"sampled": False, "cases_used": n_cases, "cases_in_log": n_cases}
    # Stable order of first appearance — deterministic, no shuffling.
    if codes is not None:
        # Case ids are plain str and already coded in order of first
        # appearance: the first N cases are the codes below N.
        kept = codes.uniques[:_MAX_CASES_FOR_ML]
        sample = df[codes.codes < _MAX_CASES_FOR_ML]
    else:
        kept = pd.unique(df[CASE_COL])[:_MAX_CASES_FOR_ML]
        sample = None
    logger.warning(
        "%s: log has %d cases (> %d); running on a deterministic sample of "
        "%d cases. Full-log result is approximate.",
        fn_name, n_cases, _MAX_CASES_FOR_ML, _MAX_CASES_FOR_ML,
    )
    return (sample if sample is not None else df[df[CASE_COL].isin(kept)]), {
        "sampled": True,
        "cases_used": len(kept),
        "cases_in_log": n_cases,
        "sample_note": (
            f"Ran on the first {len(kept):,} of {n_cases:,} cases (in file order); "
            "the analysis is too slow on the full log."
        ),
    }


def _cluster_stats(cluster_df: pd.DataFrame) -> dict | None:
    """Case count, mean case duration and most common variant of one
    cluster, the numbers the per-case loop in :func:`cluster_log` gives,
    worked out on arrays. None when the frame isn't the usual shape
    (nanosecond timestamps, no missing case ids); the loop handles those.
    """
    if cluster_df.empty or TIMESTAMP_COL not in cluster_df.columns or ACTIVITY_COL not in cluster_df.columns:
        return None
    ts = cluster_df[TIMESTAMP_COL]
    if not pd.api.types.is_datetime64_any_dtype(ts) or ts.dt.unit != "ns" or ts.isna().any():
        return None
    if cluster_df[CASE_COL].dtype != object:
        return None  # a categorical groups by its categories, seen or not
    codes, uniques = pd.factorize(cluster_df[CASE_COL], sort=False)
    if len(codes) and codes.min() < 0:
        return None
    stamps = ts.to_numpy(dtype="datetime64[ns]")
    t = stamps.view(np.int64)
    n_cases = len(uniques)

    # Timedelta.total_seconds() keeps microseconds: (ns // 1000) / 1e6. The
    # mean is taken over the cases in sorted order, as groupby gives them.
    grouped = pd.Series(t).groupby(cluster_df[CASE_COL].to_numpy())
    span = (grouped.max() - grouped.min()).to_numpy()
    avg_duration = float(pd.Series((span // 1000) / 1e6).mean())

    # Rows of each case in frame order, cases in order of first appearance.
    order = np.argsort(codes, kind="stable")
    ends = np.cumsum(np.bincount(codes, minlength=n_cases)).tolist()
    acts = cluster_df[ACTIVITY_COL].to_numpy()
    # str(a) of a str is itself: an activity column that is all text needs no call per event.
    all_text = acts.dtype == object and pd.api.types.infer_dtype(acts, skipna=False) == "string"
    variant_counts: dict[tuple, int] = {}
    start = 0
    for end in ends:
        rows = order[start:end]
        start = end
        # The sort sort_values applies to one case's timestamps: numpy's
        # quicksort of the datetime64 values, which is what decides the
        # order of events with equal timestamps.
        rows = rows[np.argsort(stamps[rows], kind="quicksort")]
        variant = tuple(acts[rows].tolist()) if all_text else tuple(str(a) for a in acts[rows].tolist())
        variant_counts[variant] = variant_counts.get(variant, 0) + 1
    top_variant = list(max(variant_counts, key=lambda k: variant_counts[k])) if variant_counts else []
    return {"case_count": n_cases, "avg_duration": avg_duration, "top_variant": top_variant}


def cluster_log(df: pd.DataFrame, n_clusters: int = 3) -> dict:
    """
    Cluster the event log into n_clusters groups using KMeans on trace profiles
    (activities, steps and low-cardinality attributes; see ``pm.advanced``).

    Returns:
        dict with key: clusters (list of {cluster_id, case_count, avg_duration,
        top_variant})

    Raises:
        ImportError: if scikit-learn is not installed.
    """
    from sklearn.cluster import KMeans
    from app.services.pm.advanced import cluster_log as _cluster_log

    df, sampling = _sample_cases_if_large(df, "cluster_log")

    # KMeans needs at least one case per cluster.
    n_clusters = max(1, min(n_clusters, int(df[CASE_COL].nunique())))
    clusterer = KMeans(n_clusters=n_clusters, random_state=42, n_init=10)
    clustered_logs = _cluster_log(df, clusterer)

    clusters = []
    for idx, cluster_df in enumerate(clustered_logs):
        fast = _cluster_stats(cluster_df)
        if fast is not None:
            clusters.append({"cluster_id": idx, **fast})
            continue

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


def _unique_rows(X: np.ndarray):
    """``np.unique(X, axis=0, return_inverse=True, return_counts=True)``
    for a matrix with many repeated rows.

    numpy sorts every row to find the distinct ones: two seconds for the
    250,000 cases of BPIC 2019, which have a few thousand distinct
    profiles. Here the rows are first told apart by a 64-bit hash of their
    bytes (checked value by value afterwards), and only the distinct rows
    go through numpy's sort. Same three arrays.
    """
    X = np.ascontiguousarray(X)
    if X.ndim != 2 or X.dtype != np.float64 or len(X) < 1000 or X.shape[1] == 0:
        return np.unique(X, axis=0, return_inverse=True, return_counts=True)
    mult = np.random.default_rng(0x5EED).integers(1, 2**63, X.shape[1], dtype=np.uint64) | np.uint64(1)
    with np.errstate(over="ignore"):
        # Simple fractions have most of their bits in the top of the word,
        # and a product only carries bits upwards: fold the top half down
        # before and after multiplying.
        bits = X.view(np.uint64)
        bits = (bits ^ (bits >> np.uint64(32))) * mult
        h = (bits ^ (bits >> np.uint64(29))).sum(axis=1, dtype=np.uint64)
    _, first, group = np.unique(h, return_index=True, return_inverse=True)
    distinct = X[first]
    if len(distinct) * 2 > len(X) or not bool((distinct[group] == X).all()):
        # Hardly any repeats, or two different rows with one hash (or a
        # row with NaN or -0.0, which the bytes tell apart differently).
        return np.unique(X, axis=0, return_inverse=True, return_counts=True)
    unique_x, order = np.unique(distinct, axis=0, return_inverse=True)
    inverse = np.asarray(order).reshape(-1)[group]
    return unique_x, inverse, np.bincount(inverse, minlength=len(unique_x))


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

    # An event without a case id or an activity belongs to no profile. Left
    # in, a missing activity made the sort of the names below raise.
    missing = df[CASE_COL].isna() | df[ACTIVITY_COL].isna()
    if missing.any():
        df = df[~missing]

    cc = _encoding.column_codes(df, CASE_COL) if len(df) else None
    ac = _encoding.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None:
        cases_all = cc.uniques
        activities = ac.sorted_uniques.tolist()
    else:
        cases_all = pd.unique(df[CASE_COL])
        activities = sorted(df[ACTIVITY_COL].unique().tolist())
    if len(cases_all) == 0 or len(activities) < 2:
        return {"clusters": [], "noise_cases": 0, "method": "dbscan"}

    # (case x activity) occurrence counts, one row per case, rows normalised
    # so long cases don't dominate.
    if ac is not None:
        # Plain str columns: the same table (cases in order of first
        # appearance, activities sorted) counted from the codes.
        cell = cc.codes.astype(np.int64) * len(activities) + ac.sorted_codes
        X = np.bincount(cell, minlength=len(cases_all) * len(activities)).reshape(len(cases_all), len(activities)).astype(float)
    else:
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
    unique_x, inverse, weights = _unique_rows(X)
    sampled = False
    if len(unique_x) > _MAX_CASES_FOR_ML:
        rng = np.random.default_rng(42)
        pick = np.sort(rng.choice(len(cases_all), size=_MAX_CASES_FOR_ML, replace=False))
        cases = cases_all[pick]
        unique_x, inverse, weights = _unique_rows(X[pick])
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

    # Labels in the order their first case comes, each with its size and
    # its first 20 cases.
    present, first, sizes = np.unique(labels, return_index=True, return_counts=True)
    by_label = np.argsort(labels, kind="stable")
    ends = np.cumsum(sizes)
    clusters = []
    noise_count = 0
    for k in np.argsort(first, kind="stable").tolist():
        label, size = int(present[k]), int(sizes[k])
        if label == -1:
            noise_count = size
            continue
        members = by_label[ends[k] - size:ends[k]][:20]
        clusters.append({
            "cluster_id": label,
            "case_count": size,
            "sample_cases": [str(c) for c in cases[members].tolist()],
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
    from app.services.pm.advanced import discover_petri_net_ilp

    df, sampling = _sample_cases_if_large(df, "run_discovery_ilp")

    try:
        info: dict = {}
        net, im, fm = discover_petri_net_ilp(df, info)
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
        # True when the search ran out of time: the model is valid but allows
        # more than a finished one would.
        "partial": info["pairs_unfinished"] > 0,
        "pairs_unfinished": info["pairs_unfinished"],
        "note": (
            f"The search stopped after 45 seconds with {info['pairs_unfinished']} activity pairs open, "
            "so this model is incomplete and allows more than the log shows. Filter the log to fewer "
            "activities, or use the Inductive Miner."
        ) if info["pairs_unfinished"] else None,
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
    # The classes as numbers, in sorted order: what the tree makes of the
    # names itself, by sorting every name (np.unique on an object array).
    # Here the names are hashed and only the distinct ones sorted.
    y, class_names = pd.factorize(np.asarray(y, dtype=object), sort=True)
    tree = DecisionTreeClassifier(max_depth=3, min_samples_leaf=max(5, len(y) // 20), random_state=0)
    tree.fit(X, y)
    text = export_text(tree, feature_names=attr_cols, class_names=list(class_names), max_depth=3)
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
    rules = _decision_rules_coded(df)
    if rules is None:
        rules = _decision_rules_frames(df)
    if isinstance(rules, dict):
        return rules
    rules.sort(key=lambda r: -r["training_accuracy"])
    return {"rules": rules[:50], "activity_count": len(rules)}


def _decision_rules_frames(df: pd.DataFrame):
    """The rules of ``discover_decision_rules`` in the order they are found,
    with a pandas frame per activity. ``_decision_rules_coded`` gives the
    same from integer codes; this is the route for every log it declines."""
    # sort_values returns a new frame; it needs no second copy.
    sorted_df = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    by_case = _encoding.groupby(sorted_df, CASE_COL, sort=False)[0][ACTIVITY_COL]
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

    return rules


def _local_codes(values: np.ndarray) -> np.ndarray:
    """Dense ranks of ``values`` among the distinct ones present, in the
    integer type pandas gives the codes of a category that size."""
    present, inverse = np.unique(values, return_inverse=True)
    width = np.int8 if len(present) < 128 else np.int16 if len(present) < 32768 else np.int32
    return inverse.astype(width)


def _fit_rule_coded(columns: list[np.ndarray], y: np.ndarray, class_names: list[str], attr_cols: list[str]):
    """``_fit_rule`` for a table that is numbers already: one array per
    attribute and the classes as codes in the sorted order of their names."""
    from sklearn.tree import DecisionTreeClassifier, export_text

    n = len(y)
    min_leaf = max(5, n // 20)
    # Rows that agree in every attribute and in the class are one row with a
    # weight. The tree comes out the same: its class counts are sums of whole
    # numbers either way, and the smallest leaf, counted in rows before, is
    # counted in weight. The bound is a quarter row lower. That keeps both
    # of the tree's tests where they were: a side needs ``min_leaf`` rows,
    # and a node under ``2 * min_leaf`` rows is a leaf without a search for
    # a split. The second matters because a search draws random numbers
    # for the order of the features, which later ties are broken by.
    weights = None
    key = y.astype(np.int64)
    span = int(key.max()) + 1 if n else 1
    for col in columns:
        low, high = (int(col.min()), int(col.max())) if col.dtype.kind == "i" else (0, 2**62)
        if high - low < 2**40:
            ids = col.astype(np.int64) - low
            width = high - low + 1
        else:
            ids = np.unique(col, return_inverse=True)[1]
            width = int(ids.max()) + 1
        if span * width >= 2**62:
            key = None
            break
        key = key * width + ids
        span *= width
    if key is not None:
        _distinct, first, counts = np.unique(key, return_index=True, return_counts=True)
        if 2 * len(first) <= n:
            columns = [col[first] for col in columns]
            y = y[first]
            weights = counts

    # The tree works on float32. Every column goes there by way of the type
    # the frame of all of them would have had, as ``DataFrame.to_numpy`` does.
    common = np.result_type(*[c.dtype for c in columns])
    X = np.empty((len(y), len(columns)), dtype=np.float32)
    for j, col in enumerate(columns):
        X[:, j] = col.astype(common, copy=False)
    if weights is None:
        tree = DecisionTreeClassifier(max_depth=3, min_samples_leaf=min_leaf, random_state=0)
        tree.fit(X, y)
    else:
        tree = DecisionTreeClassifier(max_depth=3, min_weight_fraction_leaf=(min_leaf - 0.25) / n, random_state=0)
        tree.fit(X, y, sample_weight=weights.astype(np.float64))
    text = export_text(tree, feature_names=attr_cols, class_names=class_names, max_depth=3)
    importances = [
        {"feature": attr_cols[i], "importance": round(float(v), 3)}
        for i, v in sorted(enumerate(tree.feature_importances_), key=lambda p: -p[1]) if v > 0
    ][:5]
    # ``tree.score``: the share of rows whose leaf's most common class is
    # their own. The leaf of each row is all it takes.
    leaf_class = np.argmax(tree.tree_.value[:, 0, :], axis=1)
    hits = leaf_class[tree.tree_.apply(X)] == y
    if weights is None:
        return text, float(np.average(hits)), importances
    return text, int(weights[hits].sum()) / n, importances


def _decision_rules_coded(df: pd.DataFrame):
    """What ``_decision_rules_frames`` returns, without a sorted copy of the
    log and a frame per activity. None when the log is not plain enough:
    case ids and activities must be ``str`` without gaps, timestamps
    datetimes without gaps, and every numeric attribute a numpy integer or
    float column."""
    import bisect

    import flowminer_accel as _rs

    n = len(df)
    ts = df[TIMESTAMP_COL] if TIMESTAMP_COL in df.columns else None
    if n == 0 or ts is None or not pd.api.types.is_datetime64_any_dtype(ts) or ts.isna().any():
        return None
    cc = _encoding.column_codes(df, CASE_COL)
    ac = _encoding.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is None:
        return None
    labels = ac.sorted_uniques.tolist()
    if _CASE_ENDS in labels:
        return None  # the frame route merges that activity with the end of a case

    skip_cols = {CASE_COL, ACTIVITY_COL, TIMESTAMP_COL, "prev_activity", "next_activity"}
    attr_cols = [c for c in df.columns if c not in skip_cols and _encoding.nunique(df, c) > 1]
    if not attr_cols:
        return {"rules": [], "reason": "no usable case attributes"}

    # Rows in (case, time) order, ties in file order: the stable sort.
    order = _rs.log_order(
        cc.sorted_codes.astype(np.int32, copy=False),
        np.ascontiguousarray(ts.to_numpy(dtype="datetime64[ns]").view("int64")),
    )
    case = cc.sorted_codes[order]
    act = ac.sorted_codes[order].astype(np.int64)
    n_act = len(labels)
    same = case[1:] == case[:-1]
    nxt = np.full(n, n_act, dtype=np.int64)  # n_act stands for the end of the case
    nxt[:-1][same] = act[1:][same]
    prv = np.full(n, -1, dtype=np.int64)
    prv[1:][same] = act[:-1][same]

    # One array per attribute, in log order. A numeric column as it is with
    # -1 for a gap. Any other column as the rank of its text among all
    # texts; ``_local_codes`` turns that into the category codes of a group.
    attrs: list[tuple[np.ndarray, bool]] = []
    for col in attr_cols:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s):
            if not isinstance(s.dtype, np.dtype) or s.dtype.kind not in "if":
                return None
            values = s.to_numpy()
            if values.dtype.kind == "f":
                values = np.where(np.isnan(values), values.dtype.type(-1), values)
            attrs.append((values[order], False))
        else:
            coded = _encoding.column_codes(df, col)
            ranks = coded.sorted_codes if coded is not None else pd.Categorical(s.astype(str)).codes
            attrs.append((np.asarray(ranks)[order], True))

    by_act = np.argsort(act, kind="stable")
    ends = np.cumsum(np.bincount(act, minlength=n_act))

    def table(rows):
        return [_local_codes(v[rows]) if is_text else v[rows] for v, is_text in attrs]

    rules: list[dict] = []
    for a in range(n_act):
        rows = by_act[(ends[a - 1] if a else 0):ends[a]]
        if not len(rows):
            continue
        classes, y = np.unique(nxt[rows], return_inverse=True)
        if len(classes) < 2 or len(rows) < 20:
            continue
        names = [labels[c] for c in classes.tolist() if c < n_act]
        if classes[-1] == n_act:
            # The end of a case takes its place among the names by its text.
            at = bisect.bisect_left(names, _CASE_ENDS)
            names.insert(at, _CASE_ENDS)
            place = np.arange(len(classes))
            place[at:-1] += 1
            place[-1] = at
            y = place[y]
        try:
            text, acc, importances = _fit_rule_coded(table(rows), y, names, attr_cols)
        except Exception:
            continue
        rules.append({
            "kind": "split",
            "activity": labels[a],
            "successors": names,
            "predecessors": [],
            "rule_text": text,
            "training_accuracy": round(acc, 3),
            "feature_importances": importances,
            "sample_count": int(len(rows)),
        })

    for a in range(n_act):
        rows = by_act[(ends[a - 1] if a else 0):ends[a]]
        rows = rows[prv[rows] >= 0]
        if not len(rows):
            continue
        classes, first, y = np.unique(prv[rows], return_index=True, return_inverse=True)
        if len(classes) < 2 or len(rows) < 20:
            continue
        try:
            text, acc, importances = _fit_rule_coded(table(rows), y, [labels[c] for c in classes.tolist()], attr_cols)
        except Exception:
            continue
        rules.append({
            "kind": "join",
            "activity": labels[a],
            "predecessors": [labels[c] for c in classes[np.argsort(first, kind="stable")].tolist()],
            "rule_text": text,
            "training_accuracy": round(acc, 3),
            "feature_importances": importances,
            "sample_count": int(len(rows)),
        })
    return rules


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
    # Only the two columns the loop reads, not a frame of every column per activity.
    for activity, dur in df[[ACTIVITY_COL, "dur"]].dropna(subset=["dur"]).groupby(ACTIVITY_COL)["dur"]:
        durs = dur.to_numpy()
        if not len(durs):
            continue
        try:
            # The floats statistics.mean and stdev give, see pm/exactstats.py.
            mean = _exact.mean(durs)
            stdev = _exact.stdev(durs) if len(durs) > 1 else 0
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
    by_case, plain = _encoding.groupby(df, CASE_COL)
    starts = plain(by_case[TIMESTAMP_COL].min()).sort_values()
    if len(starts) > 1:
        diffs = starts.diff().dt.total_seconds().dropna().tolist()
        inter_arrival = {
            "mean_seconds": round(_exact.mean(diffs), 1) if diffs else 0,
            "stdev_seconds": round(_exact.stdev(diffs), 1) if len(diffs) > 1 else 0,
            "sample_size": len(diffs),
        }
    else:
        inter_arrival = {"mean_seconds": 0, "stdev_seconds": 0, "sample_size": 0}

    # Resource calendar: rate per (resource, hour-of-day)
    resource_calendar = []
    if RESOURCE_COL in df.columns:
        # Grouping by the hour as a Series saves a copy of the whole log.
        hour = df[TIMESTAMP_COL].dt.hour.rename("hour")
        calendar_counts = df.groupby([df[RESOURCE_COL], hour]).size().reset_index(name="count")
        for resource, grp in calendar_counts.groupby(RESOURCE_COL):
            by_hour = {int(h): int(n) for h, n in zip(grp["hour"].tolist(), grp["count"].tolist())}
            resource_calendar.append({
                "resource": str(resource),
                "hourly_counts": by_hour,
                "peak_hour": int(grp.loc[grp["count"].idxmax(), "hour"]) if len(grp) > 0 else None,
                "total_events": int(grp["count"].sum()),
            })
        resource_calendar.sort(key=lambda r: -r["total_events"])

    # Branching probabilities per activity
    branches: list[dict] = []
    followed = sorted_df[[ACTIVITY_COL, "next_activity"]].dropna(subset=["next_activity"])
    for activity, nxt in followed.groupby(ACTIVITY_COL)["next_activity"]:
        counts = nxt.value_counts()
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

    Estimates a DFG from activity names and timestamps alone (Pourmirza et
    al.'s correlation miner, ``pm.advanced.discover_correlation_dfg``). Useful for raw logs where the
    case column is unreliable or missing.
    """
    from app.services.pm.advanced import discover_correlation_dfg

    # Only samples when an explicit case column is present and exceeds the
    # cap; for genuinely case-less logs the helper returns df unchanged.
    df, sampling = _sample_cases_if_large(df, "run_correlation_mining")

    try:
        dfg, perf = discover_correlation_dfg(df)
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
    from app.services.pm.advanced import extract_features_dataframe

    df, sampling = _sample_cases_if_large(df, "get_features")

    features_df = extract_features_dataframe(df, include_case_id=True)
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
    def cell(val):
        if pd.isna(val):
            return None
        if isinstance(val, (bool, np.bool_)):
            return bool(val)
        if isinstance(val, (int, float, np.number)):
            return float(val)
        return str(val)

    # One Python list per column, then one dict per row: a float column
    # (nearly all of them) converts as a whole instead of cell by cell.
    keys = [str(c) for c in columns]
    lists = []
    for i in range(len(columns)):
        col = features_df.iloc[:, i]
        if isinstance(col.dtype, np.dtype) and col.dtype.kind == "f":
            lists.append([None if v != v else v for v in col.to_numpy(dtype=np.float64).tolist()])
        else:
            lists.append([cell(v) for v in col])
    rows = [dict(zip(keys, r)) for r in zip(*lists)]

    return {
        "columns": [str(c) for c in columns],
        "rows": rows,
        "total_cases": total_cases,
        **sampling,
    }
