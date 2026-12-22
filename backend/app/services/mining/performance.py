"""Performance analytics: temporal profile, batching detection, case overlap."""

import logging
from typing import Optional

import numpy as np
import pandas as pd

from app.services.pm import encoding as _enc
from app.services.pm.timefmt import iso_utc

from app.services.ingestion import (
    CASE_COL,
    ACTIVITY_COL,
    TIMESTAMP_COL,
    RESOURCE_COL,
    COST_COL,
)
from app.services.rust_accel import (
    compute_temporal_profile as _rs_temporal,
    compute_batches as _rs_batches,
)

logger = logging.getLogger(__name__)


_MAX_TEMPORAL_DEVIATIONS = 500


def _cap_temporal_deviations(result: dict) -> dict:
    """Bound the per-case deviations list — on a large log it reaches tens of
    thousands of entries (~10 MB JSON), which is slow to transfer/render and a
    Cloudflare-520 risk. Keep the most severe ones + report the true total."""
    devs = result.get("deviations") or []
    total = len(devs)
    if total > _MAX_TEMPORAL_DEVIATIONS:
        def _sev(d: dict) -> float:
            try:
                return abs(float(d.get("actual", 0)) - float(d.get("expected", 0)))
            except (TypeError, ValueError):
                return 0.0
        result["deviations"] = sorted(devs, key=_sev, reverse=True)[:_MAX_TEMPORAL_DEVIATIONS]
        result["deviations_total"] = total
        result["deviations_truncated"] = True
    return result


