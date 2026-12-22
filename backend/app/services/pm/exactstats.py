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
"""

from __future__ import annotations

import math
import statistics
from fractions import Fraction

import numpy as np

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
