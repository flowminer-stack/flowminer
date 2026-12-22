"""Earth Mover's Distance between two stochastic languages of traces.

The ground distance between two traces is their Levenshtein distance over
activities, divided by the longer trace's length, as in Leemans, Syring
and van der Aalst, "Earth movers' stochastic conformance checking" (BPM
Forum 2019). The distance only looks at whether activities match, so
renaming an activity cannot change the result.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix

# Residual variants per side that get an exact transport cost. The rest of
# each side's residual mass is pooled in one bin that costs the maximum
# distance (1.0) to move, so the result is then an upper bound.
MAX_VARIANTS = 200
# Budget for the edit-distance matrix, in DP cells (log length x number of
# model variants x longest model variant, summed over log variants).
_DP_CELL_BUDGET = 60_000_000


def _normalized_levenshtein(a: list[int], others: list[list[int]]) -> np.ndarray:
    """Normalised Levenshtein distance from ``a`` to each trace in ``others``.

    One dynamic-programming row per activity of ``a``, computed for all of
    ``others`` at once. Insertions within a row use the identity
    D[j] = j + min over k <= j of (R[k] - k), so each row is three numpy
    passes instead of a Python loop.
    """
    m = len(others)
    lengths = np.array([len(b) for b in others], dtype=np.int64)
    width = int(lengths.max()) if m else 0
    padded = np.full((m, max(width, 1)), -1, dtype=np.int64)
    for j, b in enumerate(others):
        padded[j, :len(b)] = b
    idx = np.arange(width + 1, dtype=np.int64)
    row = np.broadcast_to(idx, (m, width + 1)).copy()
    for i, act in enumerate(a, start=1):
        cost = (padded[:, :width] != act).astype(np.int64)
        best = np.minimum(row[:, :-1] + cost, row[:, 1:] + 1)
        full = np.concatenate([np.full((m, 1), i, dtype=np.int64), best], axis=1)
        row = np.minimum.accumulate(full - idx, axis=1) + idx
    dist = row[np.arange(m), lengths].astype(float)
    longest = np.maximum(lengths, len(a)).astype(float)
    return np.divide(dist, longest, out=np.zeros(m), where=longest > 0)


def _top(dist: dict[tuple, float], limit: int) -> tuple[list[tuple], float]:
    ranked = sorted(dist.items(), key=lambda kv: (-kv[1], len(kv[0]), kv[0]))
    kept = [v for v, _p in ranked[:limit]]
    return kept, float(sum(p for _v, p in ranked[limit:]))


def variant_emd(log_dist: dict[tuple, float], model_dist: dict[tuple, float]) -> float:
    """EMD in [0, 1] between two variant distributions that each sum to 1.

    Mass that both sides give the same variant stays in place at no cost.
    The remaining mass is moved by a transport linear program over the
    largest residual variants of each side.
    """
    if not log_dist or not model_dist:
        return 1.0
    residual_log, residual_model = {}, {}
    # Not a set: its order changes with the hash seed, and so would the last
    # bits of the sums below.
    for v in list(log_dist) + [v for v in model_dist if v not in log_dist]:
        p, q = log_dist.get(v, 0.0), model_dist.get(v, 0.0)
        if p > q + 1e-12:
            residual_log[v] = p - q
        elif q > p + 1e-12:
            residual_model[v] = q - p
    moved = sum(residual_log.values())
    if moved <= 1e-12 or not residual_model:
        return float(min(1.0, max(0.0, moved)))

    limit = MAX_VARIANTS
    while True:
        rows, rest_log = _top(residual_log, limit)
        cols, rest_model = _top(residual_model, limit)
        width = max(len(c) for c in cols)
        cells = sum(len(r) for r in rows) * len(cols) * width
        if cells <= _DP_CELL_BUDGET or limit <= 10:
            break
        limit //= 2

    codes: dict = {}
    encode = lambda trace: [codes.setdefault(a, len(codes)) for a in trace]  # noqa: E731
    col_codes = [encode(c) for c in cols]
    cost = np.vstack([_normalized_levenshtein(encode(r), col_codes) for r in rows])

    supply = [residual_log[r] for r in rows]
    demand = [residual_model[c] for c in cols]
    # One pooled bin per side for the tail, at the maximum distance.
    if rest_log > 1e-12:
        cost = np.vstack([cost, np.ones(cost.shape[1])])
        supply.append(rest_log)
    if rest_model > 1e-12:
        cost = np.hstack([cost, np.ones((cost.shape[0], 1))])
        demand.append(rest_model)
    supply_arr = np.asarray(supply)
    demand_arr = np.asarray(demand) * (supply_arr.sum() / sum(demand))  # float drift

    n, k = cost.shape
    flow = np.arange(n * k)
    a_eq = coo_matrix(
        (np.ones(2 * n * k), (np.concatenate([flow // k, n + flow % k]), np.concatenate([flow, flow]))),
        shape=(n + k, n * k),
    ).tocsr()
    res = linprog(cost.ravel(), A_eq=a_eq, b_eq=np.concatenate([supply_arr, demand_arr]),
                  bounds=(0, None), method="highs")
    if res.status != 0:
        raise ValueError(f"EMD transport problem failed: {res.message}")
    return float(min(1.0, max(0.0, res.fun)))
