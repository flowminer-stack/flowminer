"""
Shared mining helpers used across the mining-adjacent routers.

These were previously private helpers inside ``app.api.mining`` that other
routers (ai, bi, competitive, scorecards, task_mining, ocel, event_logs) and
the MCP server reached into directly — a router-imports-router smell. They are
relocated here, in the api-deps layer, so consumers depend on a shared
dependency module rather than on a sibling router. Kept byte-for-byte
equivalent to the originals; only their home moved.

This lives in its own module (rather than ``app.api.deps``) so the heavy
pandas / mining_engine imports stay out of the lightweight auth-dependency
module that nearly every router imports.
"""

import asyncio
import functools
import hashlib
import json
import logging
import os
from contextvars import ContextVar
from uuid import UUID

import pandas as pd
from fastapi import HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _user_can_access_project
from app.models import EventLog, Project, User
from app.schemas.mining import ProcessFilter
from app.services.dashboard_metrics import ranked_variants
from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL
from app.services.mining_engine import mining_engine
from app.services import log_settings

# Shared mining result cache (Redis-backed, with in-process fallback).
# Using a shared cache means multi-worker deployments don't recompute the
# same discovery/conformance/etc. per worker.
from app.services.infra.result_cache import (
    cache_clear_event_log,
    cache_get,
    cache_set,
)

logger = logging.getLogger(__name__)

# Detail of the 422 an analysis returns when the filters match no case. The
# frontend matches on its start to show "no cases match" instead of an error.
FILTERED_TO_ZERO_DETAIL = "No cases match the active filters. Remove or change a filter to see results."


async def _run_in_thread(func, *args, **kwargs):
    """Run a blocking function in the threadpool so it doesn't block the event loop.

    Every CPU-heavy mining_engine call should be dispatched through this
    instead of being awaited directly. Using asyncio.to_thread is cheap and
    means concurrent requests can make progress on the event loop while one
    request's mining is in flight.
    """
    if kwargs:
        return await asyncio.to_thread(functools.partial(func, *args, **kwargs))
    return await asyncio.to_thread(func, *args)


def _make_params_hash(params: dict | None) -> str:
    """Create a deterministic hash for a set of parameters."""
    if not params:
        return "none"
    serialized = json.dumps(params, sort_keys=True, default=str)
    return hashlib.sha256(serialized.encode()).hexdigest()


# Contextvar set by _assert_event_log_access at the top of every request.
# Used by the cache key scoping below so redacted results can't leak
# between roles on a cache hit.
_current_user_ctx: ContextVar[User | None] = ContextVar("mining_current_user", default=None)


def _scope_params(params: dict | None, event_log_id: UUID | str | None = None) -> dict:
    """Expand the cache params with a privacy scope (see _current_user_ctx)
    and a hash of the log's step roles, so a settings change recomputes."""
    scoped = dict(params or {})
    user = _current_user_ctx.get()
    if user is not None:
        scoped["_role"] = getattr(user.role, "value", str(user.role))
    if event_log_id is not None:
        roles_hash = log_settings.hash_for(event_log_id)
        if roles_hash:
            scoped["_roles"] = roles_hash
    return scoped


def _get_cached(event_log_id: UUID, analysis_type: str, params: dict | None = None) -> dict | None:
    return cache_get(str(event_log_id), analysis_type, _make_params_hash(_scope_params(params, event_log_id)))


def _set_cached(event_log_id: UUID, analysis_type: str, result: dict, params: dict | None = None):
    cache_set(str(event_log_id), analysis_type, result, _make_params_hash(_scope_params(params, event_log_id)))


def _clear_cache_for_event_log(event_log_id: UUID):
    """Remove all cached results for a given event log (called when column mapping changes)."""
    cache_clear_event_log(str(event_log_id))


