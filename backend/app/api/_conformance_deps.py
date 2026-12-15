"""Conformance on the request path.

Shared by ``GET /mining/conformance/{id}``, the conformance PDF report and the
MCP ``get_conformance`` tool, so all three use the same method, model and
cached result.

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
    _get_cached,
    _make_params_hash,
    _run_in_thread,
    _scope_params,
    _set_cached,
)
from app.services.conformance import ALIGNMENT_METHODS, describe_model, fits_inline_alignment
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


def normalize_method(method: str) -> str:
    if method not in CONFORMANCE_METHODS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="method must be one of: " + ", ".join(CONFORMANCE_METHODS),
        )
    return method


def alignment_params(reference_model: dict | None) -> dict:
    """Cache params of an alignment result, from the background job or from
    a request that aligned a small log."""
    return {"reference_model": reference_model, "method": "alignment"}


def alignment_params_hash(reference_model: dict | None) -> str:
    """Hash of the alignment result key, scoped to the caller's role.
    Call after ``_assert_event_log_access``, which binds the caller."""
    return _make_params_hash(_scope_params(alignment_params(reference_model)))


def cached_alignment(event_log_id: UUID, reference_model: dict | None) -> dict | None:
    return _get_cached(event_log_id, "conformance", alignment_params(reference_model))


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


def with_model(result: dict, reference_model: dict | None) -> dict:
    """Say which model the numbers compare against (A-108, A-109)."""
    source, sentence = describe_model(reference_model is not None)
    return {**result, "model_source": source, "model": sentence}


async def conformance_result(
    event_log_id: UUID,
    df,
    reference_model: dict | None,
    method: str,
) -> dict:
    """The conformance result for this request. Call after
    ``_assert_event_log_access`` so cache keys are scoped to the caller."""
    method = normalize_method(method)

    if method in ALIGNMENT_METHODS:
        cached = cached_alignment(event_log_id, reference_model)
        if cached is not None:
            return with_model(cached, reference_model)
        if not await _run_in_thread(fits_inline_alignment, df):
            raise alignment_not_ready(event_log_id)
        # Small log: the bounded alignment "auto" runs. If it ran out of
        # time it fell back to token replay, and the full run needs the job.
        result = await _single_flight(
            event_log_id, alignment_params(reference_model), df, reference_model, "auto"
        )
        if result.get("method") != "alignment":
            raise alignment_not_ready(event_log_id)
        _set_cached(event_log_id, "conformance", result, alignment_params(reference_model))
        return with_model(result, reference_model)

    params = {"reference_model": reference_model, "method": method}
    cached = _get_cached(event_log_id, "conformance", params)
    if cached is not None:
        return with_model(cached, reference_model)

    result = await _single_flight(event_log_id, params, df, reference_model, method)
    _set_cached(event_log_id, "conformance", result, params)
    if method == "auto" and result.get("method") == "alignment":
        # The same exact result answers ?method=alignment and the job panel.
        _set_cached(event_log_id, "conformance", result, alignment_params(reference_model))
    return with_model(result, reference_model)
