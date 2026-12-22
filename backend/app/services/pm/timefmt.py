"""Timestamps as ISO 8601 text, a whole column at a time.

``pd.Timestamp(ns, tz="UTC").isoformat()`` in a loop costs about 3 µs per
value, which on a result with a hundred thousand rows is most of the
request. :func:`iso_utc` gives the same strings from one numpy call.
"""

from __future__ import annotations

import numpy as np


def iso_utc(ns) -> list[str]:
    """``[pd.Timestamp(v, tz="UTC").isoformat() for v in ns]`` for int64
    nanoseconds since the epoch: seconds, then six digits when there are
    microseconds, nine when there are nanoseconds, then ``+00:00``. The
    smallest int64 is NaT and comes out as ``"NaT"``."""
    ns = np.asarray(ns, dtype=np.int64)
    if not len(ns):
        return []
    stamps = ns.view("datetime64[ns]")
    out = np.empty(len(ns), dtype=object)
    missing = ns == np.iinfo(np.int64).min  # NaT, which isoformat() writes as "NaT"
    sub = ns % 1_000_000_000
    whole = (sub == 0) & ~missing
    micro = (sub != 0) & (sub % 1_000 == 0) & ~missing
    nano = (sub % 1_000 != 0) & ~missing
    out[missing] = "NaT"
    for mask, unit in ((whole, "s"), (micro, "us"), (nano, "ns")):
        if mask.any():
            text = np.datetime_as_string(stamps[mask], unit=unit)
            out[mask] = np.char.add(text, "+00:00").astype(object)
    return out.tolist()
