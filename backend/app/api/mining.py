"""
Process mining router: discovery, variant analysis, bottleneck detection,
conformance checking, root cause analysis, statistics, and auto-summary.

Results are cached in-memory keyed by (event_log_id, analysis_type, params_hash).

The printable / exported report endpoints (``/conformance/{id}/pdf`` and
``/report/{id}``) live in ``app.api.mining_reports``, whose router mounts at
the same ``/api/v1/mining`` prefix. The data-quality computation engine lives
in ``app.services.data_quality`` (the ``/quality/{id}`` route here calls into
it).
"""

import asyncio
import functools
import hashlib
import json
import logging
import os
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.cache_versions import BOTTLENECKS_CACHE_KEY, INSIGHTS_CACHE_KEY, REWORK_CACHE_KEY
from app.database import get_db
from app.models import EventLog, User
import pandas as pd

from app.schemas.mining import (
    ActivityDetailResponse,
    AttributeFilter,
    BatchResponse,
    BPMNExportResponse,
    BottleneckResponse,
    CaseDetailResponse,
    CaseListResponse,
    CaseOverlapResponse,
    ClusterRequest,
    ClusterResponse,
    ComparisonRequest,
    ComparisonResponse,
    ConformanceResponse,
    DataQualityResponse,
    DeclareResponse,
    DiscoveryRequest,
    DiscoveryResponse,
    DottedChartResponse,
    EFGResponse,
    FeatureExportResponse,
    FourEyesRequest,
    FourEyesResponse,
    DriftResponse,
    InsightsResponse,
    LogSkeletonResponse,
    OrgRolesResponse,
    PerformanceDFGResponse,
    PerformanceSpectrumResponse,
    ProcessFilter,
    ProcessStatistics,
    ProcessSummary,
    QueueMiningResponse,
    ReworkResponse,
    RootCauseResponse,
    SNAResponse,
    SimulationRequest,
    SimulationResponse,
    DESScenario,
    DESSimulationResponse,
    SocialNetworkResponse,
    StochasticConformanceResponse,
    TemporalProfileResponse,
    TimelineResponse,
    VariantCountResponse,
    VariantResponse,
)
from app.api.deps import _user_can_access_project, get_current_active_user
from app.models import Project
from app.schemas.conformance import AlignmentJobResponse, ReferenceModelInfo
from app.schemas.discovery import PNMLExportResponse, ProcessTreeResponse
from app.services.mining_engine import mining_engine
from app.services.variant_analysis import count_variants
from app.services.ingestion import CASE_COL, ACTIVITY_COL, TIMESTAMP_COL

logger = logging.getLogger(__name__)

router = APIRouter()

# Shared mining helpers now live in the api-deps layer so other routers
# (ai, bi, competitive, scorecards, task_mining, ocel, event_logs) and the
# MCP server depend on a shared dependency module instead of importing from
# this sibling router. Imported here so this router's own endpoints keep
# calling them unchanged.
from app.api._mining_deps import (  # noqa: E402
    _apply_filters,
    _filter_cache_params,
    process_filter_query,
    _assert_event_log_access,
    _build_log_context,
    _clear_cache_for_event_log,
    _get_cached,
    _load_event_log_and_df,
    _run_in_thread,
    _set_cached,
)
from app.api._conformance_deps import (  # noqa: E402
    alignment_params_hash,
    cached_alignment,
    conformance_result,
    normalize_method,
    parse_reference_model,
    resolve_reference,
    with_model,
)


def _filter_options(df: pd.DataFrame) -> dict:
    """Activities, start and end activities, date and duration ranges, and
    attribute values (columns with 2 to 100 distinct values) of a log."""
    activities = sorted(df[ACTIVITY_COL].unique().tolist())

    # Start/end activities. A stable sort keeps tied timestamps in file
    # order, as the variants and the map do (A-102).
    sorted_df = df.sort_values(TIMESTAMP_COL, kind="stable")
    first_acts = sorted_df.groupby(CASE_COL)[ACTIVITY_COL].first()
    last_acts = sorted_df.groupby(CASE_COL)[ACTIVITY_COL].last()

    date_min = str(df[TIMESTAMP_COL].min()) if len(df) > 0 else None
    date_max = str(df[TIMESTAMP_COL].max()) if len(df) > 0 else None

    # Case duration range, vectorised: a per-case lambda took 19 s on BPIC2019.
    bounds = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
    case_dur = (bounds["max"] - bounds["min"]).dt.total_seconds()

    skip = {CASE_COL, ACTIVITY_COL, TIMESTAMP_COL}
    attributes = {}
    for col in df.columns:
        if col in skip:
            continue
        nunique = df[col].nunique()
        if 1 < nunique <= 100:
            attributes[col] = sorted(df[col].dropna().astype(str).unique().tolist())

    return {
        "activities": activities,
        "start_activities": sorted(first_acts.unique().tolist()),
        "end_activities": sorted(last_acts.unique().tolist()),
        "date_min": date_min,
        "date_max": date_max,
        "duration_min": float(case_dur.min()) if len(case_dur) > 0 else 0,
        "duration_max": float(case_dur.max()) if len(case_dur) > 0 else 0,
        "attributes": attributes,
    }


@router.get("/filter-options/{event_log_id}")
async def get_filter_options(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Return available columns, activities, date range, and top attribute values for filtering."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "filter_options")
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)

    # pandas work on a large log takes seconds; keep it off the event loop (A-001).
    result = await _run_in_thread(_filter_options, df)
    _set_cached(event_log_id, "filter_options", result)
    return result


