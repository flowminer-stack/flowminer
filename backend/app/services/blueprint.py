"""
Blueprint: a ranked list of what to fix or automate first, with the time and
money each item could save in a year.

It reads the event log only. There is no task mining here: every number
comes from the timestamps, the activity names and, when the log maps one,
the cost column. The work splits in two:

``measure(df, ...)`` finds the candidates and their raw numbers. It does not
depend on the improvement factors or the cost rates, so the API caches it
per log and filter.

``price(base, ...)`` turns the candidates into items with hours and money a
year, using the caller's factors and rates. It is cheap and runs on every
request.

Two kinds of hours, kept apart on purpose:

* case hours are elapsed time a case spends (waiting, mostly). Cutting them
  makes cases finish sooner. They are priced with a cost of delay per case
  per day, never with a staff rate.
* staff hours are hands-on work. They are priced with a staff cost per hour.

Money appears only when the caller gives the matching rate, or when the log
has a cost column (rework and automation then use the logged cost of a
run). Nothing here makes up a rate.

The maths per type, with the default factors:

* Wait between two steps (process_fix). Sum of the waits on the hand-off
  from A to B, where B happens for the first time in the case, times
  365 / span days, times ``wait_reduction`` (50%).
* Repeated step (process_fix). Sum of the time before each repeat of the
  step (the time the loop adds), times 365 / span days, times
  ``rework_reduction`` (50%). With a cost column, money is the repeats a
  year times the share removed times the mean logged cost of the step.
* Automation candidate (automation). Runs times hands-on minutes per run
  (measured from start and end times, or the caller's estimate), times
  365 / span days, times ``automation_share`` (80%). Only steps with an
  automation readiness of 50 or more (see process_analytics) qualify.
* Out of the usual order or a usual step skipped (policy_conformance). The
  extra case time of the cases that deviate (mean duration of deviating
  cases minus mean duration of the cases that follow the usual path), times
  those cases, times 365 / span days, times ``conformance_reduction`` (50%).
  Only patterns that make cases slower are listed.

Effort tags follow simple rules (see ``_effort``).

Waits that start after the case had ended (a patient released and later
coming back, see ``app.services.evidence_rules``) are time between visits,
not a queue. ``price`` leaves them out of the ranking and the totals by
default and lists them under ``return_visits``; ``include_return_visits``
puts them back, each with the caveat in its text. Items on fewer cases than
the warning bar of the same rules carry a ``sample_label``.

Steps repeated by design (a lab test taken again and again, rule 3 of the
same rules) are not rework. ``price`` lists them under ``routine_repeats``
and leaves them out of the ranking, the totals and the rework rate unless
``include_routine_repeats``.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np
import pandas as pd

from app.services.evidence_rules import (
    ENDING_NOTE,
    RETURN_VISIT_LABEL,
    RETURN_VISIT_NOTE,
    ROUTINE_REPEAT_LABEL,
    ROUTINE_REPEAT_NOTE,
    ReturnVisits,
    RoutineRepeats,
    PERSON_TRANSFER_REASON,
    ROUTINE_WAIT_LABEL,
    ROUTINE_WAIT_NOTE,
    TRANSFER_LABEL,
    TRANSFER_NOTE,
    step_role_sets,
    max_severity,
    sample_label,
)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"
COST_COL = "cost:total"

DAYS_PER_YEAR = 365.0

# Defaults for the improvement factors. Conservative on purpose: half the
# wait, half the repeats, 80% of a step's hands-on work.
DEFAULT_FACTORS: dict[str, float] = {
    "wait_reduction": 0.5,
    "rework_reduction": 0.5,
    "automation_share": 0.8,
    "conformance_reduction": 0.5,
}

FACTOR_LABELS: dict[str, str] = {
    "wait_reduction": "Share of the wait removed",
    "rework_reduction": "Share of the repeats removed",
    "automation_share": "Share of the hands-on work automated",
    "conformance_reduction": "Share of the deviating cases brought in line",
}

# A pattern needs this many occurrences (or 0.5% of all hand-offs, whichever
# is larger) before it becomes an item, like the Bottlenecks page.
MIN_EVENTS = 5
MIN_SHARE = 0.005

# How many candidates of each kind to keep before ranking.
MAX_PER_KIND = 8
MAX_ITEMS = 30

# A step done in at least this share of cases is a usual step, and a pair of
# usual steps in this order in at least ORDER_SHARE of the cases that have
# both is the usual order.
USUAL_STEP_SHARE = 0.8
ORDER_SHARE = 0.9
MAX_USUAL_STEPS = 25

# Automation readiness (0 to 100) a step needs to be a candidate.
MIN_READINESS = 50.0


# ─── Formatting ─────────────────────────────────────────────────────────────


def fmt_duration(seconds: float | None) -> str:
    """3.2 days, 5.1 hours, 12 minutes, 40 seconds."""
    if seconds is None or not math.isfinite(seconds):
        return "unknown"
    s = abs(float(seconds))
    if s >= 86400:
        return f"{s / 86400:.1f} days"
    if s >= 3600:
        return f"{s / 3600:.1f} hours"
    if s >= 60:
        return f"{s / 60:.0f} minutes"
    return f"{s:.0f} seconds"


def _num(x: float, digits: int = 0) -> str:
    return f"{x:,.{digits}f}"


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def _item_id(*parts: str) -> str:
    return hashlib.sha1("\x1f".join(parts).encode("utf-8")).hexdigest()[:12]


def _finite(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# ─── Measure ────────────────────────────────────────────────────────────────


def _min_events(n_gaps: int) -> int:
    return max(MIN_EVENTS, int(n_gaps * MIN_SHARE))


def _ordered_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Case, activity, timestamp (and cost) ordered by case then time, with
    the gap before each event, the activity before it and the occurrence
    number of the activity in its case (0 for the first)."""
    cols = [CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]
    has_cost = COST_COL in df.columns
    if has_cost:
        cols.append(COST_COL)
    f = df[cols].reset_index(drop=True)
    f[ACTIVITY_COL] = f[ACTIVITY_COL].astype(str)
    f = f.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable").reset_index(drop=True)
    case = f[CASE_COL].to_numpy()
    same = np.zeros(len(f), dtype=bool)
    if len(f) > 1:
        same[1:] = case[1:] == case[:-1]
    gap = f[TIMESTAMP_COL].diff().dt.total_seconds().to_numpy(dtype=np.float64)
    gap = np.where(same, gap, np.nan)
    prev = f[ACTIVITY_COL].shift(1)
    f["_gap"] = gap
    f["_prev"] = prev.where(same, None)
    f["_occ"] = f.groupby([CASE_COL, ACTIVITY_COL], sort=False).cumcount()
    f["_seq"] = f.groupby(CASE_COL, sort=False).cumcount()
    if has_cost:
        f[COST_COL] = pd.to_numeric(f[COST_COL], errors="coerce")
    return f


