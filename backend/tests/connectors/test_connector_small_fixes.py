"""B6 to B8 and B10: the config keys the forms send now reach the backend,
and a refused private address names the setting that opens it."""

from __future__ import annotations

import json

import httpx
import pandas as pd
import pytest
import respx

from app.services.connectors import api_connector, salesforce_connector, servicenow_connector


@pytest.fixture
def out_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(salesforce_connector, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(servicenow_connector, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(api_connector, "CONNECTOR_DIR", str(tmp_path))
    return tmp_path


# ─── Salesforce (B6) ─────────────────────────────────────────────────────────


@respx.mock
async def test_salesforce_username_password_and_sobject(out_dir):
    token = respx.post("https://acme.example.com/services/oauth2/token").mock(
        return_value=httpx.Response(200, json={"access_token": "T", "instance_url": "https://acme.example.com"}))
    query = respx.get("https://acme.example.com/services/data/v59.0/query").mock(
        return_value=httpx.Response(200, json={"records": [
            {"attributes": {}, "Id": "1", "CaseNumber": "00001", "Status": "New", "LastModifiedDate": "2026-01-01"}]}))
    cfg = {"instance_url": "https://acme.example.com", "username": "u@acme", "password": "pw",
           "security_token": "TOK", "client_id": "cid", "client_secret": "cs", "sobject": "Case"}
    conn = salesforce_connector.SalesforceConnector()
    path = await conn.fetch_data(cfg, {})
    form = dict(httpx.QueryParams(token.calls.last.request.content.decode()))
    assert form["grant_type"] == "password" and form["password"] == "pwTOK"
    soql = query.calls.last.request.url.params["q"]
    assert "FROM Case" in soql and "CaseNumber" in soql
    assert conn.get_default_column_mapping(cfg)["case_id_column"] == "CaseNumber"
    assert pd.read_parquet(path)["CaseNumber"].tolist() == ["00001"]


@respx.mock
async def test_salesforce_default_object_matches_its_default_mapping(out_dir):
    respx.get("https://acme.example.com/services/data/v59.0/query").mock(
        return_value=httpx.Response(200, json={"records": []}))
    conn = salesforce_connector.SalesforceConnector()
    await conn.fetch_data({"instance_url": "https://acme.example.com", "access_token": "T"}, {})
    soql = respx.calls.last.request.url.params["q"]
    assert "FROM Opportunity" in soql
    mapping = conn.get_default_column_mapping({})
    for col in mapping.values():
        assert col in soql


async def test_salesforce_username_without_app_says_what_is_missing():
    conn = salesforce_connector.SalesforceConnector()
    res = await conn.test_connection({"instance_url": "https://acme.example.com", "username": "u", "password": "p"})
    assert res["success"] is False and "client_id" in res["message"]


# ─── REST headers (B7) ───────────────────────────────────────────────────────


@respx.mock
@pytest.mark.parametrize("headers", [{"X-Team": "ops"}, json.dumps({"X-Team": "ops"})])
async def test_rest_headers_as_dict_or_json_string(out_dir, headers):
    route = respx.get("https://api.example.com/items").mock(
        return_value=httpx.Response(200, json=[{"id": 1, "state": "open"}]))
    await api_connector.ApiConnector().fetch_data({"url": "https://api.example.com/items", "headers": headers}, {})
    assert route.calls.last.request.headers["X-Team"] == "ops"


async def test_rest_headers_that_are_not_json_are_refused(out_dir):
    with pytest.raises(ValueError):
        api_connector._config_headers({"headers": "X-Team: ops"})


# ─── ServiceNow max_records (B8) ─────────────────────────────────────────────


@respx.mock
async def test_servicenow_accepts_max_records(out_dir):
    route = respx.get("https://sn.example.com/api/now/table/incident").mock(
        return_value=httpx.Response(200, json={"result": [{"number": "INC1"}]}))
    await servicenow_connector.ServiceNowConnector().fetch_data(
        {"instance_url": "https://sn.example.com", "username": "u", "password": "p", "max_records": 25}, {})
    assert route.calls.last.request.url.params["sysparm_limit"] == "25"


# ─── Database :since (B8) ────────────────────────────────────────────────────


def test_database_since_placeholder_binds_on_full_and_incremental_syncs():
    from datetime import datetime, timezone

    from app.services.connectors.config_schemas import DatabaseConfig
    from app.services.connectors.database_connector import _query_params, check_read_only_query

    q = "SELECT * FROM t WHERE changed_at > :since"
    assert _query_params(q, None)["since"].year == 1970
    t = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert _query_params(q, t) == {"since": t}
    assert _query_params("SELECT '10:00:sinced' AS x", None) is None
    assert ":since" in DatabaseConfig.model_fields["query"].description
    with pytest.raises(ValueError):
        check_read_only_query("UPDATE t SET a = 1")


# ─── Private address hint (B10) ──────────────────────────────────────────────


def test_private_address_refusal_names_the_allowlist(monkeypatch):
    from app.services.connectors.net_policy import ALLOWED_NETWORKS_ENV, check_host, check_url
    from app.services.infra.url_guard import UnsafeUrlError

    monkeypatch.delenv(ALLOWED_NETWORKS_ENV, raising=False)
    for call in (lambda: check_host("10.1.2.3"), lambda: check_url("http://192.168.1.5/api")):
        with pytest.raises(UnsafeUrlError) as e:
            call()
        assert ALLOWED_NETWORKS_ENV in str(e.value) and "non-public" in str(e.value)
    # The setting can't open a cloud metadata address, so no hint there.
    with pytest.raises(UnsafeUrlError) as e:
        check_host("169.254.169.254")
    assert ALLOWED_NETWORKS_ENV not in str(e.value)


# ─── Column roles ────────────────────────────────────────────────────────────


def test_roles_from_a_wide_jira_like_export():
    from app.services.connectors.column_roles import infer_column_roles

    df = pd.DataFrame({
        "Issue Key": ["A-1", "A-1", "A-2", "A-2", "A-3"],
        "Activity": ["Created", "Done", "Created", "In Progress", "Created"],
        "Timestamp": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-01", "2026-01-03", "2026-01-04"]),
        "Resource": ["ana", "ben", "ana", "cid", "ben"],
        "Story Points": [3, 3, 5, 5, 1],
    })
    roles = infer_column_roles(df)
    assert roles["case"]["column"] == "Issue Key" and roles["case"]["level"] == "high"
    assert roles["activity"]["column"] == "Activity"
    assert roles["timestamp"]["column"] == "Timestamp" and roles["timestamp"]["level"] == "high"
    assert roles["resource"]["column"] == "Resource" and roles["resource"]["level"] == "high"
    assert roles["cost"]["column"] is None and roles["cost"]["level"] == "none"


def test_roles_when_nothing_fits():
    from app.services.connectors.column_roles import infer_column_roles

    roles = infer_column_roles(pd.DataFrame({"x": [1.0, 2.0], "y": [3.0, 4.0]}))
    assert roles["timestamp"]["column"] is None
