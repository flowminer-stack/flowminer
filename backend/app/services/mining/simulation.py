"""What-if simulation on real traces, plus the comprehensive process summary."""

import logging
from typing import Optional

import numpy as np
import pandas as pd

from app.services.ingestion import (
    CASE_COL,
    ACTIVITY_COL,
    TIMESTAMP_COL,
    RESOURCE_COL,
    COST_COL,
)
from app.services.rust_accel import (
    discover_performance_dfg as _rs_perf_dfg,
    compute_efg as _rs_efg,
    compute_temporal_profile as _rs_temporal,
    compute_sna as _rs_sna,
    compute_case_overlap as _rs_case_overlap,
    compute_rework as _rs_rework,
    compute_edge_stats as _rs_edge_stats,
)

logger = logging.getLogger(__name__)


MOD_TYPES = ("duration_scale", "remove_activity", "adjust_frequency")

# Resamples used for the interval around the duration change.
_BOOTSTRAP_RESAMPLES = 200


def run_simulation(df: pd.DataFrame, modifications: list[dict], num_traces: int = 500,
                   seed: int = 42) -> dict:
    """
    Run a what-if simulation by replaying the log's own cases.

    Takes the log's cases (a random sample of ``num_traces`` when the log has
    more), applies the modifications to a copy and compares the copy with
    the same cases unmodified. Nothing is generated: there is no Petri net
    playout. Real traces keep their real timing, so a change in duration is
    a change the modification caused.

    The baseline ("original") is the sampled cases, not the full log. With
    the full log as baseline a run with no modifications still reported a
    change, because a sample's mean differs from the log's (A-306).

    An activity's duration here is the time from its event to the next event
    in the case, for both ``duration_scale`` and ``remove_activity`` (A-307).
    The last event of a case has no next event, so it has no duration.

    Args:
        df: Event log as a normalised DataFrame.
        modifications: dicts with keys
            - type: "duration_scale" | "remove_activity" | "adjust_frequency"
            - activity: target activity name
            - value: scale factor (duration_scale), percentage of the cases
              through the activity to keep (adjust_frequency), or ignored.
        num_traces: most cases to replay.
        seed: seed for the case sample and for adjust_frequency.

    Returns:
        dict with keys original, simulated (SimulationStats), improvement,
        log_cases, simulated_cases and sampled.
    """
    base_df, log_cases = _sample_cases(df, num_traces, seed)
    sim_df = _apply_modifications(base_df, modifications, seed)

    original_stats = _compute_sim_stats(base_df)
    simulated_stats = _compute_sim_stats(sim_df)

    orig_dur = original_stats["avg_case_duration"]
    sim_dur = simulated_stats["avg_case_duration"]
    dur_change_pct = ((sim_dur - orig_dur) / orig_dur * 100) if orig_dur > 0 else 0.0
    low, high = _duration_change_interval(base_df, sim_df, seed)

    return {
        "original": original_stats,
        "simulated": simulated_stats,
        "improvement": {
            "avg_duration_change_pct": round(dur_change_pct, 2),
            # 90 % bootstrap interval over the replayed cases.
            "avg_duration_change_pct_low": low,
            "avg_duration_change_pct_high": high,
            "case_count_change": (
                simulated_stats["total_cases"] - original_stats["total_cases"]
            ),
            "activities_removed": [
                m["activity"]
                for m in modifications
                if m["type"] == "remove_activity"
            ],
        },
        "log_cases": log_cases,
        "simulated_cases": original_stats["total_cases"],
        "sampled": original_stats["total_cases"] < log_cases,
    }