def _waits(
    f: pd.DataFrame, min_n: int, visits: ReturnVisits | None = None, not_queue: dict[str, str] | None = None,
    roles=None,
) -> list[dict]:
    """Hand-offs A -> B where B happens for the first time in the case.
    Waits before a repeat belong to the rework items, so the two never
    count the same time twice. Return visits (``visits``) are kept apart
    so they can't push real waits out of the top ``MAX_PER_KIND``."""
    m = f["_gap"].notna() & (f["_occ"] == 0)
    sub = f.loc[m, [CASE_COL, ACTIVITY_COL, "_prev", "_gap"]]
    if sub.empty:
        return []
    g = sub.groupby(["_prev", ACTIVITY_COL], sort=False)
    table = pd.DataFrame({
        "total": g["_gap"].sum(),
        "n": g["_gap"].size(),
        "avg": g["_gap"].mean(),
        "med": g["_gap"].median(),
        "cases": g[CASE_COL].nunique(),
    })
    table = table[(table["n"] >= min_n) & (table["total"] > 0)]
    visits = visits or ReturnVisits()
    not_queue = {a: r for a, r in (not_queue or {}).items() if r in ("routine", "transfer")}
    is_return = np.array([visits.is_edge(str(a), str(b)) for a, b in table.index], dtype=bool)
    is_sched = np.array([str(b) in not_queue for _a, b in table.index], dtype=bool) & ~is_return
    endings = roles.endings if roles is not None else None
    is_end = np.array(
        [bool(endings) and endings.is_edge(str(a), str(b)) for a, b in table.index], dtype=bool,
    ) & ~is_return & ~is_sched
    keep = pd.concat([
        table[~is_return & ~is_sched & ~is_end].sort_values("total", ascending=False).head(MAX_PER_KIND),
        table[is_return].sort_values("total", ascending=False).head(MAX_PER_KIND),
        table[is_sched].sort_values("total", ascending=False).head(MAX_PER_KIND),
        table[is_end].sort_values("total", ascending=False).head(MAX_PER_KIND),
    ])

    def edge_role(src: str, tgt: str) -> str:
        if visits.is_edge(src, tgt):
            return "return"
        if tgt in not_queue:
            return not_queue[tgt]
        if endings is not None and endings.is_edge(src, tgt):
            return "end"
        return "work"

    return [
        {
            "source": str(src),
            "target": str(tgt),
            "total_wait_seconds": float(row.total),
            "occurrences": int(row.n),
            "avg_wait_seconds": float(row.avg),
            "median_wait_seconds": float(row["med"]),
            "cases": int(row.cases),
            "return_visit": visits.is_edge(str(src), str(tgt)),
            "return_reason": visits.reasons.get((str(src), str(tgt))),
            "step_role": edge_role(str(src), str(tgt)),
        }
        for (src, tgt), row in keep.iterrows()
    ]


def _repeats(
    f: pd.DataFrame, min_n: int, visits: ReturnVisits | None = None, routine: RoutineRepeats | None = None,
) -> list[dict]:
    """Steps done again in the same case: every occurrence after the first.
    A step done again right after a return visit (``visits``) belongs to
    the new visit, so it is not counted as a repeat. Steps repeated by
    design (``routine``) are kept apart so they can't push real rework out
    of the top ``MAX_PER_KIND``."""
    rep = f[f["_occ"] >= 1]
    if visits:
        keys = {f"{a}\x1f{b}" for a, b in visits.edges}
        hop = rep["_prev"].astype(str) + "\x1f" + rep[ACTIVITY_COL].astype(str)
        rep = rep[~hop.isin(keys)]
    if rep.empty:
        return []
    g = rep.groupby(ACTIVITY_COL, sort=False)
    table = pd.DataFrame({
        "repeats": g.size(),
        "gap_total": g["_gap"].sum(),
        "gap_avg": g["_gap"].mean(),
        "cases": g[CASE_COL].nunique(),
    })
    table = table[(table["repeats"] >= min_n) & (table["gap_total"] > 0)]
    routine = routine or RoutineRepeats()
    is_routine = np.array([str(a) in routine for a in table.index], dtype=bool)
    table = pd.concat([
        table[~is_routine].sort_values("gap_total", ascending=False).head(MAX_PER_KIND),
        table[is_routine].sort_values("gap_total", ascending=False).head(MAX_PER_KIND),
    ])
    cost = None
    if COST_COL in f.columns:
        cost = f.groupby(ACTIVITY_COL)[COST_COL].mean()
    out = []
    for act, row in table.iterrows():
        mean_cost = _finite(cost.get(act)) if cost is not None else None
        out.append({
            "activity": str(act),
            "repeats": int(row.repeats),
            "total_gap_seconds": float(row.gap_total),
            "avg_gap_seconds": float(row.gap_avg),
            "cases": int(row.cases),
            "mean_logged_cost": mean_cost,
            "routine_repeat": str(act) in routine,
            "routine_reason": routine.reason(str(act))
            or (PERSON_TRANSFER_REASON if str(act) in routine and str(act) not in routine.stats else None),
        })
    return out


