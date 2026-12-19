"""
Dashboard widget data.

- ``POST /widget``: data for one widget on a log the caller can read. The
  dashboard-wide filters are applied before computing.
- ``POST /shared/{share_token}/widgets/{widget_id}``: the same for a public
  shared dashboard, without auth. The log, kind, params and filters all come
  from the stored dashboard, never from the request.
- ``GET /sources``: every ready event log the caller can read, across projects.
- ``GET /filter-options``: activities, resources, time range and attribute
  values across a set of logs, for the dashboard filter bar.

The numbers come from ``app.services.dashboard_metrics``; results are cached
per log with the shared mining result cache.
"""

import logging
from uuid import UUID

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._mining_deps import (
    _apply_filters,
    _assert_event_log_access,
    _current_user_ctx,
    _get_cached,
    _load_event_log_and_df,
    _run_in_thread,
    _set_cached,
)
from app.api.deps import get_current_active_user
from app.database import get_db
from app.models import Dashboard, EventLog, Project, User, UserRole
from app.models.event_log import EventLogStatus
from app.schemas.mining import ProcessFilter
from app.services.dashboard_access import dashboard_may_read_log, redact_for_public
from app.services.dashboard_metrics import (
    WidgetParamError,
    compute_widget,
    normalize_params,
    widget_to_request,
)
from app.services.ingestion import (
    ACTIVITY_COL,
    CASE_COL,
    COST_COL,
    RESOURCE_COL,
    TIMESTAMP_COL,
)

logger = logging.getLogger(__name__)

router = APIRouter()

MAX_FILTER_OPTION_LOGS = 20
MAX_ATTRIBUTE_VALUES = 50
MAX_ATTRIBUTE_CARDINALITY = 100


class WidgetDataRequest(BaseModel):
    event_log_id: UUID
    kind: str
    filters: ProcessFilter | None = None
    params: dict | None = Field(default=None)


def _filters_key(filters: ProcessFilter | None) -> dict | None:
    return filters.model_dump(mode="json", exclude_none=True) if filters else None


def _build_envelope(
    event_log: EventLog,
    df: pd.DataFrame,
    kind: str,
    params: dict,
    filters: ProcessFilter | None,
    reference_model: dict | None,
) -> dict:
    """Apply the filters, compute the widget and wrap it in the response envelope."""
    total_cases = int(df[CASE_COL].nunique())
    filtered = _apply_filters(df, filters)
    result = compute_widget(filtered, kind, params, reference_model=reference_model)
    return {
        "kind": kind,
        "event_log_id": str(event_log.id),
        "event_log_name": event_log.name,
        "total_cases": total_cases,
        "filtered_cases": result["filtered_cases"],
        "time_range": result["time_range"],
        "data": result["data"],
    }


async def _compute_envelope(
    event_log: EventLog,
    df: pd.DataFrame,
    kind: str,
    params: dict,
    filters: ProcessFilter | None,
) -> dict:
    reference_model = None
    if kind == "conformance":
        # Same model choice as GET /mining/conformance/{id}: a reference model
        # stored next to the log wins over auto-discovery.
        from app.services.log_builder_recipes import read_reference_model_sidecar

        reference_model = read_reference_model_sidecar(event_log.file_path)
    try:
        return await _run_in_thread(
            _build_envelope, event_log, df, kind, params, filters, reference_model
        )
    except WidgetParamError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Dashboard widget %s failed: %s", kind, e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Widget computation failed: {str(e)}",
        )


def _normalize_or_400(kind: str, params: dict | None) -> dict:
    try:
        return normalize_params(kind, params)
    except WidgetParamError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.post("/widget")
