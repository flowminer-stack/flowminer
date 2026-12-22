"""``statistics.mean`` and ``statistics.stdev`` for a long array of floats.

The standard library works these out exactly: it adds the values as
fractions and rounds once at the end. That is why its answer does not
depend on the order of the values, and also why it takes a second per
million of them, one ``as_integer_ratio`` call and a few big-integer
operations per value.

A float is a whole number times a power of two. Here numpy splits every
value into that whole number and its exponent, and adds the whole numbers
of each exponent in 64-bit integers, in pieces small enough that nothing
overflows. Python integers then combine the few dozen exponents. The sums
are the same fractions the standard library gets, and they are rounded
the same way (once, to the nearest float), so the results are the same
floats. Anything this does not cover (short input, a value that is not
finite) goes to the standard library.

``mann_whitney_p`` is scipy's two-sided Mann-Whitney test with a fast
exact method.
"""

from __future__ import annotations

import math
import statistics
from fractions import Fraction
from functools import lru_cache

import numpy as np
from scipy import stats

# Below this the standard library is fast enough.
_SMALL = 64
_HALF = 26
_LOW = (1 << _HALF) - 1
_PIECE = 27
_PIECE_LOW = (1 << _PIECE) - 1


def _total(v: np.ndarray) -> int:
    """Sum of int64 values below 2**55 in size, as a Python int. The plain
    int64 sum could overflow; the two halves of each value cannot."""
    return (int((v >> _PIECE).sum()) << _PIECE) + int((v & _PIECE_LOW).sum())


def _sums(x: np.ndarray, squares: bool):
    """``(sum of x, sum of x*x, exponent)`` as integers: the sums are those
    integers times ``2**exponent`` and ``4**exponent``."""
    mantissa, exponent = np.frexp(x)
    whole = np.ldexp(mantissa, 53).astype(np.int64)  # exact: 53 bits
    exponent = exponent.astype(np.int64) - 53
    order = np.argsort(exponent, kind="stable")
    whole, exponent = whole[order], exponent[order]
    starts = np.flatnonzero(np.concatenate(([True], exponent[1:] != exponent[:-1])))
    ends = np.concatenate((starts[1:], [len(whole)]))
    base = int(exponent[0])
    sx = sxx = 0
    for s, e in zip(starts.tolist(), ends.tolist()):
        shift = int(exponent[s]) - base
        w = whole[s:e]
        hi, lo = w >> _HALF, w & _LOW  # w == hi * 2**26 + lo, also for w < 0
        sx += ((int(hi.sum()) << _HALF) + int(lo.sum())) << shift
        if squares:
            sq = (_total(hi * hi) << (2 * _HALF)) + (_total(hi * lo) << (_HALF + 1)) + _total(lo * lo)
            sxx += sq << (2 * shift)
    return sx, sxx, base


def _scaled(value: int, exponent: int) -> Fraction:
    return Fraction(value << exponent) if exponent >= 0 else Fraction(value, 1 << -exponent)


def _sqrt_of_fraction(n: int, m: int) -> float:
    """The float nearest to sqrt(n / m), for n >= 0 and m > 0: an integer
    square root with 109 bits, its last bit set when it is not exact, then
    one correctly rounded division."""
    q = (n.bit_length() - m.bit_length() - 109) // 2
    if q >= 0:
        d = m << (2 * q)
        a = math.isqrt(n // d)
        return ((a | (a * a * d != n)) << q) / 1
    k = n << (-2 * q)
    a = math.isqrt(k // m)
    return (a | (a * a * m != k)) / (1 << -q)


def _as_array(values):
    x = np.asarray(values, dtype=np.float64)
    if x.ndim != 1 or len(x) < _SMALL or not bool(np.isfinite(x).all()):
        return None
    return x


def mean(values) -> float:
    """``statistics.mean`` of floats."""
    x = _as_array(values)
    if x is None:
        return statistics.mean(values if isinstance(values, list) else np.asarray(values, dtype=float).tolist())
    sx, _, exponent = _sums(x, squares=False)
    return float(_scaled(sx, exponent) / len(x))


def stdev(values) -> float:
    """``statistics.stdev`` (sample standard deviation) of floats."""
    x = _as_array(values)
    if x is None:
        return statistics.stdev(values if isinstance(values, list) else np.asarray(values, dtype=float).tolist())
    n = len(x)
    sx, sxx, exponent = _sums(x, squares=True)
    sx, sxx = _scaled(sx, exponent), _scaled(sxx, 2 * exponent)
    mss = (n * sxx - sx * sx) / n / (n - 1)
    return _sqrt_of_fraction(mss.numerator, mss.denominator)


@lru_cache(maxsize=16)
def _u_cdf(m: int, n: int) -> np.ndarray:
    """P(U <= k) for k up to m*n/2, U the Mann-Whitney statistic of samples
    of size m and n without ties.

    The number of orderings with U = k is the coefficient of q^k in the
    Gaussian binomial [m+n choose m], the product over i = 1..m of
    (1 - q^(n+i)) / (1 - q^i). Multiplying by the numerator is a shifted
    subtraction and dividing by the denominator a running sum with stride
    i, so the whole table takes O(m * m * n) array steps.
    """
    size = m * n // 2 + 1
    f = np.zeros(size)
    f[0] = 1.0
    for i in range(1, m + 1):
        if n + i < size:
            f[n + i:] -= f[: size - n - i].copy()
        for start in range(i):
            np.cumsum(f[start::i], out=f[start::i])
    return np.cumsum(f) / float(math.comb(m + n, m))


def mann_whitney_p(x, y) -> float:
    """Two-sided Mann-Whitney U p-value, the number
    ``scipy.stats.mannwhitneyu(x, y)`` returns.

    scipy switches to its exact method when a sample has 8 values or fewer
    and nothing is tied, and builds that distribution one cell at a time in
    Python: minutes for 8 cases against 1,500, which hung the findings of a
    log with a rarely seen resource. The exact case is worked out here
    instead; every other case goes to scipy.
    """
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    m, n = sorted((len(x), len(y)))
    both = np.concatenate([x, y])
    if not 0 < m <= 8 or np.isnan(both).any() or len(np.unique(both)) < len(both):
        return float(stats.mannwhitneyu(x, y, alternative="two-sided")[1])
    u = float(stats.rankdata(both)[: len(x)].sum()) - len(x) * (len(x) + 1) / 2
    low = int(min(u, m * n - u))
    return min(1.0, 2.0 * float(_u_cdf(m, n)[low]))
