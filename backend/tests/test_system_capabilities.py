"""``GET /system/capabilities`` tells the UI whether the server can send mail (U-008)."""

import pytest

from app.config import settings
from tests.conftest import auth_header


@pytest.mark.asyncio
async def test_capabilities_needs_a_signed_in_user(client):
    r = await client.get("/api/v1/system/capabilities")
    assert r.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("host", "user", "expected"),
    [
        ("", "", False),
        ("localhost", "", False),
        ("smtp.example.com", "", True),
        ("", "mailer", True),
    ],
)
async def test_capabilities_reports_email(client, make_user, monkeypatch, host, user, expected):
    monkeypatch.setattr(settings, "SMTP_HOST", host)
    monkeypatch.setattr(settings, "SMTP_USER", user)
    _user, token = await make_user()
    r = await client.get("/api/v1/system/capabilities", headers=auth_header(token))
    assert r.status_code == 200, r.text
    assert r.json() == {"email_configured": expected}
