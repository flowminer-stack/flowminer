"""Alert emails go only to instance users or allowed domains (X-045)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import settings
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project


async def _alert_body(client, db_session, token, tmp_path, recipients):
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    return {"project_id": project_id, "event_log_id": log_id, "name": "SLA", "metric": "case_count",
            "condition": "gt", "threshold": 1, "notification_channel": "email",
            "email_recipients": recipients}


async def test_alerts_refuse_outside_addresses(client, db_session, make_user, tmp_path):
    _, token = await make_user()
    body = await _alert_body(client, db_session, token, tmp_path, ["victim@elsewhere.example"])
    r = await client.post("/api/v1/alerts", headers=auth_header(token), json=body)
    assert r.status_code == 422
    assert "victim@elsewhere.example" in r.json()["detail"]


async def test_alerts_accept_instance_users(client, db_session, make_user, tmp_path):
    colleague, _ = await make_user(email="Colleague.X045@example.com")
    _, token = await make_user()
    body = await _alert_body(client, db_session, token, tmp_path, [" colleague.x045@EXAMPLE.com "])
    r = await client.post("/api/v1/alerts", headers=auth_header(token), json=body)
    assert r.status_code == 201, r.text
    assert r.json()["email_recipients"] == ["colleague.x045@example.com"]

    upd = await client.put(f"/api/v1/alerts/{r.json()['id']}", headers=auth_header(token),
                           json={"email_recipients": ["someone@spam-target.example"]})
    assert upd.status_code == 422


async def test_alerts_accept_allowed_domains(client, db_session, make_user, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ALERT_EMAIL_ALLOWED_DOMAINS", "partner.example, @ops.example")
    _, token = await make_user()
    body = await _alert_body(client, db_session, token, tmp_path,
                             ["a@partner.example", "b@ops.example"])
    r = await client.post("/api/v1/alerts", headers=auth_header(token), json=body)
    assert r.status_code == 201, r.text


@pytest.mark.parametrize("bad", ["a@b.example\r\nBcc: x@y.example", "no-at-sign", "a@b@c", "a b@c.example"])
def test_malformed_addresses_are_refused(bad):
    from app.services.infra.notifier import refused_recipients

    assert refused_recipients([bad], {bad.lower()}) == [bad]


def test_notifier_drops_outside_addresses_before_sending(monkeypatch):
    """Alerts saved before the check existed, and action-rule emails, are
    filtered when they are sent."""
    from app.services.infra import notifier as notifier_mod

    sent = {}

    class FakeSMTP:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            sent["to"] = msg["To"]

    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example")
    monkeypatch.setattr(notifier_mod.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(notifier_mod, "_instance_user_emails_sync", lambda addrs: {"user@corp.example"})
    alert = SimpleNamespace(id="a1", name="n", metric="case_count", condition="gt", threshold=1,
                            email_recipients=["User@corp.example", "stranger@else.example"])
    notifier_mod.Notifier()._send_email(alert, {"triggered": True, "current_value": 2.0, "message": "m"})
    assert sent["to"] == "user@corp.example"

    sent.clear()
    alert.email_recipients = ["stranger@else.example"]
    notifier_mod.Notifier()._send_email(alert, {"triggered": True, "current_value": 2.0, "message": "m"})
    assert sent == {}, "an email went to an address outside the instance"
