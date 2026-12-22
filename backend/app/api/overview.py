"""
Executive Overview endpoint.

Aggregates cross-project KPIs for the current user into a single payload
used by the /overview frontend page. The goal is a one-glance view of
cases, alerts, initiatives, throughput density, and value impact without the
user needing to open individual projects.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from uuid import UUID

from app.api._mining_deps import (
    ProcessFilter,
    process_filter_query,
    _current_user_ctx,
    _get_cached,
    _load_event_log_and_df,
    _run_in_thread,
    _set_cached,
)
from app.api.deps import get_current_active_user
from app.database import get_db
from app.models.alert import Alert
from app.models.event_log import EventLog, EventLogStatus
from app.models.initiative import Initiative
from app.models.project import Project
from app.models.user import User, UserRole
from app.services import log_settings
from app.services.dashboard_metrics import (
    HEALTH_FORMULA,
    MIN_PERIOD_CASES,
    change_pct,
    compute_log_summary,
)


logger = logging.getLogger(__name__)

router = APIRouter()

# GET /overview/metrics loads a dataframe per log, so it measures only the
# most recent logs and lists the rest under "skipped".
OVERVIEW_METRICS_MAX_LOGS = 25


def _visible_project_filter(user: User):
    """Row-level filter: admins see everything, others see their own or
    their team's projects."""
    if user.role == UserRole.admin:
        return None
    conditions = [Project.created_by == user.id]
    if user.team_id is not None:
        conditions.append(Project.team_id == user.team_id)
    return or_(*conditions)


