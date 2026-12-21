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
            rank, by_value = _rs.log_factorize_str(uniques, True)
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
