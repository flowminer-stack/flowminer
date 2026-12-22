"""
Discrete-Event Simulation (DES) engine for FlowMiner.

Inspired by Simod (Camargo et al., BPM 2020 / SoftwareX 2025).
Uses simpy for the event loop when available; falls back to a pure-Python
priority-queue scheduler otherwise.

Distribution choices:
  - Inter-arrival times: empirical bootstrap of the observed gaps between
    case starts (so bursts and quiet spells keep their shape)
  - Activity durations: empirical bootstrap. With completion timestamps
    only, an activity's duration is the time from its event to the next
    event in the case, which holds waiting as well as work.
  - Paths: a first-order Markov chain over the directly-follows relation,
    with the observed start distribution and a per-activity chance to end.
  - Resource capacity: the most steps each pool held at once in the log.

The capacity choice calibrates the baseline (A-316). Treating the gap to the
next event as service time on a capacity-1 resource made the baseline about
24 times slower than the log, because the waiting already in the gap then
queued again. With capacity equal to the observed concurrency, the baseline
reproduces the observed cycle time, and a scenario that adds load or removes
capacity queues on top of it. ``observed`` in the parameters and in the
result holds the log's own numbers for comparison.

Baseline and scenario use common random numbers (A-317): replication i of
both draws the same arrivals, paths and durations, so an empty scenario has
a delta of exactly 0 and a real change isn't hidden by sampling noise.
"""

from __future__ import annotations

import logging
import math
import random
import statistics
from typing import Any

import numpy as np
import pandas as pd

import flowminer_accel as _rs

from app.services.pm import encoding as _enc
from app.services.pm import exactstats as _exact

logger = logging.getLogger(__name__)

# ─── Simpy import with graceful fallback ────────────────────────────────────

try:
    import simpy  # type: ignore

    _SIMPY = True
except ImportError:
    simpy = None  # type: ignore
    _SIMPY = False
    logger.warning("simpy not available — DES will use pure-Python fallback scheduler")


# ─── Constants ────────────────────────────────────────────────────────────────

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"
RESOURCE_COL = "org:resource"

_MAX_SAMPLES = 200  # cap stored per-activity samples
_MAX_ARRIVAL_SAMPLES = 2000  # cap stored inter-arrival samples
_MAX_EDGE_SAMPLES = 50  # cap stored samples per directly-follows edge


# ─── DESSimulator ─────────────────────────────────────────────────────────────


