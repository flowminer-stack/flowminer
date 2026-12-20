"""Plain labels and values for things the API used to send as raw keys.

Inbox task evidence came out as "case duration 20873696" and initiatives
showed metric keys like ``invoice_before_goods_receipt_pct``. These helpers
turn them into words at the source, so every client shows the same text.
"""

from __future__ import annotations

import math
import re

from app.services.blueprint import fmt_duration

# One table for metric names. Unknown keys fall back to ``_sentence``.
METRIC_LABELS: dict[str, str] = {
    "avg_case_duration": "Average case duration",
    "avg_case_duration_seconds": "Average case duration",
    "median_case_duration": "Median case duration",
    "case_duration": "Case duration",
    "avg_duration": "Average case duration",
    "segment_case_duration": "Average case duration for a group of cases",
    "activity_wait": "Average wait before a step",
    "activity_rework_rate": "Rework rate of one step",
    "avg_cycle_time": "Average cycle time",
    "avg_waiting_time": "Average waiting time",
    "time_on_activity": "Time on the current step",
    "case_count": "Number of cases",
    "cases_completed": "Cases completed",
    "cases_started": "Cases started",
    "throughput": "Throughput",
    "fitness": "Conformance fitness",
    "conformance_fitness": "Conformance fitness",
    "conformance_rate": "Conformance rate",
    "rework_rate": "Rework rate",
    "rework_count": "Repeated steps",
    "sla_compliance": "SLA compliance",
    "cost_per_case": "Cost per case",
    "total_case_cost": "Total case cost",
    "variant_count": "Number of variants",
    "wip": "Work in progress",
    "events": "Events",
    "event_count": "Events",
    "current_activity": "Current step",
    "invoice_before_goods_receipt_pct": "Invoices booked before goods receipt (%)",
    "late_shipment_pct": "Late shipments (%)",
    "triage_to_antibiotics_hours": "Triage to antibiotics (hours)",
}

# Words that read better spelled out or in capitals.
_WORDS = {
    "avg": "average",
    "num": "number",
    "qty": "quantity",
    "pct": "share (%)",
    "sla": "SLA",
    "kpi": "KPI",
    "id": "ID",
    "po": "PO",
    "wip": "work in progress",
}

# Keys whose values are seconds.
_DURATION_KEY = re.compile(r"(duration|_time|time_on|wait|_seconds|_secs)$|^time_", re.I)


def _sentence(key: str) -> str:
    words = [w for w in re.split(r"[_\s]+", str(key).strip()) if w]
    if not words:
        return str(key)
    out = [_WORDS.get(w.lower(), w.lower()) for w in words]
    text = " ".join(out)
    return text[:1].upper() + text[1:]


# Conformance deviation types. The deviations table showed raw keys like
# ``unexpected_activity``.
DEVIATION_LABELS: dict[str, str] = {
    "unexpected_activity": "Step not in the model",
    "missing_activity": "Step skipped",
    "wrong_order": "Steps out of order",
    "extra_activity": "Extra step",
    "unsupported_variant": "Path the model does not allow",
    "footprint_violation": "Hand-off the model does not allow",
    "unexpected_start": "Starts at an unusual step",
    "unexpected_end": "Ends at an unusual step",
    "missing": "Step skipped",
    "unexpected": "Step not in the model",
}


def deviation_label(key: str | None) -> str:
    """"Step not in the model" for ``unexpected_activity``."""
    if not key:
        return "Deviation"
    return DEVIATION_LABELS.get(key) or _sentence(key)


def metric_label(key: str | None) -> str:
    """A readable name for a metric key. ``late_shipment_pct`` is in the
    table; an unknown ``on_time_delivery_pct`` becomes "On time delivery
    share (%)"."""
    if not key:
        return ""
    return METRIC_LABELS.get(key) or _sentence(key)


def is_duration_key(key: str) -> bool:
    return bool(_DURATION_KEY.search(str(key)))


def format_value(key: str, value) -> str:
    """A case attribute value for people: seconds become "241.6 days",
    counts get thousands separators, the rest is the value as text."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)) and not (isinstance(value, float) and not math.isfinite(value)):
        if is_duration_key(key):
            return fmt_duration(float(value))
        if float(value).is_integer():
            return f"{int(value):,}"
        return f"{value:,.2f}"
    return str(value)


def task_evidence(context: dict | None, limit: int = 5) -> list[dict]:
    """``[{"label", "value"}]`` for the case snapshot an action rule stored
    on a task (``context["case"]``). The case id is left out because the
    task carries it, and so are empty and nested values."""
    case = (context or {}).get("case") if isinstance(context, dict) else None
    if not isinstance(case, dict):
        return []
    out = []
    for key, value in case.items():
        if key == "case_id" or value is None or isinstance(value, (dict, list, tuple)):
            continue
        if isinstance(value, str) and not value.strip():
            continue
        out.append({"label": metric_label(key), "value": format_value(key, value)})
        if len(out) >= limit:
            break
    return out
