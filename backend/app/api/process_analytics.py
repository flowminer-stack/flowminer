"""Competitive-parity analytics endpoints.

Routes that back the Wave 2/3 UX features from the competitor audit.
Kept in a separate file so the main mining router stays reviewable.

Every handler runs its pandas work in the thread pool and caches the result
in the shared mining result cache (``_cached_compute``), so one slow request
doesn't stall the event loop and a revisit doesn't recompute (A-001, A-018).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable
from uuid import UUID

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_active_user
from app.api._mining_deps import (
    _assert_event_log_access,
    _get_cached,
    _load_event_log_and_df,
    _run_in_thread,
    _set_cached,
)
from app.database import get_db
from app.models import User
from app.services.ingestion import (
    ACTIVITY_COL,
    CASE_COL,
    COST_COL,
    RESOURCE_COL,
    TIMESTAMP_COL,
)
from app.services.transition_cache import get_transitions

logger = logging.getLogger(__name__)
router = APIRouter()


async def _cached_compute(
    event_log_id: UUID,
    kind: str,
    params: dict | None,
    db: AsyncSession,
    user: User,
    compute: Callable[..., dict],
    *args: Any,
) -> dict:
    """Serve an analysis from the result cache, or compute it off the event loop.

    Uses the mining router's cache: the key is the log id, ``kind``, the
    request parameters and the caller's role, and every entry for a log is
    dropped when its file or column mapping changes. ``compute(df, *args)``
    runs in the thread pool and must return a JSON-serialisable dict.
    Callers must not mutate the returned dict: on a hit it is the cached
    object itself.
    """
    await _assert_event_log_access(event_log_id, db, user)
    cached = _get_cached(event_log_id, kind, params)
    if cached is not None:
        return cached
    _event_log, df = await _load_event_log_and_df(event_log_id, db, user)
    result = await _run_in_thread(compute, df, *args)
    _set_cached(event_log_id, kind, result, params)
    return result


def _add_dwell(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``_dwell`` (seconds to the next event in the same case) and
    ``_next_act``. Both are NaN on a case's last event.

    Uses the Rust transition cache when available, which avoids the
    sort+copy+shift pattern (about 1.3x the log in temporary memory). Either
    path returns a new frame and leaves the caller's frame untouched.
    """
    _t = get_transitions(df)
    if _t is not None:
        dwell = _t.duration_secs.astype(np.float64, copy=True)
        dwell[_t.is_last] = np.nan
        next_act = pd.Categorical.from_codes(
            _t.next_act_code.clip(0), categories=_t.act_labels,
        ).astype(object)
        next_act[_t.is_last] = np.nan
        out = df.copy(deep=False)  # new columns land on the copy only
        out["_dwell"] = dwell
        out["_next_act"] = next_act
        return out
    # Fallback: pandas copy+shift
    sdf = df.sort_values([CASE_COL, TIMESTAMP_COL]).copy()
    sdf["_next_ts"] = sdf.groupby(CASE_COL)[TIMESTAMP_COL].shift(-1)
    sdf["_dwell"] = (sdf["_next_ts"] - sdf[TIMESTAMP_COL]).dt.total_seconds()
    sdf["_next_act"] = sdf.groupby(CASE_COL)[ACTIVITY_COL].shift(-1)
    return sdf


def _case_traces(df: pd.DataFrame) -> pd.Series:
    """Each case's activities in timestamp order (ties keep the loader's
    order), as a tuple, indexed by case id."""
    if df.empty:
        return pd.Series([], dtype=object, index=pd.Index([], name=CASE_COL))
    ordered = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    cases = ordered[CASE_COL].to_numpy()
    acts = ordered[ACTIVITY_COL].to_numpy(dtype=object)
    starts = np.flatnonzero(np.r_[True, cases[1:] != cases[:-1]])
    pieces = np.split(acts, starts[1:])
    return pd.Series(
        [tuple(p) for p in pieces], index=pd.Index(cases[starts], name=CASE_COL), dtype=object,
    )


def _none_if_nan(value: Any) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


# ─── 1. What-if bottleneck sensitivity slider (Minit / IBM) ───────────────


class WhatIfBottleneckRequest(BaseModel):
    event_log_id: UUID
    activity: str
    # 0–100: how much faster we assume this activity becomes
    speedup_pct: float = Field(..., ge=0, le=100)
    # Time between visits is not a saving. Left at 0 unless asked for.
    include_return_visits: bool = False


class WhatIfBottleneckResponse(BaseModel):
    original_case_avg_seconds: float
    new_case_avg_seconds: float
    saving_per_case_seconds: float
    total_saving_seconds: float
    pct_improvement: float
    # Activity-level detail so the frontend can show what's actually
    # happening instead of just two near-identical global numbers.
    activity_avg_dwell_seconds: float = Field(
        description="Mean time from this activity to the next event in the case "
        "(waiting plus work). Occurrences that end a case are left out.",
    )
    activity_new_dwell_seconds: float
    activity_occurrences: int
    cases_affected: int
    cases_total: int
    return_visit: bool = Field(
        default=False,
        description="True when cases reach this activity after they had ended (time between visits). "
        "The savings are 0 then, unless include_return_visits was set.",
    )
    step_role: str = Field(
        default="work",
        description="The activity's step role. The savings are 0 for return, routine and transfer steps "
        "unless include_return_visits was set.",
    )
    note: str | None = None


