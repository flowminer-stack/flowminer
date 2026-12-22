"""The exact Mann-Whitney test agrees with scipy and stays fast when a tiny
group is compared with a big one, which is where scipy took minutes."""

import time

import numpy as np
import pytest
from scipy import stats

from app.services.pm.exactstats import _u_cdf, mann_whitney_p


@pytest.mark.parametrize("m,n", [(1, 1), (1, 9), (2, 5), (3, 40), (5, 30), (7, 8), (8, 8), (8, 60), (60, 8), (40, 2)])
def test_equals_scipy_without_ties(m, n):
    rng = np.random.default_rng(m * 100 + n)
    for shift in (0.0, 0.4, 3.0):
        x, y = rng.random(m) + shift, rng.random(n)
        want = stats.mannwhitneyu(x, y, alternative="two-sided")[1]
        assert mann_whitney_p(x, y) == pytest.approx(want, rel=1e-9)


def test_ties_large_groups_and_nan_go_to_scipy():
    rng = np.random.default_rng(1)
    for x, y in [([1, 2, 2], [2, 3, 4, 5]), (rng.random(30), rng.random(50)), ([1.0, np.nan], [2.0, 3.0])]:
        want = stats.mannwhitneyu(x, y, alternative="two-sided")[1]
        assert mann_whitney_p(x, y) == pytest.approx(want, nan_ok=True)


def test_small_group_against_a_big_one_is_fast_and_accurate():
    rng = np.random.default_rng(2)
    y = rng.permutation(250_000).astype(float)
    x = rng.random(8) * 250_000 + 0.5
    started = time.perf_counter()
    p = mann_whitney_p(x, y)
    assert time.perf_counter() - started < 5
    # With 250,000 values the normal approximation is close too.
    near = stats.mannwhitneyu(x, y, alternative="two-sided", method="asymptotic")[1]
    assert p == pytest.approx(near, abs=0.01)
    # A whole distribution that adds up: half of it lies at or below the middle.
    cdf = _u_cdf(8, 250_000)
    assert cdf[-1] == pytest.approx(0.5, abs=1e-5)
    assert (np.diff(cdf) >= -1e-12).all()


def test_root_cause_finishes_with_a_rare_resource():
    import pandas as pd

    from app.services.mining_engine import mining_engine

    rng = np.random.default_rng(3)
    n = 1500
    start = pd.Timestamp("2024-01-01", tz="UTC") + pd.to_timedelta(np.arange(n), unit="h")
    end = start + pd.to_timedelta(rng.permutation(n) + 1000, unit="min")  # no two alike
    who = np.where(np.arange(n) < 7, "rare", "common")
    ids = [f"c{i:04d}" for i in range(n)]
    df = pd.DataFrame({
        "case:concept:name": ids + ids, "concept:name": ["A"] * n + ["B"] * n,
        "time:timestamp": list(start) + list(end), "org:resource": list(who) * 2,
    })
    started = time.perf_counter()
    res = mining_engine.run_root_cause_analysis(df)
    assert time.perf_counter() - started < 10
    rare = [f for f in res["factors"] if f["value"] == "rare"]
    assert rare and rare[0]["p_value"] is not None