def get_temporal_profile(df: pd.DataFrame) -> dict:
    """
    Discover a temporal profile (mean/stdev of time between every
    eventually-follows activity pair) and flag deviations at zeta=2.0.

    Algorithmic details
    -------------------
    We compute mean/stdev for each (a,b) directly from the trace
    without materialising the O(n²) pair list. For each case we walk
    the events left-to-right keeping a running map
        seen[a] = (count, sum_of_timestamps)
    For each new event b at time t_b, every prior occurrence of any
    activity a contributes a delta `t_b - t_a`. Summing those gives
    `count(a)*t_b - sum(t_a)`. One walk accumulates per-pair count and
    sum_dt, which gives the mean. A second walk sums (dt - mean)² the same
    way, which gives the stdev without the cancellation of the one-pass
    Σx² - n·mean² formula. Times are relative to each case's first event.

    For deviation detection we walk each case a THIRD time, and for
    every pair (a, b) where a precedes b we compute
        |delta - mean| / stdev
    and flag if > zeta (= 2.0). To keep the output bounded and the
    pass O(n·k) instead of O(n²), we only flag the FIRST detected
    deviation per (case, pair) — matching pm4py's behaviour on long
    traces where it deduplicates by pair anyway.

    Complexity: O(N · k) where N is total events and k is alphabet
    size. ~100x faster than pm4py on the Forklift log.

    Returns:
        dict with keys: profiles (list of {source, target, mean,
        stdev}), deviations (list of deviation dicts per case).
    """
    # Rust fast path
    rs_result = _rs_temporal(df, keep=_MAX_TEMPORAL_DEVIATIONS)
    if rs_result is not None:
        if "deviations_total" in rs_result:
            # Capped already, in the order _cap_temporal_deviations gives.
            rs_result["deviations_truncated"] = True
            return rs_result
        return _cap_temporal_deviations(rs_result)

    import math
    from collections import defaultdict

    # Timestamps are seconds since the case's first event. Squaring epoch
    # seconds (~1.7e9) lost the precision of the deltas: gaps of exactly
    # 30 s came out with a stdev of 7.77 s (A-123).
    per_case_lists: dict[str, list[tuple[str, float]]] = {}
    for case_id, group in df.groupby(CASE_COL, sort=False):
        acts = group[ACTIVITY_COL].tolist()
        ts = group[TIMESTAMP_COL]
        rel = (ts - ts.min()).dt.total_seconds().tolist()
        per_case_lists[str(case_id)] = list(zip(acts, rel))

    def _accumulate(shift: dict | None) -> dict:
        """Walk every case once. Per (a, b), sum over all a-before-b pairs:
        count and Σ(dt - shift) and Σ(dt - shift)², with dt = t_b - t_a.

        For each new event b at time t_b, every prior occurrence of a
        contributes; with x = t_b - shift(a, b), the sums over the prior
        occurrences are cnt*x - Σt_a and cnt*x² - 2x*Σt_a + Σt_a²."""
        out: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0, 0.0, 0.0])
        for events in per_case_lists.values():
            # seen[a] = [count, sum_t, sum_t²] over earlier occurrences of a
            seen: dict[str, list[float]] = defaultdict(lambda: [0, 0.0, 0.0])
            for b, tb in events:
                for a, (cnt, sum_t, sum_t2) in seen.items():
                    if cnt == 0:
                        continue
                    x = tb - (shift[(a, b)] if shift is not None else 0.0)
                    cell = out[(a, b)]
                    cell[0] += cnt
                    cell[1] += cnt * x - sum_t
                    cell[2] += cnt * x * x - 2.0 * x * sum_t + sum_t2
                cell_b = seen[b]
                cell_b[0] += 1
                cell_b[1] += tb
                cell_b[2] += tb * tb
        return out

    # ── pass 1: per-pair count and mean ───────────────────────────
    per_pair = _accumulate(None)
    means: dict[tuple[str, str], float] = {
        pair: sum_dt / cnt for pair, (cnt, sum_dt, _sq) in per_pair.items() if cnt > 0
    }
    # ── pass 1b: Σ(dt - mean)², the two-pass variance ─────────────
    centred = _accumulate(means)

    # Build the profile output.
    profiles: list[dict] = []
    stdevs: dict[tuple[str, str], float] = {}
    for (a, b), mean in means.items():
        cnt, _sum, sum_sq = centred[(a, b)]
        # SAMPLE stdev (matches pm4py's default — they use
        # statistics.stdev which is Bessel-corrected).
        stdev = math.sqrt(max(0.0, sum_sq / (cnt - 1))) if cnt > 1 else 0.0
        stdevs[(a, b)] = stdev
        profiles.append(
            {
                "source": str(a),
                "target": str(b),
                "mean": float(mean),
                "stdev": float(stdev),
            }
        )

    # ── pass 2: flag z-score deviations against the freshly-computed
    # profile. Bounded O(n·k) per case: for every prior activity `a`
    # we only check the OLDEST and NEWEST prior occurrences of `a`,
    # which span the largest and smallest possible deltas to the
    # current event. Any inner occurrence's delta is between those
    # two, so if neither extreme deviates, nothing inside does. This
    # matches pm4py's "first-deviation per (case, pair)" semantics
    # well enough that the UI list is essentially identical, while
    # avoiding the O(n²) inner loop on logs with very long traces.
    zeta = 2.0
    deviations: list[dict] = []
    for case_id, events in per_case_lists.items():
        seen_pairs_in_case: set[tuple[str, str]] = set()
        # For each activity, track (oldest_ts, newest_ts).
        seen_first: dict[str, float] = {}
        seen_last: dict[str, float] = {}
        for b, tb in events:
            for a in list(seen_first.keys()):
                pair = (a, b)
                if pair in seen_pairs_in_case:
                    continue
                mean = means.get(pair)
                if mean is None:
                    continue
                sd = stdevs.get(pair, 0.0)
                if sd == 0:
                    continue
                # Largest possible delta in this case so far.
                delta_old = tb - seen_first[a]
                # Smallest possible delta (most recent prior).
                delta_new = tb - seen_last[a]
                # Test the worse of the two (whichever is further from mean).
                candidates = (
                    (delta_old, abs(delta_old - mean) / sd),
                    (delta_new, abs(delta_new - mean) / sd),
                )
                delta_used, z = max(candidates, key=lambda t: t[1])
                if z > zeta:
                    deviations.append(
                        {
                            "case_id": str(case_id),
                            "activity_pair": [str(a), str(b)],
                            "expected": float(mean),
                            "actual": float(delta_used),
                            "is_deviation": True,
                        }
                    )
                    seen_pairs_in_case.add(pair)
            if b not in seen_first:
                seen_first[b] = tb
            seen_last[b] = tb

    return _cap_temporal_deviations({"profiles": profiles, "deviations": deviations})


