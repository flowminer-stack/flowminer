"""iso_utc gives the strings of pd.Timestamp(ns, tz="UTC").isoformat()."""

import numpy as np
import pandas as pd

from app.services.pm.timefmt import iso_utc


def test_same_text_as_timestamp_isoformat():
    rng = np.random.default_rng(0)
    lo, hi = pd.Timestamp.min.value + 10**12, pd.Timestamp.max.value - 10**12
    values = np.concatenate([
        rng.integers(lo, hi, 3000),
        rng.integers(-(10**9), 2 * 10**9, 1000) * 10**9,  # whole seconds
        rng.integers(-(10**12), 2 * 10**15, 1000) * 1000,  # microseconds
        np.array([0, 1, -1, 999, 1000, 10**9 - 1, 10**9, -(10**9), np.iinfo(np.int64).min]),
    ])
    assert iso_utc(values) == [pd.Timestamp(int(v), tz="UTC").isoformat() for v in values]
    assert all(type(s) is str for s in iso_utc(values[:5]))
    assert iso_utc([]) == []
    assert iso_utc([np.iinfo(np.int64).min]) == ["NaT"]
