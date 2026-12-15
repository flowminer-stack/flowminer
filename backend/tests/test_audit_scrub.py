"""The audit log must not store connector secrets (security audit X-005)."""

from app.services.infra.audit import _scrub


def test_scrub_redacts_connector_secrets_and_headers():
    body = {
        "name": "Jira",
        "config": {
            "jira_url": "https://example.atlassian.net",
            "email": "ops@example.com",
            "api_token": "secret-token",
            "credentials_json": '{"private_key": "..."}',
            "headers": {"Authorization": "Bearer abc", "X-Api-Key": "k"},
            "webhook_secret": "s",
        },
        "password": "p",
    }
    out = _scrub(body)
    config = out["config"]
    assert config["api_token"] == "<redacted>"
    assert config["credentials_json"] == "<redacted>"
    assert config["headers"] == "<redacted>"
    assert config["webhook_secret"] == "<redacted>"
    assert out["password"] == "<redacted>"
    # Non-secret values stay readable for the audit trail.
    assert config["jira_url"] == "https://example.atlassian.net"
    assert config["email"] == "ops@example.com"
    assert out["name"] == "Jira"


def test_scrub_handles_lists_and_non_string_keys():
    out = _scrub({"steps": [{"token": "t", "n": 1}], 3: "x"})
    assert out["steps"][0]["token"] == "<redacted>" and out["steps"][0]["n"] == 1
    assert out[3] == "x"
