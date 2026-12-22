"""
Cached transition data — eliminates repeated sort+copy+shift patterns.

The sort_values().copy() + groupby().shift(-1) pattern appears 30+ times
across the codebase. Each occurrence creates a full DataFrame copy plus
temporary columns — ~1.3x the log size per call. On a single request
that touches discovery + bottleneck + competitive endpoints, this adds
up to 8x the original DataFrame in temporary memory.

This module computes the transition data ONCE via Rust (zero-copy,
streaming) and caches it per DataFrame object. All callers share
the same numpy arrays without any DataFrame copies.

Each entry holds a weak reference to the frame it was computed for. A
lookup only hits when that reference still points at the frame it is
handed: CPython reuses the address of a freed object, so ``id(df)`` alone
can match a newer frame and return a dead frame's durations and labels.

Usage:
    from app.services.transition_cache import get_transitions

    t = get_transitions(df)
    # t.duration_secs[i] = seconds from event i to next event in same case
    # t.next_activity[i] = activity label of next event (None for last)
    # t.is_last[i] = True for last event in each case
    # t.sorted_idx = sort permutation array
"""

import logging
import threading
import weakref
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

try:
    import flowminer_accel as _rs
    _RUST_OK = True
except ImportError:
    _rs = None
    _RUST_OK = False


@dataclass(frozen=True, slots=True)
class TransitionData:
    """Precomputed per-event transition arrays (original row order)."""
    sorted_idx: np.ndarray      # int32 — sort permutation
    next_act_code: np.ndarray   # int32 — next activity code (-1 = last)
    next_ts_ns: np.ndarray      # int64 — next timestamp ns (0 = last)
    duration_secs: np.ndarray   # float64 — seconds to next event (0 = last)
    is_last: np.ndarray         # bool — True for last event in case
    act_labels: list            # activity label list (code → label)


# LRU cache of at most 4 entries (typical: 1 main log + maybe 1-2 filtered
# views + 1 OCEL flatten). The key is id(df); the value keeps a weak
# reference to that frame so a reused address can't hit (A-501). Handlers
# run in the thread pool, so a lock guards the dict.
_cache: "OrderedDict[int, tuple[weakref.ref, TransitionData]]" = OrderedDict()
_MAX_CACHE = 4
_lock = threading.Lock()


def _lookup(df: pd.DataFrame) -> TransitionData | None:
    """The cached entry for this exact frame object, or None."""
    key = id(df)
    with _lock:
        entry = _cache.get(key)
        if entry is None:
            return None
        ref, td = entry
        if ref() is df and len(td.is_last) == len(df):
            _cache.move_to_end(key)
            return td
        # Another frame owned this address, or the frame changed length.
        del _cache[key]
        return None


def get_transitions(df: pd.DataFrame) -> TransitionData | None:
    """Get cached transition data for a DataFrame.

    Returns None if Rust is unavailable (callers fall back to pandas).
    The result is cached per frame object, so repeated calls with the same
    frame within a request are free, and a different frame never gets
    another frame's entry.
    """
    if not _RUST_OK or df.empty:
        return None

    cached = _lookup(df)
    if cached is not None:
        return cached

    # Encode: the codes of a pandas category (values in sorted order). For
    # plain str columns they come from the shared encoding, without pandas
    # hashing the strings again.
    from app.services.pm import encoding as _enc

    cc = _enc.column_codes(df, CASE_COL)
    ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None:
        case_codes = cc.sorted_codes.astype(np.int32, copy=False)
        act_codes = ac.sorted_codes.astype(np.int32, copy=False)
        act_labels = ac.sorted_uniques.tolist()
    else:
        case_cat = df[CASE_COL].astype("category")
        act_cat = df[ACTIVITY_COL].astype("category")
        case_codes = case_cat.cat.codes.values.astype(np.int32)
        act_codes = act_cat.cat.codes.values.astype(np.int32)
        act_labels = act_cat.cat.categories.tolist()
    raw_ts = df[TIMESTAMP_COL].astype(np.int64).values
    dtype_str = str(df[TIMESTAMP_COL].dtype)
    if "us" in dtype_str:
        raw_ts = raw_ts * 1000
    elif "ms" in dtype_str:
        raw_ts = raw_ts * 1_000_000

    result = _rs.compute_transitions(case_codes, act_codes, raw_ts)

    td = TransitionData(
        sorted_idx=np.asarray(result["sorted_idx"]),
        next_act_code=np.asarray(result["next_act_code"]),
        next_ts_ns=np.asarray(result["next_ts_ns"]),
        duration_secs=np.asarray(result["duration_ns"]).astype(np.float64) / 1_000_000_000.0,
        is_last=np.asarray(result["is_last"]),
        act_labels=act_labels,
    )

    try:
        ref = weakref.ref(df)
    except TypeError:
        return td  # not weak-referenceable: skip the cache rather than risk a stale hit

    with _lock:
        _cache[id(df)] = (ref, td)
        _cache.move_to_end(id(df))
        while len(_cache) > _MAX_CACHE:
            _cache.popitem(last=False)

    return td


def invalidate(df: pd.DataFrame) -> None:
    """Remove a DataFrame's cached transitions (e.g. after mutation)."""
    with _lock:
        entry = _cache.get(id(df))
        if entry is not None and entry[0]() is df:
            del _cache[id(df)]


def clear_cache() -> None:
    """Clear all cached transitions."""
    with _lock:
        _cache.clear()