def _deviations(f: pd.DataFrame, durations: pd.Series, min_n: int) -> list[dict]:
    """Cases that skip a usual step, or do two usual steps the other way
    round, and take longer than the cases that don't."""
    n_cases = len(durations)
    if n_cases == 0:
        return []
    firsts = f[f["_occ"] == 0]
    share = firsts.groupby(ACTIVITY_COL)[CASE_COL].nunique() / n_cases
    usual = share[share >= USUAL_STEP_SHARE].sort_values(ascending=False).head(MAX_USUAL_STEPS)
    if usual.empty:
        return []
    pos = (
        firsts[firsts[ACTIVITY_COL].isin(usual.index)]
        .pivot(index=CASE_COL, columns=ACTIVITY_COL, values="_seq")
        .reindex(durations.index)
    )
    dur = durations.to_numpy(dtype=np.float64)
    found: list[dict] = []

    def add(kind: str, deviating: np.ndarray, conforming: np.ndarray, **extra) -> None:
        n_dev = int(deviating.sum())
        if n_dev < min_n or not conforming.any():
            return
        excess = float(dur[deviating].mean() - dur[conforming].mean())
        if not math.isfinite(excess) or excess <= 0:
            return
        found.append({
            "pattern": kind,
            "deviating_cases": n_dev,
            "conforming_cases": int(conforming.sum()),
            "mean_deviating_seconds": float(dur[deviating].mean()),
            "mean_conforming_seconds": float(dur[conforming].mean()),
            "excess_seconds": excess,
            **extra,
        })

    for act, s in usual.items():
        if s >= 1.0:
            continue
        has = pos[act].notna().to_numpy()
        add("skipped", ~has, has, activity=str(act), usual_share=float(s))

    acts = list(usual.index)
    for i, a in enumerate(acts):
        pa = pos[a].to_numpy(dtype=np.float64)
        for b in acts[i + 1:]:
            pb = pos[b].to_numpy(dtype=np.float64)
            both = ~np.isnan(pa) & ~np.isnan(pb)
            n_both = int(both.sum())
            if n_both == 0:
                continue
            a_first = both & (pa < pb)
            b_first = both & (pb < pa)
            share_a = a_first.sum() / n_both
            if share_a >= ORDER_SHARE and b_first.any():
                add("order", b_first, a_first, first=str(a), second=str(b), usual_share=float(share_a))
            elif 1 - share_a >= ORDER_SHARE and a_first.any():
                add("order", a_first, b_first, first=str(b), second=str(a), usual_share=float(1 - share_a))

    found.sort(key=lambda d: d["excess_seconds"] * d["deviating_cases"], reverse=True)
    return found[:MAX_PER_KIND]


def measure(
    df: pd.DataFrame,
    automation_activities: list[dict] | None = None,
    work_time_source: str = "none",
) -> dict:
    """Candidates and raw numbers for one (filtered) log.

    ``automation_activities`` is ``activities`` from the automation
    candidates analysis (``app.api.process_analytics._automation_base``):
    runs, cases, measured work per run and readiness per activity.
    """
    empty = {
        "total_cases": 0, "span": None, "mean_case_duration_seconds": None,
        "rework_rate_pct": 0.0, "waits": [], "repeats": [], "deviations": [],
        "automation": [], "work_time_source": work_time_source, "has_cost_column": False,
    }
    if df.empty:
        return empty

    f = _ordered_frame(df)
    has_cost = COST_COL in f.columns and f[COST_COL].notna().any()
    total_cases = int(f[CASE_COL].nunique())
    n_gaps = int(f["_gap"].notna().sum())
    min_n = _min_events(n_gaps)

    ts = f.groupby(CASE_COL, sort=False)[TIMESTAMP_COL]
    durations = (ts.max() - ts.min()).dt.total_seconds()

    start, end = f[TIMESTAMP_COL].min(), f[TIMESTAMP_COL].max()
    span_days = float((end - start).total_seconds() / 86400) if pd.notna(start) else 0.0

    roles = step_role_sets(df)
    visits = roles.visits
    # Moves between units are not rework either (rule 4); Blueprint keeps
    # them with the routine repeats.
    routine = RoutineRepeats(
        activities=roles.routine.activities | roles.transfers,
        stats={a: st for a, st in roles.routine.stats.items() if a not in roles.transfers},
        marked=roles.routine.marked,
    )
    repeat_rows = f["_occ"] >= 1
    cases_with_any_repeat = f.loc[repeat_rows, CASE_COL].nunique()
    if routine:
        repeat_rows &= ~f[ACTIVITY_COL].astype(str).isin(routine.activities)
    cases_with_repeat = f.loc[repeat_rows, CASE_COL].nunique()

    cost_by_act: dict[str, float] = {}
    if has_cost:
        cost_by_act = {
            str(k): float(v) for k, v in f.groupby(ACTIVITY_COL)[COST_COL].mean().items() if _finite(v) is not None
        }
    automation = []
    for a in automation_activities or []:
        automation.append({**a, "mean_logged_cost": cost_by_act.get(str(a["activity"]))})

    return {
        "total_cases": total_cases,
        "span": {
            "start": start.isoformat() if pd.notna(start) else None,
            "end": end.isoformat() if pd.notna(end) else None,
            "days": span_days,
        },
        "mean_case_duration_seconds": float(durations.mean()) if len(durations) else None,
        "rework_rate_pct": round(100.0 * cases_with_repeat / total_cases, 2) if total_cases else 0.0,
        "rework_rate_pct_with_routine": (
            round(100.0 * cases_with_any_repeat / total_cases, 2) if total_cases else 0.0
        ),
        "waits": _waits(f, min_n, visits, roles.not_queues, roles),
        "case_ending_label": roles.endings.label,
        "repeats": _repeats(f, min_n, visits, routine),
        "deviations": _deviations(f, durations, min_n),
        "automation": automation,
        "work_time_source": work_time_source,
        "has_cost_column": bool(has_cost),
    }