async def get_widget_data(
    body: WidgetDataRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Data for one dashboard widget. Same access rule as every mining endpoint."""
    params = _normalize_or_400(body.kind, body.params)
    await _assert_event_log_access(body.event_log_id, db, current_user)

    analysis = f"dashboard:{body.kind}"
    cache_params = {"params": params, "filters": _filters_key(body.filters)}
    cached = _get_cached(body.event_log_id, analysis, cache_params)
    if cached is not None:
        return cached

    event_log, df = await _load_event_log_and_df(body.event_log_id, db, current_user)
    envelope = await _compute_envelope(event_log, df, body.kind, params, body.filters)
    _set_cached(body.event_log_id, analysis, envelope, cache_params)
    return envelope


@router.post("/shared/{share_token}/widgets/{widget_id}")
async def get_shared_widget_data(
    share_token: str,
    widget_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Widget data for a public shared dashboard. No authentication.

    Everything comes from the stored dashboard: the widget's log, kind and
    params, and the filters in ``dashboard.layout.filters``. Any request body
    is ignored. The log must belong to the dashboard's project, or for a
    cross-project dashboard to a project its creator can access. The
    project's privacy config is applied with the viewer role's rules.
    """
    result = await db.execute(select(Dashboard).where(Dashboard.share_token == share_token))
    dashboard = result.scalar_one_or_none()
    if dashboard is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared dashboard not found")
    if not dashboard.is_shared:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This dashboard is not currently shared",
        )
    from app.api.dashboards import share_link_expired

    if share_link_expired(dashboard):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This share link has expired. Ask the person who sent it for a new one.",
        )

    widget = next(
        (
            w for w in (dashboard.widgets or [])
            if isinstance(w, dict) and str(w.get("id")) == widget_id
        ),
        None,
    )
    if widget is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Widget not found")
    request = widget_to_request(widget)
    if request is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This widget has no data")
    kind, raw_params = request
    params = _normalize_or_400(kind, raw_params)

    config = widget.get("config") if isinstance(widget.get("config"), dict) else {}
    try:
        event_log_id = UUID(str(config.get("eventLogId")))
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This widget has no event log")

    raw_filters = (dashboard.layout or {}).get("filters") if isinstance(dashboard.layout, dict) else None
    try:
        filters = ProcessFilter.model_validate(raw_filters) if raw_filters else None
    except ValidationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The dashboard's stored filters are invalid",
        )

    event_log = await db.get(EventLog, event_log_id)
    log_project = await db.get(Project, event_log.project_id) if event_log is not None else None
    creator = await db.get(User, dashboard.created_by) if dashboard.project_id is None else None
    if not dashboard_may_read_log(dashboard, event_log, log_project, creator):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")

    # Anonymous request: no role scope, plus a scope of its own so shared
    # results never share cache entries with logged-in users' results.
    _current_user_ctx.set(None)
    analysis = f"dashboard:{kind}"
    cache_params = {"params": params, "filters": _filters_key(filters), "_scope": "shared"}
    cached = _get_cached(event_log_id, analysis, cache_params)
    if cached is not None:
        return cached

    event_log, df = await _load_event_log_and_df(event_log_id, db, None)
    from app.models import PrivacyConfig

    pc_result = await db.execute(
        select(PrivacyConfig).where(PrivacyConfig.project_id == event_log.project_id)
    )
    privacy_config = pc_result.scalar_one_or_none()
    if privacy_config is not None:
        df = await _run_in_thread(redact_for_public, df, privacy_config)

    envelope = await _compute_envelope(event_log, df, kind, params, filters)
    _set_cached(event_log_id, analysis, envelope, cache_params)
    return envelope


def _visible_logs_query(user: User):
    from app.models.event_log import unbuilt_clause

    query = (
        select(EventLog, Project)
        .join(Project, EventLog.project_id == Project.id)
        .where(EventLog.status == EventLogStatus.ready, EventLog.hidden.is_(False))
        # Uploads left at the mapping step have no cases to chart (P2-2).
        .where(~unbuilt_clause())
    )
    if user.role != UserRole.admin:
        visible = Project.created_by == user.id
        if user.team_id is not None:
            visible = visible | (Project.team_id == user.team_id)
        query = query.where(visible)
    return query


