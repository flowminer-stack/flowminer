"""The ILP miner and the counterfactual search on cases that used to run
for minutes (found on the JUnit software log: one case, 938 events)."""

import random
import time

import numpy as np
import pandas as pd
import pytest

from app.services.counterfactual import _edit_distance, generate_counterfactual
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL


def _log(traces):
    rows = [(str(i), a) for i, t in enumerate(traces) for a in t]
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL])
    df[TIMESTAMP_COL] = pd.Timestamp("2024-01-01", tz="UTC") + pd.to_timedelta(range(len(df)), unit="min")
    return df


def _plain_distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(prev + (x != y), row[j] + 1, row[j - 1] + 1)
    return row[-1]


def test_edit_distance():
    rng = random.Random(1)
    for _ in range(500):
        a, b = ([rng.choice("abc") for _ in range(rng.randint(0, 80))] for _ in range(2))
        assert _edit_distance(a, b) == _plain_distance(a, b)


def test_counterfactual_on_a_long_case():
    rng = random.Random(2)
    traces = [[f"a{i}" for i in range(40)] for _ in range(20)]
    traces.append([f"a{rng.randrange(40)}" for _ in range(900)])
    began = time.perf_counter()
    out = generate_counterfactual(_log(traces), "20")
    assert time.perf_counter() - began < 30
    assert 0 <= out["initial_fitness"] <= out["final_fitness"] <= 1


@pytest.mark.parametrize("budget", [0.0, 45.0])
def test_ilp_budget(budget):
    import flowminer_accel as rs

    cases = np.repeat(np.arange(4, dtype=np.int32), 3)
    acts = np.array([0, 1, 2] * 4, dtype=np.int32)
    out = rs.discover_petri_net_ilp(cases, acts, list("abc"), np.arange(12, dtype=np.int64), budget)
    assert (out["pairs_unfinished"] > 0) == (budget == 0.0)


def test_ilp_result_says_whether_it_is_complete():
    from app.services.mining.advanced_discovery import run_discovery_ilp

    out = run_discovery_ilp(_log([list("abc")] * 3))
    assert out["partial"] is False and out["note"] is None