_BATCH_MERGE_SECONDS = 15 * 60
_BATCH_MIN_EVENTS = 2


def _sort_batches(batches: list[dict]) -> list[dict]:
    """Most cases first, then activity, resource and start time."""
    batches.sort(key=lambda b: (-b["num_cases"], b["activity"], b["resource"], b["start_time"]))
    return batches


def _batches_by_gap(df: pd.DataFrame, merge_seconds: int = _BATCH_MERGE_SECONDS,
                    min_events: int = _BATCH_MIN_EVENTS) -> list[dict]:
    """Batch detection for single-timestamp logs, the rule the Rust
    ``compute_batches`` uses.

    Events of the same activity and resource are ordered by time (ties by
    case id). Consecutive events no more than ``merge_seconds`` apart form
    one cluster, and a cluster of at least ``min_events`` events is a batch:
    "Simultaneous" when every event has the same timestamp, else
    "Concurrent batching". Events without a resource are ignored.

    pm4py's ``discover_batches`` merged intervals in heap order, so events
    hours apart could land in one batch: 53 batches on sepsis where this
    rule finds 1,466 (A-013).
    """
    d = df[[CASE_COL, ACTIVITY_COL, RESOURCE_COL, TIMESTAMP_COL]].dropna(subset=[RESOURCE_COL, TIMESTAMP_COL])
    if d.empty:
        return []
    ts = d[TIMESTAMP_COL]
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("UTC").dt.tz_localize(None)
    d = pd.DataFrame({
        "act": d[ACTIVITY_COL].astype(str).to_numpy(),
        "res": d[RESOURCE_COL].astype(str).to_numpy(),
        "case": d[CASE_COL].astype(str).to_numpy(),
        "ts": ts.to_numpy().astype("datetime64[ns]").astype(np.int64),
    }).sort_values(["act", "res", "ts", "case"], kind="stable", ignore_index=True)

    same_group = (d["act"].eq(d["act"].shift())) & (d["res"].eq(d["res"].shift()))
    close = d["ts"].diff().le(merge_seconds * 1_000_000_000)
    d["cluster"] = (~(same_group & close)).cumsum()

    agg = d.groupby("cluster", sort=False).agg(
        activity=("act", "first"),
        resource=("res", "first"),
        num_events=("ts", "size"),
        num_cases=("case", "nunique"),
        start_ns=("ts", "min"),
        end_ns=("ts", "max"),
    )
    agg = agg[agg["num_events"] >= min_events]
    return [
        {
            "activity": row.activity,
            "resource": row.resource,
            "batch_type": "Simultaneous" if row.start_ns == row.end_ns else "Concurrent batching",
            "num_cases": int(row.num_cases),
            "start_time": pd.Timestamp(int(row.start_ns), tz="UTC").isoformat(),
            "end_time": pd.Timestamp(int(row.end_ns), tz="UTC").isoformat(),
        }
        for row in agg.itertuples()
    ]


def get_batches(df: pd.DataFrame, top: int | None = None) -> dict:
    """
    Detect batch execution patterns: an activity a resource performs for
    several cases within 15 minutes of each other. Returns an empty list if
    no resource column is present.

    Both code paths apply the rule in ``_batches_by_gap`` and order the
    batches the same way. ``top`` returns only the first ``top`` batches of
    that order, without formatting and sorting the rest (Findings want the
    biggest batch of what can be hundreds of thousands).

    Returns:
        dict with key: batches (list of {activity, resource, batch_type,
        num_cases, start_time, end_time})
    """
    if RESOURCE_COL not in df.columns:
        return {"batches": []}

    rs = _rs_batches(df, with_cases=False)
    if rs is not None:
        if top is not None and len(rs) > top > 0:
            # Only batches with at least as many cases as the top-th
            # largest can make the first ``top`` of the order.
            floor = np.partition(np.fromiter((b["num_cases"] for b in rs), dtype=np.int64, count=len(rs)), -top)[-top]
            rs = [b for b in rs if b["num_cases"] >= floor]
        # All the times in two numpy calls: a pd.Timestamp per batch, twice,
        # was a third of this function on a log with 100,000 batches.
        starts = iso_utc([b["start_ns"] for b in rs])
        ends = iso_utc([b["end_ns"] for b in rs])
        batches = [
            {
                "activity": b["activity"],
                "resource": b["resource"],
                "batch_type": b["batch_type"],
                "num_cases": int(b["num_cases"]),
                "start_time": start_time,
                "end_time": end_time,
            }
            for b, start_time, end_time in zip(rs, starts, ends)
        ]
        return {"batches": _sort_batches(batches)[:top]}

    return {"batches": _sort_batches(_batches_by_gap(df))[:top]}