def run_monte_carlo(df: pd.DataFrame, modifications: list[dict], num_traces: int = 500,
                    iterations: int = 20, seed: int = 42) -> dict:
    """Repeat the what-if simulation with noise and report percentile bands.

    Each iteration multiplies every duration_scale factor by a normal draw
    (mean 1, sigma 0.08) and, when the log has more than ``num_traces``
    cases, replays a different random sample. The generator is seeded, so
    the same request gives the same bands.

    The band keys used to be read from fields run_simulation never returned,
    so every band was 0 (A-308).
    """
    import statistics

    rng = np.random.default_rng(seed)
    samples: dict[str, list[float]] = {
        "avg_case_duration_seconds": [],
        "avg_duration_change_pct": [],
        "rework_rate": [],
        "variant_count": [],
        "case_count": [],
    }
    for i in range(iterations):
        jittered = []
        for m in modifications:
            mj = dict(m)
            if mj.get("type") == "duration_scale":
                mj["value"] = max(0.0, float(mj["value"]) * float(rng.normal(1.0, 0.08)))
            jittered.append(mj)
        iter_seed = int(rng.integers(0, 2**31 - 1))
        base_df, _ = _sample_cases(df, num_traces, iter_seed)
        sim_df = _apply_modifications(base_df, jittered, iter_seed)
        base = _compute_sim_stats(base_df)
        sim = _compute_sim_stats(sim_df)
        orig_dur = base["avg_case_duration"]
        samples["avg_case_duration_seconds"].append(sim["avg_case_duration"])
        samples["avg_duration_change_pct"].append(
            (sim["avg_case_duration"] - orig_dur) / orig_dur * 100 if orig_dur > 0 else 0.0
        )
        samples["case_count"].append(float(sim["total_cases"]))
        extra = _trace_stats(sim_df)
        samples["rework_rate"].append(extra["rework_rate"])
        samples["variant_count"].append(float(extra["variant_count"]))

    def _band(xs: list[float]) -> dict:
        if not xs:
            return {"mean": 0, "p05": 0, "p50": 0, "p95": 0, "stdev": 0, "n": 0}
        arr = np.asarray(xs, dtype=float)
        return {
            "mean": float(arr.mean()),
            "p05": float(np.percentile(arr, 5)),
            "p50": float(np.percentile(arr, 50)),
            "p95": float(np.percentile(arr, 95)),
            "stdev": float(statistics.stdev(xs)) if len(xs) > 1 else 0.0,
            "n": len(xs),
        }

    return {
        "iterations_attempted": iterations,
        "iterations_succeeded": len(samples["avg_case_duration_seconds"]),
        "bands": {k: _band(v) for k, v in samples.items()},
    }


def _sample_cases(df: pd.DataFrame, num_traces: int, seed: int) -> tuple[pd.DataFrame, int]:
    """The cases to replay, sorted by case and time, with only the columns
    the simulation reads. Returns the frame and the log's case count."""
    case_ids = df[CASE_COL].unique()
    log_cases = int(len(case_ids))
    cols = [CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]
    if log_cases > num_traces:
        rng = np.random.default_rng(seed)
        chosen = rng.choice(case_ids, size=num_traces, replace=False)
        out = df.loc[df[CASE_COL].isin(chosen), cols].copy()
    else:
        out = df[cols].copy()
    out[TIMESTAMP_COL] = pd.to_datetime(out[TIMESTAMP_COL], utc=True)
    out = out.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable").reset_index(drop=True)
    return out, log_cases


def _apply_modifications(base_df: pd.DataFrame, modifications: list[dict], seed: int) -> pd.DataFrame:
    sim_df = base_df
    for mod in modifications:
        mod_type = mod["type"]
        activity = mod["activity"]
        value = float(mod["value"])
        if mod_type not in MOD_TYPES:
            raise ValueError(f"Unknown modification type: {mod_type}")

        if mod_type == "duration_scale":
            if value < 0:
                raise ValueError("duration_scale needs a factor of 0 or more")
            sim_df = _apply_duration_scale(sim_df, activity, value)
        elif mod_type == "remove_activity":
            sim_df = _apply_remove_activity(sim_df, activity)
        elif mod_type == "adjust_frequency":
            # Keep value % of the cases that go through this activity; cases
            # that don't use it are always kept.
            cases_with = sim_df.loc[sim_df[ACTIVITY_COL] == activity, CASE_COL].unique()
            if len(cases_with) == 0:
                continue
            share = min(max(value, 0.0), 100.0) / 100.0
            keep_count = int(round(len(cases_with) * share))
            rng = np.random.default_rng(seed)
            keep = set(rng.choice(cases_with, size=keep_count, replace=False)) if keep_count else set()
            drop = set(cases_with) - keep
            sim_df = sim_df[~sim_df[CASE_COL].isin(drop)]
    return sim_df


