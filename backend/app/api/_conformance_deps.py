"""Conformance on the request path.

Shared by ``GET /mining/conformance/{id}``, the conformance PDF report and the
MCP ``get_conformance`` tool, so all three use the same method, model and
cached result. ``resolve_reference`` picks the model the same way for all of
them (and for the dashboard widget): a model passed with the request, else
the reference model stored with the log, else one discovered from the log.

Token replay, footprints and JSD are bounded and run in a request. ``auto``
aligns a log that is small enough to finish in a few seconds (with a hard
time budget) and uses token replay otherwise. Alignment of a larger log can
take many minutes, and pm4py holds the GIL while it runs, so a request never
does it: it returns the result of the background job
(``POST /mining/conformance/{id}/alignment``) or answers 409.
"""

from __future__ import annotations

import asyncio
import json
from uuid import UUID

from fastapi import HTTPException, status

from app.api._mining_deps import (
    _filter_cache_params,
    _get_cached,
    _make_params_hash,
    _run_in_thread,
    _scope_params,
    _set_cached,
)
from app.schemas.mining import ProcessFilter
from app.services import reference_models
from app.services.conformance import ALIGNMENT_METHODS, fits_inline_alignment
from app.services.mining_engine import mining_engine

CONFORMANCE_METHODS = ("auto", "token_replay", "alignment", "decomposed", "footprints", "jsd")


def parse_reference_model(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reference_model must be a valid JSON string",
        )


def resolve_reference(event_log, model: str | None, raw: str | None) -> tuple[dict | None, dict | None]:
    """``(model to check against, model stored with the log)`` for a request.

    ``raw`` is the ``reference_model`` JSON query parameter and wins.
    ``model`` is ``auto`` (the stored model when there is one, otherwise a
    model discovered from the log), ``reference`` (the stored model; 404
    without one) or ``discovered``.
    """
    explicit = parse_reference_model(raw)
    try:
        return reference_models.resolve_model(event_log.file_path, model or "auto", explicit)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    except reference_models.NoStoredModel as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e)) from e


def normalize_method(method: str) -> str:
    if method not in CONFORMANCE_METHODS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="method must be one of: " + ", ".join(CONFORMANCE_METHODS),
        )
    return method


def alignment_params(reference_model: dict | None, filters: ProcessFilter | None = None) -> dict:
    """Cache params of an alignment result, from the background job or from
    a request that aligned a small log. Unfiltered keys are unchanged."""
    return _filter_cache_params(filters, {"reference_model": reference_model, "method": "alignment"})


def alignment_params_hash(reference_model: dict | None, filters: ProcessFilter | None = None) -> str:
    """Hash of the alignment result key, scoped to the caller's role.
    Call after ``_assert_event_log_access``, which binds the caller."""
    return _make_params_hash(_scope_params(alignment_params(reference_model, filters)))


def cached_alignment(
    event_log_id: UUID, reference_model: dict | None, filters: ProcessFilter | None = None
) -> dict | None:
    return _get_cached(event_log_id, "conformance", alignment_params(reference_model, filters))


def alignment_not_ready(event_log_id: UUID) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=(
            "Alignment runs as a background job and has no result for this log yet. "
            f"Start it with POST /api/v1/mining/conformance/{event_log_id}/alignment "
            "and poll GET on the same path."
        ),
    )


# One computation per result key at a time: a second request for the same
# result waits for the first instead of starting its own run.
_inflight: dict[str, asyncio.Future] = {}


async def _single_flight(event_log_id: UUID, params: dict, df, reference_model, method: str) -> dict:
    key = f"{event_log_id}:{_make_params_hash(_scope_params(params))}"
    task = _inflight.get(key)
    if task is None:
        task = asyncio.ensure_future(
            _run_in_thread(
                mining_engine.run_conformance,
                df,
                reference_model=reference_model,
                method=method,
            )
        )
        _inflight[key] = task
        task.add_done_callback(lambda _t, k=key: _inflight.pop(k, None))
    # shield: a client that disconnects must not cancel the run others wait on.
    return await asyncio.shield(task)


def with_model(result: dict, reference_model: dict | None, stored: dict | None = None) -> dict:
    """Say which model the numbers compare against (A-108, A-109):
    ``model_source``, ``model`` (a sentence), ``model_name`` and
    ``model_format``. ``stored`` is the log's stored model, so a result
    checked against a discovered model can say it skipped it."""
    return {**result, **reference_models.describe_model(reference_model, stored)}


async def conformance_result(
    event_log_id: UUID,
    df,
    reference_model: dict | None,
    method: str,
    *,
    filters: ProcessFilter | None = None,
    stored: dict | None = None,
) -> dict:
    """The conformance result for this request. Call after
    ``_assert_event_log_access`` so cache keys are scoped to the caller.

    ``df`` must already hold only the cases ``filters`` keeps; the filters
    only go into the cache key here.
    """
    method = normalize_method(method)
    align_params = alignment_params(reference_model, filters)

    if method in ALIGNMENT_METHODS:
        cached = _get_cached(event_log_id, "conformance", align_params)
        if cached is not None:
            return with_model(cached, reference_model, stored)
        if not await _run_in_thread(fits_inline_alignment, df):
            raise alignment_not_ready(event_log_id)
        # Small log: the bounded alignment "auto" runs. If it ran out of
        # time it fell back to token replay, and the full run needs the job.
        result = await _single_flight(event_log_id, align_params, df, reference_model, "auto")
        if result.get("method") != "alignment":
            raise alignment_not_ready(event_log_id)
        _set_cached(event_log_id, "conformance", result, align_params)
        return with_model(result, reference_model, stored)

    params = _filter_cache_params(filters, {"reference_model": reference_model, "method": method})
    cached = _get_cached(event_log_id, "conformance", params)
    if cached is not None:
        return with_model(cached, reference_model, stored)

    result = await _single_flight(event_log_id, params, df, reference_model, method)
    _set_cached(event_log_id, "conformance", result, params)
    if method == "auto" and result.get("method") == "alignment":
        # The same exact result answers ?method=alignment and the job panel.
        _set_cached(event_log_id, "conformance", result, align_params)
    return with_model(result, reference_model, stored)
