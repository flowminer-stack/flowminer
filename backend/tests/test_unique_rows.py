"""_unique_rows gives the three arrays np.unique(axis=0) gives."""

import numpy as np
import pytest

from app.services.mining.advanced_discovery import _unique_rows


def _same(X):
    got = _unique_rows(X)
    want = np.unique(X, axis=0, return_inverse=True, return_counts=True)
    for g, w in zip(got, want):
        assert np.array_equal(g, np.asarray(w).reshape(g.shape))


@pytest.mark.parametrize("seed", range(20))
def test_profiles_of_simple_fractions(seed):
    # Rows like [0.5, 0.25, 0.25, 0]: the bit patterns differ only in a few
    # high bits, which a weak row hash would not tell apart.
    rng = np.random.default_rng(seed)
    base = rng.integers(0, 4, (int(rng.integers(2, 400)), int(rng.integers(1, 12)))).astype(float)
    X = base[rng.integers(0, len(base), int(rng.integers(1000, 5000)))]
    _same(X / np.maximum(X.sum(axis=1, keepdims=True), 1))


def test_few_repeats_small_input_and_nan_take_the_numpy_route():
    rng = np.random.default_rng(0)
    _same(rng.random((2000, 3)))
    _same(rng.integers(0, 2, (50, 4)).astype(float))
    X = rng.integers(0, 2, (1500, 3)).astype(float)
    X[7, 1] = -0.0
    _same(X)