@router.post("/discover", response_model=DiscoveryResponse)
async def discover_process(
    body: DiscoveryRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Run process discovery on an event log using the specified algorithm.
    Supported algorithms: dfg, alpha, heuristic, inductive.
    Accepts optional filters to subset the data before discovery.
    """
    filter_dict = body.filters.model_dump(exclude_none=True) if body.filters else {}
    cache_params = {"algorithm": body.algorithm, **body.parameters, "filters": filter_dict}
    await _assert_event_log_access(body.event_log_id, db, current_user)
    cached = _get_cached(body.event_log_id, "discover", cache_params)
    if cached is not None:
        return DiscoveryResponse(
            event_log_id=body.event_log_id,
            algorithm=body.algorithm,
            **cached,
        )

    event_log, df = await _load_event_log_and_df(body.event_log_id, db, current_user)
    if body.filters is not None:
        try:
            df = await _run_in_thread(_apply_filters, df, body.filters)
        except (ValueError, KeyError, TypeError) as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid filters: {e}") from e

    if df.empty:
        return DiscoveryResponse(
            event_log_id=body.event_log_id,
            algorithm=body.algorithm,
            nodes=[],
            edges=[],
            statistics={},
        )

    try:
        result = await _run_in_thread(
            mining_engine.run_discovery,
            df=df, algorithm=body.algorithm, parameters=body.parameters,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        )
    except Exception as e:
        logger.error(f"Discovery failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Discovery analysis failed: {str(e)}",
        )

    _set_cached(body.event_log_id, "discover", result, cache_params)

    return DiscoveryResponse(
        event_log_id=body.event_log_id,
        algorithm=body.algorithm,
        nodes=result.get("nodes", []),
        edges=result.get("edges", []),
        statistics=result.get("statistics", {}),
    )


@router.get("/variants/{event_log_id}", response_model=VariantResponse)
async def get_variants(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Run variant analysis on the event log."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "variants", _filter_cache_params(filters))
    if cached is not None:
        return VariantResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.run_variant_analysis, df)
    except Exception as e:
        logger.error(f"Variant analysis failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Variant analysis failed: {str(e)}",
        )

    # Cap the returned variant list — a high-variant log (BPIC has ~27k distinct
    # variants) otherwise yields a ~10 MB payload that is slow to transfer and
    # render. total_variants still reports the true count.
    MAX_VARIANTS_IN_RESPONSE = 1000
    variants = result.get("variants")
    if isinstance(variants, list) and len(variants) > MAX_VARIANTS_IN_RESPONSE:
        result = {**result, "variants": variants[:MAX_VARIANTS_IN_RESPONSE]}

    _set_cached(event_log_id, "variants", result, _filter_cache_params(filters))
    return VariantResponse(**result)


@router.get("/variant-count/{event_log_id}", response_model=VariantCountResponse)
async def get_variant_count(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Number of cases and variants, without the variant list.

    For header numbers (the scope bar, the project page). Reuses a cached
    variants answer for the same filters when there is one; otherwise counts
    with ``count_variants``, which is much lighter than the full analysis.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    params = _filter_cache_params(filters)
    cached = _get_cached(event_log_id, "variant_count", params)
    if cached is not None:
        return VariantCountResponse(**cached)
    full = _get_cached(event_log_id, "variants", params)
    if full is not None:
        result = {"total_cases": full["total_cases"], "total_variants": full["total_variants"]}
    else:
        _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
        try:
            result = await _run_in_thread(count_variants, df)
        except Exception as e:
            logger.error(f"Variant count failed: {e}", exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Variant count failed: {str(e)}",
            )
    _set_cached(event_log_id, "variant_count", result, params)
    return VariantCountResponse(**result)


@router.get("/bottlenecks/{event_log_id}", response_model=BottleneckResponse)
async def get_bottlenecks(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    include_return_visits: bool = Query(
        False,
        description=(
            "Keep activities reached after the case had ended (time between visits) in the ranking. "
            "They are never flagged either way."
        ),
    ),
    include_routine: bool = Query(
        False,
        description="Keep the waits before scheduled or routine steps (step role 'routine') in the ranking, unflagged.",
    ),
    include_transfers: bool = Query(
        False,
        description="Keep the waits before moves between units (step role 'transfer') in the ranking, unflagged.",
    ),
    include_endings: bool = Query(
        False,
        description="Keep the long waits before the step that ends the case (step role 'end') in the ranking, unflagged.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Run bottleneck analysis on the event log.

    Time between visits (a patient released and later coming back) is not a
    queue: by default it is left out of the ranking and listed under
    ``return_visit_activities``, the same rule as Blueprint. The waits
    before routine steps and moves between units (the log's step roles) are
    left out the same way and listed under ``routine_activities`` and
    ``transfer_activities``.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    params = {
        k: True
        for k, on in (
            ("include_return_visits", include_return_visits),
            ("include_routine", include_routine),
            ("include_transfers", include_transfers),
            ("include_endings", include_endings),
        )
        if on
    } or None
    cache_params = _filter_cache_params(filters, params)
    cached = _get_cached(event_log_id, BOTTLENECKS_CACHE_KEY, cache_params)
    if cached is not None:
        return BottleneckResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(
            mining_engine.run_bottleneck_analysis, df, include_return_visits, include_routine, include_transfers,
            include_endings,
        )
    except Exception as e:
        logger.error(f"Bottleneck analysis failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Bottleneck analysis failed: {str(e)}",
        )

    _set_cached(event_log_id, BOTTLENECKS_CACHE_KEY, result, cache_params)
    return BottleneckResponse(**result)


@router.get("/queue-mining/{event_log_id}", response_model=QueueMiningResponse)
async def get_queue_mining(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    M/M/c queue mining per activity: arrival/service rates, utilisation,
    Erlang-C expected wait, and wait-time decomposition (resource contention,
    inter-batch, external dependency).

    Reference: Senderovich et al., Information Systems 2015.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "queue_mining", _filter_cache_params(filters))
    if cached is not None:
        return QueueMiningResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.analyze_queue, df)
    except Exception as e:
        logger.error(f"Queue mining analysis failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Queue mining analysis failed: {str(e)}",
        )

    _set_cached(event_log_id, "queue_mining", result, _filter_cache_params(filters))
    return QueueMiningResponse(**result)


_MODEL_QUERY_DESCRIPTION = (
    "Which model to check against. 'auto' (the default): the reference model stored "
    "with the log when there is one, otherwise a model the Inductive Miner discovers "
    "from the log. 'reference': the stored model (404 without one). 'discovered': a "
    "model discovered from the log, even when one is stored. A 'reference_model' JSON "
    "parameter overrides all three. The response's model_source, model and model_name "
    "say which model was used."
)


@router.get("/conformance/{event_log_id}", response_model=ConformanceResponse)
async def check_conformance(
    event_log_id: UUID,
    reference_model: str | None = Query(
        default=None,
        description="Optional reference model as JSON string",
    ),
    model: str = Query(default="auto", description=_MODEL_QUERY_DESCRIPTION),
    method: str = Query(
        default="auto",
        description=(
            "Conformance method. 'auto' (the default) aligns logs small enough to "
            "finish in a few seconds and uses token replay otherwise. "
            "'token_replay' (fast), 'footprints' (structural only) or 'jsd' "
            "(stochastic). 'alignment' (or its alias 'decomposed') runs inline on "
            "small logs; on larger ones it returns the background job's result "
            "(POST /mining/conformance/{id}/alignment) and answers 409 until there "
            "is one. The response's 'method' says which ran and 'model_source' "
            "what the log was checked against."
        ),
    ),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Run conformance checking on the event log, or on the cases ``filters``
    keeps. The model is the one ``model`` picks (see its description); a
    model discovered from the log is discovered from the filtered cases.
    """
    parse_reference_model(reference_model)
    normalize_method(method)

    await _assert_event_log_access(event_log_id, db, current_user)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    ref_model_dict, stored = resolve_reference(event_log, model, reference_model)

    try:
        result = await conformance_result(
            event_log_id, df, ref_model_dict, method, filters=filters, stored=stored
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Conformance checking failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Conformance checking failed: {str(e)}",
        )
    return ConformanceResponse(**result)


async def _alignment_job_context(
    event_log_id: UUID,
    reference_model: str | None,
    model: str,
    filters: ProcessFilter | None,
    db: AsyncSession,
    user: User,
) -> tuple[EventLog, dict | None, dict | None, str]:
    """(event log, reference model, stored model, scoped result hash) for
    the alignment job routes. Does not load the log's data, so polling stays
    cheap."""
    parse_reference_model(reference_model)
    await _assert_event_log_access(event_log_id, db, user)
    event_log = (
        await db.execute(select(EventLog).where(EventLog.id == event_log_id))
    ).scalar_one()
    if event_log.log_type == "ocel" or not event_log.case_id_column:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Alignment needs a standard event log with its case, activity and timestamp columns mapped.",
        )
    ref_model_dict, stored = resolve_reference(event_log, model, reference_model)
    return event_log, ref_model_dict, stored, alignment_params_hash(ref_model_dict, filters)


def _alignment_unavailable_message(event_log: EventLog) -> str | None:
    from app.services.conformance import ALIGNMENT_MAX_EVENTS, alignment_method_for

    if alignment_method_for(int(event_log.total_events or 0)) is None:
        return (
            f"Alignment is not available for logs of {ALIGNMENT_MAX_EVENTS:,} events or more: "
            "it runs out of memory at that size. Token replay is the result to use."
        )
    return None


def _alignment_job_response(
    event_log: EventLog,
    ref_model_dict: dict | None,
    stored: dict | None,
    params_hash: str,
    filters: ProcessFilter | None = None,
) -> AlignmentJobResponse:
    from app.services import conformance_jobs

    record = conformance_jobs.get_job(str(event_log.id), params_hash)
    view = conformance_jobs.public_view(record)
    cached = cached_alignment(event_log.id, ref_model_dict, filters)
    if cached is not None:
        view["method"] = cached.get("method") or view["method"]
        view["error"] = None
        return AlignmentJobResponse(
            status="done",
            result=ConformanceResponse(**with_model(cached, ref_model_dict, stored)),
            **view,
        )
    message = _alignment_unavailable_message(event_log)
    if message:
        return AlignmentJobResponse(status="unavailable", message=message)
    if record is None or record.get("status") == conformance_jobs.DONE:
        # A done record without a cached result: the result expired or the
        # cache was cleared. Nothing to show, the user can run it again.
        return AlignmentJobResponse(status="not_started")
    return AlignmentJobResponse(status=record["status"], **view)