class DESSimulator:
    """
    Mine simulation parameters from an event log and run what-if DES scenarios.
    """

    # ------------------------------------------------------------------
    # Parameter mining
    # ------------------------------------------------------------------

    def mine_simulation_parameters(self, df: pd.DataFrame) -> dict:
        """
        Extract simulation parameters from a standard event-log DataFrame.

        Returns a dict with keys:
          arrival_distribution, activity_durations, gateway_probabilities,
          resource_pools, hourly_calendar
        """
        # Normalise column names (tolerate missing cols gracefully)
        case_col = _find_col(df, CASE_COL, "case")
        act_col = _find_col(df, ACTIVITY_COL, "activity", "concept:name")
        ts_col = _find_col(df, TIMESTAMP_COL, "timestamp", "time:timestamp")
        res_col = _find_col(df, RESOURCE_COL, "resource", "org:resource")

        if case_col is None or act_col is None or ts_col is None:
            raise ValueError(
                "DataFrame must contain case, activity, and timestamp columns"
            )

        # Ensure timestamps are datetime, on a copy: the caller's frame is
        # often the cached log and must not change.
        df = df.copy(deep=False)
        df[ts_col] = pd.to_datetime(df[ts_col], utc=True, errors="coerce")
        df = df.dropna(subset=[ts_col])
        # Stable sort by [case, ts] establishes a single deterministic event
        # order. The previous implementation re-sorted each case group by
        # timestamp alone with the (unstable) default quicksort, making the
        # mined edge counts / durations depend on input row order whenever
        # timestamps tied. A single stable sort fixes that and lets every
        # downstream pass reuse one ordering.
        cc = _enc.column_codes(df, case_col)
        if cc is not None and pd.api.types.is_datetime64_any_dtype(df[ts_col]):
            # The same order, from the case codes: no hashing and sorting
            # of the case ids by pandas.
            order = _rs.log_order(
                cc.sorted_codes.astype(np.int32, copy=False),
                np.ascontiguousarray(df[ts_col].to_numpy(dtype="datetime64[ns]").view("int64")),
            )
            df = df.iloc[order]
        else:
            df = df.sort_values([case_col, ts_col], kind="stable")
        # One encoding of the sorted frame's case and activity columns for
        # everything below.
        with _enc.shared(df):
            return self._mine_parameters(df, case_col, act_col, ts_col, res_col)

    def _mine_parameters(self, df: pd.DataFrame, case_col: str, act_col: str, ts_col: str, res_col: str | None) -> dict:
        # ── Arrival distribution ──────────────────────────────────────
        # Inter-arrival time between consecutive case *starts*
        by_case_sorted, plain_sorted = _enc.groupby(df, case_col)
        case_starts = (
            plain_sorted(by_case_sorted[ts_col].min()).sort_values().reset_index()
        )
        case_starts.columns = ["case_id", "start_ts"]
        # Every gap counts, zeros included: cases that start together are a
        # real batch, and dropping them overstated the gap between arrivals.
        inter_arrivals_s = (
            case_starts["start_ts"].diff().dt.total_seconds().dropna().to_numpy()
        )
        mean_iat = float(inter_arrivals_s.mean()) if len(inter_arrivals_s) else 0.0
        if mean_iat <= 0:
            mean_iat = 3600.0  # fallback: 1 case/hour
            inter_arrivals_s = np.array([], dtype=float)
        if len(inter_arrivals_s) > _MAX_ARRIVAL_SAMPLES:
            # Evenly spaced picks keep the spread of the whole log.
            pick = np.linspace(0, len(inter_arrivals_s) - 1, _MAX_ARRIVAL_SAMPLES).astype(int)
            inter_arrivals_s = inter_arrivals_s[pick]

        arrival_distribution = {
            "kind": "empirical" if len(inter_arrivals_s) else "exponential",
            "lambda": 1.0 / mean_iat,
            "mean_inter_arrival_s": mean_iat,
            "samples": [float(x) for x in inter_arrivals_s],
        }

        # ── Vectorised within-case shifts (single pass) ───────────────
        # The DataFrame is already stable-sorted by [case, ts]; grouping with
        # sort=False preserves that order. We compute the next event's
        # timestamp/activity per case once and reuse it for durations,
        # directly-follows edges, and first/last activities — replacing three
        # separate per-group sort+loop passes.
        case_groups, plain = _enc.groupby(df, case_col, sort=False)
        next_ts = case_groups[ts_col].shift(-1)
        next_act = case_groups[act_col].shift(-1)
        # Inter-event durations (NaN at case boundaries via the shift).
        durations = (next_ts - df[ts_col]).dt.total_seconds()

        src_act = df[act_col]
        # Rows that have a successor within the same case (i.e. not the last
        # event of a case) AND a non-negative duration, mirroring the old
        # `for i in range(len-1): if dur >= 0` guard.
        edge_mask = next_act.notna()
        dur_mask = (edge_mask & (durations >= 0)).to_numpy()

        # ── Activity durations ────────────────────────────────────────
        activity_durations: dict[str, dict] = {}
        # Plain str activities: their integer codes, for the two passes
        # below that otherwise touch every event in a Python loop.
        act_codes = _enc.column_codes(df, act_col)
        if act_codes is not None:
            # The durations of each activity, activities in the order they
            # first show up and durations in row order, as the loop below
            # collects them.
            code = act_codes.codes[dur_mask]
            durs_all = durations.to_numpy()[dur_mask]
            by_act = np.argsort(code, kind="stable")
            present, first, sizes = np.unique(code, return_index=True, return_counts=True)
            ends = np.cumsum(sizes)
            act_dur_map = {
                act_codes.uniques[present[k]]: durs_all[by_act[ends[k] - sizes[k]:ends[k]]]
                for k in np.argsort(first, kind="stable").tolist()
            }
        else:
            act_dur_map: dict[str, list[float]] = {}
            # Iterate in stable row order so per-activity sample lists and the
            # key insertion order match the original loop exactly.
            for act, dur in zip(
                src_act.to_numpy()[dur_mask], durations.to_numpy()[dur_mask]
            ):
                act_dur_map.setdefault(act, []).append(float(dur))

        for act, durs in act_dur_map.items():
            if not len(durs):
                continue
            # The floats statistics.mean and stdev give, see pm/exactstats.py.
            mean_d = _exact.mean(durs)
            std_d = _exact.stdev(durs) if len(durs) > 1 else 0.0
            activity_durations[act] = {
                "mean": mean_d,
                "std": std_d,
                # Evenly spaced quantiles, not the first N rows: the first
                # rows are the alphabetically first cases.
                "samples": _quantile_picks(durs, _MAX_SAMPLES),
                "count": len(durs),
            }

        # Time from an activity to the next event depends on what comes
        # next (a lab result is quick, a return visit takes months), so the
        # simulator samples the step's duration from its edge.
        edge_durations: dict[str, dict[str, list[float]]] = {}
        if act_codes is not None:
            # Edges in the order they first show up, each with its
            # durations in row order: what groupby(sort=False) lists.
            at = np.flatnonzero(dur_mask)
            n_act = len(act_codes)
            pair = act_codes.codes[at].astype(np.int64) * n_act + act_codes.codes[at + 1]
            by_pair = np.argsort(pair, kind="stable")
            present, first, sizes = np.unique(pair, return_index=True, return_counts=True)
            ends = np.cumsum(sizes)
            names = act_codes.uniques
            for k in np.argsort(first, kind="stable").tolist():
                edge_durations.setdefault(names[present[k] // n_act], {})[names[present[k] % n_act]] = _quantile_picks(
                    durs_all[by_pair[ends[k] - sizes[k]:ends[k]]], _MAX_EDGE_SAMPLES
                )
        else:
            edge_frame = pd.DataFrame({
                "src": src_act.to_numpy()[dur_mask],
                "tgt": next_act.to_numpy()[dur_mask],
                "dur": durations.to_numpy()[dur_mask],
            })
            for (src, tgt), grp in edge_frame.groupby(["src", "tgt"], sort=False):
                edge_durations.setdefault(src, {})[tgt] = _quantile_picks(
                    grp["dur"].tolist(), _MAX_EDGE_SAMPLES
                )

        # ── Gateway probabilities ─────────────────────────────────────
        # P(A→B) = freq(A→B) / sum_x(freq(A→x))
        # Directly-follows edges = (activity, next activity) for every row that
        # has a successor in the same case. Counted in stable row order so the
        # edge_counts / out_counts dict iteration order (and thus the
        # gateway_probabilities key order) matches the original loop.
        edge_counts: dict[tuple[str, str], int] = {}
        out_counts: dict[str, int] = {}
        edge_idx = edge_mask.to_numpy()
        if act_codes is not None:
            # A row with a successor is followed by it: the frame is sorted
            # by case. Edges in the order they first show up.
            at = np.flatnonzero(edge_idx)
            n_act = len(act_codes)
            source = act_codes.codes[at].astype(np.int64)
            pairs, first, counts = np.unique(source * n_act + act_codes.codes[at + 1], return_index=True, return_counts=True)
            names = act_codes.uniques
            for k in np.argsort(first, kind="stable").tolist():
                edge_counts[(names[pairs[k] // n_act], names[pairs[k] % n_act])] = int(counts[k])
            out_counts = {names[a]: int(n) for a, n in enumerate(np.bincount(source, minlength=n_act).tolist()) if n}
        else:
            for s, t in zip(src_act.to_numpy()[edge_idx], next_act.to_numpy()[edge_idx]):
                edge = (s, t)
                edge_counts[edge] = edge_counts.get(edge, 0) + 1
                out_counts[s] = out_counts.get(s, 0) + 1

        gateway_probabilities: dict[str, dict[str, float]] = {}
        for (src, tgt), cnt in edge_counts.items():
            total = out_counts.get(src, 1)
            gateway_probabilities.setdefault(src, {})[tgt] = cnt / total

        # ── Resource pools ────────────────────────────────────────────
        resource_pools: dict[str, dict] = {}
        if res_col and res_col in df.columns:
            # One pool per distinct resource. Capacity is filled in below,
            # once the per-activity "primary resource" (act_resource_map)
            # that the simulator uses is known.
            res_codes = _enc.column_codes(df, res_col)
            case_codes = _enc.column_codes(df, case_col) if res_codes is not None else None
            if case_codes is not None:
                # Distinct (resource, case) pairs from one sort of numbers,
                # resources in sorted order as groupby lists them.
                n_cases = len(case_codes)
                pairs = np.unique(res_codes.sorted_codes.astype(np.int64) * n_cases + case_codes.codes)
                handled = np.bincount(pairs // n_cases, minlength=len(res_codes))
                res_case_counts = zip(res_codes.sorted_uniques.tolist(), handled.tolist())
            else:
                res_case_counts = df.groupby(res_col)[case_col].nunique().items()
            for res, ncases in res_case_counts:
                resource_pools[str(res)] = {
                    "capacity": 1,
                    "cases_handled": int(ncases),
                }

        # ── Hourly calendar ───────────────────────────────────────────
        if hasattr(df[ts_col].iloc[0], "hour"):
            hour_counts = df[ts_col].dt.hour.value_counts().sort_index()
        else:
            hour_counts = pd.Series(dtype=int)

        total_events = len(df)
        hourly_calendar: dict[int, float] = {}
        for h in range(24):
            hourly_calendar[h] = hour_counts.get(h, 0) / max(total_events, 1)

        # ── Activity→resource mapping (used by simulator) ─────────────
        act_resource_map: dict[str, str | None] = {}
        res_codes = _enc.column_codes(df, res_col) if res_col and res_col in df.columns else None
        if res_codes is not None and act_codes is not None:
            # The most common resource of each activity, the alphabetically
            # first on a tie (what mode() puts first), activities in sorted
            # order: from the counts of (activity, resource) numbers.
            n_res = len(res_codes)
            pairs, events = np.unique(
                act_codes.sorted_codes.astype(np.int64) * n_res + res_codes.sorted_codes, return_counts=True
            )
            act_of = pairs // n_res
            best = np.lexsort((-events, act_of))  # stable: ties stay in resource order
            lead = np.ones(len(best), dtype=bool)
            lead[1:] = act_of[best][1:] != act_of[best][:-1]
            for k in best[lead].tolist():
                act_resource_map[act_codes.sorted_uniques[act_of[k]]] = str(res_codes.sorted_uniques[pairs[k] % n_res])
        elif res_col and res_col in df.columns:
            for act, res in (
                df.groupby(act_col)[res_col]
                # No mode when every event of the activity lacks a resource.
                .agg(lambda x: next(iter(x.mode()), None))
                .items()
            ):
                act_resource_map[act] = str(res) if pd.notna(res) else None
        else:
            for act in activity_durations:
                act_resource_map[act] = None

        # ── Pool capacity = observed concurrency ──────────────────────
        # The simulator holds pool act_resource_map[X] for the duration of
        # each step X. Capacity is the most such steps the log shows at the
        # same time, so the baseline needs no queue the log didn't have.
        if resource_pools:
            step_pool = src_act.map(act_resource_map)
            starts_ns = _epoch_ns(df[ts_col])
            ends_ns = _epoch_ns(next_ts)
            for pool, idx in pd.Series(np.arange(len(df)))[dur_mask].groupby(
                step_pool.to_numpy()[dur_mask]
            ):
                if pool is None or str(pool) not in resource_pools:
                    continue
                rows = idx.to_numpy()
                conc = _max_concurrency(starts_ns[rows], ends_ns[rows])
                resource_pools[str(pool)]["capacity"] = max(1, conc)
                resource_pools[str(pool)]["observed_concurrency"] = conc

        # ── Observed outcome (for calibration and comparison) ─────────
        case_span = plain(case_groups[ts_col].agg(["min", "max"]))
        observed_durations = (case_span["max"] - case_span["min"]).dt.total_seconds()
        observed = _summarise_durations(
            observed_durations.to_list(),
            (case_span["max"].max() - case_span["min"].min()).total_seconds(),
        )

        # ── Start distribution and end chance (path model) ────────────
        first_acts = plain(case_groups[act_col].first())
        last_acts = plain(case_groups[act_col].last())
        start_distribution = (first_acts.value_counts(normalize=True)).to_dict()
        act_totals = src_act.value_counts()
        end_probabilities = (last_acts.value_counts() / act_totals).dropna().to_dict()

        # ── Start / sink activities ───────────────────────────────────
        # First / last activity per case in the stable [case, ts] order
        # (groupby sort=False preserves it). first()/last() ignore NaN but
        # the activity column is non-null here, matching acts[0]/acts[-1].
        start_activities: list[str] = first_acts.tolist()
        sink_activities: list[str] = last_acts.tolist()

        from collections import Counter

        start_counter = Counter(start_activities)
        sink_counter = Counter(sink_activities)
        most_common_start = start_counter.most_common(3)
        most_common_sink = sink_counter.most_common(3)

        return {
            "arrival_distribution": arrival_distribution,
            "activity_durations": activity_durations,
            "edge_durations": edge_durations,
            "gateway_probabilities": gateway_probabilities,
            "resource_pools": resource_pools,
            "hourly_calendar": hourly_calendar,
            "act_resource_map": act_resource_map,
            "start_activities": [a for a, _ in most_common_start],
            "sink_activities": [a for a, _ in most_common_sink],
            "start_distribution": {str(k): float(v) for k, v in start_distribution.items()},
            "end_probabilities": {str(k): float(v) for k, v in end_probabilities.items()},
            "observed": observed,
            "total_cases_observed": _enc.nunique(df, case_col),
        }

    # ------------------------------------------------------------------
    # Simulation
    # ------------------------------------------------------------------

    def simulate(
        self,
        params: dict,
        scenario: dict,
        runs: int = 5,
        max_cases: int = 1000,
    ) -> dict:
        """
        Run `runs` DES replications with the given scenario and compute
        aggregate results alongside a no-scenario baseline.

        scenario fields (all optional):
          arrival_rate_multiplier: float = 1.0
          activity_duration_overrides: {activity: multiplier}
          activity_automation: {activity: True}  # duration → 0
          resource_pool_overrides: {resource: capacity}
          new_resources: [{name, capacity}]
        """
        # Replication i of the scenario and of the baseline share seed i
        # (common random numbers), so the delta measures the scenario and
        # not the luck of the draw.
        scenario_runs = [
            self._single_run(params, scenario, max_cases, seed=i)
            for i in range(runs)
        ]
        baseline_runs = [
            self._single_run(params, {}, max_cases, seed=i)
            for i in range(runs)
        ]
        scenario_summary = _aggregate_runs(scenario_runs)
        baseline_summary = _aggregate_runs(baseline_runs)

        delta = _deltas(scenario_summary, baseline_summary)
        # Spread of the paired per-replication deltas: [lowest, highest].
        per_run = [_deltas(s_run, b_run) for s_run, b_run in zip(scenario_runs, baseline_runs)]
        delta_range = {
            key: [min(d[key] for d in per_run), max(d[key] for d in per_run)]
            for key in delta
        } if per_run else {}

        return {
            "summary": scenario_summary,
            "baseline": baseline_summary,
            "delta": delta,
            "delta_range": delta_range,
            "observed": params.get("observed"),
            "runs": runs,
        }

    # ------------------------------------------------------------------
    # Internal single-run
    # ------------------------------------------------------------------

    def _single_run(
        self,
        params: dict,
        scenario: dict,
        max_cases: int,
        seed: int = 42,
    ) -> dict:
        arrival_dist = params.get("arrival_distribution", {})
        act_durs = params.get("activity_durations", {})
        res_pools = dict(params.get("resource_pools", {}))
        act_res_map = params.get("act_resource_map", {})

        # Apply scenario overrides
        arr_mult = float(scenario.get("arrival_rate_multiplier", 1.0))
        dur_overrides: dict[str, float] = scenario.get(
            "activity_duration_overrides", {}
        )
        automations: dict[str, bool] = scenario.get("activity_automation", {})
        pool_overrides: dict[str, int] = scenario.get(
            "resource_pool_overrides", {}
        )
        new_resources: list[dict] = scenario.get("new_resources", [])

        # Merge resource pool capacities
        effective_pools: dict[str, int] = {}
        for name, info in res_pools.items():
            cap = pool_overrides.get(name, info.get("capacity", 1))
            effective_pools[name] = max(1, int(cap))
        for nr in new_resources:
            effective_pools[nr["name"]] = max(1, int(nr.get("capacity", 1)))

        cases = _draw_cases(
            seed, max_cases, arrival_dist, arr_mult, params, act_durs,
            dur_overrides, automations,
        )

        if _SIMPY:
            return self._run_simpy(cases, effective_pools, act_res_map)
        return self._run_pqueue(cases, effective_pools, act_res_map)

    # ------------------------------------------------------------------
    # Simpy implementation
    # ------------------------------------------------------------------

    def _run_simpy(
        self,
        cases: list[tuple[float, list[tuple[str, float]]]],
        effective_pools: dict[str, int],
        act_res_map: dict,
    ) -> dict:
        env = simpy.Environment()
        sim_resources = {
            name: simpy.Resource(env, capacity=cap)
            for name, cap in effective_pools.items()
        }
        case_durations: list[float] = []
        resource_busy: dict[str, float] = {n: 0.0 for n in effective_pools}
        concurrent_tracker: list[int] = []
        active_cases = [0]
        last_end = [0.0]

        def run_case(steps: list[tuple[str, float]]):
            start = env.now
            active_cases[0] += 1
            concurrent_tracker.append(active_cases[0])
            for act, dur in steps:
                res_name = act_res_map.get(act)
                if res_name and res_name in sim_resources:
                    with sim_resources[res_name].request() as req:
                        yield req
                        resource_busy[res_name] = resource_busy.get(res_name, 0.0) + dur
                        yield env.timeout(dur)
                else:
                    yield env.timeout(dur)
            active_cases[0] -= 1
            case_durations.append(env.now - start)
            last_end[0] = max(last_end[0], env.now)

        def arrival_gen():
            now = 0.0
            for arrival, steps in cases:
                yield env.timeout(arrival - now)
                now = arrival
                env.process(run_case(steps))

        env.process(arrival_gen())
        # Run until every case has finished. The old fixed horizon dropped
        # the cases still running at the cut-off, which hid slow scenarios.
        env.run()
        first = cases[0][0] if cases else 0.0
        return _compile_run_stats(
            case_durations, resource_busy, effective_pools, concurrent_tracker,
            max(last_end[0] - first, 0.0),
        )

    # ------------------------------------------------------------------
    # Pure-Python fallback
    # ------------------------------------------------------------------

    def _run_pqueue(
        self,
        cases: list[tuple[float, list[tuple[str, float]]]],
        effective_pools: dict[str, int],
        act_res_map: dict,
    ) -> dict:
        """Minimal DES without resource contention: every step is a delay."""
        case_durations: list[float] = []
        resource_busy: dict[str, float] = {n: 0.0 for n in effective_pools}
        ends: list[float] = []
        for start_t, steps in cases:
            cur_t = start_t
            for act, dur in steps:
                res_name = act_res_map.get(act)
                if res_name and res_name in effective_pools:
                    resource_busy[res_name] = resource_busy.get(res_name, 0.0) + dur
                cur_t += dur
            case_durations.append(cur_t - start_t)
            ends.append(cur_t)

        # Concurrency from the case intervals.
        events = sorted([(c[0], 1) for c in cases] + [(e, -1) for e in ends],
                        key=lambda x: (x[0], x[1]))
        active, concurrent_tracker = 0, []
        for _, step in events:
            active += step
            concurrent_tracker.append(active)
        first = cases[0][0] if cases else 0.0
        return _compile_run_stats(
            case_durations, resource_busy, effective_pools, concurrent_tracker,
            max((max(ends) if ends else 0.0) - first, 0.0),
        )


# ─── Helpers ─────────────────────────────────────────────────────────────────


def _find_col(df: pd.DataFrame, *candidates: str) -> str | None:
    for c in candidates:
        if c in df.columns:
            return c
    # case-insensitive fallback
    lower = {col.lower(): col for col in df.columns}
    for c in candidates:
        if c.lower() in lower:
            return lower[c.lower()]
    return None


def _epoch_ns(ts: pd.Series) -> np.ndarray:
    """Nanoseconds since the epoch for a UTC timestamp column (0 for NaT)."""
    ns = (ts - pd.Timestamp(0, tz="UTC")) / pd.Timedelta(1, "ns")
    return ns.fillna(0).to_numpy(dtype=np.int64)


def _quantile_picks(values: list[float], k: int) -> list[float]:
    """At most ``k`` values at evenly spaced quantiles of ``values``."""
    if len(values) <= k:
        return [float(v) for v in values]
    arr = np.sort(np.asarray(values, dtype=float))
    return [float(v) for v in arr[np.linspace(0, len(arr) - 1, k).astype(int)]]


def _max_concurrency(starts: np.ndarray, ends: np.ndarray) -> int:
    """Most intervals [start, end) open at the same moment."""
    if len(starts) == 0:
        return 0
    times = np.concatenate([starts, ends])
    steps = np.concatenate([np.ones(len(starts), dtype=np.int64), -np.ones(len(ends), dtype=np.int64)])
    # At equal times close before opening: back-to-back steps don't overlap.
    order = np.lexsort((steps, times))
    return int(np.cumsum(steps[order]).max())


def _summarise_durations(durations: list[float], span_s: float) -> dict:
    """Mean, percentiles and throughput in the same shape as a run summary."""
    if not durations:
        return {"avg_case_duration_s": 0.0, "p50": 0.0, "p90": 0.0, "p95": 0.0,
                "throughput_cases_per_day": 0.0}
    sorted_d = sorted(durations)
    n = len(sorted_d)

    def _pct(p: float) -> float:
        return sorted_d[min(int(p * n), n - 1)]

    return {
        "avg_case_duration_s": _exact.mean(durations),
        "p50": _pct(0.50),
        "p90": _pct(0.90),
        "p95": _pct(0.95),
        "throughput_cases_per_day": n / max(span_s / 86400.0, 1e-9) if span_s > 0 else 0.0,
    }


def _draw_cases(
    seed: int,
    max_cases: int,
    arrival_dist: dict,
    arr_mult: float,
    params: dict,
    act_durs: dict,
    dur_overrides: dict[str, float],
    automations: dict[str, bool],
) -> list[tuple[float, list[tuple[str, float]]]]:
    """Every case's arrival time and (activity, duration) steps, drawn up front.

    Arrivals, paths and durations come from three generators seeded from
    ``seed``, and every step draws a duration even when a scenario
    automates it. A scenario therefore changes what it changes and nothing
    else: the baseline and the scenario see the same cases.
    """
    arrival_rng = random.Random(f"{seed}:arrivals")
    path_rng = random.Random(f"{seed}:paths")
    dur_rng = random.Random(f"{seed}:durations")

    mean_iat = float(arrival_dist.get("mean_inter_arrival_s", 3600.0)) or 3600.0
    iat_samples = arrival_dist.get("samples") or []
    mult = arr_mult if arr_mult > 0 else 1.0

    start_dist = params.get("start_distribution") or {
        a: 1.0 for a in params.get("start_activities", [])
    }
    end_probs = params.get("end_probabilities")
    if end_probs is None:
        # Parameters mined before the path model existed: stop at a sink.
        end_probs = {a: 1.0 for a in params.get("sink_activities", [])}
    gw_probs = params.get("gateway_probabilities", {})
    edge_durs = params.get("edge_durations") or {}

    cases: list[tuple[float, list[tuple[str, float]]]] = []
    t = 0.0
    for _ in range(max_cases):
        if iat_samples:
            iat = arrival_rng.choice(iat_samples)
        else:
            iat = arrival_rng.expovariate(1.0 / max(mean_iat, 0.001))
        t += iat / mult
        path = _sample_path(path_rng, start_dist, gw_probs, end_probs)
        steps = []
        for i, act in enumerate(path):
            nxt = path[i + 1] if i + 1 < len(path) else None
            samples = edge_durs.get(act, {}).get(nxt) if nxt is not None else None
            if nxt is None:
                # The case ends here: no next event, so no duration.
                dur = _sample_duration(dur_rng, act, {}, dur_overrides, automations)
            elif samples:
                dur = _sample_duration(dur_rng, act, {act: {"samples": samples}}, dur_overrides, automations)
            else:
                dur = _sample_duration(dur_rng, act, act_durs, dur_overrides, automations)
            steps.append((act, dur))
        cases.append((t, steps))
    return cases


def _sample_duration(
    rng: random.Random,
    activity: str,
    act_durs: dict,
    dur_overrides: dict[str, float],
    automations: dict[str, bool],
) -> float:
    info = act_durs.get(activity)
    if not info:
        return 0.0
    samples = info.get("samples")
    if samples:
        dur = rng.choice(samples)
    else:
        mean = info.get("mean", 0.0)
        std = info.get("std", 0.0)
        dur = max(0.0, rng.gauss(mean, std)) if std > 0 else mean
    # Draw first, then apply the scenario, so automating a step doesn't
    # shift the random stream for the steps after it.
    if automations.get(activity):
        return 0.0
    multiplier = float(dur_overrides.get(activity, 1.0))
    return max(0.0, dur * multiplier)


def _weighted_choice(rng: random.Random, weights: dict[str, float]) -> str | None:
    total = sum(w for w in weights.values() if w > 0)
    if total <= 0:
        return None
    r = rng.random() * total
    cumul = 0.0
    chosen = None
    for key, w in weights.items():
        if w <= 0:
            continue
        chosen = key
        cumul += w
        if r <= cumul:
            break
    return chosen


def _sample_path(
    rng: random.Random,
    start_dist: dict[str, float],
    gw_probs: dict[str, dict[str, float]],
    end_probs: dict[str, float],
    max_steps: int = 100,
) -> list[str]:
    """Walk the directly-follows chain from a start activity.

    After each activity the case ends with the chance observed in the log
    (how often that activity was the last event), else it moves on in
    proportion to the observed successors.
    """
    current = _weighted_choice(rng, start_dist)
    if current is None:
        return []
    path = [current]
    for _ in range(max_steps):
        if rng.random() < end_probs.get(current, 0.0):
            break
        nxt = _weighted_choice(rng, gw_probs.get(current, {}))
        if nxt is None:
            break
        path.append(nxt)
        current = nxt
    return path


def _deltas(scenario: dict, baseline: dict) -> dict[str, float]:
    def _pct_change(new: float, old: float) -> float:
        if old == 0:
            return 0.0
        return (new - old) / old * 100.0

    return {
        "avg_case_duration_pct": _pct_change(scenario["avg_case_duration_s"], baseline["avg_case_duration_s"]),
        "throughput_pct": _pct_change(scenario["throughput_cases_per_day"], baseline["throughput_cases_per_day"]),
        "p50_pct": _pct_change(scenario["p50"], baseline["p50"]),
        "p90_pct": _pct_change(scenario["p90"], baseline["p90"]),
        "p95_pct": _pct_change(scenario["p95"], baseline["p95"]),
    }


def _compile_run_stats(
    case_durations: list[float],
    resource_busy: dict[str, float],
    effective_pools: dict[str, int],
    concurrent_tracker: list[int],
    makespan: float,
) -> dict:
    """Summarise one replication. ``makespan`` runs from the first arrival to
    the last completion; throughput is the finished cases per day over it."""
    if not case_durations:
        return {
            "avg_case_duration_s": 0.0,
            "p50": 0.0,
            "p90": 0.0,
            "p95": 0.0,
            "throughput_cases_per_day": 0.0,
            "max_concurrent_cases": 0,
            "resource_utilization": {},
        }
    summary = _summarise_durations(case_durations, makespan)

    utilization: dict[str, float] = {}
    for res, busy in resource_busy.items():
        cap = effective_pools.get(res, 1)
        utilization[res] = min(1.0, busy / max(makespan * cap, 0.001))

    return {
        **summary,
        "max_concurrent_cases": max(concurrent_tracker) if concurrent_tracker else 0,
        "resource_utilization": utilization,
    }


def _aggregate_runs(run_stats: list[dict]) -> dict:
    if not run_stats:
        return {
            "avg_case_duration_s": 0.0,
            "p50": 0.0,
            "p90": 0.0,
            "p95": 0.0,
            "throughput_cases_per_day": 0.0,
            "max_concurrent_cases": 0,
            "resource_utilization": {},
        }

    def _mean(key: str) -> float:
        vals = [r[key] for r in run_stats if isinstance(r.get(key), (int, float))]
        return statistics.mean(vals) if vals else 0.0

    # Merge resource utilization dicts
    all_res: set[str] = set()
    for r in run_stats:
        all_res.update(r.get("resource_utilization", {}).keys())

    util_agg: dict[str, float] = {}
    for res in all_res:
        vals = [
            r["resource_utilization"][res]
            for r in run_stats
            if res in r.get("resource_utilization", {})
        ]
        util_agg[res] = statistics.mean(vals) if vals else 0.0

    return {
        "avg_case_duration_s": _mean("avg_case_duration_s"),
        "p50": _mean("p50"),
        "p90": _mean("p90"),
        "p95": _mean("p95"),
        "throughput_cases_per_day": _mean("throughput_cases_per_day"),
        "max_concurrent_cases": int(
            max((r.get("max_concurrent_cases", 0) for r in run_stats), default=0)
        ),
        "resource_utilization": util_agg,
    }
