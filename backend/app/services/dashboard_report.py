"""
HTML email for a scheduled dashboard report.

``render_dashboard_report`` runs in the Celery worker with a sync session. It
renders the dashboard name, the applied filters, one row per KPI widget
(label, value, change vs the previous period) and the top rows of the table
widgets (bottlenecks, variants, cases, rework, resource workload), plus a
link to the dashboard.

Values come from ``compute_widget_data`` after ``_apply_filters`` with the
dashboard's stored filters, under the same rules as a public share link:
each widget may only read a log the dashboard may read, and the project's
privacy config is applied with the viewer role's rules.

The link is absolute when ``FLOWMINER_PUBLIC_URL`` is set and the relative
path ``/dashboards/<id>`` otherwise.
"""

from __future__ import annotations

import logging
import uuid
from html import escape

from app.config import settings
from app.services.dashboard_access import dashboard_may_read_log, redact_for_public
from app.services.dashboard_metrics import compute_widget_data, widget_to_request

logger = logging.getLogger(__name__)

TABLE_KINDS = ("bottlenecks", "variants", "cases", "rework", "resource_workload")
TABLE_ROWS = 5

_FILTER_LABELS = {
    "time_start": "From",
    "time_end": "Until",
    "duration_min": "Min case duration",
    "duration_max": "Max case duration",
    "activities_include": "Cases containing",
    "activities_exclude": "Cases without",
    "start_activities": "Starting with",
    "end_activities": "Ending with",
    "variants": "Variants",
    "attributes": "Attributes",
    "required_edges": "Required transitions",
    "forbidden_edges": "Forbidden transitions",
}


def dashboard_link(dashboard_id) -> str:
    """Link to a dashboard, absolute when FLOWMINER_PUBLIC_URL is set."""
    path = f"/dashboards/{dashboard_id}"
    base = (settings.PUBLIC_URL or "").strip().rstrip("/")
    return f"{base}{path}" if base else path


def format_duration(seconds) -> str:
    if seconds is None:
        return "n/a"
    secs = float(seconds)
    if secs < 60:
        return f"{secs:.0f}s"
    if secs < 3600:
        return f"{secs / 60:.0f} min"
    if secs < 86400:
        return f"{secs / 3600:.1f} h"
    return f"{secs / 86400:.1f} days"


