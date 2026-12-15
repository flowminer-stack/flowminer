"""Conformance on the request path.

Shared by ``GET /mining/conformance/{id}``, the conformance PDF report and the
MCP ``get_conformance`` tool, so all three use the same method and the same
cached result.

Token replay, footprints and JSD are bounded and run in a request (``auto``
means token replay). Alignment and decomposed alignment can run for many
minutes and pm4py holds the GIL while they do, so a request never runs them:
it returns the result of the background job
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
from app.services.conformance import ALIGNMENT_METHODS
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
    return "token_replay" if method == "auto" else method


def alignment_params(reference_model: dict | None) -> dict:
    """Cache params of the background alignment result. The job decides
    between full and decomposed alignment; the result's ``method`` says which."""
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
        if cached is None:
            raise alignment_not_ready(event_log_id)
        return cached

    params = {"reference_model": reference_model, "method": method}
    cached = _get_cached(event_log_id, "conformance", params)
    if cached is not None:
        return cached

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
    result = await asyncio.shield(task)
    _set_cached(event_log_id, "conformance", result, params)
    return result