# ─── Price ──────────────────────────────────────────────────────────────────


def _effort_by_reach(share: float) -> tuple[str, str]:
    if share < 0.2:
        return "low", "Touches under 20% of cases, so a small, local change."
    if share < 0.6:
        return "medium", "Touches 20% to 60% of cases, so the change needs some coordination."
    return "high", "Touches over 60% of cases, so the change reaches most of the process."


def _effort(kind: str, share: float, readiness: float | None = None) -> tuple[str, str]:
    """Effort rules.

    * Wait and repeat items go by reach: under 20% of cases is low, 20% to
      60% medium, more is high.
    * Automation is never low (someone has to build and run it): medium
      with a readiness of 70 or more, high below.
    * Policy items are low: a rule, a check or a checklist change.
    """
    if kind == "automation":
        if readiness is not None and readiness >= 70:
            return "medium", "Building automation takes work, and this step scores 70 or more on readiness."
        return "high", "Building automation takes work, and this step scores under 70 on readiness."
    if kind == "conformance":
        return "low", "A rule, a check or a checklist change, not a redesign."
    return _effort_by_reach(share)


def _factor_assumption(key: str, value: float, overridden: bool) -> dict:
    return {
        "label": FACTOR_LABELS[key],
        "value": _pct(value),
        "source": "your input" if overridden else "default, editable",
    }


