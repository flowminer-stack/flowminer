"""Background alignment for the conformance page.

``POST /api/v1/mining/conformance/{id}/alignment`` queues ``run_alignment``.
The task loads the log the way the API does for the user who asked (same
column mapping, same privacy redaction for their role, same filters), runs
alignment, and writes the result into the mining result cache under the key
the API reads.
``app.services.conformance_jobs`` holds the status record that deduplicates
requests and reports progress.

Heavy imports (pandas, the process-mining core) happen inside the task, so registering this
module costs the beat scheduler nothing.
"""

from __future__ import annotations

import asyncio
import logging

from celery.exceptions import SoftTimeLimitExceeded

from app.services import conformance_jobs as jobs
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

TASK_NAME = "app.workers.conformance_tasks.run_alignment"


async def _load_df_for_user(event_log_id: str, user_id: str, filters: dict | None = None):
    """The DataFrame the API would analyse for this user, loaded through the
    same helper (mapping, OCEL refusal, privacy redaction by role, and the
    filters the request carried).

    A NullPool engine because every task runs on a fresh event loop, and
    pooled asyncpg connections can't move between loops.
    """
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool

    from app.api._mining_deps import _load_event_log_and_df
    from app.config import settings
    from app.models import User
    from app.schemas.mining import ProcessFilter

    process_filter = ProcessFilter.model_validate(filters) if filters else None
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as db:
            user = await db.get(User, UUID(user_id))
            if user is None or not user.is_active:
                raise RuntimeError("the user who started this job no longer exists or is inactive")
            _event_log, df = await _load_event_log_and_df(
                UUID(event_log_id), db, user, filters=process_filter
            )
            return df
    finally:
        await engine.dispose()


def _describe(exc: BaseException) -> str:
    detail = getattr(exc, "detail", None) or str(exc) or type(exc).__name__
    return str(detail)[:300]


def run_alignment_job(
    event_log_id: str,
    params_hash: str,
    job_id: str,
    reference_model: dict | None,
    load_df,
) -> str:
    """Run one queued job. ``load_df()`` returns the frame to align.

    Split from the Celery task so tests can run it with an in-memory frame.
    Returns the final status.
    """
    from app.services.conformance import alignment_method_for
    from app.services.infra.result_cache import cache_set
    from app.services.mining_engine import mining_engine

    if not jobs.mark_running(event_log_id, params_hash, job_id):
        logger.info("alignment job %s for %s was replaced or cleared; skipping", job_id, event_log_id)
        return "skipped"
    try:
        df = load_df()
        method = alignment_method_for(len(df))
        if method is None:
            jobs.mark_failed(
                event_log_id, params_hash, job_id,
                "This log is too large for alignment. Token replay is the result to use.",
            )
            return jobs.FAILED
        result = mining_engine.run_conformance(df, reference_model=reference_model, method=method)
    except SoftTimeLimitExceeded:
        jobs.mark_failed(
            event_log_id, params_hash, job_id,
            f"Alignment did not finish within {jobs.SOFT_TIME_LIMIT // 60} minutes and was stopped.",
        )
        return jobs.FAILED
    except Exception as e:  # noqa: BLE001
        logger.exception("alignment job %s for %s failed", job_id, event_log_id)
        jobs.mark_failed(event_log_id, params_hash, job_id, f"Alignment failed: {_describe(e)}")
        return jobs.FAILED

    stored = jobs.mark_done(
        event_log_id, params_hash, job_id,
        lambda: cache_set(event_log_id, "conformance", result, params_hash),
    )
    return jobs.DONE if stored else "skipped"


@celery_app.task(
    name=TASK_NAME,
    soft_time_limit=jobs.SOFT_TIME_LIMIT,
    time_limit=jobs.HARD_TIME_LIMIT,
    # Progress and outcome live in the job record, not Celery's result store.
    ignore_result=True,
)
def run_alignment(
    event_log_id: str,
    user_id: str,
    params_hash: str,
    job_id: str,
    reference_model: dict | None = None,
    filters: dict | None = None,
) -> str:
    return run_alignment_job(
        event_log_id,
        params_hash,
        job_id,
        reference_model,
        load_df=lambda: asyncio.run(_load_df_for_user(event_log_id, user_id, filters)),
    )


def dispatch_alignment(
    event_log_id: str,
    user_id: str,
    params_hash: str,
    job_id: str,
    reference_model: dict | None,
    filters: dict | None = None,
) -> None:
    """Send the job to the worker. Raises when the broker is unreachable.
    ``filters`` is a ProcessFilter as JSON-ready dict, or None."""
    run_alignment.apply_async(
        kwargs={
            "event_log_id": event_log_id,
            "user_id": user_id,
            "params_hash": params_hash,
            "job_id": job_id,
            "reference_model": reference_model,
            "filters": filters,
        },
        retry=False,
    )