def _whatif(df: pd.DataFrame, activity: str, speedup_pct: float, include_return_visits: bool = False) -> dict:
    from app.services.bottleneck import gaps_before
    from app.services.evidence_rules import (
        ENDING_NOTE, RETURN_VISIT_NOTE, ROUTINE_WAIT_NOTE, TRANSFER_NOTE, step_role_sets,
    )

    if df.empty:
        raise HTTPException(status_code=400, detail="Event log is empty")

    # Per-case duration
    case_times = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
    case_times["_dur"] = (case_times["max"] - case_times["min"]).dt.total_seconds()
    orig_avg = float(case_times["_dur"].mean())

    # The activity's time is the gap from the previous event in the case to
    # it, the same measure the Bottlenecks page ranks by (A-202), so the
    # slider speeds up the number the page shows. Occurrences that start a
    # case have no gap and are left out of the average (as A-502 did for
    # case-ending events under the old gap-after measure).
    act_rows = df[df[ACTIVITY_COL] == activity]
    if act_rows.empty:
        raise HTTPException(
            status_code=404,
            detail=f"Activity '{activity}' not found in the event log",
        )

    gaps = gaps_before(df, activity)
    activity_avg_dwell = float(gaps.mean()) if len(gaps) else 0.0
    cases_total = int(len(case_times))

    dwell_per_case = gaps.groupby(level=0).sum().reindex(case_times.index, fill_value=0)
    contrib_avg = float(dwell_per_case.mean())
    saving_per_case = contrib_avg * (speedup_pct / 100.0)
    # The wait before a return visit, a scheduled step or a move between
    # units (the log's step roles) is not a queue, so speeding it up saves
    # nothing unless asked for.
    role = step_role_sets(df).role(activity)
    is_return = role == "return"
    if role != "work" and not include_return_visits:
        saving_per_case = 0.0
    note = {
        "return": RETURN_VISIT_NOTE, "routine": ROUTINE_WAIT_NOTE, "transfer": TRANSFER_NOTE, "end": ENDING_NOTE,
    }.get(role)

    return WhatIfBottleneckResponse(
        original_case_avg_seconds=orig_avg,
        new_case_avg_seconds=max(0.0, orig_avg - saving_per_case),
        saving_per_case_seconds=saving_per_case,
        total_saving_seconds=saving_per_case * cases_total,
        pct_improvement=(saving_per_case / orig_avg * 100) if orig_avg > 0 else 0,
        activity_avg_dwell_seconds=activity_avg_dwell,
        activity_new_dwell_seconds=activity_avg_dwell * (1.0 - speedup_pct / 100.0),
        activity_occurrences=int(len(act_rows)),
        cases_affected=int(act_rows[CASE_COL].nunique()),
        cases_total=cases_total,
        return_visit=is_return,
        step_role=role,
        note=note,
    ).model_dump()


