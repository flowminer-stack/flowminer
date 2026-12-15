"""Independent reference computations in plain pandas.

None of this imports FlowMiner code. Each function takes a frame with the
plain columns used by the synthetic generators (``case``, ``activity``,
``timestamp``, ``resource``, ``cost``) and returns the textbook answer, so a
test can compare it with what the API returns.

Ordering within a case is by timestamp, ties broken by file order (a stable
sort), which is what pm4py and most tools assume.
"""

from __future__ import annotations

from collections import Counter

import pandas as pd


def normalise(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["case"] = out["case"].astype(str)
    out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True, format="mixed")
    out["_order"] = range(len(out))
    return out.sort_values(["case", "timestamp", "_order"], kind="stable").reset_index(drop=True)


def traces(df: pd.DataFrame) -> dict[str, tuple[str, ...]]:
    d = normalise(df)
    return {c: tuple(g["activity"]) for c, g in d.groupby("case", sort=False)}


def variants(df: pd.DataFrame) -> Counter:
    return Counter(traces(df).values())


def dfg(df: pd.DataFrame) -> Counter:
    """Directly-follows counts within each case."""
    out: Counter = Counter()
    for t in traces(df).values():
        for a, b in zip(t, t[1:]):
            out[(a, b)] += 1
    return out


def start_end(df: pd.DataFrame) -> tuple[Counter, Counter]:
    ts = traces(df).values()
    return Counter(t[0] for t in ts), Counter(t[-1] for t in ts)


def case_durations(df: pd.DataFrame) -> pd.Series:
    d = normalise(df)
    g = d.groupby("case")["timestamp"]
    return (g.max() - g.min()).dt.total_seconds()


def edge_durations(df: pd.DataFrame) -> dict[tuple[str, str], list[float]]:
    """Seconds between each directly-follows pair, per occurrence."""
    d = normalise(df)
    out: dict[tuple[str, str], list[float]] = {}
    for _c, g in d.groupby("case", sort=False):
        acts = list(g["activity"])
        ts = list(g["timestamp"])
        for i in range(len(acts) - 1):
            out.setdefault((acts[i], acts[i + 1]), []).append((ts[i + 1] - ts[i]).total_seconds())
    return out


def handovers(df: pd.DataFrame) -> Counter:
    """Resource -> next resource within a case, counting only real changes."""
    d = normalise(df)
    out: Counter = Counter()
    for _c, g in d.groupby("case", sort=False):
        rs = list(g["resource"])
        for a, b in zip(rs, rs[1:]):
            if a != b:
                out[(a, b)] += 1
    return out


def rework_cases(df: pd.DataFrame) -> dict[str, list[str]]:
    """Case -> activities that occur more than once in it."""
    d = normalise(df)
    out = {}
    for c, g in d.groupby("case", sort=False):
        counts = g["activity"].value_counts()
        rep = sorted(counts[counts > 1].index)
        if rep:
            out[c] = rep
    return out


def activity_counts(df: pd.DataFrame) -> Counter:
    return Counter(df["activity"])
