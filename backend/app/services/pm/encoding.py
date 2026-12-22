"""Integer codes for the case and activity columns of a log frame.

Every native function works on codes, and turning millions of Python
strings into codes used to be most of the time of a request: a discovery
call encoded the same frame four or five times with pandas. Here the
column is read once, in place, by ``flowminer_accel.log_factorize_str``.

That fast path covers a plain ``object`` column holding nothing but
``str``, which is what ingestion writes. For anything else (missing
values, numbers, categoricals, Arrow strings) the functions return None
and the caller keeps its pandas code, which gives the same codes.

``shared(df)`` makes the encodings of one frame live for the length of a
``with`` block, so the steps of one request share them. Nothing is kept
after the block, and it is keyed on the frame object itself: a copy or a
filtered frame is a different log and is encoded again.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

import flowminer_accel as _rs
import numpy as np
import pandas as pd

_shared: ContextVar[tuple | None] = ContextVar("pm_shared_encoding", default=None)


@contextmanager
def shared(df: pd.DataFrame):
    """Encode ``df`` once for everything called inside the block.

    The frame's case, activity and timestamp columns must not be changed
    inside the block. Nested blocks on the same frame share one store.
    """
    current = _shared.get()
    if current is not None and current[0] is df:
        yield
        return
    token = _shared.set((df, {}))
    try:
        yield
    finally:
        _shared.reset(token)


def memo(df: pd.DataFrame, key, build):
    """``build()``, computed once per ``shared(df)`` block. The result is
    shared: callers must not write to it."""
    current = _shared.get()
    if current is None or current[0] is not df:
        return build()
    store = current[1]
    if key not in store:
        store[key] = build()
    return store[key]


class ColumnCodes:
    """Codes of one all-``str`` column.

    ``codes`` number the values in order of first appearance (what
    ``pd.factorize(sort=False)`` gives) and ``first[c]`` is the first row
    with code ``c``. ``sorted_codes`` number them in sorted order (the
    codes of a pandas category).
    """

    __slots__ = ("values", "codes", "first", "_sorted")

    def __init__(self, values: np.ndarray, codes: np.ndarray, first: np.ndarray):
        self.values = values
        self.codes = codes
        self.first = first
        self._sorted = None

    def __len__(self) -> int:
        return len(self.first)

    @property
    def uniques(self) -> np.ndarray:
        """Distinct values in order of first appearance (object array)."""
        return self.values[self.first]

    def _sort(self):
        if self._sorted is None:
            uniques = self.uniques
            rank, by_value = _rs.log_sort_distinct_str(uniques)
            if len(rank) < 2 or bool((rank[1:] > rank[:-1]).all()):
                # Already in sorted order, as in a log sorted by case.
                self._sorted = (self.codes, uniques)
            else:
                self._sorted = (rank[self.codes], uniques[by_value])
        return self._sorted

    @property
    def sorted_codes(self) -> np.ndarray:
        return self._sort()[0]

    @property
    def sorted_uniques(self) -> np.ndarray:
        """Distinct values in sorted order (object array)."""
        return self._sort()[1]


def column_codes(df: pd.DataFrame, col: str) -> ColumnCodes | None:
    """Codes of ``df[col]``, or None when the column is not a plain object
    column of ``str`` only."""

    def build():
        s = df[col]
        if s.dtype != object:
            return None
        values = s.to_numpy()
        res = _rs.log_factorize_str(values, False)
        if res is None:
            return None
        return ColumnCodes(values, res[0], res[1])

    return memo(df, ("codes", col), build)


def tally(codes: np.ndarray, labels) -> dict[str, int]:
    """Occurrences per label, keyed in order of first appearance in
    ``codes`` (the order of ``value_counts(sort=False)``)."""
    if not len(codes):
        return {}
    uniq, first, counts = np.unique(codes, return_index=True, return_counts=True)
    order = np.argsort(first, kind="stable")
    return {str(labels[c]): int(n) for c, n in zip(uniq[order].tolist(), counts[order].tolist())}


def _identity(result):
    return result


def groupby(df: pd.DataFrame, by, sort: bool = True):
    """``df.groupby(by, sort=sort)`` without hashing the strings again.

    ``by`` is a column name or a list of them. Returns
    ``(grouped, restore)``. When every key is an all-``str`` column the
    groups come from the cached codes, as Categoricals, and
    ``restore(result)`` puts the plain values back as the index of an
    aggregated result, so it equals what grouping by the columns
    themselves gives (same order, same object index, same names). Results
    that keep the frame's own index (``diff``, ``shift``, ``cumcount``)
    need no ``restore``. For any other column this is the pandas call and
    ``restore`` does nothing.
    """
    cols = [by] if isinstance(by, str) else list(by)
    coded = [column_codes(df, c) for c in cols] if len(df) else [None]
    if any(cc is None for cc in coded):
        return df.groupby(by, sort=sort), _identity

    def key(col, cc):
        def build():
            codes, labels = (cc.sorted_codes, cc.sorted_uniques) if sort else (cc.codes, cc.uniques)
            labels = pd.Index(labels, dtype=object)
            return pd.Categorical.from_codes(codes, categories=labels), labels

        return memo(df, ("groupkey", col, sort), build)

    keys = [key(col, cc) for col, cc in zip(cols, coded)]
    if len(cols) == 1:
        labels = keys[0][1]

        def restore(result):
            result.index = labels.rename(cols[0])
            return result

        # The categories are every value, in the order asked for, so pandas
        # can take them as they are (sort=True, observed=False): it neither
        # looks for unused categories nor puts them in order itself.
        return df.groupby(keys[0][0], sort=True, observed=False), restore

    def restore_many(result):
        result.index = pd.MultiIndex(
            levels=[k[1] for k in keys], codes=result.index.codes, names=cols, verify_integrity=False
        )
        return result

    return df.groupby([k[0] for k in keys], sort=sort, observed=True), restore_many


def nunique(df: pd.DataFrame, col: str) -> int:
    """``df[col].nunique()`` from the cached codes when there are any."""
    cc = column_codes(df, col) if len(df) else None
    return len(cc) if cc is not None else int(df[col].nunique())


def case_span(df: pd.DataFrame, case_col: str, ts_col: str) -> pd.DataFrame:
    """First and last time of every case:
    ``df.groupby(case_col)[ts_col].agg(["min", "max"])``, computed once per
    ``shared(df)`` block. Shared: callers must not write to it."""

    def build():
        grouped, restore = groupby(df, case_col)
        return restore(grouped[ts_col].agg(["min", "max"]))

    return memo(df, ("span", case_col, ts_col), build)


def value_counts(df: pd.DataFrame, col: str) -> pd.Series:
    """``df[col].value_counts()`` from the cached codes when there are any:
    the counts in order of first appearance, sorted the way pandas sorts
    them, so ties come out in the same order."""
    cc = column_codes(df, col) if len(df) else None
    if cc is None:
        return df[col].value_counts()
    counts = np.bincount(cc.codes, minlength=len(cc)).astype(np.int64)
    idx = pd.Index(cc.uniques, dtype=object, name=col)
    return pd.Series(counts, index=idx, name="count").sort_values(ascending=False)
