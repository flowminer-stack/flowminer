"""MCP server: unknown arguments (M-021), the shared result cache (M-020)
and one heavy call at a time (M-022), driven through a real MCP client."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from app.mcp import server as mcp_server
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log
from tests.test_mcp_server import _call, _project, mcp_session  # noqa: F401 (fixture)


@pytest.mark.asyncio
async def test_unknown_arguments_are_named(db_session, make_user, mcp_session, tmp_path):
    owner, _ = await make_user()
    log_id = await make_log(db_session, await _project(db_session, owner), tmp_path)
    async with mcp_session(owner) as client:
        is_error, body = await _call(client, "get_bottlenecks", {"event_log_id": log_id, "view": "transitions", "mode": "x"})
        assert is_error
        assert "'mode'" in body["error"] and "'view'" in body["error"]
        assert "event_log_id, filters, top_n" in body["error"]

        is_error, body = await _call(client, "list_dashboards", {"project": "Ops"})
        assert is_error and "'project'" in body["error"] and "limit" in body["error"]

        attribute = {"column": "region", "values": ["north"], "negate": True}
        is_error, body = await _call(client, "get_variants", {"event_log_id": log_id, "filters": {"attribute": attribute}})
        assert is_error and "negate" in body["error"]

        # The same call without the unknown argument works.
        is_error, body = await _call(client, "get_bottlenecks", {"event_log_id": log_id})
        assert not is_error, body


@pytest.mark.asyncio
async def test_repeat_calls_skip_the_log_and_still_check_access(db_session, make_user, mcp_session, tmp_path, monkeypatch):
    import app.api._mining_deps as deps

    owner, _ = await make_user()
    stranger, _ = await make_user()
    log_id = await make_log(db_session, await _project(db_session, owner), tmp_path)

    loads: list[str] = []
    real = deps._load_event_log_and_df

    async def counting(event_log_id, *args, **kwargs):
        loads.append(str(event_log_id))
        return await real(event_log_id, *args, **kwargs)

    monkeypatch.setattr(deps, "_load_event_log_and_df", counting)

    async with mcp_session(owner) as client:
        _, first = await _call(client, "get_kpis", {"event_log_id": log_id, "sla_days": 3})
        _, again = await _call(client, "get_kpis", {"event_log_id": log_id, "sla_days": 3})
    # A later session (a new stdio process) reads the same entry.
    async with mcp_session(owner) as client:
        _, later = await _call(client, "get_kpis", {"event_log_id": log_id, "sla_days": 3})
        _, other_sla = await _call(client, "get_kpis", {"event_log_id": log_id, "sla_days": 30})
    assert first == again == later
    assert other_sla["sla_days"] == 30
    assert loads == [log_id, log_id]  # the first call and the different SLA

    async with mcp_session(stranger) as client:
        is_error, body = await _call(client, "get_kpis", {"event_log_id": log_id, "sla_days": 3})
    assert is_error and body["error"].startswith("Event log not found")


@pytest.mark.asyncio
async def test_chat_reads_and_fills_the_web_ui_result(client, db_session, make_user, mcp_session, tmp_path, monkeypatch):
    from app.services.mining_engine import mining_engine

    owner, token = await make_user()
    log_id = await make_log(db_session, await _project(db_session, owner), tmp_path)

    # The web UI computes the bottlenecks first ...
    r = await client.get(f"/api/v1/mining/bottlenecks/{log_id}", headers=auth_header(token))
    assert r.status_code == 200, r.text
    ui = r.json()

    calls: list[str] = []
    real_bn, real_rw = mining_engine.run_bottleneck_analysis, mining_engine.get_rework
    monkeypatch.setattr(mining_engine, "run_bottleneck_analysis", lambda df: calls.append("bn") or real_bn(df))
    monkeypatch.setattr(mining_engine, "get_rework", lambda df: calls.append("rw") or real_rw(df))

    # ... so the chat reads it instead of computing it again.
    async with mcp_session(owner) as mcp:
        _, bn = await _call(mcp, "get_bottlenecks", {"event_log_id": log_id})
        _, rw = await _call(mcp, "get_rework", {"event_log_id": log_id})
    assert "bn" not in calls
    assert [a["activity"] for a in bn["activities"]] == [b["activity"] for b in ui["bottlenecks"][:10]]

    # The chat computed rework, and the web UI now reads that result.
    assert calls == ["rw"]
    r = await client.get(f"/api/v1/mining/rework/{log_id}", headers=auth_header(token))
    assert r.status_code == 200
    assert calls == ["rw"]
    assert r.json()["overall_rework_rate"] == rw["overall_rework_pct"]


@pytest.mark.asyncio
async def test_compare_logs_caches_each_side(db_session, make_user, mcp_session, tmp_path, monkeypatch):
    import app.api._mining_deps as deps

    owner, _ = await make_user()
    project = await _project(db_session, owner)
    a = await make_log(db_session, project, tmp_path, name="a.csv")
    b = await make_log(db_session, project, tmp_path, name="b.csv")

    loads: list[str] = []
    real = deps._load_event_log_and_df

    async def counting(event_log_id, *args, **kwargs):
        loads.append(str(event_log_id))
        return await real(event_log_id, *args, **kwargs)

    monkeypatch.setattr(deps, "_load_event_log_and_df", counting)
    async with mcp_session(owner) as client:
        _, ab = await _call(client, "compare_logs", {"event_log_id_a": a, "event_log_id_b": b})
        _, ba = await _call(client, "compare_logs", {"event_log_id_a": b, "event_log_id_b": a})
    assert sorted(loads) == sorted([a, b])
    assert ab["a"] == ba["b"] and ab["b"] == ba["a"]
    assert ab["a"]["name"] == "a.csv" and "data_warning" not in ab["a"]


@pytest.mark.asyncio
async def test_parallel_calls_run_one_at_a_time(db_session, make_user, mcp_session, tmp_path, monkeypatch):
    from app.services.mining_engine import mining_engine

    owner, _ = await make_user()
    project = await _project(db_session, owner)
    logs = [await make_log(db_session, project, tmp_path, name=f"{i}.csv") for i in range(3)]

    running, peak = 0, 0
    lock = threading.Lock()
    real = mining_engine.run_bottleneck_analysis

    def slow(df):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.2)
        with lock:
            running -= 1
        return real(df)

    monkeypatch.setattr(mining_engine, "run_bottleneck_analysis", slow)
    async with mcp_session(owner) as client:
        results = await asyncio.gather(*[_call(client, "get_bottlenecks", {"event_log_id": log}) for log in logs])
    assert all(not is_error for is_error, _ in results)
    assert peak == 1


def test_warm_imports_load_the_analysis_modules():
    import sys

    mcp_server._warm_imports()
    assert "app.api._mining_deps" in sys.modules and "app.services.mining_engine" in sys.modules