@router.get("/conformance/{event_log_id}/alignment", response_model=AlignmentJobResponse)
async def get_alignment_job(
    event_log_id: UUID,
    reference_model: str | None = Query(default=None, description="Optional reference model as JSON string"),
    model: str = Query(default="auto", description=_MODEL_QUERY_DESCRIPTION),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """State of the background alignment for this log (and these filters),
    with the result once it is done. Cheap to poll: it reads the job record
    and the result cache."""
    event_log, ref_model_dict, stored, params_hash = await _alignment_job_context(
        event_log_id, reference_model, model, filters, db, current_user
    )
    return _alignment_job_response(event_log, ref_model_dict, stored, params_hash, filters)


@router.post("/conformance/{event_log_id}/alignment", response_model=AlignmentJobResponse)
async def start_alignment_job(
    event_log_id: UUID,
    reference_model: str | None = Query(default=None, description="Optional reference model as JSON string"),
    model: str = Query(default="auto", description=_MODEL_QUERY_DESCRIPTION),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Start alignment-based conformance in the background worker.

    Alignment is exact where token replay approximates, but it can take many
    minutes. At most one job runs per log and result scope (model, filters
    and role): a second call while one is queued or running returns that
    job. A finished result is returned as is; it is cleared when the log's
    column mapping or reference model changes.
    """
    from app.services import conformance_jobs
    from app.services.conformance import alignment_method_for

    event_log, ref_model_dict, stored, params_hash = await _alignment_job_context(
        event_log_id, reference_model, model, filters, db, current_user
    )
    current = _alignment_job_response(event_log, ref_model_dict, stored, params_hash, filters)
    if current.status == "unavailable":
        raise HTTPException(status_code=422, detail=current.message)
    if current.status in ("done", "queued", "running"):
        return current

    filters_json = filters.model_dump(mode="json", exclude_none=True) if filters else None

    def _dispatch(job_id: str) -> None:
        from app.workers import conformance_tasks

        conformance_tasks.dispatch_alignment(
            event_log_id=str(event_log_id),
            user_id=str(current_user.id),
            params_hash=params_hash,
            job_id=job_id,
            reference_model=ref_model_dict,
            filters=filters_json,
        )

    method = alignment_method_for(int(event_log.total_events or 0)) or "alignment"
    # The broker call can block for a moment; keep it off the event loop.
    await _run_in_thread(
        conformance_jobs.start_job, str(event_log_id), params_hash, method, _dispatch
    )
    return _alignment_job_response(event_log, ref_model_dict, stored, params_hash, filters)


@router.get(
    "/conformance/{event_log_id}/stochastic",
    response_model=StochasticConformanceResponse,
)
async def check_stochastic_conformance(
    event_log_id: UUID,
    reference_model: str | None = Query(
        default=None,
        description="Optional reference model as JSON string",
    ),
    model: str = Query(default="auto", description=_MODEL_QUERY_DESCRIPTION),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Stochastic conformance via Earth Mover's Distance (EMD).

    Computes the EMD between the log's empirical variant distribution and
    the model's sampled stochastic language, giving a frequency-weighted
    fitness score that distinguishes a 0.1% deviation from a 30% deviation.

    Reference: Polyvyanyy et al., "Earth Movers' Stochastic Conformance"
    (Information Systems 2021); Leemans & Polyvyanyy, "Stochastic-aware
    precision and recall measures" (2023).

    Returns:
        emd_distance         – float in [0, 1], lower = better distributional fit
        stochastic_fitness   – 1 - emd_distance, higher = better
        top_deviating_variants – up to 20 variants sorted by |Δ| desc
        severity_breakdown   – minor / moderate / severe variant counts
        log_variants_count   – distinct variants in the log
        model_traces_sampled – traces sampled from the model
        model_source, model, model_name – the model used, as on GET /conformance
    """
    parse_reference_model(reference_model)
    await _assert_event_log_access(event_log_id, db, current_user)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    ref_model_dict, stored = resolve_reference(_event_log, model, reference_model)

    cache_params = _filter_cache_params(filters, {"reference_model": ref_model_dict})
    cached = _get_cached(event_log_id, "conformance_stochastic", cache_params)
    if cached is not None:
        return StochasticConformanceResponse(**with_model(cached, ref_model_dict, stored))

    try:
        result = await _run_in_thread(
            mining_engine.compute_stochastic_conformance,
            df,
            reference_model=ref_model_dict,
        )
    except Exception as e:
        logger.error("Stochastic conformance failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Stochastic conformance failed: {str(e)}",
        )

    _set_cached(event_log_id, "conformance_stochastic", result, cache_params)
    return StochasticConformanceResponse(**with_model(result, ref_model_dict, stored))


# ---------------------------------------------------------------------------
# Reference model: the BPMN or PNML model a log is checked against (R-009)
# ---------------------------------------------------------------------------


async def _reference_model_log(event_log_id: UUID, db: AsyncSession, user: User) -> EventLog:
    await _assert_event_log_access(event_log_id, db, user)
    event_log = (
        await db.execute(select(EventLog).where(EventLog.id == event_log_id))
    ).scalar_one()
    if event_log.log_type == "ocel" or not event_log.case_id_column or not event_log.file_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reference models apply to standard event logs with their case, activity and timestamp columns mapped.",
        )
    return event_log


async def _reference_model_info(event_log: EventLog, db: AsyncSession, user: User) -> ReferenceModelInfo:
    from app.services import reference_models

    model = reference_models.stored_model(event_log.file_path)
    if model is None:
        return ReferenceModelInfo(**reference_models.reference_model_info(None))
    _log, df = await _load_event_log_and_df(event_log.id, db, user)
    info = await _run_in_thread(reference_models.reference_model_info, model, df)
    return ReferenceModelInfo(**info)


@router.get("/reference-model/{event_log_id}", response_model=ReferenceModelInfo)
async def get_reference_model(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """The reference model stored with this log, if any: its name and
    format, its activities, which of them the log never records (names must
    match exactly), and a graph of the activities the model allows after
    each other, with how often the log takes each step."""
    event_log = await _reference_model_log(event_log_id, db, current_user)
    return await _reference_model_info(event_log, db, current_user)


@router.put("/reference-model/{event_log_id}", response_model=ReferenceModelInfo)
async def upload_reference_model(
    event_log_id: UUID,
    file: UploadFile = File(..., description="BPMN 2.0 (.bpmn) or PNML (.pnml) file, 5 MB at most"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Store a BPMN or PNML model as this log's reference model.

    Replaces any model stored before, including one a process recipe
    attached. From then on conformance (the page, the dashboard widget, the
    PDF and the MCP tool) checks the log against it. The file is parsed with
    every XML entity and network feature off; PNML is read without pm4py.
    A model that can't be used answers 422 with the reason.
    """
    from app.services import reference_models

    event_log = await _reference_model_log(event_log_id, db, current_user)

    limit = reference_models.MAX_MODEL_BYTES
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"The model file is larger than {limit // (1024 * 1024)} MB.",
        )
    try:
        model = await _run_in_thread(
            reference_models.import_model,
            file.filename,
            data,
            uploaded_by=getattr(current_user, "email", None),
        )
    except reference_models.ModelImportError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e

    await _run_in_thread(reference_models.store_model, event_log.file_path, model)
    # Cached conformance results and widgets were computed against the old model.
    _clear_cache_for_event_log(event_log_id)
    return await _reference_model_info(event_log, db, current_user)


@router.delete("/reference-model/{event_log_id}", response_model=ReferenceModelInfo)
async def delete_reference_model(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Remove the reference model stored with this log. Conformance then
    checks the log against a model discovered from it again."""
    from app.services import reference_models

    event_log = await _reference_model_log(event_log_id, db, current_user)
    if not reference_models.delete_model(event_log.file_path):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This log has no stored reference model.")
    _clear_cache_for_event_log(event_log_id)
    return ReferenceModelInfo(**reference_models.reference_model_info(None))


@router.get("/counterfactual/{event_log_id}")
async def get_counterfactual(
    event_log_id: UUID,
    case_id: str = Query(..., description="Case ID to generate a counterfactual for"),
    max_generations: int = Query(20, ge=5, le=100),
    population_size: int = Query(32, ge=8, le=128),
    filters: ProcessFilter | None = Depends(process_filter_query),
    noise_threshold: float = Query(
        0.2, ge=0.0, le=1.0,
        description="Reference model: leave out behaviour seen in fewer than this share of cases at a choice.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Generate a temporally-constrained counterfactual for a case.

    Runs a small genetic algorithm (insert/delete/swap/replace) to
    find the minimum-edit rewrite of the case's trace that becomes
    conformant against a reference model of the log's usual behaviour
    (Inductive Miner with rare behaviour filtered out), while
    respecting mined *"A must precede B"* temporal constraints.

    Inspired by Buliga et al. (AAAI 2025, arXiv:2503.01792) — the
    first counterfactual PM approach that guarantees LTLp-style
    temporal validity on the generated explanations.
    """
    from app.services.counterfactual import generate_counterfactual

    await _assert_event_log_access(event_log_id, db, current_user)
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(
            generate_counterfactual,
            df,
            case_id,
            None,
            max_generations,
            population_size,
            42,
            noise_threshold,
        )
    except Exception as e:
        logger.error("Counterfactual generation failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Counterfactual generation failed: {e}",
        )
    return result


@router.get("/causal-dag/{event_log_id}")
async def get_causal_dag(
    event_log_id: UUID,
    top_k: int = Query(20, ge=5, le=50),
    threshold: float = Query(0.1, ge=0.0, le=1.0),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Discover a causal DAG of activity dwell-time dependencies.

    Implements Fournier et al. (KI 2025, arXiv:2310.14975): runs
    DirectLiNGAM over per-case activity durations to infer a DAG of
    likely dependencies between activities. The edges are hypotheses:
    DirectLiNGAM assumes linear effects, non-Gaussian noise and no hidden
    common cause. Each edge has a standardized weight: positive means the
    source activity's time goes with more time at the target. Above 5,000
    cases a seeded sample is used (``sampled`` in the response).

    Unlike the control-flow DFG (which only shows "what happens after
    what") this answers *"why"* — if adding a step to an upstream
    activity systematically slows down a downstream one, the edge
    shows up here even when the DFG doesn't connect them directly.
    """
    from app.services.causal import discover_causal_dag

    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "causal_dag", _filter_cache_params(filters, {"top_k": top_k, "threshold": threshold}))
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(discover_causal_dag, df, top_k, threshold)
    except Exception as e:
        logger.error("Causal DAG discovery failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Causal DAG discovery failed: {e}",
        )

    _set_cached(event_log_id, "causal_dag", result, _filter_cache_params(filters, {"top_k": top_k, "threshold": threshold}))
    return result


@router.get("/root-cause/{event_log_id}", response_model=RootCauseResponse)
async def get_root_causes(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Run root cause analysis on the event log."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "root_cause_v2", _filter_cache_params(filters))
    if cached is not None:
        return RootCauseResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.run_root_cause_analysis, df)
    except Exception as e:
        logger.error(f"Root cause analysis failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Root cause analysis failed: {str(e)}",
        )

    _set_cached(event_log_id, "root_cause_v2", result, _filter_cache_params(filters))
    return RootCauseResponse(**result)


@router.get("/statistics/{event_log_id}", response_model=ProcessStatistics)
async def get_statistics(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Compute comprehensive process statistics for the event log."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "statistics", _filter_cache_params(filters))
    if cached is not None:
        return ProcessStatistics(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.compute_statistics, df)
    except Exception as e:
        logger.error(f"Statistics computation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Statistics computation failed: {str(e)}",
        )

    _set_cached(event_log_id, "statistics", result, _filter_cache_params(filters))
    return ProcessStatistics(**result)


@router.get("/summary/{event_log_id}", response_model=ProcessSummary)
async def get_summary(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Generate a full auto-analysis summary including statistics, top variants,
    bottlenecks, and the process map.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "summary", _filter_cache_params(filters))
    if cached is not None:
        return ProcessSummary(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.generate_summary, df)
        # Ensure the process_map includes event_log_id and algorithm
        process_map = result.get("process_map", {})
        process_map["event_log_id"] = str(event_log_id)
        process_map["algorithm"] = "dfg"
        result["process_map"] = process_map
    except Exception as e:
        logger.error(f"Summary generation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Summary generation failed: {str(e)}",
        )

    _set_cached(event_log_id, "summary", result, _filter_cache_params(filters))
    return ProcessSummary(**result)


@router.get("/cases/{event_log_id}", response_model=CaseListResponse)
async def get_cases(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return a list of cases with summary data (event count, duration, start/end
    activity, variant). Limited to the first 1000 cases for performance.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "cases", _filter_cache_params(filters))
    if cached is not None:
        return CaseListResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_cases, df)
    except Exception as e:
        logger.error(f"Case list failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Case list failed: {str(e)}",
        )

    _set_cached(event_log_id, "cases", result, _filter_cache_params(filters))
    return CaseListResponse(**result)


@router.get("/cases/{event_log_id}/{case_id}", response_model=CaseDetailResponse)
async def get_case_detail(
    event_log_id: UUID,
    case_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return all events for a specific case, including resource and duration to
    the next event for each row.
    """
    cache_params = {"case_id": case_id}
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "case_detail", cache_params)
    if cached is not None:
        return CaseDetailResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)

    try:
        result = await _run_in_thread(mining_engine.get_case_detail, df, case_id=case_id)
    except Exception as e:
        logger.error(f"Case detail failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Case detail failed: {str(e)}",
        )

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Case '{case_id}' not found in event log",
        )

    _set_cached(event_log_id, "case_detail", result, cache_params)
    return CaseDetailResponse(**result)


@router.get("/timeline/{event_log_id}", response_model=TimelineResponse)
async def get_timeline(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return events sorted by timestamp for animation replay. Each event includes
    the previous activity for that case (source) so the UI can animate the
    token traversing the correct process-map edge. Limited to the first 5000
    events for performance.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "timeline", _filter_cache_params(filters))
    if cached is not None:
        return TimelineResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_timeline, df)
    except Exception as e:
        logger.error(f"Timeline failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Timeline failed: {str(e)}",
        )

    _set_cached(event_log_id, "timeline", result, _filter_cache_params(filters))
    return TimelineResponse(**result)


@router.get("/edges/{event_log_id}")
async def get_edge_stats(
    event_log_id: UUID,
    source: str = Query(..., description="Source activity"),
    target: str = Query(..., description="Target activity"),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return statistics for a single (source, target) directly-follows edge:
    frequency, case coverage, duration quantiles, and a histogram of
    transition durations. Feeds the edge-detail popover in the process map.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cache_key = f"edges:{source}→{target}"
    cached = _get_cached(event_log_id, cache_key, _filter_cache_params(filters))
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(
            mining_engine.get_edge_stats, df, source, target
        )
    except Exception as e:
        logger.error(f"Edge stats failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Edge stats failed: {str(e)}",
        )

    _set_cached(event_log_id, cache_key, result, _filter_cache_params(filters))
    return result


@router.get("/process-tree/{event_log_id}", response_model=ProcessTreeResponse)
async def get_process_tree(
    event_log_id: UUID,
    noise_threshold: float = Query(
        0.2,
        ge=0.0,
        le=1.0,
        description="Inductive miner noise filter. 0 keeps all behaviour; higher drops rare paths.",
    ),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Discover the inductive-miner process tree as JSON (operator, label,
    children). The BPMN model view draws its diagram from it. Logs with more
    than 20,000 cases are mined on a fixed random sample when the noise
    filter is on; ``sampled_cases`` says so."""
    from app.services.mining.process_tree import process_tree_result

    await _assert_event_log_access(event_log_id, db, current_user)
    params = _filter_cache_params(filters, {"noise_threshold": round(noise_threshold, 3)})
    cached = _get_cached(event_log_id, "process_tree", params)
    if cached is not None:
        return ProcessTreeResponse(event_log_id=event_log_id, **cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    if df.empty:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This log has no events to mine.")
    try:
        result = await _run_in_thread(process_tree_result, df, noise_threshold)
    except Exception as e:
        logger.error(f"Process tree failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Process tree discovery failed: {str(e)}",
        )
    _set_cached(event_log_id, "process_tree", result, params)
    return ProcessTreeResponse(event_log_id=event_log_id, **result)


@router.get("/export-pnml/{event_log_id}", response_model=PNMLExportResponse)
async def export_pnml(
    event_log_id: UUID,
    noise_threshold: float = Query(0.2, ge=0.0, le=1.0),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """The inductive-miner model (same as /process-tree) as a PNML Petri net."""
    from app.services.mining.process_tree import pnml_result

    await _assert_event_log_access(event_log_id, db, current_user)
    params = _filter_cache_params(filters, {"noise_threshold": round(noise_threshold, 3)})
    cached = _get_cached(event_log_id, "export_pnml", params)
    if cached is not None:
        return PNMLExportResponse(event_log_id=event_log_id, **cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    if df.empty:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This log has no events to mine.")
    try:
        result = await _run_in_thread(pnml_result, df, noise_threshold)
    except Exception as e:
        logger.error(f"PNML export failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"PNML export failed: {str(e)}",
        )
    _set_cached(event_log_id, "export_pnml", result, params)
    return PNMLExportResponse(event_log_id=event_log_id, **result)


@router.get("/export-bpmn/{event_log_id}", response_model=BPMNExportResponse)
async def export_bpmn(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Discover a process model using the Inductive Miner and export it as BPMN XML.
    The resulting XML string is returned in the JSON response body.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "export_bpmn", _filter_cache_params(filters))
    if cached is not None:
        return BPMNExportResponse(event_log_id=event_log_id, **cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        import tempfile

        import pm4py
        from pm4py.objects.bpmn.exporter import exporter as bpmn_exporter
        from app.services.rust_accel import discover_inductive_net as _rs_inductive_net

        # Prefer the Rust Inductive Miner (verified byte-identical net to pm4py,
        # ~65x faster on large logs). The pm4py path took ~40s on BPIC2019,
        # which is why this endpoint appeared to hang. Falls back to pm4py.
        rs_net = _rs_inductive_net(df)
        if rs_net is not None:
            net, im, fm = rs_net
        else:
            net, im, fm = pm4py.discover_petri_net_inductive(
                df.copy(deep=False),  # pm4py may add columns; not to the shared frame
                case_id_key="case:concept:name",
                activity_key="concept:name",
                timestamp_key="time:timestamp",
            )
        bpmn_model = pm4py.convert_to_bpmn(net, im, fm)

        # Apply graphviz layout so shapes get proper x/y coordinates
        from pm4py.objects.bpmn.layout import layouter as bpmn_layouter
        bpmn_model = bpmn_layouter.apply(bpmn_model)

        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".bpmn", delete=False) as tmp:
                tmp_path = tmp.name
            bpmn_exporter.apply(bpmn_model, tmp_path)
            with open(tmp_path, "r") as f:
                bpmn_xml = f.read()
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)

        # Fix pm4py's tiny shapes — enlarge task bounds so labels fit inside
        import re
        def _enlarge_bounds(match: re.Match) -> str:
            h = float(match.group(1))
            w = float(match.group(2))
            x = float(match.group(3))
            y = float(match.group(4))
            # Only enlarge task shapes (not gateways/events which are small)
            if w <= 60 and h <= 40:
                new_w = max(w, 120)
                new_h = max(h, 60)
                # Recenter: shift x,y so the center stays the same
                x -= (new_w - w) / 2
                y -= (new_h - h) / 2
                w = new_w
                h = new_h
            return f'height="{h}" width="{w}" x="{x}" y="{y}"'

        bpmn_xml = re.sub(
            r'height="([\d.]+)"\s+width="([\d.]+)"\s+x="([\-\d.]+)"\s+y="([\-\d.]+)"',
            _enlarge_bounds,
            bpmn_xml,
        )

    except Exception as e:
        logger.error(f"BPMN export failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"BPMN export failed: {str(e)}",
        )

    result = {"bpmn_xml": bpmn_xml, "algorithm": "inductive"}
    _set_cached(event_log_id, "export_bpmn", result, _filter_cache_params(filters))
    return BPMNExportResponse(event_log_id=event_log_id, **result)


@router.get("/dotted-chart/{event_log_id}", response_model=DottedChartResponse)
async def get_dotted_chart(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return event data for a dotted chart visualization. Each event includes a
    numeric case_index for Y-axis positioning based on first-occurrence order.
    Limited to the first 10,000 events.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "dotted_chart", _filter_cache_params(filters))
    if cached is not None:
        return DottedChartResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_dotted_chart, df)
    except Exception as e:
        logger.error(f"Dotted chart failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Dotted chart failed: {str(e)}",
        )

    _set_cached(event_log_id, "dotted_chart", result, _filter_cache_params(filters))
    return DottedChartResponse(**result)


@router.get("/social-network/{event_log_id}", response_model=SocialNetworkResponse)
async def get_social_network(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return a handover-of-work social network between resources. Nodes are
    resources; edges represent handovers between consecutive resources within a
    case. If no resource column is present, an empty network is returned.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "social_network", _filter_cache_params(filters))
    if cached is not None:
        return SocialNetworkResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_social_network, df)
    except Exception as e:
        logger.error(f"Social network analysis failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Social network analysis failed: {str(e)}",
        )

    _set_cached(event_log_id, "social_network", result, _filter_cache_params(filters))
    return SocialNetworkResponse(**result)


@router.post("/compare", response_model=ComparisonResponse)
async def compare_process(
    body: ComparisonRequest,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Compare two subsets of the same event log split by a column attribute.
    Returns merged DFG nodes and edges with frequency diffs and status labels
    (added, removed, increased, decreased, unchanged).
    """
    cache_params = {
        "split_attribute": body.split_attribute,
        "split_value_a": body.split_value_a,
        "split_value_b": body.split_value_b,
    }
    await _assert_event_log_access(body.event_log_id, db, current_user)
    cached = _get_cached(body.event_log_id, "compare", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return ComparisonResponse(**cached)

    event_log, df = await _load_event_log_and_df(body.event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(
            mining_engine.compare_process,
            df=df,
            split_attribute=body.split_attribute,
            split_value_a=body.split_value_a,
            split_value_b=body.split_value_b,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        )
    except Exception as e:
        logger.error(f"Process comparison failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Process comparison failed: {str(e)}",
        )

    _set_cached(body.event_log_id, "compare", result, _filter_cache_params(filters, cache_params))
    return ComparisonResponse(**result)


@router.get("/rework/{event_log_id}", response_model=ReworkResponse)
async def get_rework(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    include_routine_repeats: bool = Query(
        False,
        description="Count steps repeated by design (regular lab tests, recurring checks) as rework.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Detect rework (activities repeated within a case) and self-loops
    (consecutive identical activities). Returns per-activity rework rates and
    overall rework statistics. Steps repeated by design are listed under
    ``routine_repeats`` and left out of the rate unless asked for.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cache_params = _filter_cache_params(
        filters, {"include_routine_repeats": True} if include_routine_repeats else None,
    )
    cached = _get_cached(event_log_id, REWORK_CACHE_KEY, cache_params)
    if cached is not None:
        return ReworkResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_rework, df, include_routine_repeats)
    except Exception as e:
        logger.error(f"Rework detection failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Rework detection failed: {str(e)}",
        )

    _set_cached(event_log_id, REWORK_CACHE_KEY, result, cache_params)
    return ReworkResponse(**result)


@router.post("/simulate", response_model=SimulationResponse)
async def simulate_process(
    body: SimulationRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Run a what-if simulation by replaying the log's own cases.

    Takes the log's cases (a random sample of ``num_traces`` when the log has
    more), applies the modifications (duration scaling, activity removal,
    frequency adjustment) to a copy and compares it with the same cases
    unmodified. The response says how many cases were replayed and whether
    they are a sample.
    """
    cache_params = {
        "num_traces": body.num_traces,
        "modifications": [m.model_dump() for m in body.modifications],
    }
    await _assert_event_log_access(body.event_log_id, db, current_user)
    cached = _get_cached(body.event_log_id, "simulate_v2", cache_params)
    if cached is not None:
        return SimulationResponse(**cached)

    event_log, df = await _load_event_log_and_df(body.event_log_id, db, current_user)

    try:
        result = await _run_in_thread(
            mining_engine.run_simulation,
            df=df,
            modifications=[m.model_dump() for m in body.modifications],
            num_traces=body.num_traces,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        )
    except Exception as e:
        logger.error(f"Process simulation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Process simulation failed: {str(e)}",
        )

    _set_cached(body.event_log_id, "simulate_v2", result, cache_params)
    return SimulationResponse(**result)


@router.post("/simulate/monte-carlo")
async def simulate_monte_carlo(
    body: SimulationRequest,
    iterations: int = Query(20, ge=3, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Run the simulation ``iterations`` times and return mean + percentile
    bands for the key KPIs.

    Each iteration multiplies every duration_scale factor by a normal draw
    (sigma 0.08) and replays a different sample of cases when the log has
    more than ``num_traces``. The generator is seeded, so the same request
    gives the same bands.
    """
    from app.services.mining.simulation import run_monte_carlo

    await _assert_event_log_access(body.event_log_id, db, current_user)
    event_log, df = await _load_event_log_and_df(body.event_log_id, db, current_user)

    try:
        return await _run_in_thread(
            run_monte_carlo,
            df=df,
            modifications=[m.model_dump() for m in body.modifications],
            num_traces=body.num_traces,
            iterations=iterations,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/simulate/des-params/{event_log_id}")
async def get_des_params(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Mine and return DES simulation parameters for the given event log.

    Parameters are cached with a 12-hour TTL. Returns arrival distribution,
    per-activity duration stats (mean, std, up to 200 samples), gateway
    probabilities, resource pools, and hourly arrival calendar.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "des_params")
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)

    try:
        result = await _run_in_thread(
            mining_engine.mine_des_parameters,
            df=df,
        )
    except Exception as e:
        logger.error("DES parameter mining failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"DES parameter mining failed: {e}",
        )

    _set_cached(event_log_id, "des_params", result)
    return result


@router.post("/simulate/des/{event_log_id}", response_model=DESSimulationResponse)
async def run_des_simulation(
    event_log_id: UUID,
    body: DESScenario,
    runs: int = Query(5, ge=1, le=20),
    max_cases: int = Query(500, ge=50, le=5000),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Run a discrete-event simulation with the supplied what-if scenario.

    The simulation mines parameters fresh from the log on each call, then
    runs `runs` replications of the scenario *and* a no-change baseline so
    the caller gets absolute numbers for both plus percentage deltas.

    Result is NOT cached — each scenario combination is user-specific.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)

    try:
        result = await _run_in_thread(
            mining_engine.run_des_simulation,
            df=df,
            scenario=body.model_dump(),
            runs=runs,
            max_cases=max_cases,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("DES simulation failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"DES simulation failed: {e}",
        )

    return DESSimulationResponse(**result)


@router.get("/activity-detail/{event_log_id}/{activity_name:path}", response_model=ActivityDetailResponse)
async def get_activity_detail(
    event_log_id: UUID,
    activity_name: str,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return detailed statistics for a single activity: frequency, case count,
    duration statistics, a 10-bin histogram, resource distribution, predecessor
    and successor activities from the DFG, and start/end flags.
    """
    cache_params = {"activity_name": activity_name}
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "activity_detail", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return ActivityDetailResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_activity_detail, df, activity_name=activity_name)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(e)
        )
    except Exception as e:
        logger.error(f"Activity detail failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Activity detail failed: {str(e)}",
        )

    _set_cached(event_log_id, "activity_detail", result, _filter_cache_params(filters, cache_params))
    return ActivityDetailResponse(**result)


@router.get("/quality/{event_log_id}", response_model=DataQualityResponse)
async def get_data_quality(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Run a data quality report on the event log, or on the cases ``filters``
    keeps.

    Checks for missing values, duplicate events, timestamp anomalies,
    single-event cases, high-frequency catch-all activities, and rare
    activities. Returns a scored summary with individual issues. Rows the
    loader dropped from the file are reported for the unfiltered log only:
    they belong to no case, so no filter can select them.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    # v2: imperfection-pattern checks, and a fix for each issue (R-002).
    cached = _get_cached(event_log_id, "quality_v2", _filter_cache_params(filters))
    if cached is not None:
        return DataQualityResponse(**cached)

    event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    from app.services.data_quality import compute_data_quality, file_load_report

    def _quality() -> dict:
        # The source file shows what the loader dropped or reordered.
        report = None
        if filters is None:
            report = file_load_report(
                event_log.file_path, event_log.case_id_column, event_log.timestamp_column
            )
        return compute_data_quality(df, report)

    result = await _run_in_thread(_quality)
    _set_cached(event_log_id, "quality_v2", result, _filter_cache_params(filters))
    return DataQualityResponse(**result)


# ---------------------------------------------------------------------------
# 1. Performance DFG
# ---------------------------------------------------------------------------

@router.get("/performance-dfg/{event_log_id}", response_model=PerformanceDFGResponse)
async def get_performance_dfg(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Discover a performance DFG where each edge carries the average transition
    duration in seconds between the two activities.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "performance_dfg", _filter_cache_params(filters))
    if cached is not None:
        return PerformanceDFGResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_performance_dfg, df)
    except Exception as e:
        logger.error(f"Performance DFG failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Performance DFG failed: {str(e)}",
        )

    _set_cached(event_log_id, "performance_dfg", result, _filter_cache_params(filters))
    return PerformanceDFGResponse(**result)


# ---------------------------------------------------------------------------
# 2. Eventually-Follows Graph
# ---------------------------------------------------------------------------

@router.get("/efg/{event_log_id}", response_model=EFGResponse)
async def get_efg(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Discover the Eventually-Follows Graph: all activity pairs (a, b) where a
    eventually precedes b within a case, with occurrence counts.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "efg", _filter_cache_params(filters))
    if cached is not None:
        return EFGResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_efg, df)
    except Exception as e:
        logger.error(f"EFG discovery failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"EFG discovery failed: {str(e)}",
        )

    _set_cached(event_log_id, "efg", result, _filter_cache_params(filters))
    return EFGResponse(**result)


# ---------------------------------------------------------------------------
# 3. Temporal Profile
# ---------------------------------------------------------------------------

@router.get("/temporal-profile/{event_log_id}", response_model=TemporalProfileResponse)
async def get_temporal_profile(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Discover a temporal profile (mean and stdev of time between activity pairs)
    and flag cases/pairs that deviate by more than 2 standard deviations.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "temporal_profile", _filter_cache_params(filters))
    if cached is not None:
        return TemporalProfileResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_temporal_profile, df)
    except Exception as e:
        logger.error(f"Temporal profile failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Temporal profile failed: {str(e)}",
        )

    _set_cached(event_log_id, "temporal_profile", result, _filter_cache_params(filters))
    return TemporalProfileResponse(**result)


# ---------------------------------------------------------------------------
# 4. Batch Detection
# ---------------------------------------------------------------------------

@router.get("/batches/{event_log_id}", response_model=BatchResponse)
async def get_batches(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Detect batch execution patterns: activities performed concurrently in batches
    by the same resource. Returns an empty list if no resource column is mapped.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "batches", _filter_cache_params(filters))
    if cached is not None:
        return BatchResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_batches, df)
    except Exception as e:
        logger.error(f"Batch detection failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Batch detection failed: {str(e)}",
        )

    _set_cached(event_log_id, "batches", result, _filter_cache_params(filters))
    return BatchResponse(**result)


# ---------------------------------------------------------------------------
# 5. Case Overlap
# ---------------------------------------------------------------------------

@router.get("/case-overlap/{event_log_id}", response_model=CaseOverlapResponse)
async def get_case_overlap(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Compute the number of concurrently active cases at each event timestamp.
    Returns the raw overlap series, maximum, and average overlap.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "case_overlap", _filter_cache_params(filters))
    if cached is not None:
        return CaseOverlapResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_case_overlap, df)
    except Exception as e:
        logger.error(f"Case overlap failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Case overlap failed: {str(e)}",
        )

    _set_cached(event_log_id, "case_overlap", result, _filter_cache_params(filters))
    return CaseOverlapResponse(**result)


# ---------------------------------------------------------------------------
# 6. Organizational Roles
# ---------------------------------------------------------------------------

@router.get("/org-roles/{event_log_id}", response_model=OrgRolesResponse)
async def get_org_roles(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Discover organizational roles: groups of resources that share similar
    activity execution profiles. Returns an empty list if no resource column
    is mapped.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "org_roles_v2", _filter_cache_params(filters))
    if cached is not None:
        return OrgRolesResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_org_roles, df)
    except Exception as e:
        logger.error(f"Organizational roles failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Organizational roles failed: {str(e)}",
        )

    _set_cached(event_log_id, "org_roles_v2", result, _filter_cache_params(filters))
    return OrgRolesResponse(**result)


# ---------------------------------------------------------------------------
# 7. SNA Networks
# ---------------------------------------------------------------------------

@router.get("/sna/{event_log_id}", response_model=SNAResponse)
async def get_sna(
    event_log_id: UUID,
    network_type: str = Query(
        default="handover",
        description="Network type: handover, working_together, subcontracting",
    ),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Compute a Social Network Analysis matrix between resources (row -> column).

    - handover: share of all consecutive steps in a case where work passed
      from the row resource to the column resource; steps that stay with one
      person are not handovers.
    - working_together: share of cases in which both resources worked.
    - subcontracting: A -> B -> A runs per case, where the row resource
      handed work to the column resource and got it straight back.

    Returns an empty matrix if no resource column is mapped.
    """
    if network_type not in ("handover", "working_together", "subcontracting"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="network_type must be one of: handover, working_together, subcontracting",
        )

    cache_params = {"network_type": network_type}
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "sna_v2", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return SNAResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_sna, df, network_type=network_type)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)
        )
    except Exception as e:
        logger.error(f"SNA failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"SNA failed: {str(e)}",
        )

    _set_cached(event_log_id, "sna_v2", result, _filter_cache_params(filters, cache_params))
    return SNAResponse(**result)


# ---------------------------------------------------------------------------
# 8. Case Clustering
# ---------------------------------------------------------------------------

@router.post("/cluster/{event_log_id}", response_model=ClusterResponse)
async def cluster_log(
    event_log_id: UUID,
    body: ClusterRequest,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Cluster the event log into n_clusters groups using KMeans on pm4py-extracted
    features. Returns per-cluster case count, average duration, and the most
    frequent activity variant.

    Returns HTTP 501 if scikit-learn is not installed.
    """
    try:
        from sklearn.cluster import KMeans  # noqa: F401
    except ImportError:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="scikit-learn is not installed; clustering is unavailable",
        )

    cache_params = {"n_clusters": body.n_clusters}
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "cluster", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return ClusterResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.cluster_log, df, n_clusters=body.n_clusters)
    except Exception as e:
        logger.error(f"Clustering failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Clustering failed: {str(e)}",
        )

    _set_cached(event_log_id, "cluster", result, _filter_cache_params(filters, cache_params))
    return ClusterResponse(**result)


# ---------------------------------------------------------------------------
# 9. Log Skeleton
# ---------------------------------------------------------------------------

@router.get("/log-skeleton/{event_log_id}", response_model=LogSkeletonResponse)
async def get_log_skeleton(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Discover the log skeleton: a declarative process model capturing
    always-before, always-after, equivalence, and never-together constraints.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "log_skeleton", _filter_cache_params(filters))
    if cached is not None:
        return LogSkeletonResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_log_skeleton, df)
    except Exception as e:
        logger.error(f"Log skeleton failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Log skeleton failed: {str(e)}",
        )

    _set_cached(event_log_id, "log_skeleton", result, _filter_cache_params(filters))
    return LogSkeletonResponse(**result)


