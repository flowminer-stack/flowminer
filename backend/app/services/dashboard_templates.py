"""
Built-in dashboard templates.

Each template is a list of widgets in the stored widget format (see
``frontend/src/types/dashboard.ts``) without ``config.eventLogId``. Creating
a dashboard from a template binds every data widget to one event log.
Positions use the 12-column grid with an 80px row unit.
"""

from __future__ import annotations

import copy
import uuid


def _widget(wid, wtype, title, kind, params, x, y, w, h, **extra) -> dict:
    return {
        "id": wid,
        "type": wtype,
        "title": title,
        "config": {"kind": kind, "params": params, **extra},
        "position": {"x": x, "y": y, "w": w, "h": h},
    }


def _kpi(wid, title, metric, x, **params) -> dict:
    return _widget(wid, "kpi", title, "kpi", {"metric": metric, **params}, x, 0, 3, 2)


TEMPLATES: list[dict] = [
    {
        "id": "process-overview",
        "name": "Process overview",
        "description": (
            "Volume, cycle time, throughput and rework at a glance, with the process"
            " map, top variants and bottlenecks underneath."
        ),
        "category": "General",
        "widgets": [
            _kpi("kpi-cases", "Cases", "total_cases", 0),
            _kpi("kpi-median", "Median case duration", "median_case_duration", 3),
            _kpi("kpi-throughput", "Throughput", "throughput", 6),
            _kpi("kpi-rework", "Rework rate", "rework_rate", 9),
            _widget("trend-completed", "trend", "Cases completed", "trend",
                    {"metric": "cases_completed", "bucket": "auto"}, 0, 2, 8, 4),
            _widget("hist-duration", "duration_histogram", "Case duration distribution",
                    "case_duration_histogram", {"bins": 12}, 8, 2, 4, 4),
            _widget("map", "process_map", "Process map", "process_map",
                    {"max_nodes": 12, "max_edges": 20}, 0, 6, 8, 5),
            _widget("activities", "bar_chart", "Most frequent activities", "activity_frequency",
                    {"limit": 8, "by": "events"}, 8, 6, 4, 5),
            _widget("variants", "variant_list", "Top variants", "variants",
                    {"limit": 5}, 0, 11, 6, 4),
            _widget("bottlenecks", "bottleneck_table", "Bottlenecks", "bottlenecks",
                    {"limit": 8}, 6, 11, 6, 4),
        ],
    },
    {
        "id": "order-to-cash",
        "name": "Order to cash",
        "description": (
            "Order volume, order-to-cash time, late orders and the steps where"
            " orders wait or repeat."
        ),
        "category": "Sales",
        "widgets": [
            _kpi("kpi-orders", "Orders", "total_cases", 0),
            _kpi("kpi-o2c", "Median order-to-cash time", "median_case_duration", 3),
            _kpi("kpi-late", "Orders over 14 days", "sla_breach_rate", 6, sla_days=14),
            _kpi("kpi-rework", "Orders with rework", "rework_rate", 9),
            _widget("trend-completed", "trend", "Orders completed", "trend",
                    {"metric": "cases_completed", "bucket": "auto"}, 0, 2, 6, 4),
            _widget("trend-open", "trend", "Open orders", "trend",
                    {"metric": "wip", "bucket": "auto"}, 6, 2, 6, 4),
            _widget("bottlenecks", "bottleneck_table", "Where orders wait", "bottlenecks",
                    {"limit": 8}, 0, 6, 6, 4),
            _widget("rework", "rework", "Repeated steps", "rework", {"limit": 8}, 6, 6, 6, 4),
            _widget("variants", "variant_list", "Top order paths", "variants",
                    {"limit": 5}, 0, 10, 6, 4),
            _widget("slowest", "case_list", "Slowest orders", "cases",
                    {"limit": 10, "sort": "duration_desc"}, 6, 10, 6, 4),
        ],
    },
    {
        "id": "procure-to-pay",
        "name": "Procure to pay",
        "description": (
            "Purchase order cycle time, late POs, rework, workload per resource and"
            " conformance against the discovered model."
        ),
        "category": "Procurement",
        "widgets": [
            _kpi("kpi-pos", "Purchase orders", "total_cases", 0),
            _kpi("kpi-cycle", "Median PO cycle time", "median_case_duration", 3),
            _kpi("kpi-late", "POs over 30 days", "sla_breach_rate", 6, sla_days=30),
            _kpi("kpi-rework", "POs with rework", "rework_rate", 9),
            _widget("trend-cycle", "trend", "Average cycle time", "trend",
                    {"metric": "avg_cycle_time", "bucket": "auto"}, 0, 2, 8, 4),
            _widget("conformance", "conformance_gauge", "Conformance", "conformance",
                    {}, 8, 2, 4, 4),
            _widget("workload", "resource_workload", "Workload by resource", "resource_workload",
                    {"limit": 10}, 0, 6, 6, 4),
            _widget("rework", "rework", "Repeated steps", "rework", {"limit": 8}, 6, 6, 6, 4),
            _widget("bottlenecks", "bottleneck_table", "Bottlenecks", "bottlenecks",
                    {"limit": 8}, 0, 10, 6, 4),
            _widget("variants", "variant_list", "Top PO paths", "variants",
                    {"limit": 5}, 6, 10, 6, 4),
        ],
    },
    {
        "id": "itsm-incidents",
        "name": "IT incidents",
        "description": (
            "Incident volume, resolution time, SLA breaches, open backlog and"
            " workload per assignee."
        ),
        "category": "IT service management",
        "widgets": [
            _kpi("kpi-incidents", "Incidents", "total_cases", 0),
            _kpi("kpi-resolution", "Median resolution time", "median_case_duration", 3),
            _kpi("kpi-sla", "Incidents over 3 days", "sla_breach_rate", 6, sla_days=3),
            _kpi("kpi-rework", "Incidents with repeated work", "rework_rate", 9),
            _widget("trend-opened", "trend", "Incidents opened", "trend",
                    {"metric": "cases_started", "bucket": "auto"}, 0, 2, 6, 4),
            _widget("trend-open", "trend", "Open incidents", "trend",
                    {"metric": "wip", "bucket": "auto"}, 6, 2, 6, 4),
            _widget("workload", "resource_workload", "Workload by assignee", "resource_workload",
                    {"limit": 10}, 0, 6, 6, 4),
            _widget("hist-resolution", "duration_histogram", "Resolution time distribution",
                    "case_duration_histogram", {"bins": 12}, 6, 6, 6, 4),
            _widget("longest", "case_list", "Longest incidents", "cases",
                    {"limit": 10, "sort": "duration_desc"}, 0, 10, 6, 4),
            _widget("bottlenecks", "bottleneck_table", "Slowest steps", "bottlenecks",
                    {"limit": 8}, 6, 10, 6, 4),
        ],
    },
]


def list_templates() -> list[dict]:
    """All templates, as copies the caller may modify."""
    return copy.deepcopy(TEMPLATES)


def get_template(template_id: str) -> dict | None:
    for template in TEMPLATES:
        if template["id"] == template_id:
            return copy.deepcopy(template)
    return None


def instantiate_widgets(template: dict, event_log_id: str) -> list[dict]:
    """The template's widgets with fresh ids and every data widget bound to ``event_log_id``."""
    from app.services.dashboard_metrics import widget_to_request

    widgets = []
    for widget in copy.deepcopy(template["widgets"]):
        widget["id"] = f"widget-{uuid.uuid4().hex[:12]}"
        if widget_to_request(widget) is not None:
            widget["config"]["eventLogId"] = event_log_id
        widgets.append(widget)
    return widgets