def price(
    base: dict,
    *,
    event_log_id: str,
    factors: dict[str, float] | None = None,
    hourly_cost: float | None = None,
    delay_cost_per_day: float | None = None,
    minutes_per_run: float | None = None,
    currency: str = "",
    include_return_visits: bool = False,
    include_routine_repeats: bool = False,
    include_case_endings: bool = False,
) -> dict:
    """Items with hours and money a year, ranked. Long waits before the step
    that ends the case are listed under ``case_endings`` and left out unless
    ``include_case_endings``. Return visits are listed
    under ``return_visits`` and left out of the items unless
    ``include_return_visits``. Steps repeated by design are listed under
    ``routine_repeats`` and left out unless ``include_routine_repeats``."""
    given = {k: v for k, v in (factors or {}).items() if v is not None}
    fx = {**DEFAULT_FACTORS, **given}
    overridden = {k for k in given if given[k] != DEFAULT_FACTORS[k]}

    span = base.get("span") or {}
    span_days = float(span.get("days") or 0.0)
    total_cases = int(base.get("total_cases") or 0)
    if span_days >= 1:
        annual = DAYS_PER_YEAR / span_days
        span_note = (
            f"The log covers {span_days:,.0f} days, so totals are multiplied by "
            f"365 / {span_days:,.0f} = {annual:.2f} to make a year."
        )
    else:
        annual = 1.0
        span_note = (
            "The log covers less than a day, so figures cover the log as it is "
            "and are not scaled to a year."
        )
    if 1 <= span_days < 30:
        span_note += " A span this short makes the yearly figures rough."

    span_assumption = {
        "label": "Year",
        "value": f"365 / {span_days:,.0f} days in the log" if span_days >= 1 else "not scaled",
        "source": "measured from the log",
    }
    delay_rate = delay_cost_per_day if delay_cost_per_day and delay_cost_per_day > 0 else None
    staff_rate = hourly_cost if hourly_cost and hourly_cost > 0 else None
    has_cost = bool(base.get("has_cost_column"))
    cur = f"{currency} " if currency else ""

    def money(x: float) -> str:
        return f"{cur}{x:,.0f}"

    def delay_money(hours: float) -> tuple[float | None, str | None, str | None, str | None]:
        if delay_rate is None:
            return None, None, None, "Set a cost of delay per case per day to see money."
        value = hours / 24.0 * delay_rate
        return (
            value,
            f"{_num(hours)} case hours / 24 x {money(delay_rate)} per case per day = {money(value)} a year",
            "delay_rate",
            None,
        )

    items: list[dict] = []
    mean_dur = base.get("mean_case_duration_seconds") or 0.0

    # Waits between two steps. Time between visits is listed on its own.
    wr = fx["wait_reduction"]
    return_visits: list[dict] = []
    scheduled_waits: list[dict] = []
    case_endings: list[dict] = []
    ending_label = base.get("case_ending_label") or "Time until the case ends"
    for w in base.get("waits", []):
        total_h = w["total_wait_seconds"] / 3600.0
        hours = total_h * annual * wr
        if hours <= 0:
            continue
        share = w["cases"] / total_cases if total_cases else 0.0
        is_return = bool(w.get("return_visit"))
        sched_role = w.get("step_role") if w.get("step_role") in ("routine", "transfer") else None
        if sched_role and not is_return:
            scheduled_waits.append({
                "id": _item_id("wait", w["source"], w["target"]),
                "source_activity": w["source"],
                "activity": w["target"],
                "step_role": sched_role,
                "label": ROUTINE_WAIT_LABEL if sched_role == "routine" else TRANSFER_LABEL,
                "why": (
                    f'{w["cases"]:,} cases wait {fmt_duration(w["avg_wait_seconds"])} on average before '
                    f'"{w["target"]}" after "{w["source"]}".'
                ),
                "reason": ROUTINE_WAIT_NOTE if sched_role == "routine" else TRANSFER_NOTE,
                "cases_affected": w["cases"],
                "case_share": share,
                "avg_gap_seconds": w["avg_wait_seconds"],
                "median_gap_seconds": w["median_wait_seconds"],
                "hours_per_year": hours,
                "included": include_routine_repeats,
            })
            if not include_routine_repeats:
                continue
        is_end = w.get("step_role") == "end" and not is_return
        if is_end:
            case_endings.append({
                "id": _item_id("wait", w["source"], w["target"]),
                "source_activity": w["source"],
                "activity": w["target"],
                "step_role": "end",
                "label": ending_label,
                "why": (
                    f'{w["cases"]:,} cases take {fmt_duration(w["avg_wait_seconds"])} on average (median '
                    f'{fmt_duration(w["median_wait_seconds"])}) from "{w["source"]}" to "{w["target"]}", '
                    "the step that ends most cases."
                ),
                "reason": ENDING_NOTE,
                "cases_affected": w["cases"],
                "case_share": share,
                "avg_gap_seconds": w["avg_wait_seconds"],
                "median_gap_seconds": w["median_wait_seconds"],
                "hours_per_year": hours,
                "included": include_case_endings,
            })
            if not include_case_endings:
                continue
        if is_return:
            return_visits.append({
                "id": _item_id("wait", w["source"], w["target"]),
                "source_activity": w["source"],
                "activity": w["target"],
                "label": RETURN_VISIT_LABEL,
                "why": (
                    f'{w["cases"]:,} cases come back to "{w["target"]}" after "{w["source"]}", '
                    f'{fmt_duration(w["avg_wait_seconds"])} later on average (median '
                    f'{fmt_duration(w["median_wait_seconds"])}).'
                ),
                "reason": w.get("return_reason"),
                "cases_affected": w["cases"],
                "case_share": share,
                "avg_gap_seconds": w["avg_wait_seconds"],
                "median_gap_seconds": w["median_wait_seconds"],
                "hours_per_year": hours,
                "included": include_return_visits,
            })
            if not include_return_visits:
                continue
        saving, saving_formula, basis, missing = delay_money(hours)
        effort, effort_reason = _effort("wait", share)
        why = (
            f'Cases wait {fmt_duration(w["avg_wait_seconds"])} on average (median '
            f'{fmt_duration(w["median_wait_seconds"])}) to go from "{w["source"]}" to '
            f'"{w["target"]}". That happened {w["occurrences"]:,} times, {_num(total_h)} hours '
            f"of waiting in the log."
        )
        if is_return:
            why = f"{why} {RETURN_VISIT_NOTE}"
        if is_end:
            why = f"{why} {ENDING_NOTE}"
        items.append({
            "id": _item_id("wait", w["source"], w["target"]),
            "type": "process_fix",
            "kind": "wait",
            "return_visit": is_return,
            "case_ending": is_end,
            "title": (
                f'Time between visits, "{w["source"]}" to "{w["target"]}" (not a queue)'
                if is_return
                else f'{ending_label}, "{w["source"]}" to "{w["target"]}"'
                if is_end
                else f'Cut the wait between "{w["source"]}" and "{w["target"]}"'
            ),
            "why": why,
            "activity": w["target"],
            "source_activity": w["source"],
            "evidence": {
                "label": "Bottlenecks",
                "route": f"/bottlenecks/{event_log_id}",
                "query": {"activity": w["target"]},
            },
            "cases_affected": w["cases"],
            "case_share": share,
            "hours_kind": "case",
            "hours_per_year": hours,
            "hours_formula": (
                f"{_num(total_h)} hours waited x {annual:.2f} to make a year x {_pct(wr)} removed "
                f"= {_num(hours)} case hours a year"
            ),
            "saving_per_year": saving,
            "saving_formula": saving_formula,
            "saving_basis": basis,
            "saving_missing": missing,
            "effort": effort,
            "effort_reason": effort_reason,
            "assumptions": [
                {"label": "Waiting time", "value": f"{_num(total_h)} hours over {w['occurrences']:,} hand-offs", "source": "measured from the log"},
                span_assumption,
                _factor_assumption("wait_reduction", wr, "wait_reduction" in overridden),
                *([{"label": "Cost of delay", "value": f"{money(delay_rate)} per case per day", "source": "your input"}] if delay_rate else []),
            ],
            "initiative": {
                "metric": "avg_case_duration",
                "unit": "seconds",
                "baseline_value": mean_dur,
                "target_value": max(mean_dur - w["total_wait_seconds"] * wr / max(total_cases, 1), 0.0),
            },
        })

    # Repeated steps.
    rr = fx["rework_reduction"]
    rework_rate = float(base.get("rework_rate_pct") or 0.0)
    if include_routine_repeats and base.get("rework_rate_pct_with_routine") is not None:
        rework_rate = float(base["rework_rate_pct_with_routine"])
    routine_repeats: list[dict] = []
    for r in base.get("repeats", []):
        total_h = r["total_gap_seconds"] / 3600.0
        hours = total_h * annual * rr
        if hours <= 0:
            continue
        share = r["cases"] / total_cases if total_cases else 0.0
        is_routine = bool(r.get("routine_repeat"))
        if is_routine:
            routine_repeats.append({
                "id": _item_id("rework", r["activity"]),
                "activity": r["activity"],
                "label": ROUTINE_REPEAT_LABEL,
                "why": (
                    f'"{r["activity"]}" is done again {r["repeats"]:,} times in {r["cases"]:,} cases '
                    f"({_pct(share)} of cases). "
                    + (r.get("routine_reason") or "The repeats are spread over the case, like a regular check.")
                ),
                "reason": r.get("routine_reason"),
                "cases_affected": r["cases"],
                "case_share": share,
                "repeats": r["repeats"],
                "hours_per_year": hours,
                "included": include_routine_repeats,
            })
            if not include_routine_repeats:
                continue
        repeats_year = r["repeats"] * annual * rr
        cost = r.get("mean_logged_cost")
        if cost is not None and cost > 0:
            saving = repeats_year * cost
            saving_formula = (
                f"{r['repeats']:,} repeats x {annual:.2f} x {_pct(rr)} removed x {money(cost)} logged "
                f"cost per run = {money(saving)} a year"
            )
            basis, missing = "logged_cost", None
        else:
            saving, saving_formula, basis, missing = delay_money(hours)
        effort, effort_reason = _effort("rework", share)
        assumptions = [
            {"label": "Repeats", "value": f"{r['repeats']:,} in {r['cases']:,} cases", "source": "measured from the log"},
            {"label": "Time each repeat adds", "value": f"{fmt_duration(r['avg_gap_seconds'])} on average, the time from the step before", "source": "measured from the log"},
            span_assumption,
            _factor_assumption("rework_reduction", rr, "rework_reduction" in overridden),
        ]
        if basis == "logged_cost":
            assumptions.append({"label": "Cost of one run", "value": f"{money(cost)}, the mean of the log's cost column", "source": "measured from the log"})
        elif basis == "delay_rate":
            assumptions.append({"label": "Cost of delay", "value": f"{money(delay_rate)} per case per day", "source": "your input"})
        items.append({
            "id": _item_id("rework", r["activity"]),
            "type": "process_fix",
            "kind": "rework",
            "routine_repeat": is_routine,
            "title": (
                f'"{r["activity"]}" repeated by design (counted as rework because you included it)'
                if is_routine
                else f'Stop "{r["activity"]}" being done again'
            ),
            "why": (
                f'"{r["activity"]}" is done again {r["repeats"]:,} times in {r["cases"]:,} cases '
                f"({_pct(share)} of cases). Each repeat comes {fmt_duration(r['avg_gap_seconds'])} "
                f"after the step before it on average."
                + (f" {ROUTINE_REPEAT_NOTE}" if is_routine else "")
            ),
            "activity": r["activity"],
            "source_activity": None,
            "evidence": {"label": "Rework", "route": f"/rework/{event_log_id}", "query": {"activity": r["activity"]}},
            "cases_affected": r["cases"],
            "case_share": share,
            "hours_kind": "case",
            "hours_per_year": hours,
            "hours_formula": (
                f"{_num(total_h)} hours before repeats x {annual:.2f} to make a year x {_pct(rr)} "
                f"removed = {_num(hours)} case hours a year"
            ),
            "saving_per_year": saving,
            "saving_formula": saving_formula,
            "saving_basis": basis,
            "saving_missing": missing,
            "effort": effort,
            "effort_reason": effort_reason,
            "assumptions": assumptions,
            "initiative": {
                "metric": "rework_rate",
                "unit": "%",
                "baseline_value": rework_rate,
                "target_value": max(rework_rate - share * 100.0 * rr, 0.0),
            },
        })

    # Automation candidates.
    share_auto = fx["automation_share"]
    skipped: list[dict] = []
    auto_without_time = 0
    auto_items: list[dict] = []
    for a in base.get("automation", []):
        readiness = float(a.get("readiness_score") or 0.0)
        if readiness < MIN_READINESS:
            continue
        measured = _finite(a.get("avg_work_seconds"))
        if measured is not None and measured > 0:
            per_run, per_run_source = measured, "measured from the log"
        elif minutes_per_run:
            per_run, per_run_source = minutes_per_run * 60.0, "your input"
        else:
            auto_without_time += 1
            continue
        runs = int(a["frequency"])
        total_h = runs * per_run / 3600.0
        hours = total_h * annual * share_auto
        if hours <= 0:
            continue
        share = a["cases"] / total_cases if total_cases else 0.0
        cost = a.get("mean_logged_cost")
        if staff_rate is not None:
            saving = hours * staff_rate
            saving_formula = f"{_num(hours)} staff hours x {money(staff_rate)} per hour = {money(saving)} a year"
            basis, missing = "staff_rate", None
        elif cost is not None and cost > 0:
            saving = runs * annual * share_auto * cost
            saving_formula = (
                f"{runs:,} runs x {annual:.2f} x {_pct(share_auto)} automated x {money(cost)} logged "
                f"cost per run = {money(saving)} a year"
            )
            basis, missing = "logged_cost", None
        else:
            saving, saving_formula, basis, missing = None, None, None, "Set a staff cost per hour to see money."
        effort, effort_reason = _effort("automation", share, readiness)
        assumptions = [
            {"label": "Runs", "value": f"{runs:,} in {a['cases']:,} cases", "source": "measured from the log"},
            {"label": "Hands-on time per run", "value": fmt_duration(per_run), "source": per_run_source},
            span_assumption,
            _factor_assumption("automation_share", share_auto, "automation_share" in overridden),
            {"label": "Automation readiness", "value": f"{readiness:.0f} / 100 (volume, duration, rework, spread)", "source": "measured from the log"},
        ]
        if basis == "staff_rate":
            assumptions.append({"label": "Staff cost", "value": f"{money(staff_rate)} per hour", "source": "your input"})
        elif basis == "logged_cost":
            assumptions.append({"label": "Cost of one run", "value": f"{money(cost)}, the mean of the log's cost column", "source": "measured from the log"})
        auto_items.append({
            "id": _item_id("automation", a["activity"]),
            "type": "automation",
            "kind": "automation",
            "title": f'Automate "{a["activity"]}"',
            "why": (
                f'"{a["activity"]}" runs {runs:,} times in {a["cases"]:,} cases and takes '
                f"{fmt_duration(per_run)} of hands-on work each time. It scores {readiness:.0f} of 100 "
                f"on automation readiness, which weighs how often it runs, how long it takes, how "
                f"often it is redone and how many cases it is in."
            ),
            "activity": a["activity"],
            "source_activity": None,
            "evidence": {
                "label": "Automation candidates",
                "route": f"/bottlenecks/{event_log_id}",
                "query": {"view": "automation", "activity": a["activity"]},
            },
            "cases_affected": int(a["cases"]),
            "case_share": share,
            "hours_kind": "staff",
            "hours_per_year": hours,
            "hours_formula": (
                f"{runs:,} runs x {fmt_duration(per_run)} = {_num(total_h)} hours x {annual:.2f} to make "
                f"a year x {_pct(share_auto)} automated = {_num(hours)} staff hours a year"
            ),
            "saving_per_year": saving,
            "saving_formula": saving_formula,
            "saving_basis": basis,
            "saving_missing": missing,
            "effort": effort,
            "effort_reason": effort_reason,
            "assumptions": assumptions,
            "initiative": {
                "metric": "avg_case_duration",
                "unit": "seconds",
                "baseline_value": mean_dur,
                "target_value": max(mean_dur - runs * per_run * share_auto / max(total_cases, 1), 0.0),
            },
        })
    # Keep the steps that free the most hours.
    auto_items.sort(key=lambda i: -i["hours_per_year"])
    items.extend(auto_items[:MAX_PER_KIND])
    if auto_without_time:
        skipped.append({
            "type": "automation",
            "reason": (
                f"{auto_without_time} step{'s' if auto_without_time != 1 else ''} look ready to automate, "
                "but the log has one timestamp per event, so it does not show how long the work takes. "
                "Enter the hands-on minutes per run to include them."
            ),
        })

    # Out of the usual order, or a usual step skipped.
    cr = fx["conformance_reduction"]
    for d in base.get("deviations", []):
        total_h = d["excess_seconds"] * d["deviating_cases"] / 3600.0
        hours = total_h * annual * cr
        if hours <= 0:
            continue
        share = d["deviating_cases"] / total_cases if total_cases else 0.0
        saving, saving_formula, basis, missing = delay_money(hours)
        effort, effort_reason = _effort("conformance", share)
        if d["pattern"] == "skipped":
            title = f'Stop cases skipping "{d["activity"]}"'
            why = (
                f'"{d["activity"]}" happens in {_pct(d["usual_share"])} of cases. The '
                f"{d['deviating_cases']:,} cases that skip it take {fmt_duration(d['excess_seconds'])} "
                f"longer on average."
            )
            key = ("conf-skip", d["activity"])
            activity, source_activity = d["activity"], None
        else:
            title = f'Do "{d["first"]}" before "{d["second"]}"'
            why = (
                f'In {_pct(d["usual_share"])} of the cases that have both, "{d["first"]}" comes before '
                f'"{d["second"]}". The {d["deviating_cases"]:,} cases that do it the other way round '
                f"take {fmt_duration(d['excess_seconds'])} longer on average."
            )
            key = ("conf-order", d["first"], d["second"])
            activity, source_activity = d["second"], d["first"]
        assumptions = [
            {"label": "Deviating cases", "value": f"{d['deviating_cases']:,}", "source": "measured from the log"},
            {"label": "Extra time per deviating case", "value": f"{fmt_duration(d['excess_seconds'])} ({fmt_duration(d['mean_deviating_seconds'])} against {fmt_duration(d['mean_conforming_seconds'])})", "source": "measured from the log"},
            {"label": "Usual path", "value": "the log's own usual steps and order, not a designed model", "source": "fixed rule"},
            span_assumption,
            _factor_assumption("conformance_reduction", cr, "conformance_reduction" in overridden),
            *([{"label": "Cost of delay", "value": f"{money(delay_rate)} per case per day", "source": "your input"}] if delay_rate else []),
        ]
        items.append({
            "id": _item_id(*key),
            "type": "policy_conformance",
            "kind": "conformance",
            "title": title,
            "why": why,
            "activity": activity,
            "source_activity": source_activity,
            "evidence": {"label": "Conformance", "route": f"/conformance/{event_log_id}", "query": {}},
            "cases_affected": d["deviating_cases"],
            "case_share": share,
            "hours_kind": "case",
            "hours_per_year": hours,
            "hours_formula": (
                f"{d['deviating_cases']:,} cases x {fmt_duration(d['excess_seconds'])} extra = "
                f"{_num(total_h)} hours x {annual:.2f} to make a year x {_pct(cr)} brought in line "
                f"= {_num(hours)} case hours a year"
            ),
            "saving_per_year": saving,
            "saving_formula": saving_formula,
            "saving_basis": basis,
            "saving_missing": missing,
            "effort": effort,
            "effort_reason": effort_reason,
            "assumptions": assumptions,
            "initiative": {
                "metric": "avg_case_duration",
                "unit": "seconds",
                "baseline_value": mean_dur,
                "target_value": max(mean_dur - d["excess_seconds"] * d["deviating_cases"] * cr / max(total_cases, 1), 0.0),
            },
        })

    # Items on a small sample say so (app.services.evidence_rules).
    for item in items:
        item.setdefault("return_visit", False)
        item.setdefault("case_ending", False)
        if max_severity(item["cases_affected"], total_cases) == "info":
            item["sample_label"] = sample_label(item["cases_affected"], total_cases)
        else:
            item["sample_label"] = None

    # Rank: money first when any item has it, then hours.
    priced = [i for i in items if i["saving_per_year"] is not None]
    ranked_by = "money" if priced else "hours"
    items.sort(key=lambda i: (
        i["saving_per_year"] is None,
        -(i["saving_per_year"] or 0.0),
        -i["hours_per_year"],
        i["title"],
    ))
    items = items[:MAX_ITEMS]
    for n, item in enumerate(items, start=1):
        item["rank"] = n

    def basis_value(i: dict) -> float:
        return (i["saving_per_year"] or 0.0) if ranked_by == "money" else i["hours_per_year"]

    total_basis = sum(basis_value(i) for i in items)
    top3 = sum(basis_value(i) for i in items[:3])
    priced = [i for i in items if i["saving_per_year"] is not None]
    summary = {
        "items": len(items),
        "ranked_by": ranked_by,
        "total_hours_per_year": sum(i["hours_per_year"] for i in items),
        "case_hours_per_year": sum(i["hours_per_year"] for i in items if i["hours_kind"] == "case"),
        "staff_hours_per_year": sum(i["hours_per_year"] for i in items if i["hours_kind"] == "staff"),
        "total_saving_per_year": sum(i["saving_per_year"] for i in priced) if priced else None,
        "priced_items": len(priced),
        "top3_share": (top3 / total_basis) if total_basis > 0 else None,
    }

    notes = [
        span_note,
        "Case hours are time cases spend waiting or in progress. Cutting them makes cases "
        "finish sooner. Staff hours are hands-on work. The two are kept apart and priced "
        "with different rates.",
        "Waits count the hand-off into a step done for the first time in a case. The time "
        "before a repeat is counted under rework, so the two never count the same time.",
        "Policy items measure the extra time of cases that leave the usual path. That time "
        "can include waits listed above, so read the total as an upper bound.",
    ]
    if return_visits:
        notes.append(
            f"{len(return_visits)} hand-off{'s' if len(return_visits) != 1 else ''} start after the case had "
            "ended, for example a patient released and later coming back. That is time between visits, "
            + (
                "not a queue. They are included in the ranking because you asked for it, so read those "
                "items with care."
                if include_return_visits
                else "not a queue, so they are left out of the ranking and the totals."
            )
        )
    if case_endings:
        names = ", ".join(sorted({f'"{e["activity"]}"' for e in case_endings})[:3])
        notes.append(
            f"{len(case_endings)} wait{'s' if len(case_endings) != 1 else ''} lead into {names}, the step that ends "
            "most cases. That time is the case staying open until it is done, "
            + (
                "and it is included in the ranking because you asked for it, so read those items with care."
                if include_case_endings
                else "not a queue to cut, so it is left out of the ranking and the totals."
            )
        )
    if routine_repeats:
        names = ", ".join(f'"{r["activity"]}"' for r in routine_repeats[:4])
        notes.append(
            f"{names} {'is' if len(routine_repeats) == 1 else 'are'} repeated by design, like a regular lab test. "
            + (
                "They are counted as rework because you asked for it."
                if include_routine_repeats
                else "They are not rework, so they are left out of the ranking, the totals and the rework rate."
            )
        )
    if staff_rate is None and delay_rate is None and not has_cost:
        notes.append("No cost rate is set and the log has no cost column, so items show hours only.")

    factor_list = [
        {
            "key": k,
            "label": FACTOR_LABELS[k],
            "value": fx[k],
            "default": DEFAULT_FACTORS[k],
            "source": "your input" if k in overridden else "default, editable",
        }
        for k in DEFAULT_FACTORS
    ]

    return {
        "event_log_id": event_log_id,
        "total_cases": total_cases,
        "span": {
            "start": span.get("start"),
            "end": span.get("end"),
            "days": span_days,
            "annual_factor": annual,
            "note": span_note,
        },
        "rates": {
            "hourly_cost": staff_rate,
            "delay_cost_per_day": delay_rate,
            "has_cost_column": has_cost,
            "currency": currency or None,
            "configured": bool(staff_rate or delay_rate or has_cost),
        },
        "factors": factor_list,
        "minutes_per_run": minutes_per_run,
        "work_time_source": base.get("work_time_source", "none"),
        "baseline": {
            "mean_case_duration_seconds": base.get("mean_case_duration_seconds"),
            "rework_rate_pct": rework_rate,
        },
        "summary": summary,
        "items": items,
        "skipped": skipped,
        "notes": notes,
        "return_visits": return_visits,
        "return_visit_note": RETURN_VISIT_NOTE if return_visits else None,
        "include_return_visits": include_return_visits,
        "routine_repeats": routine_repeats,
        "routine_repeat_note": ROUTINE_REPEAT_NOTE if routine_repeats else None,
        "scheduled_waits": scheduled_waits,
        "include_routine_repeats": include_routine_repeats,
        "case_endings": case_endings,
        "case_ending_label": ending_label if case_endings else None,
        "case_ending_note": ENDING_NOTE if case_endings else None,
        "include_case_endings": include_case_endings,
    }


