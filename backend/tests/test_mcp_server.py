"""The MCP server, driven through a real MCP client session.

These go through the protocol (list_tools / call_tool), not the handler
functions, so they also catch SDK API drift: the server once crashed on
startup because an unpinned ``mcp`` upgrade removed the API it used.
"""

from __future__ import annotations

import contextlib
import json
import uuid

import pytest
from mcp.client.client import Client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.mcp import server as mcp_server
from app.models import Dashboard, Project, UserRole
from tests.dashboard_helpers import data_widget, make_log

EXPECTED_TOOLS = {
    "list_event_logs",
    "get_log_summary",
    "get_kpis",
    "get_bottlenecks",
    "get_variants",
    "get_rework",
    "get_conformance",
    "get_dfg",
    "get_insights",
    "list_dashboards",
    "get_dashboard",
    "ask_natural_language",
}


@pytest.fixture
def mcp_session(test_engine, monkeypatch):
    """Factory: an MCP client session bound to a given user."""
    Session = async_sessionmaker(test_engine, expire_on_commit=False, class_=AsyncSession)
    monkeypatch.setattr("app.database.async_session", Session)

    @contextlib.asynccontextmanager
    async def _open(user):
        monkeypatch.setattr(mcp_server._ctx, "user", user)
        monkeypatch.setattr(mcp_server._ctx, "user_email", user.email)
        async with Client(mcp_server.build_server()) as client:
            yield client

    return _open


async def _call(client, name: str, args: dict | None = None):
    result = await client.call_tool(name, args or {})
    return result.is_error, json.loads(result.content[0].text)


async def _project(db_session, owner, name="MCP project") -> str:
    project_id = uuid.uuid4()
    db_session.add(Project(id=project_id, name=name, created_by=owner.id))
    await db_session.commit()
    return str(project_id)


@pytest.mark.asyncio
async def test_lists_every_tool_as_read_only(make_user, mcp_session):
    user, _ = await make_user()
    async with mcp_session(user) as client:
        tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for tool in tools:
        assert tool.annotations is not None and tool.annotations.read_only_hint is True, tool.name
        assert tool.description


@pytest.mark.asyncio
async def test_list_event_logs_scoped_to_ready_visible_logs(db_session, make_user, mcp_session, tmp_path):
    owner, _ = await make_user()
    stranger, _ = await make_user()
    project = await _project(db_session, owner)
    ready = await make_log(db_session, project, tmp_path, name="ready.csv")
    await make_log(db_session, project, tmp_path, name="processing.csv", ready=False)
    await make_log(db_session, project, tmp_path, name="hidden.csv", hidden=True)

    async with mcp_session(owner) as client:
        is_error, body = await _call(client, "list_event_logs", {"limit": 100})
    assert not is_error
    mine = [log for log in body["event_logs"] if log["project_id"] == project]
    assert [log["id"] for log in mine] == [ready]
    assert mine[0]["total_cases"] == 5 and mine[0]["project"] == "MCP project"

    async with mcp_session(stranger) as client:
        _, body = await _call(client, "list_event_logs", {"limit": 100})
    assert all(log["project_id"] != project for log in body["event_logs"])


@pytest.mark.asyncio
async def test_log_tools_return_documented_fields(db_session, make_user, mcp_session, tmp_path):
    owner, _ = await make_user()
    log_id = await make_log(db_session, await _project(db_session, owner), tmp_path)
    args = {"event_log_id": log_id}

    async with mcp_session(owner) as client:
        _, summary = await _call(client, "get_log_summary", args)
        assert summary["total_cases"] == 5
        assert summary["avg_case_duration_seconds"] > 0
        assert summary["median_case_duration_seconds"] > 0
        assert summary["first_event"].startswith("2024-01-01")
        assert summary["last_event"].startswith("2024-01-21")

        is_error, dfg = await _call(client, "get_dfg", {**args, "max_edges": 3})
        assert not is_error, dfg
        assert {n["activity"] for n in dfg["nodes"]} == {"A", "B", "C"}
        assert len(dfg["edges"]) == 3 and dfg["truncated"] is True
        assert all(e["source"] in {"A", "B", "C"} and e["target"] in {"A", "B", "C"} for e in dfg["edges"])

        is_error, kpis = await _call(client, "get_kpis", {**args, "sla_days": 3})
        assert not is_error, kpis
        assert kpis["sla_days"] == 3
        assert 0 <= kpis["sla_breach_rate"] <= 1 and 0 <= kpis["rework_rate"] <= 1
        assert kpis["median_cycle_time_s"] > 0 and kpis["health_formula"]

        _, bottlenecks = await _call(client, "get_bottlenecks", {**args, "top_n": 2})
        assert len(bottlenecks["bottlenecks"]) <= 2
        assert {"activity", "avg_duration", "frequency", "is_bottleneck"} <= set(bottlenecks["bottlenecks"][0])

        _, variants = await _call(client, "get_variants", args)
        assert {"activities", "frequency", "percentage"} <= set(variants["variants"][0])

        _, rework = await _call(client, "get_rework", args)
        assert rework["total_cases"] == 5 and rework["cases_with_rework"] == 2

        is_error, conformance = await _call(client, "get_conformance", args)
        assert not is_error, conformance
        assert 0 <= conformance["fitness"] <= 1 and "discovered" in conformance["model"]

        is_error, insights = await _call(client, "get_insights", args)
        assert not is_error and "insights" in insights

        is_error, answer = await _call(client, "ask_natural_language", {**args, "question": "Where do cases wait?"})
        assert not is_error and answer["answer"] and answer["llm_configured"] is False


