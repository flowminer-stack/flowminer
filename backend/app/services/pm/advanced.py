"""Advanced discovery that pm4py used to provide: ILP miner, trace
clustering, feature extraction, correlation mining.

Owner: misc track. Rust side lives in ``rust_accel/src/misc/``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import flowminer_accel as _rs

from app.services.pm.log import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL, _codes, _encode, _ts_ns
from app.services.pm.objects import Marking, PetriNet, net_from_rust


# ── ILP miner ────────────────────────────────────────────────────────


def discover_petri_net_ilp(df: pd.DataFrame, info: dict | None = None) -> tuple[PetriNet, Marking, Marking]:
    """Petri net from language-based regions, like
    ``pm4py.discover_petri_net_ilp`` with its default ``alpha=1.0`` (no
    noise filtering). See ``rust_accel/src/misc/ilp.rs`` for the model.

    Places are named ``source``, ``sink`` and numbers; the artificial start
    and end transitions that are kept are silent and named ``▶`` and ``■``.

    The search stops after 45 seconds. ``info["pairs_unfinished"]`` then
    says for how many activity pairs no place was found in time.
    """
    p = _encode(df)
    found = _rs.discover_petri_net_ilp(p["case_codes"], p["act_codes"], p["act_labels"], p["ts_ns"])
    if info is not None:
        info["pairs_unfinished"] = int(found.get("pairs_unfinished", 0))
    return net_from_rust(found, "ilp")


# ── correlation miner ────────────────────────────────────────────────


def discover_correlation_dfg(
    df: pd.DataFrame,
    activity_key: str = ACTIVITY_COL,
    timestamp_key: str = TIMESTAMP_COL,
) -> tuple[dict, dict]:
    """Correlation miner (Pourmirza et al. 2017): a DFG estimated from
    activity names and timestamps, ignoring case ids.

    Returns ``(dfg, performance)``: ``{(a, b): count}`` and
    ``{(a, b): mean seconds}``, like pm4py's classic correlation miner. The
    assignment is the exact optimum of the miner's transportation problem;
    pm4py's LP solver sometimes stops at a slightly worse one, see
    ``tests/pm_parity/test_misc.py``.
    """
    d = df[[activity_key, timestamp_key]].dropna()
    if d.empty:
        return {}, {}
    acts, labels = _codes(d[activity_key])
    out = _rs.discover_correlation_dfg(acts, labels, _ts_ns(d[timestamp_key]))
    return dict(out["dfg"]), dict(out["performance"])


# ── features ─────────────────────────────────────────────────────────


def _is_numeric(s: pd.Series) -> bool:
    return isinstance(s.dtype, np.dtype) and s.dtype.kind in "iuf"


def _is_text(s: pd.Series) -> bool:
    return s.dtype == object or isinstance(s.dtype, pd.StringDtype)


def _presence(case_codes: np.ndarray, n_cases: int, values: pd.Series) -> tuple[np.ndarray, list[str]]:
    """Per case, 1.0 if the case has the value. Missing values are skipped.
    Columns follow the sorted string values."""
    ok = values.notna().to_numpy()
    codes, labels = pd.factorize(values[ok].astype(str), sort=True)
    m = np.zeros((n_cases, len(labels)), dtype=np.uint8)
    m[case_codes[ok], codes] = 1.0
    return m, [str(v) for v in labels]


def extract_features_dataframe(
    df: pd.DataFrame,
    case_id_key: str = CASE_COL,
    activity_key: str = ACTIVITY_COL,
    include_case_id: bool = True,
) -> pd.DataFrame:
    """One row per case, like ``pm4py.extract_features_dataframe`` with
    automatic attribute selection on a dataframe.

    - Numeric columns (numpy int or float, not bool): the case's last
      non-missing value, in row order.
    - The activity, and every text column with 5 to 50 distinct values:
      one ``<column>_<value>`` column per value, 1.0 if the case has it.
    - Dates, booleans and categoricals are left out.

    Rows are sorted by case id. Values are float32, as in pm4py. pm4py's
    column order depends on Python's string hashing and changes between
    runs; here it is numeric columns, then one-hot columns, each in frame
    order.
    """
    case_codes, case_labels = pd.factorize(df[case_id_key], sort=True)
    if len(case_codes) and case_codes.min() < 0:  # events without a case id belong to no row
        keep = case_codes >= 0
        df, case_codes = df[keep], case_codes[keep]
    n = len(case_labels)
    numeric: dict[str, np.ndarray] = {}
    onehot: list[tuple[np.ndarray, list[str]]] = []
    for col in df.columns:
        if col == case_id_key:
            continue
        s = df[col]
        if col == activity_key:
            m, vals = _presence(case_codes, n, s)
            onehot.append((m, [f"{col}_{v}" for v in vals]))
        elif _is_numeric(s):
            last = pd.Series(s.to_numpy(), dtype="float64").groupby(case_codes).last()
            numeric[str(col)] = last.reindex(range(n)).to_numpy()
        elif _is_text(s):
            k = s.dropna().astype(str).nunique()
            if 5 <= k <= 50:
                m, vals = _presence(case_codes, n, s)
                onehot.append((m, [f"{col}_{v}" for v in vals]))
    data: dict[str, np.ndarray] = {}
    data.update(numeric)
    for m, names in onehot:
        for j, name in enumerate(names):
            data[name] = m[:, j]
    out = pd.DataFrame(data, index=pd.RangeIndex(n)).astype("float32")
    if include_case_id:
        out.insert(0, case_id_key, np.asarray(case_labels, dtype=object))
    return out


_TRACE_PREFIX = "case:"
_MAX_PROFILE_VALUES = 12


def trace_profiles(
    df: pd.DataFrame,
    case_id_key: str = CASE_COL,
    activity_key: str = ACTIVITY_COL,
    complete_only: bool = False,
) -> tuple[np.ndarray, list[str], np.ndarray]:
    """Trace profiles for clustering, like pm4py's trace-based features
    on an event log (the profile ``pm4py.cluster_log`` clusters on).

    Returns ``(case ids in order of first appearance, feature names,
    matrix)``. Per case:
    - ``event:<activity>@<name>`` and ``succession:<activity>@<a>#<b>``:
      1.0 if the case has the activity or the step a -> b;
    - ``trace:<attr>@<value>`` for text ``case:`` columns set on every case
      with at most 12 values, and ``event:<attr>@<value>`` for text event
      columns set on every event with at most 12 values (not
      ``lifecycle:transition``): 1.0 if the case has the value;
    - ``trace:<attr>`` for numeric ``case:`` columns (the case's value) and
      ``event:<attr>`` for numeric event columns (the value on the case's
      last event), NaN when missing.
    Events keep frame order inside a case. With ``complete_only``, numeric
    features missing on some case are left out.
    """
    case_codes, case_labels = pd.factorize(df[case_id_key], sort=False)
    if len(case_codes) and case_codes.min() < 0:  # events without a case id belong to no case
        keep = case_codes >= 0
        df, case_codes = df[keep], case_codes[keep]
    n = len(case_labels)
    names: list[str] = []
    blocks: list[np.ndarray] = []

    order = np.argsort(case_codes, kind="stable")
    sorted_codes = case_codes[order]
    is_first = np.r_[True, sorted_codes[1:] != sorted_codes[:-1]] if len(order) else np.array([], bool)
    is_last = np.r_[sorted_codes[1:] != sorted_codes[:-1], True] if len(order) else np.array([], bool)
    first_rows = order[is_first]
    last_rows = order[is_last]

    for col in df.columns:
        if col in (case_id_key, TIMESTAMP_COL):
            continue
        s = df[col]
        if col == activity_key:
            m, vals = _presence(case_codes, n, s)
            names += [f"event:{col}@{v}" for v in vals]
            blocks.append(m)
            # successions
            acts = s.astype(str).to_numpy()[order]
            same = sorted_codes[1:] == sorted_codes[:-1]
            pair = pd.Series(acts[:-1][same]) + "#" + pd.Series(acts[1:][same])
            if len(pair):
                pc, pl = pd.factorize(pair, sort=True)
                pm = np.zeros((n, len(pl)), dtype=np.uint8)
                pm[sorted_codes[1:][same], pc] = 1.0
                names += [f"succession:{col}@{v}" for v in pl]
                blocks.append(pm)
            continue
        is_trace = str(col).startswith(_TRACE_PREFIX)
        key = str(col)[len(_TRACE_PREFIX):] if is_trace else str(col)
        kind = "trace" if is_trace else "event"
        if _is_numeric(s):
            rows = first_rows if is_trace else last_rows
            v = s.to_numpy(dtype="float64")[rows]
            if complete_only and np.isnan(v).any():
                continue
            names.append(f"{kind}:{key}")
            blocks.append(v.reshape(-1, 1))
        elif _is_text(s):
            if not is_trace and key == "lifecycle:transition":
                continue
            vals = s.to_numpy()[first_rows] if is_trace else s.to_numpy()
            vals = pd.Series(vals, dtype=object)
            if vals.isna().any() or vals.astype(str).nunique() > _MAX_PROFILE_VALUES:
                continue
            if is_trace:
                m, labels = _presence(np.arange(n), n, vals)
            else:
                m, labels = _presence(case_codes, n, s)
            names += [f"{kind}:{key}@{v}" for v in labels]
            blocks.append(m)
    matrix = np.empty((n, sum(b.shape[1] for b in blocks)), dtype=np.float64)
    at = 0
    while blocks:
        b = blocks.pop(0)
        matrix[:, at:at + b.shape[1]] = b
        at += b.shape[1]
    return np.asarray(case_labels, dtype=object), names, matrix


def cluster_log(df: pd.DataFrame, sklearn_clusterer, case_id_key: str = CASE_COL) -> list[pd.DataFrame]:
    """Cluster the cases on their :func:`trace_profiles` with a
    scikit-learn clusterer, like ``pm4py.cluster_log``: features with a
    missing value in any case are left out, cases are fed in order of first
    appearance, and one frame per cluster label (ascending) comes back,
    with the rows of its cases in frame order.
    """
    cases, _names, X = trace_profiles(df, case_id_key=case_id_key, complete_only=True)
    if len(cases) == 0:
        return []
    labels = np.asarray(sklearn_clusterer.fit(X).labels_)
    case_label = pd.Series(labels, index=pd.Index(cases))
    row_label = df[case_id_key].map(case_label).to_numpy()
    return [df[row_label == lab] for lab in np.unique(labels)]