async def clear_project_result_caches(project_id: UUID, db: AsyncSession) -> int:
    """Remove the cached results of every event log in a project.

    The mining routers, the competitive analytics router and dashboard
    widgets all cache per event log, keyed by role. Results computed under
    the old privacy settings would keep serving raw or redacted data after a
    change, so the privacy route calls this. Returns the number of logs.
    """
    log_ids = (
        await db.execute(select(EventLog.id).where(EventLog.project_id == project_id))
    ).scalars().all()
    for log_id in log_ids:
        _clear_cache_for_event_log(log_id)
    return len(log_ids)


async def privacy_redaction(project_id: UUID, db: AsyncSession, user: User | None) -> dict | None:
    """The ``anonymize_df`` arguments the project's privacy config imposes on
    ``user``, or None when the user sees raw data.

    Admins always see raw data. Analysts and viewers see raw data only when
    their role is allowed it and no column is pseudonymised for everyone.
    Every path that hands log data to a user (mining, download, XES export)
    uses this one rule.
    """
    from app.models import PrivacyConfig, UserRole

    if user is None or user.role == UserRole.admin:
        return None
    pc = (
        await db.execute(select(PrivacyConfig).where(PrivacyConfig.project_id == project_id))
    ).scalar_one_or_none()
    if pc is None:
        return None
    role_sees_raw = (
        (user.role == UserRole.analyst and bool(pc.analyst_sees_raw))
        or (user.role == UserRole.viewer and bool(pc.viewer_sees_raw))
    )
    if role_sees_raw and not (pc.anonymize_resources or pc.anonymize_case_ids or pc.masked_columns):
        return None
    return {
        "anonymize_resources": bool(pc.anonymize_resources) or not role_sees_raw,
        "anonymize_case_ids": bool(pc.anonymize_case_ids) or not role_sees_raw,
        "masked_columns": list(pc.masked_columns or []),
    }


async def _assert_event_log_access(event_log_id: UUID, db: AsyncSession, user: User) -> None:
    """Lightweight authorization check used BEFORE the result cache lookup.

    Without this, a cached mining result would leak to any authenticated user
    who guesses the event_log_id, because the cache bypasses the row fetch
    inside ``_load_event_log_and_df``. This helper does a small two-row lookup
    (event_log + project) and raises 404 if the caller can't access the
    parent project. It also binds ``user`` to the cache-scope contextvar so
    subsequent ``_get_cached`` / ``_set_cached`` calls are tenant-scoped.
    """
    result = await db.execute(select(EventLog).where(EventLog.id == event_log_id))
    event_log = result.scalar_one_or_none()
    if event_log is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")
    proj_result = await db.execute(select(Project).where(Project.id == event_log.project_id))
    project = proj_result.scalar_one_or_none()
    if project is None or not _user_can_access_project(user, project):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")

    # Bind the authenticated user so cache keys are scoped by role.
    _current_user_ctx.set(user)