_CONCURRENCY_POINTS = 300


def _concurrency(df: pd.DataFrame) -> dict:
    """Work in progress over time: how many cases are open at once.

    A case is open from its first to its last event, both included. Returns
    the peak, the time-weighted average over the log's span and a series of
    up to ``_CONCURRENCY_POINTS`` evenly spaced samples for a chart.
    """
    if df.empty:
        return {"max_overlap": 0, "avg_overlap": 0.0, "concurrency": []}
    # First and last time of every case. Both lists are sorted below, so
    # the order the cases come in does not matter.
    span = _enc.case_span(df, CASE_COL, TIMESTAMP_COL)

    def _ns(ts: pd.Series) -> np.ndarray:
        if ts.dt.tz is not None:
            ts = ts.dt.tz_convert("UTC").dt.tz_localize(None)
        return np.sort(ts.to_numpy().astype("datetime64[ns]").astype(np.int64))

    starts = _ns(span["min"])
    ends = _ns(span["max"])

    # Peak: sweep the start and end instants. At equal times starts come
    # first, so a case that ends exactly when another starts overlaps it
    # (the same inclusive rule as pm4py's per-case overlap).
    times = np.concatenate([starts, ends])
    steps = np.concatenate([np.ones(len(starts), dtype=np.int64), -np.ones(len(ends), dtype=np.int64)])
    order = np.lexsort((-steps, times))
    peak = int(np.cumsum(steps[order]).max())

    span_ns = int(ends.max() - starts.min())
    total_open_ns = float((ends - starts).sum())
    avg = total_open_ns / span_ns if span_ns > 0 else float(peak)

    samples = np.linspace(starts.min(), ends.max(), num=min(_CONCURRENCY_POINTS, max(2, len(starts))))
    open_at = np.searchsorted(starts, samples, side="right") - np.searchsorted(ends, samples, side="left")
    series = [
        {"timestamp": pd.Timestamp(int(t), tz="UTC").isoformat(), "open_cases": int(n)}
        for t, n in zip(samples, open_at)
    ]
    return {"max_overlap": peak, "avg_overlap": round(avg, 3), "concurrency": series}


def get_case_overlap(df: pd.DataFrame) -> dict:
    """
    Concurrency of cases.

    - ``max_overlap``, ``avg_overlap`` and ``concurrency``: the number of
      cases open at the same time (work in progress), its peak, its
      time-weighted average and a sampled series over the log's span.
    - ``overlaps``: for each case, how many cases (itself included) were open
      at some point during its lifetime (pm4py's ``get_case_overlap``), with
      ``max_case_overlap`` and ``avg_case_overlap``. These are not
      concurrency: a case that runs for a year overlaps every case in it.

    The per-case numbers were labelled "concurrent cases over time" before
    (A-208); on a log where at most 6 cases are ever open they said 11.
    """
    from app.services.pm.log import get_case_overlap as _case_overlap

    with _enc.shared(df):
        overlap_list = _case_overlap(df)
        out = _concurrency(df)
    out["overlaps"] = overlap_list
    out["max_case_overlap"] = max(overlap_list) if overlap_list else 0
    out["avg_case_overlap"] = round(float(sum(overlap_list) / len(overlap_list)), 3) if overlap_list else 0.0
    return out
