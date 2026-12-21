"""Background OCEL improvement report.

``POST /api/v1/ocel/{id}/improvement-report/job`` queues
``run_improvement_report``. The task builds the report the way
``GET /ocel/{id}/improvement-report`` does (``build_improvement_report``)
and writes it into the mining result cache under the key that route and
the job status route read. The status record lives in
``app.services.conformance_jobs`` under its own kind, so a second request
joins the job that is already queued or running.

Heavy imports (pandas, the mining modules) happen inside the task, so registering this
module costs the beat scheduler nothing.
"""

from __future__ import annotations

import logging
from typing import Callable

from celery.exceptions import SoftTimeLimitExceeded

from app.services import conformance_jobs as jobs
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

TASK_NAME = "app.workers.ocel_improvement_tasks.run_improvement_report"


def _describe(exc: BaseException) -> str:
    detail = getattr(exc, "detail", None) or str(exc) or type(exc).__name__
    return str(detail)[:300]


def run_improvement_report_job(
    ocel_id: str,
    params_hash: str,
    job_id: str,
    build: Callable | None = None,
) -> str:
    """Run one queued job and return its final status.

    ``build(ocel_id)`` returns the report; tests pass their own. Split from
    the Celery task so tests can run it in process.
    """
    from app.api.ocel_improvements import (
        IMPROVEMENT_JOB_KIND as JOB_KIND,
        IMPROVEMENT_REPORT_CACHE_KEY as CACHE_KEY,
        build_improvement_report,
    )
    from app.services.infra.result_cache import cache_set

    build = build or build_improvement_report
    if not jobs.mark_running(ocel_id, params_hash, job_id, JOB_KIND):
        logger.info("improvement report job %s for %s was replaced or cleared; skipping", job_id, ocel_id)
        return "skipped"
    try:
        report = build(ocel_id)
        payload = report.model_dump() if hasattr(report, "model_dump") else report
    except SoftTimeLimitExceeded:
        jobs.mark_failed(
            ocel_id, params_hash, job_id,
            f"The report did not finish within {jobs.SOFT_TIME_LIMIT // 60} minutes and was stopped.",
            JOB_KIND,
        )
        return jobs.FAILED
    except Exception as e:  # noqa: BLE001
        logger.exception("improvement report job %s for %s failed", job_id, ocel_id)
        jobs.mark_failed(ocel_id, params_hash, job_id, f"The report failed: {_describe(e)}", JOB_KIND)
        return jobs.FAILED

    stored = jobs.mark_done(
        ocel_id, params_hash, job_id,
        lambda: cache_set(ocel_id, CACHE_KEY, payload, params_hash),
        JOB_KIND,
    )
    return jobs.DONE if stored else "skipped"


@celery_app.task(
    name=TASK_NAME,
    soft_time_limit=jobs.SOFT_TIME_LIMIT,
    time_limit=jobs.HARD_TIME_LIMIT,
    # Progress and outcome live in the job record, not Celery's result store.
    ignore_result=True,
)
def run_improvement_report(ocel_id: str, params_hash: str, job_id: str) -> str:
    return run_improvement_report_job(ocel_id, params_hash, job_id)


def dispatch_improvement_report(ocel_id: str, params_hash: str, job_id: str) -> None:
    """Send the job to the worker. Raises when the broker is unreachable."""
    run_improvement_report.apply_async(
        kwargs={"ocel_id": ocel_id, "params_hash": params_hash, "job_id": job_id},
        retry=False,
    )
