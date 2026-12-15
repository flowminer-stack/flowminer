"""A-001: analytics handlers that compute on the event loop stall every request.

The backend runs one uvicorn worker. A handler that runs pandas directly in
``async def`` (no ``_run_in_thread``) blocks the event loop for the whole
computation, so logins, health checks and every other user's requests wait.

The test runs an endpoint while a ticker coroutine sleeps 5 ms in a loop and
records the longest gap between ticks. The ASGI test client runs the app on
the test's own event loop, so a blocked loop shows up as a long gap.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
STALL_BUDGET_S = 0.5

# Measured on this 125k-event log in the test venv (no Rust), 2026-12-15:
#   agent-mining 2.9 s, benchmark 2.2 s, variant-evolution 0.26 s,
#   automation-candidates 0.15 s, sustainability 0.14 s, compliance-matrix 0.14 s,
#   hierarchy 0.12 s, bpmn-q / whatif / treemap / inter-app / app-team ~0.09 s.
#   Control (/mining/rework, threaded): 0.016 s.
# The inline cost grows with the log; BPIC2019 is 13x this size.


def _wide_log(n_cases: int = 25_000) -> pd.DataFrame:
    acts = ["Receive", "Check", "Approve", "Ship", "Invoice"]
    case, act, ts, res = [], [], [], []
    for i in range(n_cases):
        start = T0 + timedelta(minutes=7 * i)
        for j, a in enumerate(acts):
            case.append(f"c{i:06d}")
            act.append(a)
            ts.append((start + timedelta(hours=3 * j + (i % 5))).strftime("%Y-%m-%dT%H:%M:%SZ"))
            res.append(f"r{(i + j) % 40}")
    return pd.DataFrame({"case": case, "activity": act, "timestamp": ts, "resource": res})


async def _max_stall(coro) -> tuple[float, object]:
    gaps: list[float] = []
    done = asyncio.Event()

    async def ticker():
        last = time.perf_counter()
        while not done.is_set():
            await asyncio.sleep(0.005)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    t = asyncio.create_task(ticker())
    try:
        result = await coro
    finally:
        done.set()
        await t
    return max(gaps) if gaps else 0.0, result


@pytest.fixture
async def wide_log_id(audit):
    return await audit.add_log(_wide_log(), name="wide.csv")


async def _warm_df(audit, log_id):
    # Load the frame once so the parse (which already runs in a thread) is
    # cached and not part of the measurement.
    await audit.get(f"/mining/filter-options/{log_id}")


@pytest.mark.asyncio
async def test_threaded_mining_endpoint_keeps_loop_responsive(audit, wide_log_id):
    """Control: /mining/rework runs in the thread pool, so the loop keeps ticking."""
    await _warm_df(audit, wide_log_id)
    stall, r = await _max_stall(audit.raw("GET", f"/mining/rework/{wide_log_id}"))
    assert r.status_code == 200, r.text[:300]
    assert stall < STALL_BUDGET_S, f"loop stalled {stall:.3f}s"


INLINE_ENDPOINTS = [
    ("GET", "/analytics/agent-mining/{id}", None),
    ("POST", "/analytics/benchmark", {"event_log_ids": ["{id}"]}),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,body", INLINE_ENDPOINTS, ids=[p for _m, p, _b in INLINE_ENDPOINTS])
@pytest.mark.xfail(strict=True, reason="A-001: competitive/analytics handlers run pandas on the event loop")
async def test_inline_handlers_block_the_event_loop(audit, wide_log_id, method, path, body):
    await _warm_df(audit, wide_log_id)
    if body is not None:
        body = {k: [x.format(id=wide_log_id) for x in v] for k, v in body.items()}
    stall, r = await _max_stall(audit.raw(method, path.format(id=wide_log_id), body))
    assert r.status_code == 200, r.text[:300]
    assert stall < STALL_BUDGET_S, f"{path}: event loop blocked for {stall:.3f}s"