@router.post("/whatif-bottleneck", response_model=WhatIfBottleneckResponse)
async def whatif_bottleneck(
    body: WhatIfBottleneckRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Simulate cycle-time impact of speeding up one activity.

    Computes current avg case duration, subtracts the share of time
    that activity contributes (the gaps from the previous event to each
    occurrence, summed per case), and scales that contribution down by
    ``speedup_pct``. Returns the projected new avg and the saved time per
    case / across the log.
    """
    params = {"activity": body.activity, "speedup_pct": body.speedup_pct}
    if body.include_return_visits:
        params["include_return_visits"] = True
    return await _cached_compute(
        body.event_log_id, "competitive_whatif_v3", params, db, current_user,
        _whatif, body.activity, body.speedup_pct, body.include_return_visits,
    )


# ─── 2. Automation candidates scorer (IBM / UiPath) ──────────────────────
#
# Savings are priced on work time only (A-503). The gap from one event to
# the next is mostly queue time: a patient waiting for release, an invoice
# sitting in an inbox. Pricing that gap as labour turned a 5-day wait into
# 120 hours of "manual work". Work time comes from the log when it records
# it (a start timestamp column, or start/complete lifecycle events).
# Otherwise the caller says how many minutes of hands-on work one run takes,
# and until then nothing is priced.

# Column names that carry an event's start time. discovery.discover_split_miner
# reads the same two.
_START_TS_COLS = ("start_timestamp", "time:start")
_LIFECYCLE_COL = "lifecycle:transition"


def _measured_work(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, str]:
    """Work time the log records, per row.

    Returns ``(work_seconds, is_run, source)``. ``work_seconds`` is NaN where
    nothing is measured. ``is_run`` marks the rows that count as one run of
    an activity: every row, or only the ``complete`` events when the log has
    start/complete lifecycle pairs (otherwise each run would count twice).
    ``source`` is ``start_timestamps``, ``lifecycle`` or ``none``.
    """
    n = len(df)
    for col in _START_TS_COLS:
        if col in df.columns:
            start = pd.to_datetime(df[col], utc=True, errors="coerce")
            work = (df[TIMESTAMP_COL] - start).dt.total_seconds()
            work = work.where(work >= 0)
            if work.notna().any():
                return work.to_numpy(dtype=np.float64), np.ones(n, dtype=bool), "start_timestamps"

    if _LIFECYCLE_COL in df.columns:
        lc = df[_LIFECYCLE_COL].astype(str).str.strip().str.lower().to_numpy()
        is_start = lc == "start"
        is_complete = lc == "complete"
        if is_start.any() and is_complete.any():
            pos = np.flatnonzero(is_start | is_complete)
            ts = df[TIMESTAMP_COL]
            if ts.dt.tz is not None:
                ts = ts.dt.tz_convert("UTC").dt.tz_localize(None)
            sub = pd.DataFrame({
                "case": df[CASE_COL].to_numpy()[pos],
                "act": df[ACTIVITY_COL].to_numpy()[pos],
                "ts": ts.to_numpy()[pos],
                "start": is_start[pos],
                "pos": pos,
            }).sort_values("ts", kind="stable")
            # The k-th start of an activity in a case pairs with its k-th complete.
            sub["k"] = sub.groupby(["case", "act", "start"]).cumcount()
            starts = sub[sub["start"]].set_index(["case", "act", "k"])["ts"]
            comps = sub[~sub["start"]]
            start_ts = starts.reindex(pd.MultiIndex.from_frame(comps[["case", "act", "k"]]))
            secs = (comps["ts"].to_numpy() - start_ts.to_numpy()) / np.timedelta64(1, "s")
            secs = np.where(secs >= 0, secs, np.nan)
            work = np.full(n, np.nan)
            work[comps["pos"].to_numpy()] = secs
            return work, is_complete, "lifecycle"

    return np.full(n, np.nan), np.ones(n, dtype=bool), "none"


def _compute_readiness_score(
    freq: int,
    avg_dur: float | None,
    total_time: float,
    all_freqs: "pd.Series",
    all_durs: "pd.Series",
    rework_rates: "dict[str, float]",
    case_count: int,
    total_cases: int,
    variant_breadth: int,
    strategic_weight: float = 1.0,
    activity: str | None = None,
) -> float:
    """Return a 0–100 automation-readiness score.

    Weighted signal mix (weights sum to 1.0):
      - volume percentile          0.30  share of activities that run less often
      - duration vs median         0.25  1.0 up to 2x the median gap to the next
                                         event, then falls to 0 at 10x
      - rework rate (inverted)     0.25  0 % rework scores 1, 50 %+ scores 0
      - case coverage (inverted)   0.15  ``variant_breadth`` is the number of
                                         cases that contain the activity, over
                                         ``total_cases``
      - strategic weight           0.05  optional caller-supplied 0–2 multiplier

    ``rework_rates`` maps activity to rework rate in percent. The rate used
    is the one for ``activity``; a one-entry dict is read as the rate for the
    scored activity. All sub-scores are clamped to [0, 1]; the result is
    scaled to [0, 100] and rounded to 1 decimal place.
    """
    total = max(len(all_freqs), 1)

    # 1. Volume percentile: share of activities that run less often.
    vol_percentile = float((all_freqs < freq).sum()) / total  # 0..1

    # 2. Duration score. At or below 2x the median scores 1; longer steps
    #    decay (they may be too complex or variable to automate cheaply).
    #    An activity that only ends cases has no gap and is not penalised.
    median_dur = float(all_durs.median()) if len(all_durs.dropna()) > 0 else None
    if avg_dur is None or pd.isna(avg_dur) or not median_dur:
        dur_score = 1.0
    else:
        dur_ratio = avg_dur / median_dur
        dur_score = 1.0 if dur_ratio <= 2.0 else max(0.0, 1.0 - (dur_ratio - 2.0) / 8.0)

    # 3. Rework rate (inverted): 0 % → 1.0, 50 %+ → 0. Missing → 0 % rework.
    if activity is not None:
        rwork = float(rework_rates.get(activity, 0.0))
    elif len(rework_rates) == 1:
        rwork = float(next(iter(rework_rates.values())))
    else:
        rwork = 0.0
    rework_score = max(0.0, 1.0 - rwork / 50.0)

    # 4. Case coverage (inverted): an activity in most cases sits on many
    #    paths and is harder to automate in one go.
    if total_cases > 0:
        breadth_score = max(0.0, 1.0 - variant_breadth / total_cases)
    else:
        breadth_score = 1.0

    # 5. Strategic weight: caller-supplied 0–2 multiplier, mapped to 0–1.
    strat_score = min(1.0, max(0.0, strategic_weight / 2.0))

    raw = (
        0.30 * vol_percentile
        + 0.25 * dur_score
        + 0.25 * rework_score
        + 0.15 * breadth_score
        + 0.05 * strat_score
    )
    return round(min(100.0, max(0.0, raw * 100)), 1)


class AutomationCandidate(BaseModel):
    activity: str
    frequency: int = Field(description="Runs: every occurrence of the activity "
                           "(completed instances when the log has start/complete events).")
    cases: int = Field(0, description="Cases that contain the activity.")
    work_time_basis: str | None = Field(
        None, description="'measured' (from the log), 'assumed' (minutes_per_run) or "
        "null when the work time is unknown and nothing is priced.",
    )
    measured_runs: int = Field(0, description="Runs with a measured work time.")
    work_seconds_per_run: float | None = Field(
        None, description="Hands-on time per run used for pricing.",
    )
    total_work_seconds: float | None = Field(
        None, description="work_seconds_per_run x frequency.",
    )
    avg_gap_to_next_seconds: float | None = Field(
        None, description="Mean time from this activity to the next event in the case. "
        "Mostly waiting, so it is never priced. Null when the activity only ends cases.",
    )
    score: float = Field(description="Ranking key: total_work_seconds, or runs when the "
                         "work time is unknown.")
    estimated_hours_saved: float | None = None
    estimated_cost_saved: float | None = None
    readiness_score: float = 0.0


class AutomationCandidatesResponse(BaseModel):
    candidates: list[AutomationCandidate]
    hourly_cost_used: float
    automation_rate_used: float
    minutes_per_run_used: float | None = None
    work_time_source: str = Field(
        description="'start_timestamps', 'lifecycle' or 'none' (the log records "
        "one timestamp per event, so it has no work time).",
    )
    total_cases: int
    log_start: str | None = None
    log_end: str | None = None
    log_span_days: float = 0.0
    assumptions: list[str]


def _automation_base(df: pd.DataFrame) -> dict:
    """Per-activity runs, work time, gaps and readiness. Independent of the
    price inputs, so it's cached once per log."""
    if df.empty:
        return {"activities": [], "work_time_source": "none", "total_cases": 0,
                "log_start": None, "log_end": None, "log_span_days": 0.0}

    work, is_run, source = _measured_work(df)
    dwell_df = _add_dwell(df)
    runs = pd.DataFrame({
        "act": df[ACTIVITY_COL].to_numpy(),
        "case": df[CASE_COL].to_numpy(),
        "work": work,
    })[is_run]
    # _add_dwell may reorder rows (pandas path), so align the gap by index.
    gap = dwell_df["_dwell"].reindex(df.index).to_numpy(dtype=np.float64)[is_run]
    runs["gap"] = gap

    per_act = runs.groupby("act").agg(
        frequency=("act", "size"),
        cases=("case", "nunique"),
        measured_runs=("work", "count"),
        avg_work=("work", "mean"),
        avg_gap=("gap", "mean"),
    )
    # Rework: share of the cases containing the activity that run it twice or more.
    per_case = runs.groupby(["act", "case"]).size()
    rework_cases = (per_case > 1).groupby(level="act").sum()
    rework_rates = (rework_cases / per_act["cases"] * 100).fillna(0.0).to_dict()

    total_cases = int(df[CASE_COL].nunique())
    all_freqs = per_act["frequency"]
    all_durs = per_act["avg_gap"]
    activities = []
    for act, row in per_act.iterrows():
        avg_gap = _none_if_nan(row["avg_gap"])
        activities.append({
            "activity": str(act),
            "frequency": int(row["frequency"]),
            "cases": int(row["cases"]),
            "measured_runs": int(row["measured_runs"]),
            "avg_work_seconds": _none_if_nan(row["avg_work"]),
            "avg_gap_to_next_seconds": avg_gap,
            "readiness_score": _compute_readiness_score(
                freq=int(row["frequency"]),
                avg_dur=avg_gap,
                total_time=0.0,
                all_freqs=all_freqs,
                all_durs=all_durs,
                rework_rates=rework_rates,
                case_count=int(row["cases"]),
                total_cases=total_cases,
                variant_breadth=int(row["cases"]),
                activity=act,
            ),
        })

    start, end = df[TIMESTAMP_COL].min(), df[TIMESTAMP_COL].max()
    return {
        "activities": activities,
        "work_time_source": source,
        "total_cases": total_cases,
        "log_start": start.isoformat() if pd.notna(start) else None,
        "log_end": end.isoformat() if pd.notna(end) else None,
        "log_span_days": float((end - start).total_seconds() / 86400) if pd.notna(start) else 0.0,
    }


def _price_candidates(
    base: dict, hourly_cost: float, automation_rate: float, minutes_per_run: float | None,
) -> dict:
    """Rank the activities and price their work time with the caller's inputs."""
    candidates = []
    for a in base["activities"]:
        if a["avg_work_seconds"] is not None:
            per_run, basis = a["avg_work_seconds"], "measured"
        elif minutes_per_run is not None:
            per_run, basis = minutes_per_run * 60.0, "assumed"
        else:
            per_run, basis = None, None
        total = per_run * a["frequency"] if per_run is not None else None
        hours = total / 3600.0 * automation_rate if total is not None else None
        candidates.append({
            "activity": a["activity"],
            "frequency": a["frequency"],
            "cases": a["cases"],
            "work_time_basis": basis,
            "measured_runs": a["measured_runs"],
            "work_seconds_per_run": per_run,
            "total_work_seconds": total,
            "avg_gap_to_next_seconds": a["avg_gap_to_next_seconds"],
            "score": float(total if total is not None else a["frequency"]),
            "estimated_hours_saved": hours,
            "estimated_cost_saved": hours * hourly_cost if hours is not None else None,
            "readiness_score": a["readiness_score"],
        })
    # Priced activities first, by work time; the rest by runs.
    candidates.sort(key=lambda c: (c["total_work_seconds"] is None, -c["score"], c["activity"]))

    source = base["work_time_source"]
    assumptions: list[str] = []
    if source == "start_timestamps":
        assumptions.append("Work time per run is the time from each event's start "
                           "timestamp to its completion timestamp.")
    elif source == "lifecycle":
        assumptions.append("Work time per run is the time from each 'start' event to "
                           "its matching 'complete' event.")
    else:
        assumptions.append("The log records one timestamp per event, so it does not "
                           "show how long anyone worked on a step. The time between "
                           "events is mostly waiting and is not priced.")
    if minutes_per_run is not None:
        assumptions.append(f"Runs without a measured work time take {minutes_per_run:g} "
                           "minutes of hands-on work each (your input).")
    elif source == "none":
        assumptions.append("Enter the hands-on minutes per run to estimate savings.")
    assumptions.append(f"Savings = runs x work time per run x automatable share "
                       f"({automation_rate:.0%}) x hourly cost ({hourly_cost:g} per hour).")
    if base["total_cases"]:
        assumptions.append(f"Totals cover the whole log ({base['total_cases']:,} cases over "
                           f"{base['log_span_days']:.0f} days), not one year.")

    return {
        "candidates": candidates[:20],
        "hourly_cost_used": hourly_cost,
        "automation_rate_used": automation_rate,
        "minutes_per_run_used": minutes_per_run,
        "work_time_source": source,
        "total_cases": base["total_cases"],
        "log_start": base["log_start"],
        "log_end": base["log_end"],
        "log_span_days": base["log_span_days"],
        "assumptions": assumptions,
    }


@router.get("/automation-candidates/{event_log_id}", response_model=AutomationCandidatesResponse)
async def automation_candidates(
    event_log_id: UUID,
    hourly_cost: float = Query(50.0, ge=0, description="Loaded hourly cost per resource in your currency"),
    automation_rate: float = Query(0.7, ge=0, le=1, description="Fraction of the work that can be automated (0–1)"),
    minutes_per_run: float | None = Query(
        None, ge=0, le=60 * 24,
        description="Hands-on minutes one run takes, for activities whose work time the log doesn't record",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Rank activities by the work time automation could take over.

    hours saved = runs x work time per run x ``automation_rate``, and
    cost saved = hours saved x ``hourly_cost``. Work time is measured from
    the log when it has start timestamps or start/complete events, and is
    ``minutes_per_run`` otherwise. Without either, candidates are ranked by
    runs and the savings fields are null. The time between events is
    reported as ``avg_gap_to_next_seconds`` and never priced.

    Returns the top 20 candidates, each with a ``readiness_score`` (0–100,
    see ``_compute_readiness_score``), plus the inputs and ``assumptions``
    behind the numbers.
    """
    base = await _cached_compute(
        event_log_id, "competitive_automation", None, db, current_user, _automation_base,
    )
    return _price_candidates(base, hourly_cost, automation_rate, minutes_per_run)


# ─── 3. Variant evolution over time (Minit) ──────────────────────────────


class VariantEvolutionBucket(BaseModel):
    period: str
    total_cases: int
    top_variants: list[dict]  # [{rank, signature, case_count}]


class VariantEvolutionResponse(BaseModel):
    buckets: list[VariantEvolutionBucket]
    granularity: str


def _variant_evolution(df: pd.DataFrame, granularity: str) -> dict:
    if df.empty:
        return {"buckets": [], "granularity": granularity}

    case_start = df.groupby(CASE_COL)[TIMESTAMP_COL].min()
    case_seq = _case_traces(df)
    # Periods are UTC calendar periods, like the timestamps.
    periods = case_start.dt.tz_convert(None) if case_start.dt.tz is not None else case_start
    periods = periods.dt.to_period({"day": "D", "week": "W", "month": "M", "quarter": "Q"}[granularity])

    out: list[dict] = []
    for period, case_ids in case_start.groupby(periods).groups.items():
        counts = case_seq.reindex(case_ids).value_counts().head(5)
        top = [
            {
                "rank": i + 1,
                "signature": " → ".join(seq[:8]) + (" …" if len(seq) > 8 else ""),
                "case_count": int(cnt),
            }
            for i, (seq, cnt) in enumerate(counts.items())
        ]
        out.append({"period": str(period), "total_cases": len(case_ids), "top_variants": top})
    return {"buckets": out, "granularity": granularity}


@router.get("/variant-evolution/{event_log_id}", response_model=VariantEvolutionResponse)
async def variant_evolution(
    event_log_id: UUID,
    granularity: str = Query("month", pattern="^(day|week|month|quarter)$"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Bucket cases by their start time and show how the top-5 variant
    mix shifts over time — the core Minit 'variant evolution' view."""
    return await _cached_compute(
        event_log_id, "competitive_variant_evolution", {"granularity": granularity},
        db, current_user, _variant_evolution, granularity,
    )


# ─── 4. Attribute histogram for filter popover (Apromore) ────────────────


class AttributeHistogramResponse(BaseModel):
    attribute: str
    buckets: list[dict]  # [{label, count}]
    min: float | None = None
    max: float | None = None
    is_numeric: bool


def _attribute_histogram(df: pd.DataFrame, attribute: str, bins: int) -> dict:
    if attribute not in df.columns:
        raise HTTPException(status_code=404, detail=f"Attribute '{attribute}' not found")

    series = df[attribute].dropna()
    if pd.api.types.is_numeric_dtype(series):
        counts, edges = np.histogram(series.astype(float), bins=bins)
        buckets = [
            {
                "label": f"{edges[i]:.2f}–{edges[i+1]:.2f}",
                "count": int(counts[i]),
                "min": float(edges[i]),
                "max": float(edges[i + 1]),
            }
            for i in range(len(counts))
        ]
        return {
            "attribute": attribute,
            "buckets": buckets,
            "min": float(series.min()) if len(series) else None,
            "max": float(series.max()) if len(series) else None,
            "is_numeric": True,
        }

    counts = series.value_counts().head(bins)
    buckets = [
        {"label": str(v), "count": int(c), "min": None, "max": None}
        for v, c in counts.items()
    ]
    return {"attribute": attribute, "buckets": buckets, "min": None, "max": None, "is_numeric": False}


@router.get("/attribute-histogram/{event_log_id}", response_model=AttributeHistogramResponse)
async def attribute_histogram(
    event_log_id: UUID,
    attribute: str = Query(..., description="Column name to histogram"),
    bins: int = Query(15, ge=2, le=60),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Return a histogram of an attribute's distribution.

    Used by the Apromore-style filter popover that lets users drag-range
    over a mini histogram to filter cases by numeric attribute, and by
    the categorical value-list for non-numeric attributes.
    """
    return await _cached_compute(
        event_log_id, "competitive_attribute_histogram", {"attribute": attribute, "bins": bins},
        db, current_user, _attribute_histogram, attribute, bins,
    )


# ─── 5. Activity treemap breakdown (ABBYY Timeline) ──────────────────────


class TreemapCell(BaseModel):
    label: str
    value: int
    avg_duration_seconds: float | None = Field(
        None, description="Mean time from the activity to the next event in the case.",
    )


class ActivityTreemapResponse(BaseModel):
    activity: str
    split_by: str
    cells: list[TreemapCell]


def _activity_treemap(df: pd.DataFrame, activity: str, split_by: str) -> dict:
    if not (df[ACTIVITY_COL] == activity).any():
        raise HTTPException(status_code=404, detail="Activity not found in log")
    if split_by not in df.columns:
        others = [str(c) for c in df.columns if c not in (CASE_COL, ACTIVITY_COL, TIMESTAMP_COL)][:8]
        missing = "resource column" if split_by == RESOURCE_COL else f"column '{split_by}'"
        raise HTTPException(
            status_code=404,
            detail=f"This log has no {missing}."
            + (f" Split by one of: {', '.join(others)}." if others else " It has no other columns to split by."),
        )

    dwell_df = _add_dwell(df)
    sub = dwell_df[dwell_df[ACTIVITY_COL] == activity].dropna(subset=[split_by])
    grouped = sub.groupby(split_by).agg(
        count=(split_by, "size"),
        avg_dwell=("_dwell", "mean"),
    ).sort_values("count", ascending=False).head(20)

    cells = [
        {"label": str(k), "value": int(row["count"]),
         "avg_duration_seconds": _none_if_nan(row["avg_dwell"])}
        for k, row in grouped.iterrows()
    ]
    return {"activity": activity, "split_by": split_by, "cells": cells}


@router.get("/activity-treemap/{event_log_id}", response_model=ActivityTreemapResponse)
async def activity_treemap(
    event_log_id: UUID,
    activity: str = Query(..., description="Activity to split"),
    split_by: str = Query("org:resource", description="Attribute column to split by"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Within one activity, break down occurrences by a chosen attribute
    and report the volume + avg dwell per cell. Powers the mid-map
    treemap drill-down copied from ABBYY Timeline."""
    return await _cached_compute(
        event_log_id, "competitive_treemap", {"activity": activity, "split_by": split_by},
        db, current_user, _activity_treemap, activity, split_by,
    )


# ─── 6. Case Gantt (Disco) — ordered event timelines per case ────────────


class CaseGanttCase(BaseModel):
    case_id: str
    start: str
    end: str
    events: list[dict]  # [{activity, start, end}]


class CaseGanttResponse(BaseModel):
    cases: list[CaseGanttCase]
    total: int


def _case_gantt(df: pd.DataFrame, limit: int) -> dict:
    sorted_df = df.sort_values([CASE_COL, TIMESTAMP_COL])
    cases: list[dict] = []
    for cid, g in sorted_df.groupby(CASE_COL, sort=False):
        if len(cases) >= limit:
            break
        events = []
        ts = g[TIMESTAMP_COL].tolist()
        acts = g[ACTIVITY_COL].tolist()
        for i, (a, t) in enumerate(zip(acts, ts)):
            nxt = ts[i + 1] if i + 1 < len(ts) else t
            events.append(
                {
                    "activity": str(a),
                    "start": pd.Timestamp(t).isoformat(),
                    "end": pd.Timestamp(nxt).isoformat(),
                }
            )
        if events:
            cases.append(
                {"case_id": str(cid), "start": events[0]["start"], "end": events[-1]["end"],
                 "events": events}
            )
    return {"cases": cases, "total": int(df[CASE_COL].nunique())}


@router.get("/case-gantt/{event_log_id}", response_model=CaseGanttResponse)
async def case_gantt(
    event_log_id: UUID,
    limit: int = Query(30, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Return per-case Gantt data: one lane per case, each event a
    horizontal block with start/end timestamps computed from the
    between-event dwell time."""
    return await _cached_compute(
        event_log_id, "competitive_case_gantt", {"limit": limit},
        db, current_user, _case_gantt, limit,
    )


# ─── 7. Cohort significance p-values (Apromore) ──────────────────────────


class CohortSignificanceRequest(BaseModel):
    event_log_id: UUID
    cohort_a_cases: list[str]
    cohort_b_cases: list[str]


class SignificanceResult(BaseModel):
    metric: str
    cohort_a_value: float
    cohort_b_value: float
    p_value: float | None
    significant: bool


class CohortSignificanceResponse(BaseModel):
    results: list[SignificanceResult]
    cohort_a_cases_found: int = Field(0, description="Cohort A ids that are cases in this log.")
    cohort_b_cases_found: int = Field(0, description="Cohort B ids that are cases in this log.")
    unknown_case_ids: int = Field(0, description="Ids in either cohort that aren't in the log; ignored.")


def _cohort_significance(df: pd.DataFrame, cohort_a: list[str], cohort_b: list[str]) -> dict:
    try:
        from scipy import stats as scistats  # type: ignore
    except Exception:
        scistats = None  # type: ignore

    # Only ids that are cases in this log count (A-505).
    log_cases = set(df[CASE_COL].astype(str).unique())
    a_req, b_req = set(cohort_a), set(cohort_b)
    a_set, b_set = a_req & log_cases, b_req & log_cases

    case_times = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
    case_times["_dur"] = (case_times["max"] - case_times["min"]).dt.total_seconds()
    dur_a = case_times.loc[case_times.index.isin(a_set), "_dur"].dropna()
    dur_b = case_times.loc[case_times.index.isin(b_set), "_dur"].dropna()

    def _p(x: pd.Series, y: pd.Series) -> float | None:
        if scistats is None or len(x) < 2 or len(y) < 2:
            return None
        try:
            from app.services.pm.exactstats import mann_whitney_p

            return mann_whitney_p(x, y)
        except Exception:
            return None

    results: list[dict] = []
    if len(dur_a) > 0 and len(dur_b) > 0:
        p = _p(dur_a, dur_b)
        results.append({
            "metric": "avg_case_duration_seconds",
            "cohort_a_value": float(dur_a.mean()),
            "cohort_b_value": float(dur_b.mean()),
            "p_value": p,
            "significant": p is not None and p < 0.05,
        })

    # Rework cases: cases that repeat an activity.
    cnt = df.groupby([CASE_COL, ACTIVITY_COL]).size()
    rework_cases = set(cnt[cnt > 1].index.get_level_values(0).astype(str))
    a_rw = len(a_set & rework_cases)
    b_rw = len(b_set & rework_cases)
    ra = a_rw / len(a_set) if a_set else 0.0
    rb = b_rw / len(b_set) if b_set else 0.0
    # No Mann-Whitney on a single fraction — use chi-squared on the 2x2.
    chi_p = None
    if scistats is not None and a_set and b_set:
        try:
            from scipy.stats import chi2_contingency
            chi_p = float(
                chi2_contingency([[a_rw, len(a_set) - a_rw], [b_rw, len(b_set) - b_rw]])[1]
            )
        except Exception:
            chi_p = None
    results.append({
        "metric": "rework_rate",
        "cohort_a_value": ra,
        "cohort_b_value": rb,
        "p_value": chi_p,
        "significant": chi_p is not None and chi_p < 0.05,
    })

    if COST_COL in df.columns:
        case_cost = df.groupby(CASE_COL)[COST_COL].sum()
        ca = case_cost[case_cost.index.isin(a_set)]
        cb = case_cost[case_cost.index.isin(b_set)]
        if len(ca) > 0 and len(cb) > 0:
            p = _p(ca, cb)
            results.append({
                "metric": "total_case_cost",
                "cohort_a_value": float(ca.mean()),
                "cohort_b_value": float(cb.mean()),
                "p_value": p,
                "significant": p is not None and p < 0.05,
            })

    return {
        "results": results,
        "cohort_a_cases_found": len(a_set),
        "cohort_b_cases_found": len(b_set),
        "unknown_case_ids": len((a_req | b_req) - log_cases),
    }


@router.post("/cohort-significance", response_model=CohortSignificanceResponse)
async def cohort_significance(
    body: CohortSignificanceRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Compare two case cohorts on a few standard metrics (avg case
    duration, rework rate, cost if present). Uses Mann-Whitney U for
    each continuous metric since distributions are rarely normal in
    process data. Ids that aren't cases in the log are ignored and
    counted in ``unknown_case_ids``."""
    params = {"a": sorted(set(body.cohort_a_cases)), "b": sorted(set(body.cohort_b_cases))}
    return await _cached_compute(
        body.event_log_id, "competitive_cohort_significance", params, db, current_user,
        _cohort_significance, body.cohort_a_cases, body.cohort_b_cases,
    )


# ─── 8. Compliance matrix (Minit / ARIS) ─────────────────────────────────


class ComplianceCell(BaseModel):
    rule: str
    segment: str
    pass_rate: float
    cases: int


class ComplianceMatrixResponse(BaseModel):
    segments: list[str]
    rules: list[str]
    cells: list[ComplianceCell]
    total_segments: int = Field(
        default=0, description="Distinct case-level segment values; the matrix shows the largest 12",
    )
    cases_without_segment: int = Field(
        default=0, description="Cases with no value in the segment column, left out of every cell",
    )


_MAX_COMPLIANCE_SEGMENTS = 12


def _segment_label(value) -> str:
    # 2.0 -> "2": a numeric column read with gaps comes back as float.
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _compliance_matrix(df: pd.DataFrame, segment_by: str) -> dict:
    """Pass rate of three structural rules for each segment of cases.

    A case belongs to the segment given by its first non-empty value of
    ``segment_by`` in time order, so every case sits in exactly one
    segment, and every listed segment has the cases it is named after.
    """
    if segment_by not in df.columns:
        raise HTTPException(status_code=404, detail=f"Segment column '{segment_by}' not found")
    ordered = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    cases = ordered[CASE_COL]
    acts = ordered[ACTIVITY_COL].astype(str)

    case_seg = ordered.groupby(CASE_COL, sort=False)[segment_by].first()
    cases_without_segment = int(case_seg.isna().sum())
    case_seg = case_seg.dropna().map(_segment_label)
    seg_sizes = case_seg.value_counts()
    ranked = sorted(seg_sizes.items(), key=lambda kv: (-kv[1], kv[0]))
    segments = [seg for seg, _n in ranked[:_MAX_COMPLIANCE_SEGMENTS]]

    # Per-case results, computed once for the whole log.
    top = acts.value_counts()
    required_activity = str(top.index[0]) if len(top) else None
    # A self-loop is an activity directly followed by itself in the same case.
    self_loop = cases.eq(cases.shift()) & acts.eq(acts.shift())
    case_has_self_loop = self_loop.groupby(cases).any()
    case_times = ordered.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
    case_duration = (case_times["max"] - case_times["min"]).dt.total_seconds()
    case_has_required = (
        (acts == required_activity).groupby(cases).any() if required_activity else None
    )

    rules: list[str] = []
    if required_activity:
        rules.append(f"Has activity: {required_activity}")
    rules.append("No self-loop rework")
    rules.append("Completes within 30 days")

    cells: list[dict] = []
    for seg in segments:
        seg_cases = case_seg.index[case_seg == seg]
        n = len(seg_cases)
        if required_activity:
            cells.append({
                "rule": f"Has activity: {required_activity}", "segment": seg,
                "pass_rate": float(case_has_required.loc[seg_cases].mean()), "cases": n,
            })
        cells.append({
            "rule": "No self-loop rework", "segment": seg,
            "pass_rate": 1.0 - float(case_has_self_loop.loc[seg_cases].mean()), "cases": n,
        })
        durations = case_duration.loc[seg_cases].dropna()
        cells.append({
            "rule": "Completes within 30 days", "segment": seg,
            "pass_rate": float((durations <= 30 * 86400).mean()) if len(durations) else 0.0,
            "cases": n,
        })

    return {
        "segments": segments,
        "rules": rules,
        "cells": cells,
        "total_segments": len(ranked),
        "cases_without_segment": cases_without_segment,
    }


@router.get("/compliance-matrix/{event_log_id}", response_model=ComplianceMatrixResponse)
async def compliance_matrix(
    event_log_id: UUID,
    segment_by: str = Query(..., description="Attribute to segment cases by"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Rule x segment heatmap of pass rates.

    Three structural rules: the case contains the log's most frequent
    activity, no activity is directly repeated (a self-loop), and the case
    completes within 30 days. Each case belongs to the segment named by its
    first non-empty value of ``segment_by``. The 12 largest segments are
    shown; ``total_segments`` and ``cases_without_segment`` say what was
    left out.
    """
    result = await _cached_compute(
        event_log_id, "competitive_compliance_matrix", {"segment_by": segment_by},
        db, current_user, _compliance_matrix, segment_by,
    )
    return ComplianceMatrixResponse(**result)


# ─── 9. Inter-app path graph (Workfellow) ────────────────────────────────


class InterAppEdge(BaseModel):
    source_app: str
    target_app: str
    count: int
    avg_dwell_seconds: float = Field(
        description="Mean time on the source app before the switch: from the first "
        "event of the run of source-app events to the first target-app event.",
    )


class InterAppGraphResponse(BaseModel):
    apps: list[str]
    edges: list[InterAppEdge]


def _inter_app_graph(df: pd.DataFrame, app_column: str) -> dict:
    if app_column not in df.columns:
        raise HTTPException(
            status_code=404,
            detail=f"No '{app_column}' column — enable task mining to populate it",
        )

    # Events without an app value are skipped, so A, (blank), B is a switch A -> B.
    sdf = df.dropna(subset=[app_column]).sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    case = sdf[CASE_COL].to_numpy()
    app = sdf[app_column].to_numpy()
    ts = sdf[TIMESTAMP_COL]
    if ts.dt.tz is not None:
        ts = ts.dt.tz_convert("UTC").dt.tz_localize(None)
    if len(sdf) < 2:
        return {"apps": [], "edges": []}

    same_case = np.r_[False, case[1:] == case[:-1]]
    same_app = np.r_[False, app[1:] == app[:-1]]
    # A segment is a run of consecutive events on one app within a case.
    seg_id = np.cumsum(~(same_case & same_app))
    seg_start = ts.groupby(seg_id).transform("min").to_numpy()
    switch = same_case & ~same_app
    idx = np.flatnonzero(switch)
    # Time on the source app: start of the previous segment to the switch.
    dwell = (ts.to_numpy()[idx] - seg_start[idx - 1]) / np.timedelta64(1, "s")

    transitions = pd.DataFrame({
        "source": app[idx - 1].astype(str),
        "target": app[idx].astype(str),
        "dwell": dwell.astype(np.float64),
    })
    grouped = transitions.groupby(["source", "target"]).agg(
        count=("dwell", "size"), avg_dwell=("dwell", "mean"),
    )
    edges = [
        {"source_app": str(src), "target_app": str(tgt), "count": int(row["count"]),
         "avg_dwell_seconds": float(row["avg_dwell"]) if not pd.isna(row["avg_dwell"]) else 0.0}
        for (src, tgt), row in grouped.iterrows()
    ]
    apps = sorted({e["source_app"] for e in edges} | {e["target_app"] for e in edges})
    return {"apps": apps, "edges": edges}


@router.get("/inter-app-graph/{event_log_id}", response_model=InterAppGraphResponse)
async def inter_app_graph(
    event_log_id: UUID,
    app_column: str = Query("application", description="Column carrying the application name"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Directed graph of worker navigation between applications.

    Each case's events are walked in order; every time the app column
    changes, we record a transition from app A to app B. Edge count =
    transition count, avg dwell = time from the first event of the source
    app segment to the first event on the target app.
    """
    return await _cached_compute(
        event_log_id, "competitive_inter_app", {"app_column": app_column},
        db, current_user, _inter_app_graph, app_column,
    )


# ─── 10. App × team time heatmap (Workfellow) ────────────────────────────


class HeatmapCell(BaseModel):
    team: str
    app: str
    seconds: float


class AppTeamHeatmapResponse(BaseModel):
    teams: list[str]
    apps: list[str]
    cells: list[HeatmapCell]


def _app_team_heatmap(df: pd.DataFrame, app_column: str, team_column: str) -> dict:
    for col in (app_column, team_column):
        if col not in df.columns:
            raise HTTPException(status_code=404, detail=f"Column '{col}' not found")

    dwell_df = _add_dwell(df)
    sub = dwell_df.dropna(subset=["_dwell", app_column, team_column])
    grouped = sub.groupby([team_column, app_column])["_dwell"].sum()

    cells = [{"team": str(t), "app": str(a), "seconds": float(v)} for (t, a), v in grouped.items()]
    return {
        "teams": sorted({c["team"] for c in cells}),
        "apps": sorted({c["app"] for c in cells}),
        "cells": cells,
    }


@router.get("/app-team-heatmap/{event_log_id}", response_model=AppTeamHeatmapResponse)
async def app_team_heatmap(
    event_log_id: UUID,
    app_column: str = Query("application"),
    team_column: str = Query(RESOURCE_COL),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Heatmap of time per (team, application) cell. The time of an event
    is the gap to the next event in its case."""
    return await _cached_compute(
        event_log_id, "competitive_app_team", {"app_column": app_column, "team_column": team_column},
        db, current_user, _app_team_heatmap, app_column, team_column,
    )


# ─── 11. Filter expression language (Apromore power-user parity) ─────────
#
# Text-input DSL that looks like SQL but binds to the DataFrame:
#
#   case.duration > 3d and (activity = "Approve" or activity = "Reject")
#   case.start > "2024-01-01" and attr.amount > 500
#
# Supported:
#   - case.duration (seconds), case.start, case.end
#   - activity, resource, org:resource
#   - attr.<column> for any column in the DataFrame
#   - wait_before "<activity>" (seconds from the previous event to that activity)
#   - ops: = != > < >= <= contains
#   - durations: 30s / 5m / 2h / 7d
#   - dates: "2024-01-15" (ISO)
#   - combiners: and / or
#   - parentheses for grouping
#
# Implemented as a tiny recursive-descent parser over a hand-tokenised
# stream. Returns the intersection (or union) of case_id masks the
# caller can push into the filter chip store.


class FilterExpressionRequest(BaseModel):
    event_log_id: UUID
    expression: str


class FilterExpressionResponse(BaseModel):
    case_ids: list[str]
    total_matched: int
    total_in_log: int
    warnings: list[str]


# The filter-expression DSL engine now lives in the services layer
# (``app.services.filter_engine``) so other routers (e.g. custom_kpis) can
# evaluate filter expressions without importing from this sibling router.
from app.services.filter_engine import _evaluate_filter  # noqa: E402


def _filter_expression(df: pd.DataFrame, expression: str) -> dict:
    total_cases = int(df[CASE_COL].nunique())
    all_case_ids = set(str(c) for c in df[CASE_COL].unique())
    matched, warnings = _evaluate_filter(expression, df, all_case_ids)
    return {
        "case_ids": sorted(matched),
        "total_matched": len(matched),
        "total_in_log": total_cases,
        "warnings": warnings,
    }


@router.post("/filter-expression", response_model=FilterExpressionResponse)
async def filter_expression(
    body: FilterExpressionRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Evaluate a filter expression against the event log.

    Grammar:
      <expr>  := <or>
      <or>    := <and> ( "or" <and> )*
      <and>   := <atom> ( "and" <atom> )*
      <atom>  := "(" <expr> ")" | <cmp>
      <cmp>   := <metric> <op> <value>

    Metrics: ``case.duration``, ``case.start``, ``case.end``,
    ``activity``, ``resource``, ``org:resource``, ``attr.<column>``.
    Ops: ``=``, ``!=``, ``>``, ``<``, ``>=``, ``<=``, ``contains``
    (a case-sensitive substring match).
    Values: quoted strings, numbers, durations (``30s``/``5m``/``2h``/
    ``7d``), ISO dates inside quotes.

    Returns matching case_ids which the caller pushes into the filter
    chip store as a single ``case`` chip.
    """
    expression = body.expression.strip()
    return await _cached_compute(
        body.event_log_id, "competitive_filter_expression", {"expression": expression},
        db, current_user, _filter_expression, expression,
    )


# ─── 12. BPMN-Q pattern query (Apromore) ─────────────────────────────────
#
# Small structural query engine on the directly-follows relation of the
# log. Patterns supported:
#   "A -> B"      A directly followed by B
#   "A -> ?"      A directly followed by any activity
#   "A -> <end>"  A as the last activity of a case


class BpmnQRequest(BaseModel):
    event_log_id: UUID
    pattern: str  # e.g. "Approve -> Pay" or "Approve -> ?"


class BpmnQResponse(BaseModel):
    matches: list[dict]
    pattern: str


def _bpmn_q(df: pd.DataFrame, src: str, dst: str) -> list[dict]:
    ordered = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    cases = ordered[CASE_COL]
    acts = ordered[ACTIVITY_COL].astype(str)
    if dst == "<end>":
        # Cases whose last event (in time order) is src.
        count = int((acts.groupby(cases, sort=False).last() == src).sum())
        return [{"source": src, "target": "<end>", "count": count}] if count else []

    # The next activity in the same case, or NaN after the last event.
    nxt = acts.shift(-1).where(cases.eq(cases.shift(-1)))
    mask = (acts == src) & nxt.notna()
    if dst != "?":
        mask &= nxt == dst
    return [
        {"source": src, "target": str(target), "count": int(count)}
        for target, count in nxt[mask].value_counts().items()
    ]


def _bpmn_q_matches(df: pd.DataFrame, src: str, dst: str) -> dict:
    return {"matches": _bpmn_q(df, src, dst)}


@router.post("/bpmn-q", response_model=BpmnQResponse)
async def bpmn_q(
    body: BpmnQRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Evaluate a small structural pattern against the log.

    Grammar: ``<src> -> <dst>``. ``<dst>`` is an activity (directly
    follows), ``?`` (any next activity) or ``<end>`` (``<src>`` is the last
    activity of the case). Directly-follows matches return one row per
    edge with its frequency; an ``<end>`` match returns the number of cases
    that end with ``<src>``.
    """
    parts = [p.strip() for p in body.pattern.split("->")]
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise HTTPException(
            status_code=400, detail="Pattern must be 'A -> B', 'A -> ?' or 'A -> <end>'",
        )
    result = await _cached_compute(
        body.event_log_id, "competitive_bpmn_q", {"src": parts[0], "dst": parts[1]},
        db, current_user, _bpmn_q_matches, parts[0], parts[1],
    )
    return BpmnQResponse(matches=result["matches"], pattern=body.pattern)


# ─── 13. Hierarchical activity drill (IBM) ───────────────────────────────
#
# Group activity labels into higher-level buckets using user-supplied
# regex rules, then return aggregated DFG. Enables multi-level drill
# from a high-level P2P view down to detailed steps.


class HierarchyRule(BaseModel):
    pattern: str  # regex
    bucket: str


class HierarchyRequest(BaseModel):
    event_log_id: UUID
    rules: list[HierarchyRule]


class HierarchyBucket(BaseModel):
    bucket: str
    activity_count: int
    total_events: int
    avg_duration_seconds: float = Field(
        description="Mean time from the bucket's events to the next event in the case.",
    )


class HierarchyResponse(BaseModel):
    buckets: list[HierarchyBucket]


def _hierarchy(df: pd.DataFrame, rules: list[tuple[str, str]]) -> dict:
    compiled = [(re.compile(pattern, re.IGNORECASE), bucket) for pattern, bucket in rules]

    def bucket_for(act: str) -> str:
        for pat, b in compiled:
            if pat.search(act):
                return b
        return "other"

    sorted_df = _add_dwell(df)
    # One regex pass per distinct activity, not per event.
    mapping = {a: bucket_for(a) for a in sorted_df[ACTIVITY_COL].astype(str).unique()}
    sorted_df["_bucket"] = sorted_df[ACTIVITY_COL].astype(str).map(mapping)

    agg = sorted_df.groupby("_bucket").agg(
        total_events=("_bucket", "size"),
        avg_dwell=("_dwell", "mean"),
        unique_acts=(ACTIVITY_COL, "nunique"),
    )
    buckets = [
        {
            "bucket": str(b),
            "activity_count": int(row["unique_acts"]),
            "total_events": int(row["total_events"]),
            "avg_duration_seconds": float(row["avg_dwell"]) if not pd.isna(row["avg_dwell"]) else 0.0,
        }
        for b, row in agg.iterrows()
    ]
    return {"buckets": buckets}


@router.post("/hierarchy", response_model=HierarchyResponse)
async def hierarchy(
    body: HierarchyRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Aggregate activities into higher-level buckets via regex rules.

    The first rule whose pattern matches an activity name assigns that
    activity to the rule's bucket. Activities with no matching rule land
    in a synthetic ``other`` bucket. Returns volume + avg dwell per
    bucket so the caller can render a collapsed DFG.
    """
    rules = [(r.pattern, r.bucket) for r in body.rules]
    for pattern, _bucket in rules:
        try:
            re.compile(pattern)
        except re.error as e:
            raise HTTPException(status_code=400, detail=f"Invalid pattern '{pattern}': {e}")
    return await _cached_compute(
        body.event_log_id, "competitive_hierarchy", {"rules": rules},
        db, current_user, _hierarchy, rules,
    )
