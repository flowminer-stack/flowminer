"""FlowMiner MCP server — stdio mode.

Exposes the mining engine as MCP tools so any MCP-aware client (Claude
Desktop, Cursor, Zed, Bedrock, etc.) can ask questions about a
FlowMiner event log and get back grounded numeric answers.

Run from inside the backend container:

    docker exec -it processmining-backend-1 python3 -m app.mcp.server

Authentication
--------------
The server is intended to be run as a subprocess by a trusted client
on the same host (that's the MCP stdio model). It still needs to
scope access to a single user account so the tool results only
contain event logs that user can see via the REST API. Configure the
user by setting ``FLOWMINER_MCP_USER_EMAIL`` in the environment — the
server looks up that user once at startup and treats every tool call
as coming from them. When unset, the server refuses to start rather
than silently exposing all data.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from typing import Any
from uuid import UUID

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolRequest,
    CallToolResult,
    ListToolsRequest,
    ListToolsResult,
    TextContent,
    Tool,
)

logger = logging.getLogger("flowminer.mcp")


# ── Tool schemas ─────────────────────────────────────────────────────
#
# One schema per mining-engine function we want to expose. Keep
# descriptions crisp and parameters tightly typed so the calling
# LLM hallucinates args less often.

_TOOL_SCHEMAS: list[Tool] = [
    Tool(
        name="list_event_logs",
        description=(
            "List event logs the current user can access. Returns an "
            "array of {id, name, project, total_cases, total_events, "
            "created_at} objects. Always call this first to discover "
            "what logs exist before asking about a specific one."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Max logs to return (default 20).",
                    "default": 20,
                    "minimum": 1,
                    "maximum": 100,
                }
            },
            "required": [],
        },
    ),
    Tool(
        name="get_log_summary",
        description=(
            "Get the headline stats for one event log — total cases, "
            "total events, unique activities, date range, average case "
            "duration. Use this to orient yourself before drilling into "
            "bottlenecks or variants."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {
                    "type": "string",
                    "description": "UUID of the event log to summarise.",
                }
            },
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="get_bottlenecks",
        description=(
            "Return the activities with the longest average duration "
            "in the given event log. Each entry has activity, "
            "avg_duration_seconds, frequency, and is_bottleneck flag."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {"type": "string"},
                "top_n": {
                    "type": "integer",
                    "description": "Max bottlenecks to return.",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="get_variants",
        description=(
            "Return the most common execution paths through the "
            "process, ranked by case count. Each variant has an "
            "activity list and a case_count."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {"type": "string"},
                "top_n": {
                    "type": "integer",
                    "description": "Max variants to return.",
                    "default": 10,
                    "minimum": 1,
                    "maximum": 50,
                },
            },
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="get_rework",
        description=(
            "Return activity-level rework rates and the cases-with-"
            "rework count. Each entry is {activity, rework_rate, "
            "rework_count}."
        ),
        inputSchema={
            "type": "object",
            "properties": {"event_log_id": {"type": "string"}},
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="get_conformance",
        description=(
            "Run token-based conformance checking against an inductive-"
            "miner model and return fitness, precision, and the list "
            "of deviations."
        ),
        inputSchema={
            "type": "object",
            "properties": {"event_log_id": {"type": "string"}},
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="get_dfg",
        description=(
            "Return the directly-follows graph as a list of {source, "
            "target, count} edges. Useful for drawing or reasoning "
            "about the process topology."
        ),
        inputSchema={
            "type": "object",
            "properties": {"event_log_id": {"type": "string"}},
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="get_insights",
        description=(
            "Return the automated plain-language insights (bottlenecks, "
            "waiting times, rework, variants, conformance) computed "
            "by the mining engine — the same set the web UI displays."
        ),
        inputSchema={
            "type": "object",
            "properties": {"event_log_id": {"type": "string"}},
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="ask_natural_language",
        description=(
            "Delegate an open-ended question about the log to the "
            "FlowMiner chat endpoint. Returns a fully narrated answer "
            "with references to real numbers. Use this when the "
            "user's question doesn't map cleanly to one of the "
            "structured tools above."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {"type": "string"},
                "question": {
                    "type": "string",
                    "description": "Free-form question in English.",
                },
            },
            "required": ["event_log_id", "question"],
        },
    ),
    Tool(
        name="list",
        description=(
            "List resources the current user can access, by kind. Kinds: "
            "projects, pipelines, connectors, change_requests, "
            "scheduled_reports, alerts, tasks. Returns [{id, name, ...}]. "
            "Call this to discover ids before running a write tool."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": [
                        "projects", "pipelines", "connectors",
                        "change_requests", "scheduled_reports", "alerts", "tasks",
                    ],
                },
            },
            "required": ["kind"],
        },
    ),
    Tool(
        name="create_project",
        description=(
            "Create a new project owned by the current user. Returns the "
            "new project id and name. Reversible, no confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Project display name.",
                },
                "description": {
                    "type": "string",
                    "description": "Optional project description.",
                },
            },
            "required": ["name"],
        },
    ),
    Tool(
        name="rename_project",
        description=(
            "Rename a project the current user can access. Returns the "
            "updated id and name. Reversible, no confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "UUID of the project to rename.",
                },
                "name": {
                    "type": "string",
                    "description": "New project name.",
                },
            },
            "required": ["project_id", "name"],
        },
    ),
    Tool(
        name="delete_project",
        description=(
            "Delete a project the current user can access. Irreversible, "
            "requires confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "project_id": {
                    "type": "string",
                    "description": "UUID of the project to delete.",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm deletion.",
                },
            },
            "required": ["project_id"],
        },
    ),
    Tool(
        name="create_event_log",
        description=(
            "Create an event log in a project from inline CSV content. "
            "Writes the CSV to the upload dir, stores the row, returns the "
            "new event log id. Reversible, no confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Event log name."},
                "project_id": {
                    "type": "string",
                    "description": "UUID of the project to own the log.",
                },
                "csv_content": {
                    "type": "string",
                    "description": "CSV text with header row, e.g. "
                    "'case,activity,timestamp\\n1,A,2024-01-01'.",
                },
                "case_id_column": {
                    "type": "string",
                    "description": "Column holding the case id.",
                },
                "activity_column": {
                    "type": "string",
                    "description": "Column holding the activity.",
                },
                "timestamp_column": {
                    "type": "string",
                    "description": "Column holding the timestamp.",
                },
                "resource_column": {
                    "type": "string",
                    "description": "Optional column holding the resource.",
                },
                "cost_column": {
                    "type": "string",
                    "description": "Optional column holding the cost.",
                },
            },
            "required": [
                "name",
                "project_id",
                "csv_content",
                "case_id_column",
                "activity_column",
                "timestamp_column",
            ],
        },
    ),
    Tool(
        name="update_event_log_columns",
        description=(
            "Update the column mapping (case/activity/timestamp/resource/"
            "cost) of an existing event log the current user can access. "
            "Reversible, no confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {
                    "type": "string",
                    "description": "UUID of the event log to update.",
                },
                "case_id_column": {
                    "type": "string",
                    "description": "Column holding the case id.",
                },
                "activity_column": {
                    "type": "string",
                    "description": "Column holding the activity.",
                },
                "timestamp_column": {
                    "type": "string",
                    "description": "Column holding the timestamp.",
                },
                "resource_column": {
                    "type": "string",
                    "description": "Optional column holding the resource.",
                },
                "cost_column": {
                    "type": "string",
                    "description": "Optional column holding the cost.",
                },
            },
            "required": [
                "event_log_id",
                "case_id_column",
                "activity_column",
                "timestamp_column",
            ],
        },
    ),
    Tool(
        name="delete_event_log",
        description=(
            "Delete an event log the current user can access, including "
            "its file on disk. Irreversible, requires confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {
                    "type": "string",
                    "description": "UUID of the event log to delete.",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm deletion.",
                },
            },
            "required": ["event_log_id"],
        },
    ),
    Tool(
        name="submit_change_request",
        description=(
            "Move a changerequest from draft to submitted for review. "
            "Reversible, no confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "cr_id": {
                    "type": "string",
                    "description": "UUID of the change request to submit.",
                },
            },
            "required": ["cr_id"],
        },
    ),
    Tool(
        name="approve_change_request",
        description=(
            "Approve a submitted changerequest. Only listed reviewers or "
            "an admin may approve; sends no external traffic but is a "
            "state change, requires confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "cr_id": {
                    "type": "string",
                    "description": "UUID of the change request to approve.",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm approval.",
                },
            },
            "required": ["cr_id"],
        },
    ),
    Tool(
        name="reject_change_request",
        description=(
            "Reject a change request with an optional reason. Requires "
            "confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "cr_id": {
                    "type": "string",
                    "description": "UUID of the change request to reject.",
                },
                "reason": {
                    "type": "string",
                    "description": "Optional reason for the rejection.",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm rejection.",
                },
            },
            "required": ["cr_id"],
        },
    ),
    Tool(
        name="send_scheduled_report",
        description=(
            "Send a scheduled report to its email recipients now. Sends "
            "external traffic, requires confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "report_id": {
                    "type": "string",
                    "description": "UUID of the scheduled report to send.",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm sending.",
                },
            },
            "required": ["report_id"],
        },
    ),
    Tool(
        name="run_etl_pipeline",
        description=(
            "Apply an ETL pipeline to an event log and save the result as "
            "a new event log. Requires the pipeline_id and the event_log_id "
            "of the log to transform."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "pipeline_id": {
                    "type": "string",
                    "description": "UUID of the ETL pipeline to run.",
                },
                "event_log_id": {
                    "type": "string",
                    "description": "UUID of the source event log.",
                },
            },
            "required": ["pipeline_id", "event_log_id"],
        },
    ),
    Tool(
        name="sync_connector",
        description=(
            "Manually trigger a data sync for a connector: fetch data from "
            "its source and create a fresh event log for it. Requires the "
            "connector_id."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "connector_id": {
                    "type": "string",
                    "description": "UUID of the connector to sync.",
                },
            },
            "required": ["connector_id"],
        },
    ),
    Tool(
        name="create_alert",
        description=(
            "Create a new alert on a project/event log. Reversible, no "
            "confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "event_log_id": {"type": "string"},
                "name": {"type": "string"},
                "metric": {"type": "string"},
                "condition": {
                    "type": "string",
                    "description": "One of: gt, lt, eq, gte, lte.",
                },
                "threshold": {"type": "number"},
                "notification_channel": {
                    "type": "string",
                    "description": "One of: email, webhook, slack, teams, in_app. Default email.",
                },
                "webhook_url": {"type": "string"},
                "email_recipients": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            "required": ["project_id", "event_log_id", "name", "metric", "condition", "threshold"],
        },
    ),
    Tool(
        name="update_alert",
        description=(
            "Update an alert's configuration. Reversible, no confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "alert_id": {"type": "string"},
                "name": {"type": "string"},
                "metric": {"type": "string"},
                "condition": {"type": "string"},
                "threshold": {"type": "number"},
                "is_active": {"type": "boolean"},
                "notification_channel": {"type": "string"},
                "webhook_url": {"type": "string"},
                "email_recipients": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            "required": ["alert_id"],
        },
    ),
    Tool(
        name="delete_alert",
        description=(
            "Permanently delete an alert. Irreversible, requires confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "alert_id": {"type": "string"},
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm deletion.",
                },
            },
            "required": ["alert_id"],
        },
    ),
    Tool(
        name="test_alert",
        description=(
            "Send a test notification through the alert's configured channel. "
            "Sends external traffic, requires confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "alert_id": {"type": "string"},
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm sending.",
                },
            },
            "required": ["alert_id"],
        },
    ),
    Tool(
        name="create_task",
        description=(
            "Create a new task in the user's inbox. Reversible, no confirm "
            "needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "event_log_id": {"type": "string"},
                "title": {"type": "string"},
                "description": {"type": "string"},
                "priority": {
                    "type": "string",
                    "description": "One of: low, medium, high, urgent. Default medium.",
                },
                "assignee_id": {"type": "string"},
            },
            "required": ["project_id", "title"],
        },
    ),
    Tool(
        name="update_task",
        description=(
            "Update a task's title, status, priority, assignee, description "
            "or snoozed_until. Reversible, no confirm needed."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "title": {"type": "string"},
                "description": {"type": "string"},
                "priority": {"type": "string"},
                "status": {
                    "type": "string",
                    "description": "One of: open, in_progress, snoozed, closed, resolved.",
                },
                "assignee_id": {"type": "string"},
                "snoozed_until": {"type": "string"},
            },
            "required": ["task_id"],
        },
    ),
    Tool(
        name="delete_task",
        description=(
            "Permanently delete a task. Irreversible, requires confirm=true."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "confirm": {
                    "type": "boolean",
                    "description": "Set to true to confirm deletion.",
                },
            },
            "required": ["task_id"],
        },
    ),
    Tool(
        name="check_timed_declare",
        description=(
            "Run SLA-aware Timed-Declare conformance over an event log. Pure "
            "analysis, persists nothing. Pass an event_log_id and a list of "
            "time-bounded constraints. Each constraint has type (response, "
            "precedence, existence, absence), activity_a, optional activity_b, "
            "bound_value, optional bound_unit (minutes, hours, days), optional "
            "business_days, optional label."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {"type": "string"},
                "constraints": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "List of TimedConstraint objects.",
                },
            },
            "required": ["event_log_id", "constraints"],
        },
    ),
    Tool(
        name="create_annotation",
        description=(
            "Create an annotation on an event log. Reversible, no confirm "
            "needed. Optionally pin it to an activity (activity_name) or an "
            "edge (edge_source, edge_target)."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "project_id": {"type": "string"},
                "event_log_id": {"type": "string"},
                "content": {"type": "string"},
                "activity_name": {"type": "string"},
                "edge_source": {"type": "string"},
                "edge_target": {"type": "string"},
            },
            "required": ["project_id", "event_log_id", "content"],
        },
    ),
    Tool(
        name="create_case_tag",
        description=(
            "Tag a single case on an event log. Reversible, no confirm needed. "
            "Provide event_log_id, case_id and tag; optional color (default "
            "#06b6d4) and note."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "event_log_id": {"type": "string"},
                "case_id": {"type": "string"},
                "tag": {"type": "string"},
                "color": {"type": "string"},
                "note": {"type": "string"},
            },
            "required": ["event_log_id", "case_id", "tag"],
        },
    ),
]


# ── Request context ──────────────────────────────────────────────────


class _Ctx:
    """Container for the resolved user + DB factory used by tool
    handlers. Populated once at startup so every tool call can run
    without re-looking-up the user every time."""

    user_email: str | None = None
    user = None  # app.models.User


_ctx = _Ctx()


async def _resolve_user() -> None:
    """Load the FlowMiner user named by FLOWMINER_MCP_USER_EMAIL."""
    from sqlalchemy import select

    from app.database import async_session
    from app.models import User

    email = os.getenv("FLOWMINER_MCP_USER_EMAIL", "").strip()
    if not email:
        raise RuntimeError(
            "FLOWMINER_MCP_USER_EMAIL is required. Set it to the email "
            "of the FlowMiner user whose logs the MCP server should "
            "expose."
        )
    async with async_session() as db:
        result = await db.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if user is None:
            raise RuntimeError(f"User {email!r} not found.")
        _ctx.user = user
        _ctx.user_email = email
    logger.info("MCP server bound to user %s", email)


# ── Helpers ──────────────────────────────────────────────────────────


def _text(obj: Any) -> list[TextContent]:
    """Render an arbitrary object as a single TextContent block."""
    try:
        payload = json.dumps(obj, indent=2, default=str)
    except Exception:
        payload = str(obj)
    return [TextContent(type="text", text=payload)]


def _parse_uuid(raw: Any) -> UUID:
    try:
        return UUID(str(raw))
    except Exception as e:
        raise ValueError(f"event_log_id must be a UUID, got {raw!r}") from e


def _confirm_required(tool_name: str) -> list[TextContent]:
    """Rejection payload for a confirm-required write that got no confirm."""
    return _text(
        {
            "error": (
                "This action is irreversible or sends external traffic. "
                "Pass confirm=true to proceed."
            ),
            "requires_confirm": True,
            "tool": tool_name,
        }
    )


async def _audit(
    tool_name: str,
    resource_type: str | None,
    resource_id: str | None,
    payload_snapshot: Any,
    status_code: int = 200,
) -> None:
    """Persist one audit entry for an MCP write. Never raises."""
    from app.services.infra.audit import _persist_audit_entry

    await _persist_audit_entry(
        user_id=_ctx.user.id if _ctx.user else None,
        ip=None,
        user_agent="flowminer-mcp",
        method="MCP",
        path=f"mcp/{tool_name}",
        status_code=status_code,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        payload_snapshot=payload_snapshot,
    )


async def _load_df(event_log_id: UUID):
    """Load the (event_log, df) pair using the same guarded path the
    REST API uses. Raises if the user can't access the log."""
    from app.api._mining_deps import _load_event_log_and_df
    from app.database import async_session

    async with async_session() as db:
        return await _load_event_log_and_df(event_log_id, db, _ctx.user)


