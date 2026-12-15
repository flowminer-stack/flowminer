"""FlowMiner MCP server, stdio transport.

Exposes FlowMiner's process-mining results as read-only MCP tools, so an
MCP client (Claude Desktop, Cursor, Zed, ...) can answer questions about an
installation's event logs and dashboards with real numbers.

Run it inside the backend container, with ``-i`` and without ``-t`` (a TTY
corrupts the stdio JSON-RPC stream):

    docker exec -i -e FLOWMINER_MCP_USER_EMAIL=you@example.com \\
        flowminer-backend-1 python -m app.mcp.server

Access
------
Every tool call runs as the single FlowMiner user named by
``FLOWMINER_MCP_USER_EMAIL`` and goes through the same access checks as the
REST API, so a client only sees what that user sees in the web UI. The server
refuses to start without the variable, for an unknown user, or for a
deactivated one. Each tool call is logged to stderr with the tool name and the
user's email.

Built on the ``mcp`` 2.x SDK (handlers are passed to ``Server(...)``); the
requirement is pinned below 3 so a new major can't change the API underneath.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from typing import Any, Awaitable, Callable
from uuid import UUID

import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server

logger = logging.getLogger("flowminer.mcp")

READ_ONLY = types.ToolAnnotations(readOnlyHint=True, openWorldHint=False)

_LOG_ID = {"type": "string", "description": "UUID of the event log (from list_event_logs)."}


def _tool(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> types.Tool:
    return types.Tool(
        name=name,
        description=description,
        inputSchema={
            "type": "object",
            "properties": properties or {},
            "required": required or [],
        },
        annotations=READ_ONLY,
    )


# ── Tool schemas ─────────────────────────────────────────────────────
#
# Descriptions name the exact fields each tool returns, with units, so the
# calling model reads the numbers correctly.

TOOLS: list[types.Tool] = [
    _tool(
        "list_event_logs",
        "List the event logs the user can open, newest first. Only logs that "
        "finished processing are listed. Returns {event_logs: [{id, name, "
        "project_id, project, log_type, total_cases, total_events, "
        "created_at}], count}. Call this first to find a log id. log_type "
        "'ocel' logs can't be used with the per-case tools.",
        {"limit": {"type": "integer", "description": "Max logs to return.", "default": 20, "minimum": 1, "maximum": 100}},
    ),
    _tool(
        "get_log_summary",
        "Headline statistics for one event log: total_cases, total_events, "
        "total_activities, avg/median/min/max_case_duration_seconds, "
        "avg_events_per_case, first_event and last_event timestamps, and the "
        "most common start_activities and end_activities.",
        {"event_log_id": _LOG_ID},
        ["event_log_id"],
    ),
    _tool(
        "get_kpis",
        "Process health KPIs for one event log, the same numbers as the "
        "Overview page: median and average cycle time in seconds, throughput "
        "(cases completed in the latest period vs the period before, with "
        "period_days), sla_breach_rate and rework_rate as fractions 0-1, "
        "total_cost and cost_per_case (null when the log has no cost column) "
        "and a 0-100 health_score. Periods are measured on the log's own "
        "timeline, so they work for historical logs.",
        {
            "event_log_id": _LOG_ID,
            "sla_days": {"type": "number", "description": "A case breaches the SLA when it takes longer than this many days.", "default": 7, "exclusiveMinimum": 0},
        },
        ["event_log_id"],
    ),
    _tool(
        "get_bottlenecks",
        "Activities ranked by how long cases wait before them. Each entry: "
        "activity, avg_duration, median_duration and p95_duration (all in "
        "seconds), frequency (number of events) and is_bottleneck.",
        {"event_log_id": _LOG_ID, "top_n": {"type": "integer", "default": 10, "minimum": 1, "maximum": 50}},
        ["event_log_id"],
    ),
    _tool(
        "get_variants",
        "The most common paths through the process. Each variant: "
        "activities (ordered list), frequency (number of cases), percentage "
        "(share of all cases, 0-100) and avg_duration (seconds). Also returns "
        "total_variants.",
        {"event_log_id": _LOG_ID, "top_n": {"type": "integer", "default": 10, "minimum": 1, "maximum": 50}},
        ["event_log_id"],
    ),
    _tool(
        "get_rework",
        "Rework, meaning an activity repeated within one case. Returns "
        "activities: [{activity, total_occurrences, cases_with_rework, "
        "rework_rate, avg_repetitions}], overall_rework_rate, "
        "cases_with_rework, total_cases and self_loops. Both rework rates are "
        "percentages of cases (0-100).",
        {"event_log_id": _LOG_ID},
        ["event_log_id"],
    ),
    _tool(
        "get_conformance",
        "Token-replay conformance: fitness and precision (0-1), "
        "generalization, conformant_cases, total_cases and deviations. The "
        "log is checked against the reference model stored with it if there "
        "is one, otherwise against an Inductive Miner model discovered from "
        "the same log, in which case fitness is close to 1 by construction. "
        "The 'model' field says which.",
        {"event_log_id": _LOG_ID},
        ["event_log_id"],
    ),
    _tool(
        "get_dfg",
        "The directly-follows graph: nodes [{activity, count, is_start, "
        "is_end}] and edges [{source, target, count, avg_duration_seconds}] "
        "using real activity names, most frequent edges first.",
        {"event_log_id": _LOG_ID, "max_edges": {"type": "integer", "default": 50, "minimum": 1, "maximum": 500}},
        ["event_log_id"],
    ),
    _tool(
        "get_insights",
        "The automated plain-language findings the web UI shows "
        "(bottlenecks, waiting time, rework, variants, conformance), each "
        "with category, severity, title and description.",
        {"event_log_id": _LOG_ID},
        ["event_log_id"],
    ),
    _tool(
        "list_dashboards",
        "List the dashboards the user can open: {dashboards: [{id, name, "
        "description, project_id, project, widgets, is_shared, "
        "updated_at}]}. project_id is null for cross-project dashboards.",
        {"limit": {"type": "integer", "default": 50, "minimum": 1, "maximum": 200}},
    ),
    _tool(
        "get_dashboard",
        "Compute every data widget on a dashboard with the dashboard's saved "
        "filters applied, the way the web UI shows it. Returns the dashboard "
        "name, the filters, and widgets: [{id, title, type, kind, "
        "event_log_id, event_log, filtered_cases, total_cases, data}] where "
        "data matches the widget kind (KPI values carry change_pct vs the "
        "previous period). Text and alert widgets are skipped.",
        {"dashboard_id": {"type": "string", "description": "UUID of the dashboard (from list_dashboards)."}},
        ["dashboard_id"],
    ),
    _tool(
        "ask_natural_language",
        "Ask FlowMiner's own AI assistant an open question about one event "
        "log and get a narrated answer grounded in that log's numbers. Use "
        "it when no structured tool fits. Needs an LLM provider configured "
        "in FlowMiner; llm_configured in the result says whether one is.",
        {"event_log_id": _LOG_ID, "question": {"type": "string", "description": "The question, in plain language."}},
        ["event_log_id", "question"],
    ),
]


# ── User context ─────────────────────────────────────────────────────


class _Ctx:
    """The user every tool call runs as. Set once at startup."""

    user_email: str | None = None
    user = None  # app.models.User


_ctx = _Ctx()


class ToolError(Exception):
    """A tool failure with a message meant for the MCP client."""


async def _resolve_user() -> None:
    """Load the user named by FLOWMINER_MCP_USER_EMAIL, or refuse to start."""
    from sqlalchemy import select

    from app.database import async_session
    from app.models import User

    email = os.getenv("FLOWMINER_MCP_USER_EMAIL", "").strip()
    if not email:
        raise RuntimeError(
            "FLOWMINER_MCP_USER_EMAIL is required. Set it to the email of the "
            "FlowMiner user whose data the MCP server should expose."
        )
    async with async_session() as db:
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is None:
        raise RuntimeError(f"User {email!r} not found.")
    if not user.is_active:
        raise RuntimeError(f"User {email!r} is deactivated.")
    _ctx.user = user
    _ctx.user_email = email
    logger.info("MCP server bound to user %s", email)


# ── Helpers ──────────────────────────────────────────────────────────


def _uuid(raw: Any, field: str = "event_log_id") -> UUID:
    try:
        return UUID(str(raw))
    except Exception as e:
        raise ToolError(f"{field} must be a UUID, got {raw!r}") from e


def _int(args: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = int(args.get(key, default))
    except (TypeError, ValueError) as e:
        raise ToolError(f"{key} must be an integer") from e
    return max(lo, min(value, hi))


async def _in_thread(func: Callable, *args, **kwargs):
    """Run blocking mining work off the event loop, so pings and other
    messages are still answered while a large log is being processed."""
    return await asyncio.to_thread(func, *args, **kwargs)


async def _load_df(event_log_id: UUID):
    """(event_log, df) through the same guarded loader the REST API uses."""
    from app.api._mining_deps import _load_event_log_and_df
    from app.database import async_session

    async with async_session() as db:
        return await _load_event_log_and_df(event_log_id, db, _ctx.user)


# ── Tools ────────────────────────────────────────────────────────────


async def _tool_list_event_logs(args: dict) -> dict:
    from sqlalchemy import select

    from app.api.deps import _user_can_access_project
    from app.database import async_session
    from app.models import EventLog, Project
    from app.models.event_log import EventLogStatus

    limit = _int(args, "limit", 20, 1, 100)
    out: list[dict] = []
    async with async_session() as db:
        rows = await db.execute(
            select(EventLog, Project)
            .join(Project, EventLog.project_id == Project.id)
            .where(EventLog.status == EventLogStatus.ready, EventLog.hidden.is_(False))
            .order_by(EventLog.created_at.desc())
            .limit(500)
        )
        for log, project in rows.all():
            if not _user_can_access_project(_ctx.user, project):
                continue
            out.append(
                {
                    "id": str(log.id),
                    "name": log.name,
                    "project_id": str(project.id),
                    "project": project.name,
                    "log_type": getattr(log.log_type, "value", log.log_type) or "standard",
                    "total_cases": log.total_cases,
                    "total_events": log.total_events,
                    "created_at": log.created_at.isoformat() if log.created_at else None,
                }
            )
            if len(out) >= limit:
                break
    return {"event_logs": out, "count": len(out)}


async def _tool_get_log_summary(args: dict) -> dict:
    from app.services.ingestion import TIMESTAMP_COL
    from app.services.mining_engine import mining_engine

    event_log, df = await _load_df(_uuid(args.get("event_log_id")))
    stats = await _in_thread(mining_engine.compute_statistics, df)
    times = df[TIMESTAMP_COL] if TIMESTAMP_COL in df.columns and len(df) else None
    return {
        "event_log_id": str(event_log.id),
        "name": event_log.name,
        "total_cases": stats.get("total_cases"),
        "total_events": stats.get("total_events"),
        "total_activities": stats.get("total_activities"),
        "avg_case_duration_seconds": stats.get("avg_case_duration"),
        "median_case_duration_seconds": stats.get("median_case_duration"),
        "min_case_duration_seconds": stats.get("min_case_duration"),
        "max_case_duration_seconds": stats.get("max_case_duration"),
        "avg_events_per_case": stats.get("avg_events_per_case"),
        "first_event": times.min().isoformat() if times is not None else None,
        "last_event": times.max().isoformat() if times is not None else None,
        "start_activities": (stats.get("start_activities") or [])[:5],
        "end_activities": (stats.get("end_activities") or [])[:5],
    }


async def _tool_get_kpis(args: dict) -> dict:
    from app.services.dashboard_metrics import HEALTH_FORMULA, compute_log_summary

    try:
        sla_days = float(args.get("sla_days", 7))
    except (TypeError, ValueError) as e:
        raise ToolError("sla_days must be a number") from e
    if sla_days <= 0:
        raise ToolError("sla_days must be greater than 0")
    event_log, df = await _load_df(_uuid(args.get("event_log_id")))
    summary = await _in_thread(compute_log_summary, df, sla_days=sla_days)
    return {
        "event_log_id": str(event_log.id),
        "name": event_log.name,
        "sla_days": sla_days,
        "health_formula": HEALTH_FORMULA,
        **summary,
    }


async def _tool_get_bottlenecks(args: dict) -> dict:
    from app.services.mining_engine import mining_engine

    _log, df = await _load_df(_uuid(args.get("event_log_id")))
    top_n = _int(args, "top_n", 10, 1, 50)
    result = await _in_thread(mining_engine.run_bottleneck_analysis, df)
    items = (result.get("bottlenecks") or [])[:top_n]
    return {"bottlenecks": items, "count": len(items)}


async def _tool_get_variants(args: dict) -> dict:
    from app.services.mining_engine import mining_engine

    _log, df = await _load_df(_uuid(args.get("event_log_id")))
    top_n = _int(args, "top_n", 10, 1, 50)
    result = await _in_thread(mining_engine.run_variant_analysis, df)
    return {
        "variants": (result.get("variants") or [])[:top_n],
        "total_variants": result.get("total_variants"),
    }


async def _tool_get_rework(args: dict) -> dict:
    from app.services.mining_engine import mining_engine

    _log, df = await _load_df(_uuid(args.get("event_log_id")))
    return await _in_thread(mining_engine.get_rework, df)


async def _tool_get_conformance(args: dict) -> dict:
    from app.services.log_builder_recipes import read_reference_model_sidecar
    from app.services.mining_engine import mining_engine

    event_log, df = await _load_df(_uuid(args.get("event_log_id")))
    # Same model choice as GET /mining/conformance: a reference model stored
    # next to the log wins over discovery from the log itself.
    reference = read_reference_model_sidecar(event_log.file_path)
    result = await _in_thread(
        mining_engine.run_conformance, df, reference_model=reference, method="token_replay"
    )
    result["model"] = (
        "Reference model stored with this event log"
        if reference
        else "Inductive Miner model discovered from this same log, so fitness is close to 1 by construction"
    )
    return result


async def _tool_get_dfg(args: dict) -> dict:
    from app.services.mining_engine import mining_engine

    _log, df = await _load_df(_uuid(args.get("event_log_id")))
    max_edges = _int(args, "max_edges", 50, 1, 500)
    graph = await _in_thread(mining_engine.run_discovery, df, "dfg")
    # Node ids are sanitized for the UI ("a", "b"); report real activity names.
    label = {n["id"]: n.get("label", n["id"]) for n in graph.get("nodes", [])}
    edges = sorted(graph.get("edges", []), key=lambda e: e.get("frequency", 0), reverse=True)
    return {
        "nodes": [
            {
                "activity": n.get("label", n["id"]),
                "count": n.get("frequency"),
                "is_start": bool(n.get("is_start")),
                "is_end": bool(n.get("is_end")),
            }
            for n in graph.get("nodes", [])
        ],
        "edges": [
            {
                "source": label.get(e["source"], e["source"]),
                "target": label.get(e["target"], e["target"]),
                "count": e.get("frequency"),
                "avg_duration_seconds": e.get("avg_duration"),
            }
            for e in edges[:max_edges]
        ],
        "total_edges": len(edges),
        "truncated": len(edges) > max_edges,
    }


async def _tool_get_insights(args: dict) -> dict:
    from app.services.mining_engine import mining_engine

    _log, df = await _load_df(_uuid(args.get("event_log_id")))
    return await _in_thread(mining_engine.generate_insights, df)


async def _tool_list_dashboards(args: dict) -> dict:
    from sqlalchemy import and_, or_, select

    from app.database import async_session
    from app.models import Dashboard, Project, UserRole

    limit = _int(args, "limit", 50, 1, 200)
    user = _ctx.user
    query = select(Dashboard, Project).join(Project, Dashboard.project_id == Project.id, isouter=True)
    if user.role != UserRole.admin:
        # Same rule as GET /dashboards: dashboards of projects the user can
        # open, plus the user's own cross-project dashboards.
        accessible = select(Project.id).where(
            (Project.created_by == user.id)
            | ((Project.team_id.is_not(None)) & (Project.team_id == user.team_id))
        )
        query = query.where(
            or_(
                Dashboard.project_id.in_(accessible),
                and_(Dashboard.project_id.is_(None), Dashboard.created_by == user.id),
            )
        )
    async with async_session() as db:
        rows = (await db.execute(query.order_by(Dashboard.updated_at.desc()).limit(limit))).all()
    return {
        "dashboards": [
            {
                "id": str(d.id),
                "name": d.name,
                "description": d.description,
                "project_id": str(d.project_id) if d.project_id else None,
                "project": p.name if p is not None else None,
                "widgets": len(d.widgets or []),
                "is_shared": bool(d.is_shared),
                "updated_at": d.updated_at.isoformat() if d.updated_at else None,
            }
            for d, p in rows
        ],
    }


async def _tool_get_dashboard(args: dict) -> dict:
    from sqlalchemy import select

    from app.api._mining_deps import _apply_filters
    from app.api.deps import assert_dashboard_access
    from app.database import async_session
    from app.models import Dashboard
    from app.schemas.mining import ProcessFilter
    from app.services.dashboard_metrics import compute_widget_data, widget_to_request
    from app.services.ingestion import CASE_COL

    dashboard_id = _uuid(args.get("dashboard_id"), "dashboard_id")
    async with async_session() as db:
        dashboard = (
            await db.execute(select(Dashboard).where(Dashboard.id == dashboard_id))
        ).scalar_one_or_none()
        if dashboard is None:
            raise ToolError("Dashboard not found")
        await assert_dashboard_access(dashboard, db, _ctx.user)

    raw_filters = (dashboard.layout or {}).get("filters") or None
    try:
        filters = ProcessFilter(**raw_filters) if raw_filters else None
    except Exception as e:
        raise ToolError(f"The dashboard's saved filters are invalid: {e}") from e
    frames: dict[str, tuple] = {}
    widgets: list[dict] = []
    for widget in dashboard.widgets or []:
        request = widget_to_request(widget)
        if request is None:
            continue  # text notes, alert feeds
        kind, params = request
        log_id = (widget.get("config") or {}).get("eventLogId")
        entry = {"id": widget.get("id"), "title": widget.get("title"), "type": widget.get("type"), "kind": kind, "event_log_id": log_id}
        try:
            if not log_id:
                raise ToolError("widget has no event log")
            if log_id not in frames:
                event_log, df = await _load_df(_uuid(log_id))
                filtered = await _in_thread(_apply_filters, df, filters) if filters else df
                frames[log_id] = (event_log, df, filtered)
            event_log, df, filtered = frames[log_id]
            entry["event_log"] = event_log.name
            entry["total_cases"] = int(df[CASE_COL].nunique()) if len(df) else 0
            entry["filtered_cases"] = int(filtered[CASE_COL].nunique()) if len(filtered) else 0
            entry["data"] = await _in_thread(compute_widget_data, filtered, kind, params)
        except Exception as e:  # one broken widget shouldn't hide the rest
            entry["error"] = _error_message(e)
        widgets.append(entry)
    return {
        "id": str(dashboard.id),
        "name": dashboard.name,
        "project_id": str(dashboard.project_id) if dashboard.project_id else None,
        "filters": raw_filters,
        "widgets": widgets,
    }


async def _tool_ask_natural_language(args: dict) -> dict:
    from app.api.ai import _SYSTEM_PROMPT, _build_log_context
    from app.database import async_session
    from app.services.ai import llm

    event_log_id = _uuid(args.get("event_log_id"))
    question = str(args.get("question") or "").strip()
    if not question:
        raise ToolError("question must be a non-empty string")
    async with async_session() as db:
        context = await _build_log_context(event_log_id, db, _ctx.user)
    prompt = f"Context for the event log the user is asking about:\n\n{context}\n\nUser question: {question}"
    text = await _in_thread(llm.complete, _SYSTEM_PROMPT, prompt, model=llm.model_for("chat"))
    return {"answer": text, "llm_configured": llm.is_llm_configured()}


_DISPATCH: dict[str, Callable[[dict], Awaitable[dict]]] = {
    "list_event_logs": _tool_list_event_logs,
    "get_log_summary": _tool_get_log_summary,
    "get_kpis": _tool_get_kpis,
    "get_bottlenecks": _tool_get_bottlenecks,
    "get_variants": _tool_get_variants,
    "get_rework": _tool_get_rework,
    "get_conformance": _tool_get_conformance,
    "get_dfg": _tool_get_dfg,
    "get_insights": _tool_get_insights,
    "list_dashboards": _tool_list_dashboards,
    "get_dashboard": _tool_get_dashboard,
    "ask_natural_language": _tool_ask_natural_language,
}

assert set(_DISPATCH) == {t.name for t in TOOLS}, "every tool needs a schema and a handler"


# ── Server wiring ────────────────────────────────────────────────────


def _error_message(e: Exception) -> str:
    from fastapi import HTTPException

    if isinstance(e, HTTPException):  # raised by the shared REST access checks
        return str(e.detail)
    if isinstance(e, (ToolError, ValueError, KeyError)):
        return str(e).strip("'\"") or type(e).__name__
    return f"{type(e).__name__}: {str(e)[:240]}"


def _result(payload: Any, *, is_error: bool = False) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, indent=2, default=str))],
        is_error=is_error,
    )


async def _on_list_tools(ctx, params) -> types.ListToolsResult:
    return types.ListToolsResult(tools=TOOLS)


async def _on_call_tool(ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
    name = params.name
    args = params.arguments or {}
    logger.info("tool=%s user=%s args=%s", name, _ctx.user_email, json.dumps(args, default=str)[:300])
    handler = _DISPATCH.get(name)
    if handler is None:
        return _result({"error": f"Unknown tool: {name}"}, is_error=True)
    try:
        return _result(await handler(args))
    except Exception as e:
        if not isinstance(e, ToolError):
            logger.exception("tool %s failed", name)
        return _result({"error": _error_message(e)}, is_error=True)


def build_server() -> Server:
    return Server(
        "flowminer",
        version=os.getenv("FLOWMINER_VERSION", "dev"),
        instructions=(
            "Read-only access to one FlowMiner installation's process mining "
            "data. Start with list_event_logs or list_dashboards to find ids."
        ),
        on_list_tools=_on_list_tools,
        on_call_tool=_on_call_tool,
    )


async def _async_main() -> None:
    logging.basicConfig(
        level=os.getenv("FLOWMINER_MCP_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(name)s [%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    await _resolve_user()
    server = build_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    try:
        asyncio.run(_async_main())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.error("flowminer-mcp stopped: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