# ---------------------------------------------------------------------------
# 10. DECLARE
# ---------------------------------------------------------------------------

@router.get("/declare/{event_log_id}", response_model=DeclareResponse)
async def get_declare(
    event_log_id: UUID,
    support_threshold: float = Query(default=0.7, ge=0.0, le=1.0, description="Minimum support threshold (0–1). Rules with support below this value are omitted."),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Discover DECLARE constraints (e.g. response, precedence, coexistence) from
    the event log. Returns a list of rules with template name, activity pair,
    support, confidence, and a plain-language narrative.

    Use ``support_threshold`` (default 0.7) to filter out low-support rules.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cache_params = {"support_threshold": support_threshold}
    cached = _get_cached(event_log_id, "declare", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return DeclareResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_declare, df, support_threshold)
    except Exception as e:
        logger.error(f"DECLARE discovery failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"DECLARE discovery failed: {str(e)}",
        )

    _set_cached(event_log_id, "declare", result, _filter_cache_params(filters, cache_params))
    return DeclareResponse(**result)


# ---------------------------------------------------------------------------
# 11. Four-Eyes Principle
# ---------------------------------------------------------------------------

@router.post("/four-eyes/{event_log_id}", response_model=FourEyesResponse)
async def check_four_eyes(
    event_log_id: UUID,
    body: FourEyesRequest,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Detect violations of the four-eyes principle: cases where the same resource
    performed both activity1 and activity2. Requires a resource column to be
    mapped; otherwise returns zero violations.
    """
    cache_params = {"activity1": body.activity1, "activity2": body.activity2}
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "four_eyes_v2", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return FourEyesResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.check_four_eyes, df, body.activity1, body.activity2)
    except Exception as e:
        logger.error(f"Four-eyes check failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Four-eyes check failed: {str(e)}",
        )

    _set_cached(event_log_id, "four_eyes_v2", result, _filter_cache_params(filters, cache_params))
    return FourEyesResponse(**result)


# ---------------------------------------------------------------------------
# 12. Performance Spectrum
# ---------------------------------------------------------------------------

@router.get("/performance-spectrum/{event_log_id}", response_model=PerformanceSpectrumResponse)
async def get_performance_spectrum(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Return per-case activity timelines for performance spectrum visualization.
    Limited to the first 100 cases. Each case contains an ordered list of
    {activity, timestamp} events.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "performance_spectrum", _filter_cache_params(filters))
    if cached is not None:
        return PerformanceSpectrumResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_performance_spectrum, df, limit=100)
    except Exception as e:
        logger.error(f"Performance spectrum failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Performance spectrum failed: {str(e)}",
        )

    _set_cached(event_log_id, "performance_spectrum", result, _filter_cache_params(filters))
    return PerformanceSpectrumResponse(**result)


# ---------------------------------------------------------------------------
# 13. Feature Export
# ---------------------------------------------------------------------------

@router.get("/features/{event_log_id}", response_model=FeatureExportResponse)
async def get_features(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Extract a feature vector per case using pm4py's feature extraction.
    Returns all feature column names, one row dict per case, and the total
    case count.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "features_v2", _filter_cache_params(filters))
    if cached is not None:
        return FeatureExportResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.get_features, df)
    except Exception as e:
        logger.error(f"Feature extraction failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Feature extraction failed: {str(e)}",
        )

    _set_cached(event_log_id, "features_v2", result, _filter_cache_params(filters))
    return FeatureExportResponse(**result)


# ---------------------------------------------------------------------------
# 14. Automated Insights
# ---------------------------------------------------------------------------

@router.get("/insights/{event_log_id}", response_model=InsightsResponse)
async def get_insights(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Generate automated plain-language insights for an event log.

    Runs bottleneck, variant, rework, conformance, and resource analyses,
    then synthesises the results into actionable Insight objects sorted by
    severity (critical → warning → info) with a short summary string.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, INSIGHTS_CACHE_KEY, _filter_cache_params(filters))
    if cached is not None:
        return InsightsResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    try:
        result = await _run_in_thread(mining_engine.generate_insights, df)
    except Exception as e:
        logger.error(f"Insights generation failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Insights generation failed: {str(e)}",
        )

    _set_cached(event_log_id, INSIGHTS_CACHE_KEY, result, _filter_cache_params(filters))
    return InsightsResponse(**result)


@router.get("/drift/{event_log_id}", response_model=DriftResponse)
async def get_drift(
    event_log_id: UUID,
    window: str = Query(
        default="auto",
        description=(
            "Window granularity for drift detection. "
            "Accepted values: 'auto' (picks day/week/month/quarter to yield 8-30 windows), "
            "'day', 'week', 'month', 'quarter', or '<N>cases' (e.g. '50cases')."
        ),
    ),
    sensitivity: float = Query(
        default=0.15,
        ge=0.0,
        le=1.0,
        description=(
            "Jensen-Shannon divergence threshold in [0, 1]. "
            "Windows whose JSD exceeds this value are flagged as drift points. "
            "Lower = more sensitive; default 0.15."
        ),
    ),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Detect concept drift in an event log using a sliding-window JSD detector.

    Slides a time- or case-count window over the log, computes a normalized
    transition-frequency distribution per window, and flags consecutive window
    pairs whose Jensen-Shannon divergence exceeds the sensitivity threshold.

    Returns per-window metadata, drift points with structural change
    explanations (added / removed / magnitude-changed edges), and a summary.
    """
    await _assert_event_log_access(event_log_id, db, current_user)

    cache_params = {"window": window, "sensitivity": sensitivity}
    cached = _get_cached(event_log_id, "drift", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return DriftResponse(**cached)

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)

    from app.services.drift import InvalidWindowError

    try:
        result = await _run_in_thread(
            mining_engine.detect_drifts, df, window, sensitivity
        )
    except InvalidWindowError as e:
        # An unknown window spec is the caller's mistake, not a server error.
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error(f"Drift detection failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Drift detection failed: {str(e)}",
        )

    _set_cached(event_log_id, "drift", result, _filter_cache_params(filters, cache_params))
    return DriftResponse(**result)


# ── Export endpoints ─────────────────────────────────────────────────────────

from fastapi.responses import StreamingResponse
import io

from app.services.infra.spreadsheet import csv_text, dataframe_to_xlsx


# Analyses both export formats accept (A-216: one list for CSV and Excel).
EXPORT_ANALYSES = ("variants", "bottlenecks", "cases", "statistics", "features", "insights")


def _export_cell(value):
    """A flat cell value. Variant paths become "A → B → C" (A-212); other
    lists and dicts become JSON instead of being dropped."""
    if isinstance(value, list) and all(not isinstance(v, (dict, list)) for v in value):
        return " → ".join(str(v) for v in value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, default=str, ensure_ascii=False)
    return value


async def _export_rows(analysis: str, df: pd.DataFrame) -> list[dict]:
    if analysis == "variants":
        result = await _run_in_thread(mining_engine.run_variant_analysis, df)
        rows = result.get("variants", [])
    elif analysis == "bottlenecks":
        result = await _run_in_thread(mining_engine.run_bottleneck_analysis, df)
        rows = result.get("bottlenecks", [])
    elif analysis == "cases":
        result = await _run_in_thread(mining_engine.get_cases, df, limit=10000)
        rows = result.get("cases", [])
    elif analysis == "statistics":
        result = await _run_in_thread(mining_engine.compute_statistics, df)
        # Flatten the stats dict into rows
        rows = [{"metric": k, "value": v} for k, v in result.items() if not isinstance(v, (dict, list))]
    elif analysis == "features":
        # get_features is the engine's feature table (A-213 called a method
        # that doesn't exist, so this export returned 500).
        result = await _run_in_thread(mining_engine.get_features, df)
        rows = result.get("rows", [])
    elif analysis == "insights":
        result = await _run_in_thread(mining_engine.generate_insights, df)
        rows = result.get("insights", [])
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown analysis type: {analysis}. Use one of: {', '.join(EXPORT_ANALYSES)}",
        )
    if not rows:
        raise HTTPException(status_code=404, detail="No data to export")
    return [{k: _export_cell(v) for k, v in row.items()} for row in rows]


@router.get("/export/{event_log_id}/csv")
async def export_csv(
    event_log_id: UUID,
    analysis: str = Query(description="Analysis type: " + ", ".join(EXPORT_ANALYSES)),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Export analysis results as CSV. With ``filters``, only the matching cases."""
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    rows = await _export_rows(analysis, df)

    fieldnames: list[str] = []
    for row in rows:
        fieldnames.extend(k for k in row if k not in fieldnames)
    # Cells that start with = + - @ get an apostrophe so a spreadsheet shows
    # them as text instead of running them (X-021).
    text = csv_text(rows, fieldnames)

    return StreamingResponse(
        iter([text]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={analysis}_{event_log_id}.csv"},
    )


@router.get("/export/{event_log_id}/excel")
async def export_excel(
    event_log_id: UUID,
    analysis: str = Query(description="Analysis type: " + ", ".join(EXPORT_ANALYSES)),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Export analysis results as Excel (.xlsx). With ``filters``, only the matching cases."""
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    rows = await _export_rows(analysis, df)

    export_df = pd.DataFrame(rows)
    # Strings that look like formulas are stored as text cells (X-021).
    content = await _run_in_thread(dataframe_to_xlsx, export_df)

    return StreamingResponse(
        io.BytesIO(content),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={analysis}_{event_log_id}.xlsx"},
    )


# ── Predictive Process Monitoring ────────────────────────────────────────────

from app.services.predictive import predictive_service


@router.get("/predict/remaining-time/{event_log_id}")
async def predict_remaining_time(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Predict remaining time for each case based on prefix analysis."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "predict_remaining_time_v2")
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)
    # predict_remaining_time trains a model synchronously; run it in the
    # threadpool so it doesn't block the event loop during the fit+predict.
    result = await _run_in_thread(predictive_service.predict_remaining_time, df)
    _set_cached(event_log_id, "predict_remaining_time_v2", result)
    return result


@router.get("/predict/outcome/{event_log_id}")
async def predict_outcome(
    event_log_id: UUID,
    sla_threshold: float | None = Query(default=None, description="SLA threshold in seconds. Defaults to median case duration."),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Predict case outcome (fast/slow) with risk scoring."""
    cache_params = {"sla_threshold": sla_threshold}
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "predict_outcome_v2", cache_params)
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)
    result = await _run_in_thread(predictive_service.predict_outcome, df, sla_threshold)
    _set_cached(event_log_id, "predict_outcome_v2", result, cache_params)
    return result


@router.post("/cluster-dbscan/{event_log_id}")
async def cluster_log_dbscan(
    event_log_id: UUID,
    eps: float = Query(0.5, ge=0.0),
    min_samples: int = Query(5, ge=2),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Density-based trace clustering (DBSCAN on PCA-reduced features).

    Complements the existing k-means clustering for irregular
    behavioural distributions — finds naturally-shaped groups and
    flags outliers.
    """
    cache_params = {"eps": eps, "min_samples": min_samples}
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "cluster_dbscan", _filter_cache_params(filters, cache_params))
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    try:
        result = await _run_in_thread(
            mining_engine.cluster_log_dbscan, df, eps=eps, min_samples=min_samples,
        )
    except Exception as e:
        logger.error("DBSCAN clustering failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"DBSCAN clustering failed: {e}")
    _set_cached(event_log_id, "cluster_dbscan", result, _filter_cache_params(filters, cache_params))
    return result


@router.get("/discover-ilp/{event_log_id}")
async def discover_ilp(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Discover a Petri net using ILP Miner. More precise than Inductive
    Miner on logs with complex concurrency; slower."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "discover_ilp", _filter_cache_params(filters))
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    try:
        result = await _run_in_thread(mining_engine.run_discovery_ilp, df)
    except Exception as e:
        logger.error("ILP discovery failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"ILP discovery failed: {e}")
    _set_cached(event_log_id, "discover_ilp", result, _filter_cache_params(filters))
    return result


@router.get("/discover-correlation/{event_log_id}")
async def discover_correlation(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Correlation-miner discovery for logs with unreliable case IDs."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "discover_correlation", _filter_cache_params(filters))
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    try:
        result = await _run_in_thread(mining_engine.run_correlation_mining, df)
    except Exception as e:
        logger.error("Correlation mining failed: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Correlation mining failed: {e}")
    _set_cached(event_log_id, "discover_correlation", result, _filter_cache_params(filters))
    return result


@router.get("/predict/next-activity/{event_log_id}")
async def predict_next_activity(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Predict the next activity for each running case (top-3 with probabilities)."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "predict_next_activity_v2")
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)
    result = await _run_in_thread(predictive_service.predict_next_activity, df)
    _set_cached(event_log_id, "predict_next_activity_v2", result)
    return result


@router.get("/predict/suffix/{event_log_id}")
async def predict_suffix(
    event_log_id: UUID,
    max_suffix_length: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Predict the entire future trace suffix for each running case.

    Implements an iterative adaptation of SuTraN (Wuyts, Vanden Broucke,
    De Weerdt — ICPM 2024) — chains next-activity and remaining-time
    predictors to unroll the full predicted suffix step by step, with
    probability and time estimates at each step, terminating on sink
    activities or the max-length cap.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cache_params = {"max_suffix_length": max_suffix_length}
    cached = _get_cached(event_log_id, "predict_suffix_v2", cache_params)
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)
    result = await _run_in_thread(
        predictive_service.predict_suffix, df, max_suffix_length,
    )
    _set_cached(event_log_id, "predict_suffix_v2", result, cache_params)
    return result


# ── Close-the-loop: alarms, explainability, model health ─────────────────────
#
# These three endpoints sit on top of the per-log model persistence in
# ``app.services.model_store``: passing ``event_log_id`` lets the predictive
# service reuse a fitted model across the (potentially repeated) alarm /
# explanation calls instead of refitting every request.


class NextActivityPrediction(BaseModel):
    activity: str
    probability: float


class CaseAtRisk(BaseModel):
    case_id: str
    prefix_length: int
    last_activity: str
    elapsed_seconds: float = Field(..., description="Seconds from the case's first event to as_of")
    waiting_since_last_event_seconds: float | None = Field(
        default=None, description="Seconds from the case's last event before as_of to as_of"
    )
    breach_probability: float = Field(..., description="P(case finishes over SLA)")
    risk_label: str
    predicted_remaining_seconds: float | None = Field(
        default=None, description="Predicted seconds left after as_of"
    )
    predicted_total_seconds: float | None = None
    predicted_finish_over_sla: bool | None = None
    top_next_activities: list[NextActivityPrediction] = Field(default_factory=list)


class CasesAtRiskResponse(BaseModel):
    event_log_id: UUID
    sla_hours: float
    sla_seconds: float
    risk_threshold: float
    as_of: str | None = Field(
        default=None,
        description="The cutoff used as 'now': cases open at this moment were scored",
    )
    as_of_source: str = Field(
        default="default",
        description="'request' when the caller gave as_of, 'default' when the service picked it",
    )
    log_start: str | None = Field(default=None, description="First event in the log")
    log_end: str | None = Field(default=None, description="Last event in the log")
    open_cases: int = Field(default=0, description="Cases open at as_of (all scored)")
    reason: str | None = Field(default=None, description="Why no case was scored, if none was")
    count: int
    cases_at_risk: list[CaseAtRisk] = Field(default_factory=list)


class FeatureContribution(BaseModel):
    feature: str
    value: float
    contribution: float = Field(..., description="Signed SHAP contribution")


class ExplainResponse(BaseModel):
    available: bool
    reason: str | None = None
    case_id: str | None = None
    kind: str | None = None
    as_of: str | None = Field(default=None, description="Cutoff the case was taken at")
    prefix_length: int | None = None
    current_activity: str | None = None
    base_value: float | None = Field(
        default=None, description="Model expected value (waterfall start)"
    )
    predicted_value: float | None = Field(
        default=None, description="This case's prediction (waterfall end)"
    )
    top_contributions: list[FeatureContribution] = Field(default_factory=list)
    model_info: dict | None = None


class ModelHealthEntry(BaseModel):
    kind: str
    trained: bool
    trained_at: str | None = None
    n_cases: int | None = None
    metrics: dict = Field(default_factory=dict)
    content_hash: str | None = None
    serializer: str | None = None


class ModelHealthResponse(BaseModel):
    event_log_id: UUID
    models: list[ModelHealthEntry] = Field(default_factory=list)


@router.get("/predict/cases-at-risk/{event_log_id}", response_model=CasesAtRiskResponse)
async def predict_cases_at_risk(
    event_log_id: UUID,
    sla_hours: float = Query(..., gt=0, description="SLA threshold in hours; cases predicted to finish beyond it are at risk."),
    risk_threshold: float = Query(0.7, ge=0.0, le=1.0, description="Minimum breach probability for a case to be flagged."),
    as_of: datetime | None = Query(
        default=None,
        description=(
            "ISO datetime cutoff defining 'now'. Only cases open at this moment "
            "(started but not finished) are scored, on every event they had by then. "
            "Defaults to the ~0.6 quantile of case end times so part of a historical "
            "log is still in flight; the response returns the cutoff used."
        ),
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Score the cases open at ``as_of`` for SLA-breach risk (the close-the-loop alarm layer).

    A case is "open" at ``as_of`` when it had started but not yet finished by
    then; it is scored on the events that had occurred by the cutoff (its
    in-progress prefix). Already-finished and not-yet-started cases are
    excluded. When ``as_of`` is omitted, a default cutoff (~0.6 quantile of
    case end times) is derived so a fully-historical log still yields a
    meaningful set of in-flight cases.

    Returns those open cases whose predicted breach probability meets
    ``risk_threshold``, each with P(breach), predicted remaining time, and the
    top likely next activities for routing the alarm.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    sla_seconds = sla_hours * 3600.0
    cache_params = {
        "sla_hours": sla_hours,
        "risk_threshold": risk_threshold,
        "as_of": as_of.isoformat() if as_of is not None else None,
    }
    cached = _get_cached(event_log_id, "predict_cases_at_risk_v2", cache_params)
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)
    scored = await _run_in_thread(
        predictive_service.score_open_cases,
        df,
        sla_seconds,
        risk_threshold,
        str(event_log_id),
        as_of,
    )
    result = {
        "event_log_id": event_log_id,
        "sla_hours": sla_hours,
        "sla_seconds": sla_seconds,
        "risk_threshold": risk_threshold,
        "as_of": scored["as_of"],
        "as_of_source": scored["as_of_source"],
        "log_start": scored["log_start"],
        "log_end": scored["log_end"],
        "open_cases": scored["open_cases"],
        "reason": scored["reason"],
        "count": len(scored["cases"]),
        "cases_at_risk": scored["cases"],
    }
    _set_cached(event_log_id, "predict_cases_at_risk_v2", result, cache_params)
    return result


@router.get("/predict/explain/{event_log_id}/{case_id}", response_model=ExplainResponse)
async def predict_explain(
    event_log_id: UUID,
    case_id: str,
    kind: str = Query("outcome", description="Which model to explain: outcome | remaining_time | next_activity."),
    top_n: int = Query(8, ge=1, le=50, description="Number of top signed feature contributions to return."),
    sla_threshold: float | None = Query(default=None, description="SLA threshold in seconds for the outcome model (defaults to median)."),
    as_of: datetime | None = Query(
        default=None,
        description="Take the case as it was at this cutoff. Defaults to the same cutoff as cases-at-risk.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Explain a single case's prediction via SHAP feature attributions.

    Returns the top-N signed feature contributions for the case as it was at
    ``as_of`` (the cases-at-risk cutoff by default), on the same model that
    scored it in the list. When SHAP isn't installed (or the model/case
    can't be resolved) the service returns ``{"available": false, ...}``.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    cache_params = {
        "case_id": case_id, "kind": kind, "top_n": top_n, "sla_threshold": sla_threshold,
        "as_of": as_of.isoformat() if as_of is not None else None,
    }
    cached = _get_cached(event_log_id, "predict_explain_v2", cache_params)
    if cached is not None:
        return cached

    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)
    result = await _run_in_thread(
        predictive_service.explain_case,
        df,
        case_id,
        kind,
        top_n,
        sla_threshold,
        str(event_log_id),
        as_of,
    )
    _set_cached(event_log_id, "predict_explain_v2", result, cache_params)
    return result


@router.get("/predict/model-health/{event_log_id}", response_model=ModelHealthResponse)
async def predict_model_health(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Report the persisted-model metadata (trained_at, n_cases, MAE/AUC/etc.)
    for each predictive model kind cached for this event log.

    Reads ``model_store`` envelope metadata only — it does not retrain or load
    the (potentially large) estimator into memory. Kinds with no cached model
    report ``trained: false``.
    """
    await _assert_event_log_access(event_log_id, db, current_user)

    import os as _os

    from app.services import model_store

    log_id = str(event_log_id)

    # Discover every kind actually persisted for this log by scanning the cache
    # directory. The outcome model is stored under a threshold-folded kind
    # (e.g. ``outcome__median`` / ``outcome__sla3600``), so a fixed kind list
    # would miss it — enumerate the .pkl files instead.
    discovered: list[str] = []
    try:
        model_dir = model_store._model_dir(log_id)  # creates the dir if absent
        for name in sorted(_os.listdir(model_dir)):
            if name.endswith(".pkl"):
                discovered.append(name[: -len(".pkl")])
    except Exception as e:  # noqa: BLE001 - health must never 500
        logger.warning("model-health: could not list cache dir for %s: %s", log_id, e)

    # Always surface the three core kinds (reporting trained=false when absent),
    # plus any extra persisted kinds (e.g. threshold-specific outcome models).
    base_kinds = ["remaining_time", "outcome", "next_activity"]
    ordered = base_kinds + [k for k in discovered if k not in base_kinds]

    models: list[dict] = []
    for kind in ordered:
        meta = model_store.model_meta(log_id, kind)
        if meta is None:
            # Skip a base kind only if a threshold-variant of it is present
            # (avoids a misleading "outcome: not trained" alongside the real
            # "outcome__median: trained" entry).
            if kind in base_kinds and any(d.startswith(kind + "__") for d in discovered):
                continue
            models.append({"kind": kind, "trained": False, "metrics": {}})
        else:
            models.append({"kind": kind, "trained": True, **meta})

    return {"event_log_id": event_log_id, "models": models}


@router.get("/digital-twin/{event_log_id}")
async def digital_twin(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """IBM-style Digital Twin: auto-infer resource-aware simulation
    parameters (activity durations, inter-arrival, resource calendars,
    branching probabilities) directly from the log."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "digital_twin")
    if cached is not None:
        return cached
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user)
    result = await _run_in_thread(mining_engine.digital_twin_parameters, df)
    _set_cached(event_log_id, "digital_twin", result)
    return result


@router.get("/decision-rules/{event_log_id}")
async def decision_rules(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Decision mining: tree-based rules for each branching point."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "decision_rules_v2", _filter_cache_params(filters))
    if cached is not None:
        return cached
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    result = await _run_in_thread(mining_engine.discover_decision_rules, df)
    _set_cached(event_log_id, "decision_rules_v2", result, _filter_cache_params(filters))
    return result


@router.get("/decision-rules/{event_log_id}/dmn")
async def decision_rules_dmn(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Export discovered decision rules as a DMN 1.4 XML file.

    Returns an ``application/xml`` response suitable for import into
    Camunda Modeler, Trisotech, or any DMN 1.4-compliant engine.
    The filename is derived from the event log name.
    """
    from fastapi.responses import Response as FastAPIResponse
    from app.services.dmn_export import decision_rules_to_dmn

    await _assert_event_log_access(event_log_id, db, current_user)

    # Reuse cached decision-rules result if available
    cached = _get_cached(event_log_id, "decision_rules_v2", _filter_cache_params(filters))
    if cached is not None:
        rules = cached
        # Fetch log name separately (cheap)
        result = await db.execute(select(EventLog).where(EventLog.id == event_log_id))
        event_log = result.scalar_one_or_none()
        log_name = event_log.name if event_log else "Process"
    else:
        event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
        log_name = event_log.name
        rules = await _run_in_thread(mining_engine.discover_decision_rules, df)
        _set_cached(event_log_id, "decision_rules_v2", rules, _filter_cache_params(filters))

    xml_content = decision_rules_to_dmn(rules, log_name)

    from app.services.dmn_export import _slugify
    slug = _slugify(log_name)
    filename = f"{slug}_decisions.dmn"

    return FastAPIResponse(
        content=xml_content,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/staff-assignment/{event_log_id}")
async def staff_assignment(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Staff assignment mining: who does what, with confidence."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "staff_assignment", _filter_cache_params(filters))
    if cached is not None:
        return cached
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    result = await _run_in_thread(mining_engine.discover_staff_assignment, df)
    _set_cached(event_log_id, "staff_assignment", result, _filter_cache_params(filters))
    return result


@router.get("/dcr-rules/{event_log_id}")
async def dcr_rules(
    event_log_id: UUID,
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """DCR graph discovery: conditions ('B requires A') and responses ('A obliges B')."""
    await _assert_event_log_access(event_log_id, db, current_user)
    cached = _get_cached(event_log_id, "dcr_rules", _filter_cache_params(filters))
    if cached is not None:
        return cached
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    result = await _run_in_thread(mining_engine.discover_dcr_rules, df)
    _set_cached(event_log_id, "dcr_rules", result, _filter_cache_params(filters))
    return result


@router.post("/ltl-check/{event_log_id}")
async def ltl_check(
    event_log_id: UUID,
    formula: str = Query(..., description="LTL-f formula as a string"),
    filters: ProcessFilter | None = Depends(process_filter_query),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Check every case against an LTL-f formula. Returns per-case
    compliance plus a global compliance rate.

    Supported operators (subset): ``a BEFORE b``, ``a AFTER b``,
    ``a AND b``, ``a OR b``, ``NOT a``, ``a ALWAYS_WITH b``,
    ``a NEVER_WITH b``, ``a EXACTLY_ONCE``, ``a AT_LEAST_ONCE``.
    Operators are whole words in any letter case; AND binds tighter than
    OR and parentheses group. Quote a name that contains an operator word
    or a parenthesis: ``"Pay and close" BEFORE Archive``. A malformed
    formula returns 400, and ``unknown_activities`` lists names that do
    not occur in the log. This is a minimal evaluator for common
    patterns, not full LTL-f.
    """
    await _assert_event_log_access(event_log_id, db, current_user)
    _event_log, df = await _load_event_log_and_df(event_log_id, db, current_user, filters=filters)
    try:
        result = await _run_in_thread(mining_engine.check_ltl, df, formula)
    except Exception as e:
        logger.error("LTL check failed: %s", e, exc_info=True)
        raise HTTPException(status_code=400, detail=f"LTL check failed: {e}")
    return result