# ── Tool dispatchers ─────────────────────────────────────────────────


async def _tool_list_event_logs(args: dict) -> list[TextContent]:
    from sqlalchemy import select

    from app.api.deps import _user_can_access_project
    from app.database import async_session
    from app.models import EventLog, Project

    limit = int(args.get("limit", 20))
    async with async_session() as db:
        # Single join instead of a per-row Project lookup (was up to 500 N+1
        # queries). We over-fetch up to 500 candidates and stop once `limit`
        # accessible logs are collected.
        result = await db.execute(
            select(EventLog, Project)
            .join(Project, EventLog.project_id == Project.id)
            .order_by(EventLog.created_at.desc())
            .limit(500)
        )
        out: list[dict] = []
        for log, project in result.all():
            if project is None or not _user_can_access_project(_ctx.user, project):
                continue
            out.append(
                {
                    "id": str(log.id),
                    "name": log.name,
                    "project": project.name,
                    "log_type": log.log_type.value
                    if hasattr(log.log_type, "value")
                    else str(log.log_type),
                    "created_at": log.created_at.isoformat()
                    if log.created_at
                    else None,
                }
            )
            if len(out) >= limit:
                break
    return _text({"event_logs": out, "count": len(out)})


async def _tool_list(args: dict) -> list[TextContent]:
    """List resources the bound user can access, by kind. Write tools
    need these ids, so this is the discovery entry point."""
    from sqlalchemy import select

    from app.api.deps import _user_can_access_project
    from app.database import async_session
    from app.models import (
        Alert,
        ChangeRequest,
        Connector,
        ETLPipeline,
        Project,
        ScheduledReport,
        Task,
    )

    kind = str(args.get("kind") or "")

    if kind == "projects":
        async with async_session() as db:
            rows = (await db.execute(select(Project))).scalars().all()
        items = [
            {
                "id": str(p.id),
                "name": p.name,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in rows
            if _user_can_access_project(_ctx.user, p)
        ]
        return _text({"kind": kind, "items": items, "count": len(items)})

    # All other kinds hang off a project via project_id; each row is only
    # returned when the bound user may access its project.
    model_for_kind = {
        "pipelines": ETLPipeline,
        "connectors": Connector,
        "change_requests": ChangeRequest,
        "scheduled_reports": ScheduledReport,
        "alerts": Alert,
        "tasks": Task,
    }
    model = model_for_kind.get(kind)
    if model is None:
        valid = list(model_for_kind) + ["projects"]
        return _text({"error": f"Unknown kind: {kind}", "valid": valid})

    async with async_session() as db:
        rows = (await db.execute(select(model))).scalars().all()
        items = []
        for row in rows:
            project = await db.get(Project, row.project_id)
            if project is None or not _user_can_access_project(_ctx.user, project):
                continue
            item = {"id": str(row.id), "project_id": str(row.project_id)}
            if kind == "change_requests":
                item["title"] = row.title
            elif kind == "scheduled_reports" and row.email_recipients:
                item["email"] = row.email_recipients[0]
            elif hasattr(row, "name"):
                item["name"] = row.name
            elif hasattr(row, "title"):
                item["title"] = row.title
            items.append(item)
    return _text({"kind": kind, "items": items, "count": len(items)})


async def _tool_get_log_summary(args: dict) -> list[TextContent]:
    from app.services.mining_engine import mining_engine

    event_log, df = await _load_df(_parse_uuid(args["event_log_id"]))
    stats = mining_engine.compute_statistics(df)
    return _text(
        {
            "event_log_id": str(event_log.id),
            "name": event_log.name,
            "total_cases": stats.get("total_cases"),
            "total_events": stats.get("total_events"),
            "total_activities": stats.get("total_activities"),
            "avg_case_duration_seconds": stats.get("avg_case_duration_seconds"),
            "date_range": stats.get("date_range"),
        }
    )


async def _tool_get_bottlenecks(args: dict) -> list[TextContent]:
    from app.services.mining_engine import mining_engine

    _event_log, df = await _load_df(_parse_uuid(args["event_log_id"]))
    top_n = max(1, min(int(args.get("top_n", 10)), 50))
    result = mining_engine.run_bottleneck_analysis(df)
    bottlenecks = result.get("bottlenecks", [])[:top_n]
    return _text({"bottlenecks": bottlenecks, "total": len(bottlenecks)})


async def _tool_get_variants(args: dict) -> list[TextContent]:
    from app.services.mining_engine import mining_engine

    _event_log, df = await _load_df(_parse_uuid(args["event_log_id"]))
    top_n = max(1, min(int(args.get("top_n", 10)), 50))
    result = mining_engine.run_variant_analysis(df)
    return _text(
        {
            "variants": result.get("variants", [])[:top_n],
            "total_variants": result.get("total_variants"),
        }
    )


async def _tool_get_rework(args: dict) -> list[TextContent]:
    from app.services.mining_engine import mining_engine

    _event_log, df = await _load_df(_parse_uuid(args["event_log_id"]))
    return _text(mining_engine.get_rework(df))


async def _tool_get_conformance(args: dict) -> list[TextContent]:
    from app.services.mining_engine import mining_engine

    _event_log, df = await _load_df(_parse_uuid(args["event_log_id"]))
    return _text(mining_engine.run_conformance(df, method="token_replay"))


async def _tool_get_dfg(args: dict) -> list[TextContent]:
    from app.services.mining_engine import mining_engine

    _event_log, df = await _load_df(_parse_uuid(args["event_log_id"]))
    return _text(mining_engine.discover_process(df, algorithm="dfg"))


async def _tool_get_insights(args: dict) -> list[TextContent]:
    from app.services.mining_engine import mining_engine

    _event_log, df = await _load_df(_parse_uuid(args["event_log_id"]))
    return _text(mining_engine.generate_insights(df))


async def _tool_ask_natural_language(args: dict) -> list[TextContent]:
    """Delegate to the FlowMiner chat endpoint by running the same
    pipeline inline. Returns a fully-narrated text answer; any charts
    or filter proposals from the tool loop are flattened into text
    summaries for MCP consumption (MCP clients don't render charts
    today — that's the web UI's job)."""
    from app.api.ai import _SYSTEM_PROMPT, _build_log_context
    from app.database import async_session
    from app.services.ai import llm

    event_log_id = _parse_uuid(args["event_log_id"])
    question = str(args.get("question") or "").strip()
    if not question:
        raise ValueError("question must be a non-empty string")

    async with async_session() as db:
        context = await _build_log_context(event_log_id, db, _ctx.user)

    user_prompt = (
        f"Context for the event log the user is asking about:\n\n{context}\n\n"
        f"User question: {question}"
    )
    text = llm.complete(_SYSTEM_PROMPT, user_prompt, model=llm.model_for("chat"))
    return _text({"answer": text, "llm_configured": llm.is_llm_configured()})


async def _tool_create_project(args: dict) -> list[TextContent]:
    from app.database import async_session
    from app.models import Project

    name = str(args.get("name") or "").strip()
    if not name:
        raise ValueError("name must be a non-empty string")
    project = Project(
        name=name,
        description=args.get("description"),
        created_by=_ctx.user.id,
    )
    async with async_session() as db:
        db.add(project)
        await db.commit()
        await db.refresh(project)
        await _audit("create_project", "project", project.id, {"name": project.name})
        return _text({"created": True, "id": str(project.id), "name": project.name})


async def _tool_rename_project(args: dict) -> list[TextContent]:
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Project

    project_id = _parse_uuid(args["project_id"])
    name = str(args.get("name") or "").strip()
    if not name:
        raise ValueError("name must be a non-empty string")
    async with async_session() as db:
        project = await db.get(Project, project_id)
        if project is None:
            raise ValueError("Project not found")
        await assert_project_access(project_id, db, _ctx.user)
        old = project.name
        project.name = name
        await db.commit()
        await _audit(
            "rename_project", "project", project.id, {"old": old, "new": name}
        )
        return _text({"updated": True, "id": str(project.id), "name": project.name})


async def _tool_delete_project(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("delete_project")
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Project

    project_id = _parse_uuid(args["project_id"])
    async with async_session() as db:
        await assert_project_access(project_id, db, _ctx.user)
        project = await db.get(Project, project_id)
        await db.delete(project)
        await db.commit()
        await _audit("delete_project", "project", project_id, {"id": str(project_id)})
        return _text({"deleted": True, "id": str(project_id)})


async def _tool_create_event_log(args: dict) -> list[TextContent]:
    from uuid import uuid4

    from app.api.deps import assert_project_access
    from app.config import settings
    from app.database import async_session
    from app.models import EventLog

    name = str(args.get("name") or "").strip()
    if not name:
        raise ValueError("name must be a non-empty string")
    project_id = _parse_uuid(args["project_id"])
    csv_content = str(args.get("csv_content") or "")
    if not csv_content.strip():
        raise ValueError("csv_content must not be empty")
    case_id_column = str(args.get("case_id_column") or "").strip()
    activity_column = str(args.get("activity_column") or "").strip()
    timestamp_column = str(args.get("timestamp_column") or "").strip()
    if not (case_id_column and activity_column and timestamp_column):
        raise ValueError(
            "case_id_column, activity_column and timestamp_column are required"
        )

    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    filename = f"{uuid4().hex}.csv"
    file_path = os.path.join(settings.UPLOAD_DIR, filename)
    with open(file_path, "w", encoding="utf-8") as fh:
        fh.write(csv_content)

    async with async_session() as db:
        await assert_project_access(project_id, db, _ctx.user)
        event_log = EventLog(
            name=name,
            project_id=project_id,
            file_path=file_path,
            case_id_column=case_id_column,
            activity_column=activity_column,
            timestamp_column=timestamp_column,
            resource_column=args.get("resource_column"),
            cost_column=args.get("cost_column"),
            status="ready",
        )
        db.add(event_log)
        await db.commit()
        await db.refresh(event_log)
        await _audit(
            "create_event_log",
            "event_log",
            event_log.id,
            {"name": event_log.name, "project_id": str(project_id)},
        )
        return _text({"created": True, "id": str(event_log.id), "name": event_log.name})


async def _tool_update_event_log_columns(args: dict) -> list[TextContent]:
    from app.api.deps import assert_event_log_access
    from app.database import async_session
    from app.models import EventLog

    event_log_id = _parse_uuid(args["event_log_id"])
    case_id_column = str(args.get("case_id_column") or "").strip()
    activity_column = str(args.get("activity_column") or "").strip()
    timestamp_column = str(args.get("timestamp_column") or "").strip()
    if not (case_id_column and activity_column and timestamp_column):
        raise ValueError(
            "case_id_column, activity_column and timestamp_column are required"
        )
    async with async_session() as db:
        await assert_event_log_access(event_log_id, db, _ctx.user)
        event_log = await db.get(EventLog, event_log_id)
        if event_log is None:
            raise ValueError("Event log not found")
        event_log.case_id_column = case_id_column
        event_log.activity_column = activity_column
        event_log.timestamp_column = timestamp_column
        event_log.resource_column = args.get("resource_column")
        event_log.cost_column = args.get("cost_column")
        await db.commit()
        await _audit(
            "update_event_log_columns",
            "event_log",
            event_log_id,
            {
                "case_id_column": case_id_column,
                "activity_column": activity_column,
                "timestamp_column": timestamp_column,
            },
        )
        return _text({"updated": True, "id": str(event_log_id)})


async def _tool_delete_event_log(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("delete_event_log")
    from app.api.deps import assert_event_log_access
    from app.database import async_session
    from app.models import EventLog

    event_log_id = _parse_uuid(args["event_log_id"])
    async with async_session() as db:
        event_log = await assert_event_log_access(event_log_id, db, _ctx.user)
        if event_log is None:
            event_log = await db.get(EventLog, event_log_id)
        if event_log.file_path and os.path.exists(event_log.file_path):
            try:
                os.remove(event_log.file_path)
            except OSError as e:
                logger.warning("Non-critical error removing event log file: %s", e)
        await db.delete(event_log)
        await db.commit()
        await _audit("delete_event_log", "event_log", event_log_id, {"id": str(event_log_id)})
        return _text({"deleted": True, "id": str(event_log_id)})


async def _tool_submit_change_request(args: dict) -> list[TextContent]:
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import ChangeRequest

    cr_id = _parse_uuid(args["cr_id"])
    async with async_session() as db:
        cr = await db.get(ChangeRequest, cr_id)
        if cr is None:
            raise ValueError("Change request not found")
        await assert_project_access(cr.project_id, db, _ctx.user)
        if cr.status != "draft":
            raise ValueError(f"Cannot submit from status '{cr.status}'")
        cr.status = "submitted"
        await db.commit()
        await _audit(
            "submit_change_request", "change_request", cr.id, {"id": str(cr.id)}
        )
        return _text({"submitted": True, "id": str(cr.id), "status": cr.status})


async def _tool_approve_change_request(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("approve_change_request")
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import ChangeRequest, UserRole

    cr_id = _parse_uuid(args["cr_id"])
    async with async_session() as db:
        cr = await db.get(ChangeRequest, cr_id)
        if cr is None:
            raise ValueError("Change request not found")
        await assert_project_access(cr.project_id, db, _ctx.user)
        if (
            cr.reviewers
            and str(_ctx.user.id) not in (cr.reviewers or [])
            and _ctx.user.role != UserRole.admin
        ):
            raise ValueError("Not in the reviewers list for this change request")
        if cr.status not in ("submitted", "in_review"):
            raise ValueError(f"Cannot approve from status '{cr.status}'")
        cr.status = "approved"
        cr.approver_id = _ctx.user.id
        await db.commit()
        await _audit(
            "approve_change_request", "change_request", cr.id, {"id": str(cr.id)}
        )
        return _text({"approved": True, "id": str(cr.id), "status": cr.status})


async def _tool_reject_change_request(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("reject_change_request")
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import ChangeRequest

    cr_id = _parse_uuid(args["cr_id"])
    reason = args.get("reason")
    async with async_session() as db:
        cr = await db.get(ChangeRequest, cr_id)
        if cr is None:
            raise ValueError("Change request not found")
        await assert_project_access(cr.project_id, db, _ctx.user)
        cr.status = "rejected"
        cr.rejection_reason = reason
        await db.commit()
        await _audit(
            "reject_change_request",
            "change_request",
            cr.id,
            {"id": str(cr.id), "reason": reason},
        )
        return _text({"rejected": True, "id": str(cr.id), "status": cr.status})


async def _tool_send_scheduled_report(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("send_scheduled_report")
    from app.workers.tasks import send_scheduled_report as _run_send
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import ScheduledReport

    report_id = _parse_uuid(args["report_id"])
    async with async_session() as db:
        report = await db.get(ScheduledReport, report_id)
        if report is None:
            raise ValueError("Scheduled report not found")
        await assert_project_access(report.project_id, db, _ctx.user)
        _run_send(str(report.id))
        await _audit(
            "send_scheduled_report",
            "scheduled_report",
            report.id,
            {"report_id": str(report.id)},
        )
        return _text({"sent": True, "report_id": str(report.id)})


async def _tool_run_etl_pipeline(args: dict) -> list[TextContent]:
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.api.deps import assert_event_log_access, assert_project_access
    from app.config import settings
    from app.database import async_session
    from app.models import ETLPipeline, EventLog, EventLogStatus, SourceType
    from app.services.etl_executor import execute_pipeline
    from app.services.mining_engine import mining_engine

    pipeline_id = _parse_uuid(args["pipeline_id"])
    event_log_id = _parse_uuid(args["event_log_id"])
    async with async_session() as db:
        pipeline = await db.get(ETLPipeline, pipeline_id)
        if pipeline is None:
            raise ValueError("Pipeline not found")
        await assert_project_access(pipeline.project_id, db, _ctx.user)
        event_log = await assert_event_log_access(event_log_id, db, _ctx.user)
        if not event_log.file_path:
            raise ValueError("Event log not found")

        df = mining_engine.load_event_log(
            file_path=event_log.file_path,
            case_id_col=event_log.case_id_column,
            activity_col=event_log.activity_column,
            timestamp_col=event_log.timestamp_column,
            resource_col=event_log.resource_column,
            cost_col=event_log.cost_column,
        )

        try:
            transformed = execute_pipeline(df, pipeline.steps or [])
        except ValueError as e:
            pipeline.last_run_status = "error"
            pipeline.last_run_error = str(e)
            pipeline.last_run_at = datetime.now(timezone.utc)
            await db.commit()
            raise ValueError(str(e))

        os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
        output_path = os.path.join(
            settings.UPLOAD_DIR, f"etl_{uuid4().hex[:8]}.parquet"
        )
        transformed.to_parquet(output_path, index=False)

        new_log = EventLog(
            project_id=event_log.project_id,
            name=f"{event_log.name} (transformed: {pipeline.name})",
            file_path=output_path,
            source_type=SourceType.upload,
            status=EventLogStatus.ready,
            case_id_column=event_log.case_id_column,
            activity_column=event_log.activity_column,
            timestamp_column=event_log.timestamp_column,
            resource_column=event_log.resource_column,
            cost_column=event_log.cost_column,
            total_cases=(
                int(transformed[event_log.case_id_column].nunique())
                if event_log.case_id_column
                and event_log.case_id_column in transformed.columns
                else 0
            ),
            total_events=len(transformed),
            total_activities=(
                int(transformed[event_log.activity_column].nunique())
                if event_log.activity_column
                and event_log.activity_column in transformed.columns
                else 0
            ),
        )
        db.add(new_log)

        pipeline.last_run_at = datetime.now(timezone.utc)
        pipeline.last_run_rows = len(transformed)
        pipeline.last_run_status = "success"
        pipeline.last_run_error = None
        await db.commit()
        await db.refresh(new_log)
        await _audit(
            "run_etl_pipeline",
            "pipeline",
            pipeline.id,
            {
                "pipeline_id": str(pipeline.id),
                "event_log_id": str(event_log_id),
            },
        )
        return _text(
            {
                "ran": True,
                "pipeline_id": str(pipeline.id),
                "result_event_log_id": str(new_log.id),
            }
        )


async def _tool_sync_connector(args: dict) -> list[TextContent]:
    from datetime import datetime, timezone

    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import (
        Connector,
        ConnectorStatus,
        EventLog,
        EventLogStatus,
        SourceType,
    )
    from app.services.connectors import get_connector_class
    from app.services.connectors.incremental import compute_since, next_sync_state
    from app.services.infra.secret_box import decrypt_connector_config

    connector_id = _parse_uuid(args["connector_id"])
    async with async_session() as db:
        connector = await db.get(Connector, connector_id)
        if connector is None:
            raise ValueError("Connector not found")
        await assert_project_access(connector.project_id, db, _ctx.user)

        cls = get_connector_class(connector.connector_type.value)
        if cls is None:
            raise ValueError(f"Unknown connector type: {connector.connector_type}")
        service = cls()

        decrypted_config = decrypt_connector_config(connector.config)
        supports_incremental = bool(
            getattr(service, "meta", None) and service.meta.supports_incremental
        )
        since = compute_since(
            supports_incremental=supports_incremental,
            sync_state=connector.sync_state,
            last_sync=connector.last_sync,
            config=decrypted_config,
        )
        fetch_kwargs = {"since": since} if supports_incremental else {}
        try:
            file_path = await service.fetch_data(
                config=decrypted_config,
                column_mapping=connector.column_mapping,
                **fetch_kwargs,
            )
        except Exception as e:
            connector.status = ConnectorStatus.error
            connector.error_message = f"Sync failed: {str(e)}"
            await db.commit()
            raise ValueError(f"Data sync failed: {str(e)}")

        event_log = EventLog(
            project_id=connector.project_id,
            name=f"Sync: {connector.name} ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')})",
            file_path=file_path,
            source_type=SourceType.connector,
            status=EventLogStatus.ready,
        )

        col_map = connector.column_mapping
        if not col_map:
            col_map = service.get_default_column_mapping(connector.config) or {}
            connector.column_mapping = col_map
        if col_map:
            event_log.case_id_column = col_map.get("case_id_column")
            event_log.activity_column = col_map.get("activity_column")
            event_log.timestamp_column = col_map.get("timestamp_column")
            event_log.resource_column = col_map.get("resource_column")
            event_log.cost_column = col_map.get("cost_column")

        db.add(event_log)

        now = datetime.now(timezone.utc)
        connector.status = ConnectorStatus.active
        connector.last_sync = now
        connector.sync_state = next_sync_state(now)
        connector.error_message = None
        await db.commit()
        await db.refresh(event_log)
        await _audit(
            "sync_connector",
            "connector",
            connector.id,
            {"connector_id": str(connector.id)},
        )
        return _text(
            {
                "synced": True,
                "connector_id": str(connector.id),
                "event_log_id": str(event_log.id),
            }
        )


async def _tool_create_alert(args: dict) -> list[TextContent]:
    from sqlalchemy import select

    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Alert, AlertCondition, EventLog, NotificationChannel

    project_id = _parse_uuid(args["project_id"])
    event_log_id = _parse_uuid(args["event_log_id"])
    name = str(args.get("name") or "").strip()
    if not name:
        raise ValueError("name must be a non-empty string")
    metric = str(args.get("metric") or "").strip()
    if not metric:
        raise ValueError("metric must be a non-empty string")

    try:
        condition = AlertCondition(args["condition"])
    except (KeyError, ValueError):
        raise ValueError("condition must be one of: gt, lt, eq, gte, lte")
    threshold = float(args["threshold"])
    channel_raw = str(args.get("notification_channel") or "email")
    try:
        channel = NotificationChannel(channel_raw)
    except ValueError:
        raise ValueError(
            "notification_channel must be one of: email, webhook, slack, teams, in_app"
        )

    async with async_session() as db:
        await assert_project_access(project_id, db, _ctx.user)
        el_result = await db.execute(select(EventLog).where(EventLog.id == event_log_id))
        if el_result.scalar_one_or_none() is None:
            raise ValueError("Event log not found")
        alert = Alert(
            project_id=project_id,
            event_log_id=event_log_id,
            name=name,
            metric=metric,
            condition=condition,
            threshold=threshold,
            notification_channel=channel,
            webhook_url=args.get("webhook_url"),
            email_recipients=args.get("email_recipients") or [],
            created_by=_ctx.user.id,
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        await _audit(
            "create_alert",
            "alert",
            alert.id,
            {"name": alert.name, "project_id": str(project_id)},
        )
        return _text(
            {
                "created": True,
                "alert_id": str(alert.id),
                "name": alert.name,
                "metric": alert.metric,
                "condition": alert.condition.value,
                "threshold": alert.threshold,
                "notification_channel": alert.notification_channel.value,
                "is_active": alert.is_active,
            }
        )


async def _tool_update_alert(args: dict) -> list[TextContent]:
    from sqlalchemy import select

    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Alert, AlertCondition, NotificationChannel

    alert_id = _parse_uuid(args["alert_id"])
    async with async_session() as db:
        result = await db.execute(select(Alert).where(Alert.id == alert_id))
        alert = result.scalar_one_or_none()
        if alert is None:
            raise ValueError("Alert not found")
        await assert_project_access(alert.project_id, db, _ctx.user)

        changed: dict = {}
        if args.get("name") is not None:
            alert.name = str(args["name"]).strip()
            changed["name"] = alert.name
        if args.get("metric") is not None:
            alert.metric = str(args["metric"]).strip()
            changed["metric"] = alert.metric
        if args.get("condition") is not None:
            try:
                alert.condition = AlertCondition(args["condition"])
            except ValueError:
                raise ValueError("Invalid condition, must be one of: gt, lt, eq, gte, lte")
            changed["condition"] = alert.condition.value
        if args.get("threshold") is not None:
            alert.threshold = float(args["threshold"])
            changed["threshold"] = alert.threshold
        if args.get("is_active") is not None:
            alert.is_active = bool(args["is_active"])
            changed["is_active"] = alert.is_active
        if args.get("notification_channel") is not None:
            try:
                alert.notification_channel = NotificationChannel(args["notification_channel"])
            except ValueError:
                raise ValueError(
                    "notification_channel must be one of: email, webhook, slack, teams, in_app"
                )
            changed["notification_channel"] = alert.notification_channel.value
        if args.get("webhook_url") is not None:
            alert.webhook_url = args["webhook_url"]
            changed["webhook_url"] = alert.webhook_url
        if args.get("email_recipients") is not None:
            alert.email_recipients = args["email_recipients"]
            changed["email_recipients"] = alert.email_recipients

        await db.commit()
        await _audit("update_alert", "alert", alert.id, changed)
        return _text(
            {"updated": True, "alert_id": str(alert.id), "changed": changed}
        )


async def _tool_delete_alert(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("delete_alert")
    from sqlalchemy import select

    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Alert

    alert_id = _parse_uuid(args["alert_id"])
    async with async_session() as db:
        result = await db.execute(select(Alert).where(Alert.id == alert_id))
        alert = result.scalar_one_or_none()
        if alert is None:
            raise ValueError("Alert not found")
        await assert_project_access(alert.project_id, db, _ctx.user)
        await db.delete(alert)
        await db.commit()
        await _audit("delete_alert", "alert", alert_id, {"id": str(alert_id)})
        return _text({"deleted": True, "alert_id": str(alert_id)})


async def _tool_test_alert(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("test_alert")
    import asyncio

    from sqlalchemy import select

    from app.api.alerts import (
        _channel_value,
        _check_channel_ready,
        alert_evaluator,
        notifier,
    )
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Alert, EventLog
    from app.services.mining_engine import mining_engine

    alert_id = _parse_uuid(args["alert_id"])
    async with async_session() as db:
        result = await db.execute(select(Alert).where(Alert.id == alert_id))
        alert = result.scalar_one_or_none()
        if alert is None:
            raise ValueError("Alert not found")
        await assert_project_access(alert.project_id, db, _ctx.user)
        el_result = await db.execute(
            select(EventLog).where(EventLog.id == alert.event_log_id)
        )
        event_log = el_result.scalar_one_or_none()

    if event_log is None:
        raise ValueError("Associated event log not found")
    if not event_log.case_id_column:
        raise ValueError("Event log column mapping not set")
    if not event_log.file_path:
        raise ValueError("Event log file not found")

    try:
        df = mining_engine.load_event_log(
            file_path=event_log.file_path,
            case_id_col=event_log.case_id_column,
            activity_col=event_log.activity_column,
            timestamp_col=event_log.timestamp_column,
            resource_col=event_log.resource_column,
            cost_col=event_log.cost_column,
        )
        evaluation = alert_evaluator.evaluate(alert, df)
    except ValueError as e:
        raise ValueError(str(e))
    except Exception as e:
        raise ValueError(f"Alert evaluation failed: {e}")

    channel = _channel_value(alert)
    ready, reason = _check_channel_ready(alert)
    if not ready:
        await _audit("test_alert", "alert", alert.id, {"success": False})
        return _text(
            {"success": False, "message": reason or "Notification could not be delivered."}
        )

    test_result = {
        "triggered": True,
        "current_value": evaluation.get("current_value", 0.0),
        "message": (
            f'This is a TEST notification from FlowMiner for alert "{alert.name}". '
            f"{evaluation.get('message', '')}"
        ).strip(),
    }

    try:
        await asyncio.to_thread(notifier.send, alert, test_result)
    except Exception as e:
        await _audit("test_alert", "alert", alert.id, {"success": False})
        return _text(
            {"success": False, "message": f"Test notification delivery failed: {e}"}
        )

    if channel == "in_app":
        message = (
            f'Test ready: the in-app alert "{alert.name}" will surface here '
            "when its condition is met."
        )
    else:
        message = f'Test notification sent via {channel} for "{alert.name}".'

    await _audit("test_alert", "alert", alert.id, {"success": True, "channel": channel})
    return _text({"success": True, "message": message, "channel": channel})


async def _tool_create_task(args: dict) -> list[TextContent]:
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import TASK_PRIORITIES, Task

    title = str(args.get("title") or "").strip()
    if not title:
        raise ValueError("title must be a non-empty string")
    project_id = _parse_uuid(args["project_id"])
    priority = str(args.get("priority") or "medium")
    if priority not in TASK_PRIORITIES:
        raise ValueError(f"priority must be one of: {', '.join(TASK_PRIORITIES)}")

    async with async_session() as db:
        await assert_project_access(project_id, db, _ctx.user)
        task = Task(
            project_id=project_id,
            event_log_id=(
                _parse_uuid(args["event_log_id"]) if args.get("event_log_id") else None
            ),
            title=title,
            description=args.get("description"),
            priority=priority,
            assignee_id=(
                _parse_uuid(args["assignee_id"]) if args.get("assignee_id") else None
            ),
            created_by=_ctx.user.id,
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        await _audit(
            "create_task",
            "task",
            task.id,
            {"title": task.title, "project_id": str(project_id)},
        )
        return _text(
            {"created": True, "task_id": str(task.id), "title": task.title}
        )


async def _tool_update_task(args: dict) -> list[TextContent]:
    from app.models import TASK_PRIORITIES, TASK_STATUSES
    from datetime import datetime, timezone

    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Task

    task_id = _parse_uuid(args["task_id"])
    async with async_session() as db:
        task = await db.get(Task, task_id)
        if task is None:
            raise ValueError("Task not found")
        await assert_project_access(task.project_id, db, _ctx.user)

        changed: dict = {}
        if args.get("title") is not None:
            title = str(args["title"]).strip()
            if not title:
                raise ValueError("title must be a non-empty string")
            task.title = title
            changed["title"] = task.title
        if args.get("description") is not None:
            task.description = args["description"]
            changed["description"] = task.description
        if args.get("priority") is not None:
            if args["priority"] not in TASK_PRIORITIES:
                raise ValueError(f"priority must be one of: {', '.join(TASK_PRIORITIES)}")
            task.priority = args["priority"]
            changed["priority"] = task.priority
        if args.get("status") is not None:
            if args["status"] not in TASK_STATUSES:
                raise ValueError(f"status must be one of: {', '.join(TASK_STATUSES)}")
            old = task.status
            task.status = args["status"]
            if task.status in ("resolved", "closed") and old not in ("resolved", "closed"):
                task.resolved_at = datetime.now(timezone.utc)
            elif task.status not in ("resolved", "closed"):
                task.resolved_at = None
            changed["status"] = task.status
        if args.get("assignee_id") is not None:
            task.assignee_id = _parse_uuid(args["assignee_id"])
            changed["assignee_id"] = str(task.assignee_id)
        if args.get("snoozed_until") is not None:
            task.snoozed_until = datetime.fromisoformat(args["snoozed_until"])
            changed["snoozed_until"] = str(task.snoozed_until)

        await db.commit()
        await _audit("update_task", "task", task.id, changed)
        return _text({"updated": True, "task_id": str(task.id), "changed": changed})


async def _tool_delete_task(args: dict) -> list[TextContent]:
    if args.get("confirm") is not True:
        return _confirm_required("delete_task")
    from app.api.deps import assert_project_access
    from app.database import async_session
    from app.models import Task

    task_id = _parse_uuid(args["task_id"])
    async with async_session() as db:
        task = await db.get(Task, task_id)
        if task is None:
            raise ValueError("Task not found")
        await assert_project_access(task.project_id, db, _ctx.user)
        await db.delete(task)
        await db.commit()
        await _audit("delete_task", "task", task_id, {"id": str(task_id)})
        return _text({"deleted": True, "task_id": str(task_id)})


async def _tool_check_timed_declare(args: dict) -> list[TextContent]:
    """SLA-aware Timed-Declare conformance. Pure calculation, persists nothing."""
    from app.api._mining_deps import _run_in_thread
    from app.api.deps import assert_event_log_access
    from app.database import async_session
    from app.schemas.formal_methods import TimedConstraint
    from app.services.mining_engine import mining_engine

    event_log_id = _parse_uuid(args["event_log_id"])
    async with async_session() as db:
        await assert_event_log_access(event_log_id, db, _ctx.user)

    raw_constraints = args.get("constraints") or []
    constraints = [
        c.model_dump()
        for c in (TimedConstraint.model_validate(c) for c in raw_constraints)
    ]

    if not constraints:
        return _text({"total_cases": 0, "results": []})

    _event_log, df = await _load_df(event_log_id)
    result = await _run_in_thread(mining_engine.check_timed_declare, df, constraints)
    return _text(result)


async def _tool_create_annotation(args: dict) -> list[TextContent]:
    from app.api.deps import assert_event_log_access
    from app.database import async_session
    from app.models import Annotation

    event_log_id = _parse_uuid(args["event_log_id"])
    content = str(args.get("content") or "").strip()
    if not content:
        raise ValueError("content must be a non-empty string")
    project_id = _parse_uuid(args["project_id"])
    activity_name = args.get("activity_name")
    edge_source = args.get("edge_source")
    edge_target = args.get("edge_target")

    async with async_session() as db:
        await assert_event_log_access(event_log_id, db, _ctx.user)
        annotation = Annotation(
            project_id=project_id,
            event_log_id=event_log_id,
            activity_name=activity_name,
            edge_source=edge_source,
            edge_target=edge_target,
            content=content,
            created_by=_ctx.user.id,
        )
        db.add(annotation)
        await db.commit()
        await db.refresh(annotation)
        await _audit(
            "create_annotation",
            "annotation",
            annotation.id,
            {
                "project_id": str(project_id),
                "event_log_id": str(event_log_id),
                "activity_name": activity_name,
            },
        )
        return _text(
            {
                "created": True,
                "annotation_id": str(annotation.id),
                "content": annotation.content,
                "activity_name": annotation.activity_name,
                "edge_source": annotation.edge_source,
                "edge_target": annotation.edge_target,
            }
        )


async def _tool_create_case_tag(args: dict) -> list[TextContent]:
    from app.api.deps import assert_event_log_access
    from app.database import async_session
    from app.models import CaseTag

    event_log_id = _parse_uuid(args["event_log_id"])
    case_id = str(args.get("case_id") or "").strip()
    tag = str(args.get("tag") or "").strip()
    if not case_id:
        raise ValueError("case_id must be a non-empty string")
    if not tag:
        raise ValueError("tag must be a non-empty string")
    color = args.get("color") or "#06b6d4"
    note = args.get("note")

    async with async_session() as db:
        await assert_event_log_access(event_log_id, db, _ctx.user)
        case_tag = CaseTag(
            event_log_id=event_log_id,
            case_id=case_id,
            tag=tag,
            color=color,
            note=note,
            created_by=_ctx.user.id,
        )
        db.add(case_tag)
        await db.commit()
        await db.refresh(case_tag)
        await _audit(
            "create_case_tag",
            "case_tag",
            case_tag.id,
            {"event_log_id": str(event_log_id), "case_id": case_id, "tag": tag},
        )
        return _text(
            {
                "created": True,
                "case_tag_id": str(case_tag.id),
                "event_log_id": str(event_log_id),
                "case_id": case_tag.case_id,
                "tag": case_tag.tag,
                "color": case_tag.color,
                "note": case_tag.note,
            }
        )


_DISPATCH = {
    "list": _tool_list,
    "list_event_logs": _tool_list_event_logs,
    "get_log_summary": _tool_get_log_summary,
    "get_bottlenecks": _tool_get_bottlenecks,
    "get_variants": _tool_get_variants,
    "get_rework": _tool_get_rework,
    "get_conformance": _tool_get_conformance,
    "get_dfg": _tool_get_dfg,
    "get_insights": _tool_get_insights,
    "ask_natural_language": _tool_ask_natural_language,
    "create_project": _tool_create_project,
    "rename_project": _tool_rename_project,
    "delete_project": _tool_delete_project,
    "create_event_log": _tool_create_event_log,
    "update_event_log_columns": _tool_update_event_log_columns,
    "delete_event_log": _tool_delete_event_log,
    "submit_change_request": _tool_submit_change_request,
    "approve_change_request": _tool_approve_change_request,
    "reject_change_request": _tool_reject_change_request,
    "send_scheduled_report": _tool_send_scheduled_report,
    "run_etl_pipeline": _tool_run_etl_pipeline,
    "sync_connector": _tool_sync_connector,
    "create_alert": _tool_create_alert,
    "update_alert": _tool_update_alert,
    "delete_alert": _tool_delete_alert,
    "test_alert": _tool_test_alert,
    "create_task": _tool_create_task,
    "update_task": _tool_update_task,
    "delete_task": _tool_delete_task,
    "check_timed_declare": _tool_check_timed_declare,
    "create_annotation": _tool_create_annotation,
    "create_case_tag": _tool_create_case_tag,
}


# ── Server wiring ────────────────────────────────────────────────────


def _build_server() -> Server:
    server: Server = Server("flowminer-mcp")

    # mcp 2.x request-handler API. `tools/list` returns the registered
    # schemas, `tools/call` dispatches by name into _DISPATCH.

    async def _handle_list_tools(request: ListToolsRequest) -> ListToolsResult:
        return ListToolsResult(tools=_TOOL_SCHEMAS)

    async def _handle_call_tool(request: CallToolRequest) -> CallToolResult:
        name = request.params.name
        arguments = request.params.arguments or {}
        handler = _DISPATCH.get(name)
        if handler is None:
            raise ValueError(f"Unknown tool: {name}")
        try:
            items = await handler(arguments)
        except Exception as e:
            logger.exception("tool %s failed", name)
            items = _text({"error": f"{type(e).__name__}: {str(e)[:240]}"})
        return CallToolResult(content=items)

    server.add_request_handler("tools/list", ListToolsRequest, _handle_list_tools)
    server.add_request_handler("tools/call", CallToolRequest, _handle_call_tool)

    return server


async def _async_main() -> None:
    logging.basicConfig(
        level=os.getenv("FLOWMINER_MCP_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(name)s [%(levelname)s] %(message)s",
        stream=sys.stderr,
    )
    await _resolve_user()
    server = _build_server()
    async with stdio_server() as (read_stream, write_stream):
        init = server.create_initialization_options()
        await server.run(read_stream, write_stream, init)


def main() -> None:
    try:
        asyncio.run(_async_main())
    except KeyboardInterrupt:
        pass
    except Exception as e:
        logger.exception("flowminer-mcp crashed: %s", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