@router.get("/sources")
async def list_sources(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Every ready, non-hidden event log the caller can read, across projects."""
    rows = (await db.execute(_visible_logs_query(current_user))).all()
    sources = [
        {
            "id": str(log.id),
            "name": log.name,
            "project_id": str(project.id),
            "project_name": project.name,
            "total_cases": int(log.total_cases or 0),
            "log_type": log.log_type or "standard",
            "created_at": log.created_at.isoformat() if log.created_at else None,
        }
        for log, project in rows
    ]
    sources.sort(key=lambda s: (s["project_name"].casefold(), s["name"].casefold(), s["id"]))
    return sources


def _utc_iso(value) -> str:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("UTC")
    return stamp.isoformat()


def _log_filter_options(df: pd.DataFrame) -> dict:
    """Filter values of one log: activities, resources, time range, attributes."""
    activities = sorted({str(a) for a in df[ACTIVITY_COL].dropna().unique()})
    resources: list[str] = []
    if RESOURCE_COL in df.columns:
        resources = sorted({str(r) for r in df[RESOURCE_COL].dropna().unique()})
    time_range = None
    if len(df):
        time_range = {
            "start": _utc_iso(df[TIMESTAMP_COL].min()),
            "end": _utc_iso(df[TIMESTAMP_COL].max()),
        }
    skip = {CASE_COL, ACTIVITY_COL, TIMESTAMP_COL, RESOURCE_COL, COST_COL}
    attributes: dict[str, list[str]] = {}
    for col in df.columns:
        if col in skip:
            continue
        series = df[col]
        try:
            # A cheap look at the first rows rules out id-like columns before
            # counting distinct values over the whole log.
            if series.head(50_000).nunique() > MAX_ATTRIBUTE_CARDINALITY:
                continue
            values = series.dropna().unique()
        except TypeError:  # unhashable cell values such as lists
            continue
        if 1 < len(values) <= MAX_ATTRIBUTE_CARDINALITY:
            attributes[col] = sorted({str(v) for v in values})
    return {
        "activities": activities,
        "resources": resources,
        "time_range": time_range,
        "attributes": attributes,
    }


@router.get("/filter-options")
async def get_filter_options(
    event_log_ids: str = Query("", description="Comma-separated event log ids"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Union of the filter values across the given logs."""
    ids: list[UUID] = []
    for raw in event_log_ids.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            log_id = UUID(raw)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid event log id: {raw}",
            )
        if log_id not in ids:
            ids.append(log_id)
    if len(ids) > MAX_FILTER_OPTION_LOGS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"At most {MAX_FILTER_OPTION_LOGS} event logs per request",
        )

    activities: set[str] = set()
    resources: set[str] = set()
    attributes: dict[str, set[str]] = {}
    start = end = None
    for log_id in ids:
        await _assert_event_log_access(log_id, db, current_user)
        options = _get_cached(log_id, "dashboard:filter_options")
        if options is None:
            _event_log, df = await _load_event_log_and_df(log_id, db, current_user)
            options = await _run_in_thread(_log_filter_options, df)
            _set_cached(log_id, "dashboard:filter_options", options)
        activities.update(options["activities"])
        resources.update(options["resources"])
        for col, values in options["attributes"].items():
            attributes.setdefault(col, set()).update(values)
        if options["time_range"]:
            s = pd.Timestamp(_utc_iso(options["time_range"]["start"]))
            e = pd.Timestamp(_utc_iso(options["time_range"]["end"]))
            start = s if start is None or s < start else start
            end = e if end is None or e > end else end

    return {
        "activities": sorted(activities),
        "resources": sorted(resources),
        "time_range": (
            {"start": start.isoformat(), "end": end.isoformat()} if start is not None else None
        ),
        "attributes": [
            {"column": col, "values": sorted(values)[:MAX_ATTRIBUTE_VALUES]}
            for col, values in sorted(attributes.items())
        ],
    }
