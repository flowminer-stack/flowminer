"""``POST /mining/compare-logs``: compare two event logs (U-015).

``POST /mining/compare`` splits one log by an attribute. This route takes two
logs the caller can open, in the same project or not, and returns their KPIs,
variants and a directly-follows diff (see ``app.services.log_comparison``).
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api._mining_deps import (
    _assert_event_log_access,
    _get_cached,
    _load_event_log_and_df,
    _run_in_thread,
    _set_cached,
)
from app.api.deps import get_current_active_user
from app.database import get_db
from app.models import EventLog, Project, User
from app.schemas.log_comparison import LogComparisonRequest, LogComparisonResponse
from app.services.log_comparison import compare_logs

logger = logging.getLogger(__name__)

router = APIRouter()


def _log_version(event_log: EventLog) -> dict:
    """What log B's cached comparison depends on. The cache entry lives
    under log A, so a change to log A clears it; a new file or column
    mapping for log B changes this key instead."""
    try:
        mtime = os.path.getmtime(event_log.file_path) if event_log.file_path else None
    except OSError:
        mtime = None
    return {
        "id": str(event_log.id),
        "mtime": mtime,
        "mapping": [
            event_log.case_id_column, event_log.activity_column, event_log.timestamp_column,
            event_log.resource_column, event_log.cost_column,
        ],
    }


async def _describe(db: AsyncSession, event_log: EventLog) -> dict:
    project = await db.get(Project, event_log.project_id)
    return {
        "id": event_log.id,
        "name": event_log.name,
        "project_id": event_log.project_id,
        "project_name": project.name if project is not None else "",
    }


@router.post("/compare-logs", response_model=LogComparisonResponse)
async def compare_two_logs(
    body: LogComparisonRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Compare two event logs the caller can open, side by side.

    Returns each log's KPIs, the top variants with their share of cases in
    each log, and every activity and directly-follows path with counts,
    case shares, mean time between the two events and a status (added,
    removed, increased, decreased, unchanged). Statuses compare case shares,
    not raw counts, because the logs usually differ in size. Filter chips
    don't apply: they belong to one log.
    """
    await _assert_event_log_access(body.event_log_id_a, db, current_user)
    await _assert_event_log_access(body.event_log_id_b, db, current_user)

    log_b_row = (
        await db.execute(select(EventLog).where(EventLog.id == body.event_log_id_b))
    ).scalar_one()
    cache_params = {"other": _log_version(log_b_row)}
    cached = _get_cached(body.event_log_id_a, "compare_logs", cache_params)
    if cached is not None:
        return LogComparisonResponse(**cached)

    log_a, df_a = await _load_event_log_and_df(body.event_log_id_a, db, current_user)
    log_b, df_b = await _load_event_log_and_df(body.event_log_id_b, db, current_user)

    try:
        result = await _run_in_thread(compare_logs, df_a, df_b)
    except Exception as e:
        logger.error("Log comparison failed: %s", e, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Log comparison failed: {e}",
        )

    result["log_a"] = await _describe(db, log_a)
    result["log_b"] = await _describe(db, log_b)
    response = LogComparisonResponse(**result)
    _set_cached(
        body.event_log_id_a, "compare_logs", response.model_dump(mode="json"), cache_params
    )
    return response