@pytest.mark.asyncio
async def test_other_users_log_is_refused(db_session, make_user, mcp_session, tmp_path):
    owner, _ = await make_user()
    stranger, _ = await make_user()
    log_id = await make_log(db_session, await _project(db_session, owner), tmp_path)

    async with mcp_session(stranger) as client:
        for tool in ("get_log_summary", "get_bottlenecks", "get_kpis", "get_dfg", "ask_natural_language"):
            is_error, body = await _call(client, tool, {"event_log_id": log_id, "question": "x"})
            assert is_error, tool
            assert body["error"] == "Event log not found", (tool, body)


@pytest.mark.asyncio
async def test_bad_arguments_are_tool_errors(make_user, mcp_session):
    user, _ = await make_user()
    async with mcp_session(user) as client:
        is_error, body = await _call(client, "get_bottlenecks", {"event_log_id": "not-a-uuid"})
        assert is_error and "must be a UUID" in body["error"]
        is_error, body = await _call(client, "get_kpis", {"event_log_id": str(uuid.uuid4()), "sla_days": 0})
        assert is_error and "sla_days" in body["error"]
        is_error, body = await _call(client, "no_such_tool")
        assert is_error and "Unknown tool" in body["error"]


@pytest.mark.asyncio
async def test_dashboard_tools(db_session, make_user, mcp_session, tmp_path):
    owner, _ = await make_user()
    stranger, _ = await make_user()
    project = await _project(db_session, owner)
    log_id = await make_log(db_session, project, tmp_path)
    dashboard_id = uuid.uuid4()
    db_session.add(
        Dashboard(
            id=dashboard_id,
            project_id=uuid.UUID(project),
            name="Ops",
            created_by=owner.id,
            # Case 3 is the only one without a B, so this keeps 4 of 5 cases.
            layout={"filters": {"activities_include": ["B"]}},
            widgets=[
                data_widget("cases", log_id),
                data_widget("bn", log_id, "bottleneck_table", "bottlenecks", {"limit": 2}),
                {"id": "note", "type": "text_note", "title": "Note", "config": {"text": "hi"},
                 "position": {"x": 0, "y": 4, "w": 3, "h": 2}},
            ],
        )
    )
    await db_session.commit()

    async with mcp_session(owner) as client:
        _, listed = await _call(client, "list_dashboards")
        ops = next(d for d in listed["dashboards"] if d["id"] == str(dashboard_id))
        assert ops["project"] == "MCP project" and ops["widgets"] == 3

        is_error, dash = await _call(client, "get_dashboard", {"dashboard_id": str(dashboard_id)})
    assert not is_error, dash
    assert dash["filters"] == {"activities_include": ["B"]}
    by_id = {w["id"]: w for w in dash["widgets"]}
    assert set(by_id) == {"cases", "bn"}  # the text note is skipped
    assert by_id["cases"]["filtered_cases"] == 4 and by_id["cases"]["total_cases"] == 5
    assert by_id["cases"]["data"]["value"] == 4
    assert len(by_id["bn"]["data"]["items"]) <= 2

    async with mcp_session(stranger) as client:
        _, listed = await _call(client, "list_dashboards")
        assert all(d["id"] != str(dashboard_id) for d in listed["dashboards"])
        is_error, body = await _call(client, "get_dashboard", {"dashboard_id": str(dashboard_id)})
        assert is_error


@pytest.mark.asyncio
async def test_admin_sees_other_users_dashboards(db_session, make_user, mcp_session, tmp_path):
    owner, _ = await make_user()
    admin, _ = await make_user(role=UserRole.admin)
    dashboard_id = uuid.uuid4()
    db_session.add(Dashboard(id=dashboard_id, project_id=None, name="Cross", created_by=owner.id, widgets=[]))
    await db_session.commit()
    async with mcp_session(admin) as client:
        _, listed = await _call(client, "list_dashboards", {"limit": 200})
    assert any(d["id"] == str(dashboard_id) and d["project_id"] is None for d in listed["dashboards"])


@pytest.mark.asyncio
async def test_startup_refuses_missing_unknown_or_inactive_user(db_session, make_user, test_engine, monkeypatch):
    Session = async_sessionmaker(test_engine, expire_on_commit=False, class_=AsyncSession)
    monkeypatch.setattr("app.database.async_session", Session)

    monkeypatch.delenv("FLOWMINER_MCP_USER_EMAIL", raising=False)
    with pytest.raises(RuntimeError, match="FLOWMINER_MCP_USER_EMAIL is required"):
        await mcp_server._resolve_user()

    monkeypatch.setenv("FLOWMINER_MCP_USER_EMAIL", f"nobody-{uuid.uuid4().hex}@example.com")
    with pytest.raises(RuntimeError, match="not found"):
        await mcp_server._resolve_user()

    user, _ = await make_user()
    user.is_active = False
    await db_session.merge(user)
    await db_session.commit()
    monkeypatch.setenv("FLOWMINER_MCP_USER_EMAIL", user.email)
    with pytest.raises(RuntimeError, match="deactivated"):
        await mcp_server._resolve_user()