async def _load_event_log_and_df(
    event_log_id: UUID,
    db: AsyncSession,
    user: User | None = None,
    filters: ProcessFilter | None = None,
):
    """
    Fetch the EventLog record from the DB, verify the caller has access to
    its parent project, validate it has column mapping, and load the
    DataFrame using the mining engine.

    With ``filters`` (from ``process_filter_query``), the frame holds only
    the matching cases. Filters run after the privacy step, so they match
    the redacted names the caller sees.

    Every mining endpoint funnels through this helper, so the authorization
    check applied here covers all 39 endpoints at once. The ``user``
    argument is optional only so callers that pass an explicit user can
    do so without keyword ambiguity — in practice every caller should
    pass the authenticated user.

    Returns:
        (event_log, df) tuple
    """
    result = await db.execute(select(EventLog).where(EventLog.id == event_log_id))
    event_log = result.scalar_one_or_none()
    if event_log is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found"
        )

    # Row-level authorization: verify the current user can access the parent
    # project. If no user was passed in (shouldn't happen in practice but
    # guards against legacy callers), skip the check — existing endpoints
    # still authenticate via their own dependency.
    if user is not None:
        proj_result = await db.execute(select(Project).where(Project.id == event_log.project_id))
        project = proj_result.scalar_one_or_none()
        if project is None or not _user_can_access_project(user, project):
            # Mask existence — don't leak the row to unauthorized callers.
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event log not found")

    if event_log.log_type == "ocel":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "This is an OCEL log. Standard process-mining analyses require a "
                "case/activity/timestamp mapping, which OCEL logs don't have. "
                "Use the OCEL views (/ocpm) or a standard event log instead."
            ),
        )

    if not event_log.case_id_column:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Column mapping not set. Please set case_id_column, activity_column, "
            "and timestamp_column before running analysis.",
        )

    if not event_log.file_path or not os.path.exists(event_log.file_path):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Event log file not found on disk",
        )

    try:
        # File I/O + pandas parsing runs in the threadpool so a 500 MB CSV
        # parse doesn't freeze every other request on the worker.
        df = await _run_in_thread(
            mining_engine.load_event_log,
            file_path=event_log.file_path,
            case_id_col=event_log.case_id_column,
            activity_col=event_log.activity_column,
            timestamp_col=event_log.timestamp_column,
            resource_col=event_log.resource_column,
            cost_col=event_log.cost_column,
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error loading event log: {str(e)}",
        )

    # Apply per-project privacy config if one exists. This is how GDPR /
    # PII rules are enforced — the anonymizer runs on every frame that
    # flows into mining endpoints, so downstream analyses only ever see
    # the redacted version. Admins always see raw data. A failure here
    # stops the request: carrying on would hand out the raw data the
    # settings hide.
    try:
        from app.services.anonymizer import anonymize_df

        redaction = await privacy_redaction(event_log.project_id, db, user)
        if redaction is not None:
            df = await _run_in_thread(anonymize_df, df, **redaction)
    except Exception as e:
        logger.error("Privacy enforcement failed for event log %s: %s", event_log.id, e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not apply this project's privacy settings.",
        ) from None

    # The step roles a person set for this log travel with the frame, where
    # the rules in app.services.evidence_rules read them.
    log_settings.apply_to_frame(df, event_log.settings)

    if filters is not None and not df.empty:
        try:
            df = await _run_in_thread(_apply_filters, df, filters)
        except (ValueError, KeyError, TypeError) as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid filters: {e}",
            ) from e
        if df.empty:
            # Most analyses can't run on zero cases. Say why instead of
            # failing with a 500 from deep inside the analysis.
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=FILTERED_TO_ZERO_DETAIL,
            )

    return event_log, df


def _time_bound(value: str, column: pd.Series) -> pd.Timestamp:
    """Parse a filter bound so it compares with the timestamp column.

    The UI sends bounds without an offset (``2024-01-10T00:00`` from the
    datetime-local inputs, ``2024-01-10T00:00:00`` from the dashboard date
    picker) while the loader stores UTC. Comparing a naive bound with an aware
    column raises TypeError, which used to be swallowed so the filter did
    nothing (A-002). A naive bound is read as UTC.
    """
    stamp = pd.Timestamp(value)
    column_tz = getattr(column.dt, "tz", None) if pd.api.types.is_datetime64_any_dtype(column) else None
    if column_tz is not None:
        return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")
    # A naive column holds UTC wall times (the loader converts aware input).
    return stamp.tz_convert("UTC").tz_localize(None) if stamp.tzinfo is not None else stamp


def _time_ordered(df: pd.DataFrame) -> pd.DataFrame:
    """Rows in timestamp order, ties in frame order.

    The loader's frame keeps file order for tied timestamps. A default
    (quicksort) sort scrambles them, which flipped start and end activities
    and variants for cases with simultaneous events (A-004, A-102).
    """
    return df.sort_values(TIMESTAMP_COL, kind="stable")


def _keep_cases(df: pd.DataFrame, keep) -> pd.DataFrame:
    return df[df[CASE_COL].isin(keep)]


