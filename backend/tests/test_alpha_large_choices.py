"""Alpha miner on wide choices: one place between two choices of 14 has 2^28
sub-pairs, so visiting them all never finishes."""

import time

import pandas as pd

from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.pm.discovery import discover_petri_net_alpha


def test_place_between_two_wide_choices():
    rows = [(f"{i}-{j}", a) for i in range(14) for j in range(14) for a in (f"a{i}", f"b{j}")]
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL])
    df[TIMESTAMP_COL] = pd.Timestamp("2024-01-01", tz="UTC") + pd.to_timedelta(range(len(df)), unit="s")
    began = time.perf_counter()
    net, _, _ = discover_petri_net_alpha(df)
    assert time.perf_counter() - began < 5
    assert len(net.places) == 3
    assert len(net.transitions) == 28


def test_too_many_places_is_refused_with_advice():
    """Real log prCm6 (311 activities, much of it parallel) used up all
    memory. Here 18 pairs of exclusive activities give 2^18 places."""
    import numpy as np
    import pytest

    import flowminer_accel as rs

    n = 18
    labels = ["s", "e"] + [f"{side}{i}{k}" for side in "xy" for i in range(n) for k in "ab"]
    x = lambda i, k: 2 + 2 * i + k  # noqa: E731
    y = lambda i, k: 2 + 2 * n + 2 * i + k  # noqa: E731
    traces = []
    for i in range(n):
        for k in (0, 1):
            for j in range(n):
                for m in (0, 1):
                    if (i, k) != (j, 1 - m):
                        traces.append([0, x(i, k), y(j, m), 1])
    # The two of a pair also follow each other directly, so no place can hold both.
    for i in range(n):
        traces += [[0, x(i, 0), x(i, 1), 1], [0, x(i, 1), x(i, 0), 1]]
    cases = np.repeat(np.arange(len(traces), dtype=np.int32), 4)
    acts = np.array([a for t in traces for a in t], dtype=np.int32)
    with pytest.raises(ValueError, match="Inductive Miner"):
        rs.discover_petri_net_alpha(cases, acts, labels, np.arange(len(acts), dtype=np.int64))