@router.get("/overview")
async def get_overview(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return an executive overview payload aggregated across every project the
    current user can see:

    - totals: projects, event logs, cases, events, activities, and
      avg_events_per_case (a throughput-density proxy — see note below)
    - alerts: total, active, triggered in the last 24h
    - initiatives: total, active, achieved, realized savings
    - working_capital: which logs have a `cost_column` mapped (a pointer to
      cost-tracked projects — per-case dollar rollups are computed lazily by
      the Initiatives cost calculator, not here)
    - recent_event_logs: the 5 most recently created logs with their project

    NOTE: this endpoint intentionally never loads an event-log dataframe, so it
    reports `avg_events_per_case` (events ÷ cases) as a cheap density metric.
    That is NOT case cycle time (first-to-last event duration) — real cycle
    time lives on the per-log Bottlenecks / Performance views.
    """

    proj_filter = _visible_project_filter(current_user)

    # --- Projects ---
    proj_q = select(Project)
    if proj_filter is not None:
        proj_q = proj_q.where(proj_filter)
    projects = (await db.execute(proj_q)).scalars().all()
    project_ids = [p.id for p in projects]

    if not project_ids:
        return _empty_overview(project_count=0)

    proj_by_id = {p.id: p for p in projects}

    # --- Event logs ---
    logs_q = select(EventLog).where(EventLog.project_id.in_(project_ids))
    logs = (await db.execute(logs_q)).scalars().all()
    # One count for every page: the logs a user can open, object-centric ones
    # included, hidden flattened views and unbuilt uploads left out (same as
    # GET /projects).
    visible_logs = [l for l in logs if not l.hidden and l.is_built]
    ocel_logs = [l for l in visible_logs if (l.log_type or "standard") == "ocel"]
    ready_logs = [
        l for l in logs
        if l.status == EventLogStatus.ready
        and not l.hidden
        and (l.log_type or "standard") == "standard"
        and l.is_built
    ]

    total_cases = sum(int(l.total_cases or 0) for l in ready_logs)
    total_events = sum(int(l.total_events or 0) for l in ready_logs)
    activity_union: set[str] = set()
    for l in ready_logs:
        for a in (l.activities_list or []):
            activity_union.add(str(a))

    # --- Throughput density (NOT cycle time) ---
    # Real case cycle time needs per-case durations, which would mean loading
    # every CSV. To keep this endpoint dataframe-free we report events ÷ cases —
    # a cheap density proxy the UI labels honestly as "Throughput density".
    # Cycle time proper is on the per-log Bottlenecks view.
    avg_events_per_case = (
        total_events / total_cases if total_cases > 0 else 0.0
    )

    # --- Alerts ---
    alerts_q = select(Alert).where(
        Alert.project_id.in_(project_ids)
    )
    alerts = (await db.execute(alerts_q)).scalars().all()
    active_alerts = [a for a in alerts if a.is_active]
    now = datetime.now(timezone.utc)
    last_24h = now - timedelta(hours=24)
    triggered_24h = [
        a for a in alerts
        if a.last_triggered is not None and a.last_triggered >= last_24h
    ]

    # --- Initiatives ---
    init_q = select(Initiative).where(Initiative.project_id.in_(project_ids))
    initiatives = (await db.execute(init_q)).scalars().all()
    active_initiatives = [i for i in initiatives if i.status == "active"]
    achieved_initiatives = [i for i in initiatives if i.status == "achieved"]
    realized_savings = sum(
        float(i.estimated_annual_savings or 0.0) for i in initiatives
    )

    # --- Working capital (opt-in: any log with cost_column set) ---
    cost_logs = [l for l in ready_logs if l.cost_column]
    working_capital: Optional[dict] = None
    if cost_logs:
        # Pointer only: we never load dataframes here, so rather than promise a
        # dollar figure we can't compute (the old payload returned total_cost /
        # cost_per_case = null on every call) we report *which* logs have a cost
        # column mapped. The per-case dollar rollup is computed on demand by the
        # Initiatives cost-per-case calculator.
        working_capital = {
            "logs_with_cost": len(cost_logs),
            "logs": [
                {
                    "id": str(l.id),
                    "name": l.name,
                    "project_id": str(l.project_id),
                    "project_name": proj_by_id.get(l.project_id).name
                    if proj_by_id.get(l.project_id)
                    else None,
                    "total_cases": int(l.total_cases or 0),
                }
                for l in cost_logs
            ],
        }

    # --- Recent event logs (for the activity feed) ---
    recent_logs = sorted(
        ready_logs,
        key=lambda l: l.created_at or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )[:5]
    recent_event_logs = [
        {
            "id": str(l.id),
            "name": l.name,
            "project_id": str(l.project_id),
            "project_name": proj_by_id.get(l.project_id).name if proj_by_id.get(l.project_id) else None,
            "total_cases": int(l.total_cases or 0),
            "total_events": int(l.total_events or 0),
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }
        for l in recent_logs
    ]

    initiative_projects = {i.project_id for i in initiatives}
    return {
        "totals": {
            "projects": len(projects),
            "event_logs": len(visible_logs),
            "ocel_logs": len(ocel_logs),
            # Ready standard logs: the ones the health metrics measure.
            "measured_logs": len(ready_logs),
            "total_cases": total_cases,
            "total_events": total_events,
            "total_activities": len(activity_union),
            "avg_events_per_case": round(avg_events_per_case, 2),
        },
        "alerts": {
            "total": len(alerts),
            "active": len(active_alerts),
            "triggered_last_24h": len(triggered_24h),
        },
        "initiatives": {
            "total": len(initiatives),
            "active": len(active_initiatives),
            "achieved": len(achieved_initiatives),
            "realized_savings": round(realized_savings, 2),
            # Where the savings card links: one project opens its list, more
            # open the all-projects view.
            "projects": len(initiative_projects),
            "project_id": str(next(iter(initiative_projects))) if len(initiative_projects) == 1 else None,
        },
        "working_capital": working_capital,
        "recent_event_logs": recent_event_logs,
    }


def _empty_overview(project_count: int) -> dict:
    return {
        "totals": {
            "projects": project_count,
            "event_logs": 0,
            "ocel_logs": 0,
            "measured_logs": 0,
            "total_cases": 0,
            "total_events": 0,
            "total_activities": 0,
            "avg_events_per_case": 0.0,
        },
        "alerts": {"total": 0, "active": 0, "triggered_last_24h": 0},
        "initiatives": {
            "total": 0,
            "active": 0,
            "achieved": 0,
            "realized_savings": 0.0,
            "projects": 0,
            "project_id": None,
        },
        "working_capital": None,
        "recent_event_logs": [],
    }


# ─── Overview metrics ────────────────────────────────────────────────────────


def _skip_reason(exc: Exception) -> str:
    """Short, human reason for a log that could not be measured."""
    if isinstance(exc, HTTPException):
        text = str(exc.detail).split(". ")[0].strip().rstrip(".")
        return text[:120] or "Could not load the event log"
    return "Could not compute metrics for this log"


def _case_weighted(entries: list[dict], key: str, weight_key: str = "cases") -> float | None:
    pairs = [
        (e[key], e[weight_key])
        for e in entries
        if e.get(key) is not None and e[weight_key] > 0
    ]
    weight = sum(c for _, c in pairs)
    if not weight:
        return None
    return sum(v * c for v, c in pairs) / weight


def _parse_log_sla(values) -> dict[str, float]:
    """``["<log id>:<days>", ...]`` to ``{log id: days}``. Bad entries are
    dropped: a stale browser setting must not fail the page."""
    out: dict[str, float] = {}
    if not isinstance(values, (list, tuple)):
        return out
    for raw in values:
        log_id, _, days = str(raw).partition(":")
        try:
            d = float(days)
        except ValueError:
            continue
        if 0 < d <= 3650 and log_id:
            out[log_id.strip()] = d
    return out


SLA_RULE = (
    "Each log is measured against its own target: the one someone on the team set for it, or else the 80th percentile of "
    "its case durations, rounded up. The 7, 14 and 30 day switch on the Overview replaces every target at once."
)


SUMMARY_CACHE_KIND = "overview:summary:v4"


def _target_for(log, sla_days: float | None, custom: dict[str, float] | None) -> tuple[float | None, str, str | None]:
    """The SLA target a log is measured against: the Overview switch, else
    the target saved in the log's settings, else an old browser target,
    else None (derived from the log)."""
    if sla_days is not None:
        return float(sla_days), "override", None
    saved = log_settings.sla_target_of(log.settings)
    if saved is not None:
        return saved, "custom", log_settings.sla_set_by(log.settings)
    if custom and str(log.id) in custom:
        # Older browsers sent targets kept in localStorage.
        return custom[str(log.id)], "custom", None
    return None, "derived", None


async def _log_summary(
    log, db: AsyncSession, user: User, *, sla_days: float | None = None,
    custom: dict[str, float] | None = None, filters=None,
) -> dict:
    """``compute_log_summary`` for one log with its target, cached. The
    Overview, the project page and Process health all read this, so one log
    has one health score."""
    from app.api._mining_deps import _filter_cache_params

    target, source, set_by = _target_for(log, sla_days, custom)
    cache_params = _filter_cache_params(filters, {"sla_days": target, "sla_source": source, "sla_set_by": set_by})
    # Scope cached summaries by role, like every mining result.
    _current_user_ctx.set(user)
    summary = _get_cached(log.id, SUMMARY_CACHE_KIND, cache_params)
    if summary is None:
        _event_log, df = await _load_event_log_and_df(log.id, db, user, filters=filters)
        summary = await _run_in_thread(
            compute_log_summary, df, sla_days=target, sla_source=source, sla_set_by=set_by,
        )
        _set_cached(log.id, SUMMARY_CACHE_KIND, summary, cache_params)
    return summary


def _entry(log, project, summary: dict) -> dict:
    keys = (
        "cases", "median_cycle_time_s", "avg_cycle_time_s", "median_cycle_time_current_s",
        "median_cycle_time_previous_s", "cycle_time_change_pct", "throughput_current", "throughput_previous",
        "throughput_change_pct", "trend_note", "period_days", "sla_breach_rate", "rework_rate", "total_cost",
        "cost_per_case", "health_score", "health_band", "health_note", "health_parts", "sla_days", "sla_source",
        "sla_label", "sla_set_by", "sparkline",
    )
    return {
        "event_log_id": str(log.id),
        "name": log.name,
        "project_id": str(log.project_id),
        "project_name": project.name if project else None,
        **{k: summary.get(k) for k in keys},
    }


@router.get("/overview/metrics/logs/{event_log_id}")
async def get_log_health(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """One log's health numbers, measured against its own target (the one
    saved in its settings, else its typical duration). The same score the
    Overview and the project page show for the log, with its parts
    (``health_parts``) and the formula. Process health reads this."""
    from app.api._mining_deps import _assert_event_log_access

    await _assert_event_log_access(event_log_id, db, current_user)
    log = (await db.execute(select(EventLog).where(EventLog.id == event_log_id))).scalar_one_or_none()
    if log is None:
        raise HTTPException(status_code=404, detail="Event log not found")
    project = (await db.execute(select(Project).where(Project.id == log.project_id))).scalar_one_or_none()
    summary = await _log_summary(log, db, current_user, filters=filters)
    return {**_entry(log, project, summary), "health_formula": HEALTH_FORMULA, "filtered": filters is not None}


@router.get("/overview/metrics")
async def get_overview_metrics(
    sla_days: float | None = Query(
        None, gt=0, le=3650,
        description="One SLA target in days for every log (the Overview switch). Leave out to use each log's own target.",
    ),
    log_sla: list[str] | None = Query(
        None,
        description="Per-log targets as <event log id>:<days>, repeated. Used when sla_days is not set.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Cycle time, throughput, SLA, rework, cost and a health score per log.

    Same visibility rule as ``/overview``: ready, non-hidden standard logs in
    the projects the user can see. The most recent 25 are measured with
    ``compute_log_summary`` (cached per log); older ones and logs that fail
    to load are listed under ``skipped``. The rollup sums throughput across
    logs and weights rates, health and the typical cycle time (the mean of
    per-log medians) by case count. The cycle-time change compares per-log
    medians over the cases that ended in each log's current and previous
    period, weighted by those case counts. Rollup changes only count logs
    whose ``trend_note`` is None; ``rollup.trend_note`` says what was left out.
    """
    proj_filter = _visible_project_filter(current_user)
    proj_q = select(Project)
    if proj_filter is not None:
        proj_q = proj_q.where(proj_filter)
    projects = (await db.execute(proj_q)).scalars().all()
    proj_by_id = {p.id: p for p in projects}

    logs: list = []
    if proj_by_id:
        logs_q = select(EventLog).where(EventLog.project_id.in_(list(proj_by_id)))
        logs = [
            l for l in (await db.execute(logs_q)).scalars().all()
            if l.status == EventLogStatus.ready
            and not l.hidden
            and (l.log_type or "standard") == "standard"
            and l.is_built
        ]
    logs.sort(
        key=lambda l: l.created_at or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )

    entries: list[dict] = []
    failed: list[dict] = []
    custom = {} if sla_days is not None else _parse_log_sla(log_sla)
    for log in logs[:OVERVIEW_METRICS_MAX_LOGS]:
        try:
            summary = await _log_summary(log, db, current_user, sla_days=sla_days, custom=custom)
        except Exception as exc:  # noqa: BLE001 - one bad log must not fail the page
            if not isinstance(exc, HTTPException):
                logger.warning("overview metrics failed for log %s: %s", log.id, exc)
            failed.append(
                {"event_log_id": str(log.id), "name": log.name, "reason": _skip_reason(exc)}
            )
            continue
        project = proj_by_id.get(log.project_id)
        entries.append(_entry(log, project, summary))

    throughput_current = sum(e["throughput_current"] for e in entries)
    throughput_previous = sum(e["throughput_previous"] for e in entries)
    cost_entries = [e for e in entries if e["total_cost"] is not None]
    total_cost = sum(e["total_cost"] for e in cost_entries) if cost_entries else None
    cost_cases = sum(e["cases"] for e in cost_entries)
    health = _case_weighted(entries, "health_score")
    # Period cycle times are weighted by the cases that ended in that period.
    cycle_current = _case_weighted(entries, "median_cycle_time_current_s", "throughput_current")
    cycle_previous = _case_weighted(entries, "median_cycle_time_previous_s", "throughput_previous")
    # The rollup changes only count logs whose own periods make a trend. A
    # finished extract's tail or a handful of cases would swamp them (A-016).
    trending = [e for e in entries if e["trend_note"] is None]
    trend_cycle_current = _case_weighted(trending, "median_cycle_time_current_s", "throughput_current")
    trend_cycle_previous = _case_weighted(trending, "median_cycle_time_previous_s", "throughput_previous")
    trend_throughput_current = sum(e["throughput_current"] for e in trending)
    trend_throughput_previous = sum(e["throughput_previous"] for e in trending)
    left_out = len(entries) - len(trending)
    if not entries:
        rollup_trend_note = None
    elif not trending:
        rollup_trend_note = (
            "No measured log has a period comparison that is a trend (each has fewer than "
            f"{MIN_PERIOD_CASES} cases per period or ended more than one period ago)."
        )
    elif left_out:
        rollup_trend_note = (
            f"The changes cover {len(trending)} of {len(entries)} logs. The other {left_out} have "
            f"fewer than {MIN_PERIOD_CASES} cases per period or ended more than one period ago."
        )
    else:
        rollup_trend_note = None
    skipped = failed + [
        {"event_log_id": str(log.id), "name": log.name, "reason": "limit"}
        for log in logs[OVERVIEW_METRICS_MAX_LOGS:]
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        # None when each log uses its own target (see each log's sla_label).
        "sla_days": (int(sla_days) if float(sla_days).is_integer() else sla_days) if sla_days is not None else None,
        "sla_mode": "override" if sla_days is not None else "per_log",
        "sla_rule": SLA_RULE,
        "health_formula": HEALTH_FORMULA,
        # sla_breach_rate and rework_rate are ratios from 0 to 1 here;
        # GET /mining/rework reports a percent (A-020).
        "rate_unit": "ratio",
        "rollup": {
            "logs_measured": len(entries),
            "cases": sum(e["cases"] for e in entries),
            "typical_cycle_time_s": _case_weighted(entries, "median_cycle_time_s"),
            "typical_cycle_time_current_s": cycle_current,
            "typical_cycle_time_previous_s": cycle_previous,
            "cycle_time_change_pct": change_pct(trend_cycle_current, trend_cycle_previous) if trending else None,
            "sla_breach_rate": _case_weighted(entries, "sla_breach_rate"),
            "rework_rate": _case_weighted(entries, "rework_rate"),
            "total_cost": total_cost,
            "cost_per_case": (total_cost / cost_cases) if total_cost is not None and cost_cases else None,
            "throughput_current": throughput_current,
            "throughput_previous": throughput_previous,
            "throughput_change_pct": (
                change_pct(trend_throughput_current, trend_throughput_previous) if trending else None
            ),
            "trend_note": rollup_trend_note,
            "health_score": round(health, 1) if health is not None else None,
        },
        "logs": entries,
        "skipped": skipped,
    }