def _apply_time_filter(df: pd.DataFrame, filters: ProcessFilter) -> pd.DataFrame:
    ts = df[TIMESTAMP_COL]
    lo = _time_bound(filters.time_start, ts) if filters.time_start else None
    hi = _time_bound(filters.time_end, ts) if filters.time_end else None
    mode = filters.time_mode or "trim"
    if mode == "trim":
        mask = pd.Series(True, index=df.index)
        if lo is not None:
            mask &= ts >= lo
        if hi is not None:
            mask &= ts <= hi
        return df[mask]

    bounds = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
    first, last = bounds["min"], bounds["max"]
    keep = pd.Series(True, index=bounds.index)
    if mode == "intersecting":
        if lo is not None:
            keep &= last >= lo
        if hi is not None:
            keep &= first <= hi
    elif mode == "started":
        if lo is not None:
            keep &= first >= lo
        if hi is not None:
            keep &= first <= hi
    elif mode == "completed":
        if lo is not None:
            keep &= last >= lo
        if hi is not None:
            keep &= last <= hi
    else:  # contained
        if lo is not None:
            keep &= first >= lo
        if hi is not None:
            keep &= last <= hi
    return _keep_cases(df, keep[keep].index)


def _apply_filters(df: pd.DataFrame, filters: ProcessFilter | None) -> pd.DataFrame:
    """Apply process-level filters to a DataFrame, returning a filtered copy.

    Every condition must hold. Conditions keep or drop whole cases, except a
    time range in ``trim`` mode, which drops events outside it.
    """
    if filters is None:
        return df

    filtered = df

    # Timeframe filter
    if filters.time_start or filters.time_end:
        filtered = _apply_time_filter(filtered, filters)

    # Explicit case ids
    if filters.case_ids is not None:
        wanted = {str(c) for c in filters.case_ids}
        filtered = filtered[filtered[CASE_COL].astype(str).isin(wanted)]

    # Filter expressions (the expression bar's chips), each one must match
    if filters.expressions:
        from app.services.filter_engine import _evaluate_filter

        for expression in filters.expressions:
            expression = expression.strip()
            if not expression or filtered.empty:
                continue
            all_ids = set(filtered[CASE_COL].astype(str).unique())
            matched, _warnings = _evaluate_filter(expression, filtered, all_ids)
            filtered = filtered[filtered[CASE_COL].astype(str).isin(matched)]

    # Case duration filter
    if filters.duration_min is not None or filters.duration_max is not None:
        # Vectorized: one grouped min/max instead of a per-case apply(lambda).
        mm = filtered.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
        case_dur = (mm["max"] - mm["min"]).dt.total_seconds()
        keep = case_dur.index
        if filters.duration_min is not None:
            keep = case_dur[case_dur >= filters.duration_min].index
        if filters.duration_max is not None:
            keep = keep.intersection(case_dur[case_dur <= filters.duration_max].index)
        filtered = _keep_cases(filtered, keep)

    # Activity include (cases must contain ALL listed activities)
    if filters.activities_include:
        case_acts = filtered.groupby(CASE_COL)[ACTIVITY_COL].apply(set)
        required = set(filters.activities_include)
        keep = case_acts[case_acts.apply(lambda s: required.issubset(s))].index
        filtered = _keep_cases(filtered, keep)

    # Activity exclude (cases containing ANY listed activity are removed)
    if filters.activities_exclude:
        excluded = set(filters.activities_exclude)
        case_acts = filtered.groupby(CASE_COL)[ACTIVITY_COL].apply(set)
        keep = case_acts[case_acts.apply(lambda s: s.isdisjoint(excluded))].index
        filtered = _keep_cases(filtered, keep)

    # Start activity filter
    if filters.start_activities:
        starts = set(filters.start_activities)
        first_act = _time_ordered(filtered).groupby(CASE_COL)[ACTIVITY_COL].first()
        filtered = _keep_cases(filtered, first_act[first_act.isin(starts)].index)

    # End activity filter
    if filters.end_activities:
        ends = set(filters.end_activities)
        last_act = _time_ordered(filtered).groupby(CASE_COL)[ACTIVITY_COL].last()
        filtered = _keep_cases(filtered, last_act[last_act.isin(ends)].index)

    # Resources: cases with at least one event by one of them
    if filters.resources:
        if RESOURCE_COL not in filtered.columns:
            filtered = filtered.iloc[0:0]
        else:
            wanted = {str(r) for r in filters.resources}
            matched = filtered.loc[filtered[RESOURCE_COL].astype(str).isin(wanted), CASE_COL].unique()
            filtered = _keep_cases(filtered, matched)

    # Attribute filters
    if filters.attributes:
        for attr_filter in filters.attributes:
            col = attr_filter.column
            if col not in filtered.columns:
                # A filter on a column the log doesn't have matches nothing
                # (or, as an exclusion, removes nothing). Skipping it used to
                # show the whole log under the chip.
                if not attr_filter.exclude:
                    filtered = filtered.iloc[0:0]
                continue
            vals = set(attr_filter.values)
            # Vectorized membership instead of building a Python set per case:
            # a case matches if ANY of its rows has col in vals.
            matched = pd.Index(
                filtered.loc[filtered[col].astype(str).isin(vals), CASE_COL].unique()
            )
            if attr_filter.exclude:  # keep cases with NO matching value
                keep = pd.Index(filtered[CASE_COL].unique()).difference(matched)
            else:                    # keep cases with a matching value
                keep = matched
            filtered = _keep_cases(filtered, keep)

    # Numeric attribute ranges: cases with at least one event inside [min, max]
    if filters.attribute_ranges:
        for rng in filters.attribute_ranges:
            if rng.column not in filtered.columns:
                filtered = filtered.iloc[0:0]
                continue
            values = pd.to_numeric(filtered[rng.column], errors="coerce")
            mask = values.notna()
            if rng.min is not None:
                mask &= values >= rng.min
            if rng.max is not None:
                mask &= values <= rng.max
            filtered = _keep_cases(filtered, filtered.loc[mask, CASE_COL].unique())

    # Edge-based filters: walk each case's activity sequence in time order
    # and build a set of consecutive (prev, current) pairs. Required edges
    # must ALL be present; forbidden edges must NOT appear.
    if filters.required_edges or filters.forbidden_edges:
        ordered = _time_ordered(filtered)
        case_pairs: dict = {}
        for case_id, group in ordered.groupby(CASE_COL, sort=False):
            acts = group[ACTIVITY_COL].tolist()
            pairs = set()
            for i in range(len(acts) - 1):
                pairs.add((str(acts[i]), str(acts[i + 1])))
            case_pairs[case_id] = pairs

        required_set = {tuple(p) for p in (filters.required_edges or [])}
        forbidden_set = {tuple(p) for p in (filters.forbidden_edges or [])}

        def case_passes(pairs: set) -> bool:
            if required_set and not required_set.issubset(pairs):
                return False
            if forbidden_set and not pairs.isdisjoint(forbidden_set):
                return False
            return True

        keep_ids = [cid for cid, p in case_pairs.items() if case_passes(p)]
        filtered = _keep_cases(filtered, keep_ids)

    # Variant filters. They run last so variant indices rank the variants of
    # the data every other filter left, which is what the dashboard variants
    # widget lists. ranked_variants is the one definition of that ranking.
    if filters.variant_paths is not None:
        case_variants, rows = ranked_variants(filtered)
        wanted_paths = {tuple(str(a) for a in path) for path in filters.variant_paths}
        selected = {variant for variant, _count, acts in rows if acts in wanted_paths}
        filtered = _keep_cases(filtered, case_variants[case_variants.isin(selected)].index)

    if filters.variants is not None:
        case_variants, rows = ranked_variants(filtered)
        selected = {rows[i][0] for i in filters.variants if 0 <= i < len(rows)}
        filtered = _keep_cases(filtered, case_variants[case_variants.isin(selected)].index)

    return filtered