# ─── Cases at risk (only with a model that is already trained) ──────────────


def trained_outcome_models(event_log_id: Any) -> list[tuple[str, float]]:
    """``(kind, mtime)`` of the SLA outcome models saved for this log.

    Reads the model cache folder and nothing else: Blueprint never trains a
    model. The list goes into the result cache key, so a model trained later
    shows up on the next request.
    """
    import os
    import re

    from app.config import settings

    # The same folder as model_store._model_dir, without creating it.
    log_dir = os.path.join(
        settings.UPLOAD_DIR, "_model_cache", re.sub(r"[^A-Za-z0-9_.-]", "_", str(event_log_id)),
    )
    if not os.path.isdir(log_dir):
        return []
    found = []
    for name in sorted(os.listdir(log_dir)):
        if name.startswith("outcome__sla") and name.endswith(".pkl"):
            found.append((name[:-4], os.path.getmtime(os.path.join(log_dir, name))))
    return found


def cases_at_risk(df: pd.DataFrame, event_log_id: Any, kinds: list[str]) -> dict | None:
    """Open cases at the end of the log that a saved SLA model scores at 50%
    or more, or None when no saved model matches this log (and filter).

    Uses the newest matching model. Scores with the fold models, as the
    Cases at risk page does, but never trains the remaining-time or
    next-step models that page also uses.
    """
    from app.services import model_store
    from app.services.predictive import (
        PredictiveService,
        _assemble_X,
        _current_state_features,
        _score_rows,
    )

    if df.empty or not kinds:
        return None
    chash = model_store.content_hash(df)
    for kind in reversed(kinds):
        suffix = kind.split("__", 1)[1]
        payload = model_store.load_model(event_log_id, kind, content_hash=f"{chash}:{suffix}")
        if not payload or payload.get("degenerate") or payload.get("model") is None:
            continue
        try:
            sla = float(suffix[3:])
        except ValueError:
            continue
        svc = PredictiveService()
        as_of = svc._default_as_of(df)
        if as_of is None:
            return None
        current = _current_state_features(svc._open_case_prefixes(df, as_of))
        if current.empty:
            return {"sla_seconds": sla, "open_cases": 0, "at_risk": 0, "as_of": str(as_of)}
        case_ids = current["case_id"].tolist()
        probs = _score_rows(payload, _assemble_X(current, payload["activities"]), case_ids, "positive")
        return {
            "sla_seconds": sla,
            "open_cases": int(len(current)),
            "at_risk": int((np.asarray(probs) >= 0.5).sum()),
            "as_of": pd.Timestamp(as_of).isoformat(),
        }
    return None