def _case_durations(df: pd.DataFrame) -> pd.Series:
    ts = df.groupby(CASE_COL, sort=False)[TIMESTAMP_COL]
    return (ts.max() - ts.min()).dt.total_seconds()


def _duration_change_interval(base_df: pd.DataFrame, sim_df: pd.DataFrame,
                              seed: int) -> tuple[float, float]:
    """90 % bootstrap interval for the change in mean case duration.

    Resamples the replayed cases and pairs each case with its own simulated
    duration, so a run that changes nothing has an interval of exactly 0.
    A case that adjust_frequency dropped counts in the baseline mean only.
    """
    base = _case_durations(base_df)
    if base.empty:
        return 0.0, 0.0
    sim = _case_durations(sim_df).reindex(base.index).to_numpy(dtype=float)
    base_arr = base.to_numpy(dtype=float)
    n = len(base_arr)
    rng = np.random.default_rng(seed + 1)
    idx = rng.integers(0, n, size=(_BOOTSTRAP_RESAMPLES, n))
    base_means = base_arr[idx].mean(axis=1)
    sim_vals = sim[idx]
    counts = np.sum(~np.isnan(sim_vals), axis=1)
    sim_means = np.where(counts > 0, np.nansum(sim_vals, axis=1) / np.maximum(counts, 1), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        pct = np.where(base_means > 0, (sim_means - base_means) / base_means * 100, 0.0)
    return round(float(np.percentile(pct, 5)), 2), round(float(np.percentile(pct, 95)), 2)


def _trace_stats(df: pd.DataFrame) -> dict:
    """Rework rate (share of cases that repeat an activity) and variant count."""
    if df.empty:
        return {"rework_rate": 0.0, "variant_count": 0}
    per_case = df.groupby(CASE_COL, sort=False)[ACTIVITY_COL]
    repeats = per_case.size() > per_case.nunique()
    variants = per_case.agg(tuple).nunique()
    return {"rework_rate": float(repeats.mean()), "variant_count": int(variants)}


def _compute_sim_stats(df: pd.DataFrame) -> dict:
    """
    Compute summary statistics for simulation comparison.

    Returns a dict compatible with the SimulationStats schema. An activity's
    ``avg_duration`` is the mean time from its events to the next event in
    the case, the same definition the modifications use.
    """
    if df.empty:
        return {
            "total_cases": 0,
            "total_events": 0,
            "avg_case_duration": 0.0,
            "median_case_duration": 0.0,
            "avg_events_per_case": 0.0,
            "activities": [],
        }

    durations = _case_durations(df)
    gaps = _gaps_after_seconds(df)
    freq = df[ACTIVITY_COL].value_counts()
    mean_gap = gaps.groupby(df[ACTIVITY_COL]).mean()
    activity_stats = [
        {
            "name": str(act),
            "frequency": int(n),
            "avg_duration": float(mean_gap.get(act)) if pd.notna(mean_gap.get(act)) else 0.0,
        }
        for act, n in freq.items()
    ]

    return {
        "total_cases": int(df[CASE_COL].nunique()),
        "total_events": int(len(df)),
        "avg_case_duration": float(durations.mean()) if len(durations) > 0 else 0.0,
        "median_case_duration": float(durations.median()) if len(durations) > 0 else 0.0,
        "avg_events_per_case": float(df.groupby(CASE_COL).size().mean()) if len(df) > 0 else 0.0,
        "activities": sorted(activity_stats, key=lambda x: x["frequency"], reverse=True),
    }


def _gaps_after_seconds(df: pd.DataFrame) -> pd.Series:
    """Seconds from each event to the next event of its case (NaN for the
    last event). ``df`` must be sorted by case and time."""
    nxt = df.groupby(CASE_COL, sort=False)[TIMESTAMP_COL].shift(-1)
    return (nxt - df[TIMESTAMP_COL]).dt.total_seconds()


def _shift_following_events(df: pd.DataFrame, delta_ns: np.ndarray) -> pd.DataFrame:
    """Add ``delta_ns[i]`` to the gap after event i: every later event of the
    same case moves by the sum of the deltas before it."""
    delta = pd.Series(delta_ns, index=df.index)
    before = delta.groupby(df[CASE_COL], sort=False).cumsum() - delta
    out = df.copy()
    out[TIMESTAMP_COL] = out[TIMESTAMP_COL] + pd.to_timedelta(before.to_numpy(), unit="ns")
    return out


def _apply_duration_scale(df: pd.DataFrame, activity: str, scale_factor: float
) -> pd.DataFrame:
    """
    Scale the time from each ``activity`` event to the next event in its case.

    Later events of the case move by the change, so the rest of the timeline
    keeps its gaps. ``df`` must be sorted by case and time.
    """
    gap_ns = _gaps_after_ns(df)
    is_target = (df[ACTIVITY_COL] == activity).to_numpy()
    delta = np.where(is_target, np.rint(gap_ns * (scale_factor - 1.0)), 0.0).astype(np.int64)
    return _shift_following_events(df, delta)


def _apply_remove_activity(df: pd.DataFrame, activity: str
) -> pd.DataFrame:
    """Remove every event of ``activity`` and the time it takes.

    An activity takes the time from its event to the next one, as in
    ``_apply_duration_scale``, so removing it is the same as scaling it to 0
    and then dropping its events. When the activity ends a case, nothing
    follows it, and the case now ends at the event before it.
    """
    out = _apply_duration_scale(df, activity, 0.0)
    return out[out[ACTIVITY_COL] != activity]


def _gaps_after_ns(df: pd.DataFrame) -> np.ndarray:
    """Nanoseconds from each event to the next one in its case, 0 for the last."""
    nxt = df.groupby(CASE_COL, sort=False)[TIMESTAMP_COL].shift(-1)
    gap = (nxt - df[TIMESTAMP_COL]) / pd.Timedelta(1, "ns")
    return np.nan_to_num(gap.to_numpy(dtype=float), nan=0.0)


def generate_summary(engine, df: pd.DataFrame) -> dict:
    """
    Generate a comprehensive process summary by running DFG discovery,
    variant analysis (top 10), bottleneck analysis, and statistics.

    Returns:
        dict compatible with the ProcessSummary schema, containing:
        - statistics: ProcessStatistics dict
        - top_variants: list of up to 10 Variant dicts
        - bottlenecks: list of Bottleneck dicts (only those flagged as bottlenecks)
        - process_map: DiscoveryResponse dict (DFG)
    """
    try:
        # Run all analyses
        statistics = engine.compute_statistics(df)
        discovery_result = engine.run_discovery(df, algorithm="dfg")
        variant_result = engine.run_variant_analysis(df)
        bottleneck_result = engine.run_bottleneck_analysis(df)

        # Extract top 10 variants
        top_variants = variant_result.get("variants", [])[:10]

        # Extract only activities classified as bottlenecks
        all_bottlenecks = bottleneck_result.get("bottlenecks", [])
        active_bottlenecks = [
            b for b in all_bottlenecks if b.get("is_bottleneck", False)
        ]

        return {
            "statistics": statistics,
            "top_variants": top_variants,
            "bottlenecks": active_bottlenecks,
            "process_map": discovery_result,
        }

    except Exception as e:
        logger.error(f"Error generating process summary: {e}", exc_info=True)
        raise