def _filter_cache_params(filters: ProcessFilter | None, params: dict | None = None) -> dict | None:
    """Cache params for an analysis, with the active filter folded in.

    An unfiltered call keeps the exact key it had before filters existed, so
    the existing cache entries stay valid.
    """
    if filters is None:
        return params
    filter_dict = filters.model_dump(exclude_none=True)
    if not filter_dict:
        return params
    return {**(params or {}), "filters": filter_dict}


def process_filter_query(
    filters: str | None = Query(
        default=None,
        description=(
            "Optional ProcessFilter as JSON (the same object POST /mining/discover takes in "
            "its filters field). The analysis runs on the matching cases only."
        ),
    ),
) -> ProcessFilter | None:
    """FastAPI dependency: the ``filters`` query parameter as a ProcessFilter.

    This is how GET analysis endpoints accept the same filter the process map
    and dashboards apply. Pass the result to ``_load_event_log_and_df`` and to
    ``_filter_cache_params``.
    """
    if filters is None or filters.strip() in ("", "{}", "null"):
        return None
    try:
        parsed = ProcessFilter.model_validate_json(filters)
    except ValidationError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid filters: {e.errors(include_url=False, include_input=False)}",
        ) from e
    if not parsed.model_dump(exclude_none=True):
        return None
    return parsed


