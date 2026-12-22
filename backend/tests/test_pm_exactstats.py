"""exactstats gives the floats the statistics module gives."""

import statistics

import numpy as np
import pytest

from app.services.pm import exactstats


def _samples():
    rng = np.random.default_rng(11)
    yield "seconds", np.round(rng.exponential(5e4, 5000), 3)
    yield "ns over 1e9", rng.integers(0, 10**15, 3000).astype(np.float64) / 1e9
    yield "mixed signs", rng.normal(0, 1e6, 4000)
    yield "tiny and huge", np.concatenate([rng.random(500) * 1e-300, rng.random(500) * 1e300])
    yield "subnormal", np.concatenate([np.full(100, 5e-324), rng.random(200) * 1e-310])
    yield "all equal", np.full(1000, 86400.123)
    yield "zeros", np.zeros(500)
    yield "one outlier", np.concatenate([np.zeros(999), [1e17]])
    yield "integers", rng.integers(-1000, 1000, 2000).astype(np.float64)
    yield "largest", np.full(200, 1.7e308) * rng.choice([-1.0, 1.0], 200)
    for k in range(40):
        n = int(rng.integers(64, 400))
        yield f"random {k}", rng.random(n) * 10.0 ** int(rng.integers(-20, 20)) - rng.random() * 3


@pytest.mark.parametrize("name,x", list(_samples()), ids=lambda v: v if isinstance(v, str) else "")
def test_same_floats_as_statistics(name, x):
    data = x.tolist()
    assert exactstats.mean(x) == statistics.mean(data)
    assert exactstats.stdev(x) == statistics.stdev(data)
    assert exactstats.mean(data) == statistics.mean(data)


def test_short_and_non_finite_input_goes_to_statistics():
    assert exactstats.mean([1.0, 2.0, 4.0]) == statistics.mean([1.0, 2.0, 4.0])
    assert exactstats.stdev(np.array([1.0, 2.0, 4.0])) == statistics.stdev([1.0, 2.0, 4.0])
    x = np.concatenate([np.ones(100), [np.inf]])
    assert exactstats.mean(x) == statistics.mean(x.tolist()) == np.inf
    with pytest.raises(statistics.StatisticsError):
        exactstats.mean([])
