"""Stability audit (2026-12-15): tests for findings in docs/audits/2026-12-15/stability.md.

Each xfail marks a confirmed bug. Whoever fixes it removes the marker.
"""

from __future__ import annotations

import asyncio
import time

import pandas as pd
import pytest

from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project


def _two_regime_log(months: int = 14) -> pd.DataFrame:
    """Cases spread over `months` months; the process changes halfway."""
    from app.services.mining_engine import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL

    rows = []
    start = pd.Timestamp("2024-01-01", tz="UTC")
    n = months * 20
    for c in range(n):
        t = start + pd.Timedelta(days=int(c * 30 * months / n))
        acts = ["A", "B", "C", "D"] if c < n // 2 else ["A", "C", "B", "E"]
        for i, a in enumerate(acts):
            rows.append({CASE_COL: f"c{c}", ACTIVITY_COL: a, TIMESTAMP_COL: t + pd.Timedelta(hours=i)})
    return pd.DataFrame(rows)


@pytest.mark.xfail(strict=True, reason="S-013: monthly drift windows use Period freq 'ME', which pandas 2.x rejects")
def test_drift_monthly_windows_are_built():
    from app.services.drift import DriftDetector

    result = DriftDetector().detect_drifts(_two_regime_log(), window="month")
    assert result["summary"]["total_windows"] >= 12


@pytest.mark.xfail(strict=True, reason="S-013: auto picks monthly windows for logs over a few months, so drift is never found")
def test_drift_auto_window_finds_the_planted_change_on_a_long_log():
    from app.services.drift import DriftDetector

    result = DriftDetector().detect_drifts(_two_regime_log(), window="auto")
    assert result["summary"]["total_drifts"] >= 1


def test_drift_weekly_windows_find_the_planted_change():
    """Control for S-013: the same log with weekly windows works."""
    from app.services.drift import DriftDetector

    result = DriftDetector().detect_drifts(_two_regime_log(), window="week")
    assert result["summary"]["total_drifts"] >= 1


@pytest.mark.xfail(strict=True, reason="S-018: tasks are acked on receipt, so a worker killed mid-task loses it")
def test_celery_requeues_tasks_lost_with_their_worker():
    from app.workers.celery_app import celery_app

    conf = celery_app.conf
    assert conf.task_acks_late is True
    assert conf.task_reject_on_worker_lost is True


@pytest.mark.xfail(strict=True, reason="S-020: one queue for uploads and scheduled jobs; nothing routes interactive work apart")
def test_interactive_tasks_have_their_own_queue():
    from app.workers.celery_app import celery_app

    routes = celery_app.conf.task_routes or {}
    assert "app.workers.tasks.process_uploaded_file" in routes
    assert "app.workers.tasks.compute_event_log_stats" in routes


async def test_slow_llm_does_not_block_the_event_loop(client, make_user, db_session, tmp_path, monkeypatch):
    """While /ai/narrate waits 2 s on the LLM, the event loop must keep running.

    A 50 ms ticker runs next to the request. If the LLM call blocks the loop,
    one tick takes about 2 s, and every other request on the worker (/health
    included) waits that long too.
    """
    from app.services.ai import llm

    def slow_complete(*args, **kwargs):
        time.sleep(2.0)
        return "slow answer"

    monkeypatch.setattr(llm, "complete", slow_complete)
    # A configured provider that is slow, as in S-015. Without one, narrate
    # now answers "AI is off" at once and never reaches the LLM (U-003).
    monkeypatch.setattr(llm, "is_llm_configured", lambda: True)
    _, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)

    done = asyncio.Event()

    async def narrate():
        try:
            return await client.get(f"/api/v1/ai/narrate/{log_id}", headers=auth_header(token))
        finally:
            done.set()

    async def ticker():
        worst = 0.0
        while not done.is_set():
            t0 = time.perf_counter()
            await asyncio.sleep(0.05)
            worst = max(worst, time.perf_counter() - t0)
        return worst

    resp, worst_tick = await asyncio.gather(narrate(), ticker())
    assert resp.status_code == 200
    assert worst_tick < 0.5, f"the event loop stalled for {worst_tick:.2f}s during the LLM call"