def _build_log_context(
    df: "pd.DataFrame",
    *,
    algorithm: str | None = None,
    noise_threshold: float | None = None,
    complexity: float | None = None,
    visible_nodes: int | None = None,
    visible_edges: int | None = None,
) -> dict:
    """Build a compact context dict for AI narration of a process map.

    Called by endpoints that want to narrate "what does this map mean?"
    in an algorithm- and filter-aware way.  All map-level params are
    optional so existing callers (and any future callers that don't have
    map context) can pass only the DataFrame and still get a useful
    context block.

    Parameters
    ----------
    df:
        The event-log DataFrame already loaded and filtered for this request.
    algorithm:
        Discovery algorithm used to produce the map (e.g. "dfg", "inductive",
        "heuristic", "alpha").  ``None`` means the map was produced by the
        default algorithm or the caller does not know.
    noise_threshold:
        Noise/frequency threshold applied during discovery (0.0–1.0).
        Higher values prune low-frequency paths.  ``None`` if not applied.
    complexity:
        Complexity score of the resulting model (e.g. CFC or arc density),
        if computed by the caller.  ``None`` if unavailable.
    visible_nodes:
        Number of activity nodes visible in the rendered map after pruning.
        ``None`` if the caller does not track this.
    visible_edges:
        Number of directed edges visible in the rendered map after pruning.
        ``None`` if the caller does not track this.

    Returns
    -------
    dict
        A flat dict with stats, map metadata, and top-activity entries.
        Designed to be serialised as JSON and embedded in an LLM prompt.
    """
    context: dict = {}

    # ── Basic log stats ──────────────────────────────────────────────────
    try:
        context["total_cases"] = int(df[CASE_COL].nunique())
        context["total_events"] = int(len(df))
        context["total_activities"] = int(df[ACTIVITY_COL].nunique())
    except Exception:
        pass

    # ── Map-level metadata ────────────────────────────────────────────────
    if algorithm is not None:
        context["algorithm"] = algorithm
    if noise_threshold is not None:
        context["noise_threshold"] = noise_threshold
    if complexity is not None:
        context["complexity"] = complexity
    if visible_nodes is not None:
        context["visible_nodes"] = visible_nodes
    if visible_edges is not None:
        context["visible_edges"] = visible_edges

    # ── Top activities by frequency ───────────────────────────────────────
    try:
        top_acts = (
            df[ACTIVITY_COL]
            .value_counts()
            .head(10)
            .rename_axis("activity")
            .reset_index(name="count")
            .to_dict(orient="records")
        )
        context["top_activities"] = top_acts
    except Exception:
        pass

    return context