def format_value(value, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "seconds":
        return format_duration(value)
    if unit == "ratio":
        return f"{float(value) * 100:.1f}%"
    if unit == "count":
        return f"{int(round(float(value))):,}"
    return f"{float(value):,.2f}"


def describe_filters(filters) -> str:
    """One line per non-empty filter field, or 'None'."""
    if filters is None:
        return "None"
    parts = []
    for field, label in _FILTER_LABELS.items():
        value = getattr(filters, field, None)
        if value in (None, [], ""):
            continue
        if field in ("duration_min", "duration_max"):
            text = format_duration(value)
        elif field == "attributes":
            text = "; ".join(
                f"{a.column} {'not in' if a.exclude else 'in'} {', '.join(a.values)}" for a in value
            )
        elif field in ("required_edges", "forbidden_edges"):
            text = ", ".join(f"{s} → {t}" for s, t in value)
        elif isinstance(value, list):
            text = ", ".join(str(v) for v in value)
        else:
            text = str(value)
        parts.append(f"{label}: {text}")
    return "; ".join(parts) or "None"


def _kpi_row(title: str, data: dict) -> str:
    if not data.get("available", True):
        value, change = "n/a", escape(data.get("reason") or "")
    else:
        value = format_value(data.get("value"), data.get("unit", "number"))
        pct = data.get("change_pct")
        period = data.get("period") or {}
        if pct is None:
            change = "no comparison"
        else:
            arrow = "up" if pct > 0 else "down" if pct < 0 else "flat"
            change = f"{pct:+.1f}% ({arrow}) vs previous {period.get('days', '?')} days"
        change = escape(change)
    return (
        "<tr>"
        f"<td style='padding:4px 12px 4px 0;color:#475569'>{escape(title)}</td>"
        f"<td style='padding:4px 12px 4px 0;font-weight:600'>{escape(value)}</td>"
        f"<td style='padding:4px 0;color:#64748b'>{change}</td>"
        "</tr>"
    )


def _table_rows(kind: str, data: dict) -> tuple[list[str], list[list[str]]] | str:
    """Header and rows for a table widget, or a message when there is nothing to show."""
    if kind == "resource_workload" and not data.get("available", True):
        return data.get("reason") or "No resource data"
    items = (data.get("items") or [])[:TABLE_ROWS]
    if not items:
        return "No rows for the current filters"
    if kind == "bottlenecks":
        return ["Activity", "Avg duration", "Events", "Severity"], [
            [i["activity"], format_duration(i["avg_duration"]), f"{i['frequency']:,}", i["severity"]]
            for i in items
        ]
    if kind == "variants":
        return ["#", "Path", "Cases", "Share"], [
            [str(i["index"] + 1), " → ".join(i["activities"]), f"{i['count']:,}",
             f"{i['share'] * 100:.1f}%"]
            for i in items
        ]
    if kind == "cases":
        return ["Case", "Duration", "Events", "Last activity"], [
            [i["case_id"], format_duration(i["duration"]), str(i["events"]), i["last_activity"]]
            for i in items
        ]
    if kind == "rework":
        return ["Activity", "Cases", "Repeats"], [
            [i["activity"], f"{i['cases']:,}", f"{i['repeats']:,}"] for i in items
        ]
    return ["Resource", "Events", "Cases", "Share"], [
        [i["label"], f"{i['events']:,}", f"{i['cases']:,}", f"{i['share'] * 100:.1f}%"]
        for i in items
    ]


def _table_html(title: str, kind: str, data: dict) -> str:
    out = f"<h3 style='margin:16px 0 6px'>{escape(title)}</h3>"
    table = _table_rows(kind, data)
    if isinstance(table, str):
        return out + f"<p style='color:#64748b;margin:0'>{escape(table)}</p>"
    header, rows = table
    head = "".join(
        f"<th style='text-align:left;padding:4px 12px 4px 0;color:#475569'>{escape(h)}</th>"
        for h in header
    )
    body = "".join(
        "<tr>" + "".join(
            f"<td style='padding:4px 12px 4px 0;vertical-align:top'>{escape(str(c))}</td>"
            for c in row
        ) + "</tr>"
        for row in rows
    )
    return out + (
        "<table style='border-collapse:collapse;font-size:13px'>"
        f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
    )


def render_dashboard_report(session, dashboard, report=None) -> dict:
    """Render a dashboard as an email. Returns ``{"html", "kpis", "tables"}``.

    Raises ``ValueError`` when the dashboard's stored filters are invalid.
    """
    from pydantic import ValidationError

    from app.api._mining_deps import _apply_filters
    from app.models import EventLog, PrivacyConfig, Project, User
    from app.schemas.mining import ProcessFilter
    from app.services.mining_engine import mining_engine
    from sqlalchemy import select

    layout = dashboard.layout if isinstance(dashboard.layout, dict) else {}
    raw_filters = layout.get("filters")
    try:
        filters = ProcessFilter.model_validate(raw_filters) if raw_filters else None
    except ValidationError as e:
        raise ValueError(f"Dashboard {dashboard.id} has invalid stored filters") from e

    creator = session.get(User, dashboard.created_by) if dashboard.project_id is None else None
    frames: dict = {}

    def filtered_frame(event_log_id):
        """The filtered frame of a log, or a string saying why there is none."""
        if event_log_id in frames:
            return frames[event_log_id]
        event_log = session.get(EventLog, event_log_id)
        project = session.get(Project, event_log.project_id) if event_log is not None else None
        if not dashboard_may_read_log(dashboard, event_log, project, creator):
            frames[event_log_id] = "This widget's event log is not available to the dashboard"
        elif event_log.log_type == "ocel" or not event_log.file_path or not event_log.case_id_column:
            frames[event_log_id] = "This widget's event log is not ready for analysis"
        else:
            try:
                df = mining_engine.load_event_log(
                    file_path=event_log.file_path,
                    case_id_col=event_log.case_id_column,
                    activity_col=event_log.activity_column,
                    timestamp_col=event_log.timestamp_column,
                    resource_col=event_log.resource_column,
                    cost_col=event_log.cost_column,
                )
                privacy = session.execute(
                    select(PrivacyConfig).where(PrivacyConfig.project_id == event_log.project_id)
                ).scalar_one_or_none()
                df = redact_for_public(df, privacy)
                frames[event_log_id] = _apply_filters(df, filters)
            except Exception as e:  # noqa: BLE001 - reported in the email instead
                logger.warning("dashboard report: loading log %s failed: %s", event_log_id, e)
                frames[event_log_id] = "Could not load this widget's event log"
        return frames[event_log_id]

    kpi_rows: list[str] = []
    tables: list[str] = []
    widgets = sorted(
        (w for w in (dashboard.widgets or []) if isinstance(w, dict)),
        key=lambda w: (
            (w.get("position") or {}).get("y", 0),
            (w.get("position") or {}).get("x", 0),
        ),
    )
    for widget in widgets:
        request = widget_to_request(widget)
        if request is None:
            continue
        kind, params = request
        if kind != "kpi" and kind not in TABLE_KINDS:
            continue
        title = str(widget.get("title") or kind)
        config = widget.get("config") if isinstance(widget.get("config"), dict) else {}
        data, message = None, ""
        try:
            frame = filtered_frame(uuid.UUID(str(config.get("eventLogId"))))
        except (TypeError, ValueError):
            frame = "This widget has no event log"
        if isinstance(frame, str):
            message = frame
        else:
            try:
                data = compute_widget_data(frame, kind, params)
            except Exception as e:  # noqa: BLE001 - one widget must not sink the email
                logger.warning("dashboard report: widget %s failed: %s", widget.get("id"), e)
                message = "Could not compute this widget"
        if kind == "kpi":
            if data is None:
                kpi_rows.append(_kpi_row(title, {"available": False, "reason": message}))
            else:
                kpi_rows.append(_kpi_row(title, data))
        elif data is None:
            tables.append(
                f"<h3 style='margin:16px 0 6px'>{escape(title)}</h3>"
                f"<p style='color:#64748b;margin:0'>{escape(message)}</p>"
            )
        else:
            tables.append(_table_html(title, kind, data))

    link = dashboard_link(dashboard.id)
    heading = getattr(report, "name", None) or dashboard.name
    kpi_html = (
        "<table style='border-collapse:collapse;font-size:14px'>" + "".join(kpi_rows) + "</table>"
        if kpi_rows
        else "<p style='color:#64748b'>This dashboard has no KPI widgets.</p>"
    )
    html = (
        "<div style='font-family:system-ui,Segoe UI,Arial,sans-serif;color:#0f172a;max-width:680px'>"
        f"<h2 style='margin-bottom:4px'>{escape(heading)}</h2>"
        f"<p style='color:#64748b;margin-top:0'>Dashboard: {escape(dashboard.name)}</p>"
        f"<p style='font-size:13px;color:#475569'>Filters: {escape(describe_filters(filters))}</p>"
        "<h3 style='margin-bottom:6px'>Key metrics</h3>"
        f"{kpi_html}"
        f"{''.join(tables)}"
        "<hr style='border:none;border-top:1px solid #e2e8f0;margin:16px 0'/>"
        f"<p style='font-size:13px'>Open the dashboard in FlowMiner: "
        f"<a href='{escape(link)}'>{escape(link)}</a></p>"
        "</div>"
    )
    return {"html": html, "kpis": len(kpi_rows), "tables": len(tables)}
