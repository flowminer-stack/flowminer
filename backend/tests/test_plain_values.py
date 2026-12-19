"""Raw backend values turned into words at the source (UX audit P2-1).

Inbox evidence showed "case duration 20873696", initiatives showed
``invoice_before_goods_receipt_pct`` and connector tests showed
"[Errno -2] Name or service not known".
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.services.connectors import errors as E
from app.services.connectors.checks import run_checks
from app.services.connectors.errors import plain_connection_error
from app.services.humanize import format_value, metric_label, task_evidence


# ─── Metric labels ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("key, label", [
    ("invoice_before_goods_receipt_pct", "Invoices booked before goods receipt (%)"),
    ("avg_case_duration", "Average case duration"),
    ("sla_compliance", "SLA compliance"),
])
def test_known_metric_keys_have_labels(key, label):
    assert metric_label(key) == label


@pytest.mark.parametrize("key, label", [
    ("on_time_delivery_pct", "On time delivery share (%)"),
    ("avg_handover_count", "Average handover count"),
    ("first_pass_sla_rate", "First pass SLA rate"),
])
def test_unknown_metric_keys_fall_back_to_sentence_case(key, label):
    assert metric_label(key) == label


def test_empty_metric_key():
    assert metric_label(None) == ""


def test_initiative_response_carries_metric_label():
    from app.api.initiatives import _to_response

    init = SimpleNamespace(
        id=uuid.uuid4(), project_id=uuid.uuid4(), event_log_id=None, name="Fewer early invoices",
        description=None, metric="invoice_before_goods_receipt_pct", unit="%", baseline_value=12.0,
        baseline_at=None, target_value=5.0, current_value=None, last_measured_at=None,
        value_per_unit_improvement=None, estimated_annual_savings=None, status="active", scope=None,
        owner_id=None, created_at=None, updated_at=None,
    )
    out = _to_response(init)
    assert out["metric"] == "invoice_before_goods_receipt_pct"
    assert out["metric_label"] == "Invoices booked before goods receipt (%)"


@pytest.mark.parametrize(
    "metric, scope, label",
    [
        ("activity_wait", {"activity": "Approve"}, 'Average wait before "Approve"'),
        ("activity_wait", None, "Average wait before a step"),
        ("activity_rework_rate", {"activity": "Check"}, 'Rework rate of "Check"'),
        ("segment_case_duration", {"attribute": "region", "value": "EU"}, 'Average case duration where region is "EU"'),
        ("avg_duration", None, "Average case duration"),
    ],
)
def test_initiative_metric_label_names_its_subject(metric, scope, label):
    from app.api.initiatives import _metric_label

    assert _metric_label(metric, scope) == label


# ─── Task evidence ──────────────────────────────────────────────────────────


def test_durations_are_in_human_units():
    assert format_value("case_duration", 20873696) == "241.6 days"
    assert format_value("time_on_activity", 0) == "0 seconds"
    assert format_value("time_on_activity", 5400) == "1.5 hours"


def test_counts_and_text():
    assert format_value("event_count", 1234) == "1,234"
    assert format_value("current_activity", "Approve") == "Approve"


def test_task_evidence_from_a_rule_case_snapshot():
    context = {"case": {"case_id": "42", "case_duration": 20873696, "time_on_activity": 0,
                        "current_activity": "Record Goods Receipt", "event_count": 7,
                        "rework_count": None, "attrs": {"x": 1}}}
    assert task_evidence(context) == [
        {"label": "Case duration", "value": "241.6 days"},
        {"label": "Time on the current step", "value": "0 seconds"},
        {"label": "Current step", "value": "Record Goods Receipt"},
        {"label": "Events", "value": "7"},
    ]


def test_task_evidence_without_a_case():
    assert task_evidence(None) == []
    assert task_evidence({"source": "conformance_drift"}) == []


def test_task_response_includes_evidence():
    from app.api.tasks import TaskResponse

    now = datetime.now(timezone.utc)
    row = SimpleNamespace(
        id=uuid.uuid4(), project_id=uuid.uuid4(), event_log_id=None, case_id="42", title="Slow case",
        description=None, priority="medium", status="open", assignee_id=None, source_rule_id=None,
        context={"case": {"case_id": "42", "case_duration": 86400 * 3}}, created_by=None,
        created_at=now, updated_at=now, snoozed_until=None, resolved_at=None,
    )
    body = TaskResponse.model_validate(row).model_dump()
    assert body["evidence"] == [{"label": "Case duration", "value": "3.0 days"}]


async def test_default_write_back_description_formats_the_duration(monkeypatch):
    from app.services import action_engine

    rendered = []
    real = action_engine._render
    monkeypatch.setattr(action_engine, "_render", lambda t, c: rendered.append(real(t, c)) or rendered[-1])
    case = {"case_id": "C-1", "current_activity": "Approve", "case_duration": 20873696}
    action = {"type": "create_external_record", "params": {"connector_id": str(uuid.uuid4())}}
    await action_engine.dispatch_action(action, case, dry_run=True)
    description = rendered[-1]
    assert "241.6 days" in description
    assert "20873696" not in description


# ─── Connector errors ───────────────────────────────────────────────────────


@pytest.mark.parametrize("raw, plain", [
    ("[Errno -2] Name or service not known", E.DNS_MESSAGE),
    ("DNS lookup for erp.example.invalid failed: [Errno -2] Name or service not known", E.DNS_MESSAGE),
    ("Blocked: DNS lookup for x failed: [Errno -3] Temporary failure in name resolution", E.DNS_MESSAGE),
    ("[Errno 8] nodename nor servname provided, or not known", E.DNS_MESSAGE),
    ("[Errno 111] Connection refused", E.REFUSED_MESSAGE),
    ("timed out", E.TIMEOUT_MESSAGE),
    ("The request timed out", E.TIMEOUT_MESSAGE),
    ("[Errno 113] No route to host", E.UNREACHABLE_MESSAGE),
    ("[Errno 104] Connection reset by peer", E.RESET_MESSAGE),
    ("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: self-signed certificate", E.CERT_MESSAGE),
    ("[SSL: WRONG_VERSION_NUMBER] wrong version number (_ssl.c:1000)", E.SSL_MESSAGE),
    ("The server answered HTTP 401", E.AUTH_MESSAGE),
    ("The server answered HTTP 403", E.AUTH_MESSAGE),
])
def test_raw_connection_errors_become_plain(raw, plain):
    assert plain_connection_error(raw) == plain
    assert plain_connection_error(Exception(raw)) == plain


@pytest.mark.parametrize("text", [
    "The database rejected the user name or password.",
    "Host db.internal resolves to a non-public address",
    "Couldn't reach erp.example.com on port 5432.",
    "The server answered HTTP 404",
    "",
])
def test_plain_or_policy_messages_are_kept(text):
    assert plain_connection_error(text) == text


def test_raw_text_goes_to_the_log(caplog):
    with caplog.at_level("INFO", logger="app.services.connectors.errors"):
        plain_connection_error("[Errno -2] Name or service not known")
    assert "Name or service not known" in caplog.text


class _Service:
    object_field = "table"

    def __init__(self, *, reach_error=None, sign_in=None):
        self.reach_error = reach_error
        self.sign_in = sign_in or {"success": True, "message": "Signed in."}

    def validate_config(self, config, **kw):
        return config

    async def probe_reach(self, config):
        if self.reach_error:
            raise self.reach_error
        return None

    async def test_connection(self, config):
        return self.sign_in

    async def discover(self, config):
        return []

    async def preview(self, config, **kw):
        import pandas as pd
        return pd.DataFrame()


async def test_setup_check_shows_plain_dns_error():
    from app.services.infra.url_guard import UnsafeUrlError

    service = _Service(reach_error=UnsafeUrlError("DNS lookup for erp.invalid failed: [Errno -2] Name or service not known"))
    result = await run_checks(service, {})
    assert result["success"] is False
    assert result["message"] == E.DNS_MESSAGE
    assert "Errno" not in str(result)


async def test_sign_in_failure_from_dns_is_reported_as_reach_not_private():
    service = _Service(sign_in={"success": False,
                                "message": "Blocked: DNS lookup for x failed: [Errno -2] Name or service not known"})
    result = await run_checks(service, {})
    reach = next(c for c in result["checks"] if c["id"] == "reach")
    assert reach["status"] == "failed"
    assert reach["message"] == E.DNS_MESSAGE
    assert "admin" not in (reach["hint"] or "")


async def test_sign_in_401_keeps_the_credentials_hint():
    service = _Service(sign_in={"success": False, "message": "The server answered HTTP 401"})
    result = await run_checks(service, {})
    sign_in = next(c for c in result["checks"] if c["id"] == "sign_in")
    assert sign_in["message"] == E.AUTH_MESSAGE
    assert "token or password" in sign_in["hint"]
