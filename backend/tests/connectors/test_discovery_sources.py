"""Process discovery on APIs that answer with records, and on systems whose
events are known."""

import json
import re

import httpx
import pandas as pd
import pytest
import respx

from app.services.connectors.coupa_connector import CoupaConnector
from app.services.connectors.jira_connector import JiraConnector
from app.services.connectors.odoo_connector import _history_sql
from app.services.connectors.record_source import RecordSource, split_records
from app.services.connectors.sap_connector import SAPConnector, _plain_value, read_metadata
from app.services.connectors.servicenow_connector import ServiceNowConnector
from app.services.process_finder.extract import build_from
from app.services.process_finder.plan import Plan
from app.services.process_finder.source import ConnectorSource
from app.services.process_finder.trial import try_plan

COUPA = {"instance_url": "https://coupa.test", "api_key": "k"}
NOW = {"instance_url": "https://now.test", "username": "u", "password": "p"}


def test_nested_records_become_linked_tables():
    tables, links = split_records("orders", [
        {"id": 1, "supplier": {"name": "A", "address": {"city": "Wien"}}, "approvals": [{"at": "2026-01-01"}, {"at": "2026-01-02"}], "tags": ["x"]},
        {"id": 2, "supplier": None, "approvals": [], "links": [{"href": "/1"}]},
    ])
    assert tables["orders"]["supplier.address.city"][0] == "Wien" and "links" not in tables["orders"]
    assert tables["orders_approvals"].to_dict("list") == {"parent_id": [1, 1], "at": ["2026-01-01", "2026-01-02"]}
    assert links["orders_approvals"] == {"column": "parent_id", "ref_table": "orders", "ref_column": "id"}
    assert json.loads(tables["orders"]["tags"][0]) == ["x"]


def test_records_without_a_key_keep_their_lists_as_text():
    tables, _ = split_records("rows", [{"a": 1, "l": [{"b": 1}]}, {"a": 1, "l": [{"b": 2}]}])
    assert list(tables) == ["rows"]


def _coupa(filters: bool):
    """300 orders, and an invoice for each with the numbers the other way."""
    orders = [{"id": i, "created-at": f"2026-01-01T{i % 24:02}:00:00Z", "approvals": [
        {"id": 5000 + i, "status": "approved", "approval-date": f"2026-01-02T{i % 24:02}:00:00Z"}]} for i in range(1, 3001)]
    invoices = [{"id": 9000 + i, "order": {"id": 3001 - i}, "invoice-date": "2026-02-01T00:00:00Z"} for i in range(1, 3001)]

    def answer(request):
        kind, q = request.url.path.rsplit("/", 1)[-1], request.url.params
        rows = {"purchase_orders": orders, "invoices": invoices}.get(kind)
        if rows is None:
            return httpx.Response(403)
        for key, value in q.items():
            if key.endswith("[in]") and filters:
                wanted = set(value.split(","))
                rows = [r for r in rows if str(r["id"] if key == "id[in]" else r["order"]["id"]) in wanted]
        at = int(q["offset"])
        return httpx.Response(200, json=rows[at : at + min(50, int(q["limit"]))])

    return answer


PLAN = Plan.model_validate({"name": "Orders", "tables": [
    {"table": "purchase_orders", "case_id_column": "id", "events": [{"name": "Create order", "time_column": "created-at"}]},
    {"table": "purchase_orders_approvals", "case_id_column": "parent_id", "events": [{"name_column": "status", "time_column": "approval-date"}]},
    {"table": "invoices", "case_id_column": "order.id", "events": [{"name": "Create invoice", "time_column": "invoice-date"}]}]})


@respx.mock
async def test_a_plan_over_an_api(upload_dir):
    calls = respx.get(url__startswith="https://coupa.test/api/").mock(side_effect=_coupa(True))
    source = ConnectorSource(CoupaConnector(), COUPA)
    names = [t["name"] for t in await source.tables()]
    assert names == ["purchase_orders", "purchase_orders_approvals", "invoices"]  # what may not be read is left out
    report = await try_plan(source, PLAN)
    assert report["cases_found"] == 60 and report["events"] == 180 and not report["warnings"]
    assert calls.call_count < 60  # looked up, not read whole
    built = await build_from(source, PLAN, str(upload_dir / "log.csv"))
    assert (built["total_events"], built["total_cases"]) == (9000, 3000)


@respx.mock
async def test_an_ignored_filter_is_noticed(upload_dir):
    respx.get(url__startswith="https://coupa.test/api/").mock(side_effect=_coupa(False))
    coupa = CoupaConnector()
    source = ConnectorSource(coupa, COUPA)
    found = await source.lookup("invoices", "order.id", [2990, 1500])
    assert sorted(found["order.id"]) == [1500, 2990]
    assert ("invoices", "order.id") in coupa._no_filter


async def test_nothing_readable_says_why():
    with respx.mock:
        respx.get(url__startswith="https://coupa.test/").mock(return_value=httpx.Response(401))
        with pytest.raises(ConnectionError):
            await ConnectorSource(CoupaConnector(), COUPA).tables()


# ── ServiceNow ──────────────────────────────────────────────────────────────

def _now(request):
    path, q = request.url.path.removeprefix("/api/now/"), request.url.params
    query = q.get("sysparm_query", "")
    wanted = re.search(r"(\w+?)IN([^\^]+)", query)
    ids = set(wanted[2].split(",")) if wanted else None
    cell = lambda v, d=None, **more: {"value": v, "display_value": d or v, **more}  # noqa: E731
    if path == "table/sys_db_object":
        return httpx.Response(403)
    if path.startswith("stats/"):
        n = {"stats/incident": 40, "stats/sys_audit": 80 if "tablename=incident" in query else 0}.get(path)
        return httpx.Response(200, json={"result": {"stats": {"count": str(n)}}}) if n is not None else httpx.Response(403)
    if path == "table/sys_choice":
        return httpx.Response(200, json={"result": [
            {"name": "incident", "element": "state", "value": "2", "label": "In Progress"},
            {"name": "task", "element": "state", "value": "2", "label": "Work in Progress"},
            {"name": "task", "element": "state", "value": "7", "label": "Closed"}]})
    if path == "table/incident":
        rows = [{"sys_id": cell(f"id{i}"), "number": cell(f"INC{i}"), "state": cell("7", "Closed"),
                 "opened_at": cell(f"2026-01-01 {i % 24:02}:00:00", "01/01/2026 9:00 AM"),
                 "assigned_to": cell("u1", "Eva Horvat", link="https://now.test/api/now/table/sys_user/u1"),
                 "company": cell("", "")} for i in range(40)]
        rows = [r for r in rows if ids is None or r[wanted[1]]["value"] in ids]
    else:
        assert path == "table/sys_audit" and query.startswith("tablename=incident")
        rows = [{"documentkey": f"id{i // 2}", "fieldname": "state", "oldvalue": "1", "newvalue": "27"[i % 2],
                 "sys_created_on": f"2026-01-0{2 + i % 2} 10:00:00", "user": "eva"} for i in range(80)]
        rows = [r for r in rows if ids is None or r[wanted[1]] in ids]
    at = int(q["sysparm_offset"])
    return httpx.Response(200, json={"result": rows[at : at + int(q["sysparm_limit"])]})


@respx.mock
async def test_servicenow_history_with_readable_states(upload_dir):
    respx.get(url__startswith="https://now.test/").mock(side_effect=_now)
    source = ConnectorSource(ServiceNowConnector(), NOW)
    assert [t["name"] for t in await source.tables()] == ["incident", "incident_history"]
    row = (await source.sample("incident")).iloc[0]
    assert row["opened_at"] == "2026-01-01 00:00:00"  # not in the account's format
    assert (row["state"], row["assigned_to"], row["assigned_to_full_name"]) == ("Closed", "u1", "Eva Horvat")
    plan = Plan.model_validate({"name": "Incidents", "tables": [
        {"table": "incident_history", "case_id_column": "incident.number",
         "joins": [{"table": "incident", "left_on": "documentkey", "right_on": "sys_id"}],
         "events": [{"name_column": "newvalue", "time_column": "sys_created_on", "where_column": "fieldname", "where_values": ["state"]}]},
        {"table": "incident", "case_id_column": "number", "events": [{"name": "Open incident", "time_column": "opened_at"}]}]})
    report = await try_plan(source, plan)
    assert [s["step"] for s in report["steps"]] == ["Open incident", "In Progress", "Closed"]
    built = await build_from(source, plan, str(upload_dir / "log.csv"))
    assert (built["total_events"], built["total_cases"]) == (120, 40)


@respx.mock
async def test_servicenow_ids_cannot_change_the_query():
    route = respx.get("https://now.test/api/now/table/incident").mock(return_value=httpx.Response(200, json={"result": []}))
    await ServiceNowConnector().read_records(NOW, "incident", limit=5, where=("number", ["INC1", "x^ORnumberISNOTEMPTY"]))
    assert route.calls[0].request.url.params["sysparm_query"].startswith("numberININC1^ORDERBY")


# ── SAP ─────────────────────────────────────────────────────────────────────

METADATA = b"""<edmx:Edmx xmlns:edmx="e" xmlns:sap="http://sap"><Schema xmlns="s">
<EntityType Name="Order"><Property Name="Vbeln" Type="Edm.String" sap:label="Order"/><Property Name="Erdat" Type="Edm.DateTime"/></EntityType>
<EntityType Name="Item"><Property Name="Vbeln" Type="Edm.String"/><Property Name="Posnr" Type="Edm.Int32"/></EntityType>
<Association Name="a"><End Type="N.Order" Role="o"/><End Type="N.Item" Role="i"/><ReferentialConstraint>
<Principal Role="o"><PropertyRef Name="Vbeln"/></Principal><Dependent Role="i"><PropertyRef Name="Vbeln"/></Dependent></ReferentialConstraint></Association>
<EntityContainer><EntitySet Name="Orders" EntityType="N.Order"/><EntitySet Name="Items" EntityType="N.Item"/></EntityContainer></Schema></edmx:Edmx>"""


def test_sap_metadata_gives_tables_labels_and_links():
    orders, items = read_metadata(METADATA)
    assert orders["columns"][0] == {"name": "Vbeln", "type": "Edm.String", "label": "Order"}
    assert items["foreign_keys"] == [{"column": "Vbeln", "ref_table": "Orders", "ref_column": "Vbeln"}]


def test_sap_dates():
    assert _plain_value("/Date(1767225600000)/") == "2026-01-01 00:00:00"
    assert _plain_value("PT08H30M05S") == "08:30:05" and _plain_value("PTA") == "PTA"


@respx.mock
async def test_sap_never_sends_the_password_elsewhere():
    base = "https://sap.test/svc"
    respx.get(f"{base}/$metadata").mock(return_value=httpx.Response(200, content=METADATA))
    respx.get(url__regex=rf"{re.escape(base)}/\w+/\$count").mock(return_value=httpx.Response(404))
    respx.get(f"{base}/Orders").mock(return_value=httpx.Response(200, json={"d": {"results": [{"Vbeln": "1"}], "__next": "https://evil.test/x"}}))
    with pytest.raises(ValueError, match="another server"):
        await SAPConnector().read_records({"base_url": base, "username": "u", "password": "p"}, "Orders")


@pytest.mark.parametrize("mode", ["odata", "change_documents"])
@respx.mock
async def test_sap_passes_the_checks_without_a_chosen_table(mode, upload_dir):
    """The form's own default used to fail with "Unknown SAP mode"."""
    from app.services.connectors.checks import run_checks

    base = "https://sap.test/svc"
    respx.get(f"{base}/$metadata").mock(return_value=httpx.Response(200, content=METADATA))
    respx.get(url__startswith=f"{base}/").mock(return_value=httpx.Response(200, json={"d": {"results": []}}))
    respx.get(f"{base}/Orders").mock(return_value=httpx.Response(200, json={"d": {"results": [{"Vbeln": "1"}]}}))
    result = await run_checks(SAPConnector(), {"mode": mode, "base_url": base, "username": "u", "password": "p"})
    by_id = {c["id"]: c for c in result["checks"]}
    assert by_id["sign_in"]["status"] == by_id["read"]["status"] == "passed", result
    if mode == "odata":
        assert result["success"], result


# ── The other APIs ──────────────────────────────────────────────────────────

ROWS = [{"id": i, "status": {"name": "open"}, "createdOn": f"2026-01-{1 + i % 28:02}T08:00:00Z"} for i in range(1, 251)]


def _page(q, size="limit", start="offset"):
    at = int(q.get(start) or 0)
    return ROWS[at : at + int(q[size])], at + int(q[size])


def _workday(request):
    if request.method == "POST":
        return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
    if not request.url.path.endswith("/recruiting/v1/jobRequisitions"):
        return httpx.Response(403)
    return httpx.Response(200, json={"data": _page(request.url.params)[0], "total": len(ROWS)})


def _ariba(request):
    if request.method == "POST":
        return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
    if not request.url.path.endswith("/InvoiceHeader"):
        return httpx.Response(403)
    q = request.url.params
    rows, after = _page(q, start="pageToken")
    return httpx.Response(200, json={"Records": rows, **({"PageToken": str(after)} if after < len(ROWS) else {})})


def _oracle(request):
    if not request.url.path.endswith("/invoices"):
        return httpx.Response(404)
    q = request.url.params
    if "q" in q:
        assert request.headers["REST-Framework-Version"] == "2"
        wanted = {int(v) for v in re.search(r"id in \((.+)\)", q["q"])[1].split(",")}
        return httpx.Response(200, json={"items": [r for r in ROWS if r["id"] in wanted], "hasMore": False})
    rows, after = _page(q)
    return httpx.Response(200, json={"items": rows, "hasMore": after < len(ROWS)})


def _plain(request):
    return httpx.Response(200, json={"data": ROWS})


LOGIN = {"client_id": "c", "client_secret": "s"}


@pytest.mark.parametrize("kind,config,answer,table", [
    ("workday", {"base_url": "https://x.test", "tenant": "t", **LOGIN}, _workday, "jobRequisitions"),
    ("ariba", {"base_url": "https://x.test", "realm": "r", "api_key": "k", **LOGIN}, _ariba, "InvoiceHeader"),
    ("oracle_fusion", {"base_url": "https://x.test", "username": "u", "password": "p"}, _oracle, "invoices"),
    ("api_endpoint", {"url": "https://x.test/v1/orders", "data_path": "data"}, _plain, "orders"),
])
@respx.mock
async def test_find_try_and_build(kind, config, answer, table, upload_dir):
    from app.services.connectors.base import _REGISTRY

    respx.route(url__startswith="https://x.test/").mock(side_effect=answer)
    source = ConnectorSource(_REGISTRY[kind](), config)
    assert [t["name"] for t in await source.tables()] == [table]
    assert sorted((await source.lookup(table, "id", [3, 240]))["id"]) == [3, 240]
    plan = Plan.model_validate({"name": "x", "tables": [{"table": table, "case_id_column": "id", "events": [
        {"name_column": "status.name", "time_column": "createdOn"}]}]})
    report = await try_plan(source, plan)
    assert report["cases_found"] == 60 and [s["step"] for s in report["steps"]] == ["open"]
    # A sync starts with a connector that has not listed anything yet.
    built = await build_from(ConnectorSource(_REGISTRY[kind](), config), plan, str(upload_dir / "log.csv"))
    assert (built["total_events"], built["total_cases"]) == (250, 250)


# ── Systems with known events ───────────────────────────────────────────────

def _issue(i, changes=1):
    when = f"2026-01-01T{i % 24:02}:00:00.000+0000"
    return {"id": str(i), "key": f"P-{i}", "fields": {"created": when, "issuetype": {"name": "Bug"}, "creator": {"displayName": "Eva"}},
            "changelog": {"total": changes, "histories": [{"created": "2026-01-02T00:00:00.000+0000", "author": {"displayName": "Eva"},
                                                           "items": [{"field": "status", "toString": "Done"}]}]}}


JIRA = {"url": "https://jira.test", "email": "e", "api_token": "t", "project_key": "P"}


@respx.mock
async def test_jira_needs_no_search(upload_dir):
    def search(request):
        page = int(request.url.params.get("nextPageToken", 0))
        size = int(request.url.params["maxResults"])
        issues = [_issue(i) for i in range(1, 121)][page : page + size]
        return httpx.Response(200, json={"issues": issues, **({"nextPageToken": str(page + size)} if page + size < 120 else {})})

    respx.get("https://jira.test/rest/api/3/search/jql").mock(side_effect=search)
    jira = JiraConnector()
    source = ConnectorSource(jira, JIRA)
    plan = Plan.model_validate(jira.ready_plan(JIRA))
    report = await try_plan(source, plan)
    assert plan.case_label == "issue" and [s["step"] for s in report["steps"]] == ["Created", "Done"]
    built = await build_from(source, plan, str(upload_dir / "log.csv"))
    assert (built["total_events"], built["total_cases"]) == (240, 120)


@respx.mock
async def test_jira_on_your_own_server_and_long_histories(upload_dir):
    respx.get("https://jira.test/rest/api/3/search/jql").mock(return_value=httpx.Response(404))
    respx.get("https://jira.test/rest/api/2/search").mock(return_value=httpx.Response(200, json={"issues": [_issue(1, changes=3)], "total": 1}))
    respx.get("https://jira.test/rest/api/3/issue/1/changelog").mock(return_value=httpx.Response(200, json={
        "total": 3, "values": _issue(1)["changelog"]["histories"] * 3}))
    df = pd.read_csv(await JiraConnector().fetch_data(JIRA, {}))
    assert list(df["Activity"]) == ["Created", "Done", "Done", "Done"]


def test_odoo_history_for_old_and_new_tables():
    old = _history_sql({"field", "field_desc", "old_value_char", "new_value_char"})
    new = _history_sql({"field_id", "field_info", "old_value_char", "new_value_char"})
    assert "v.field_desc" in old and "ir_model_fields" not in old
    assert "f.id = v.field_id" in new


def test_every_connector_can_be_searched():
    import app.services.connectors  # noqa: F401
    from app.services.connectors.base import _REGISTRY

    assert not [k for k, c in _REGISTRY.items() if not c.supports_discovery]
    assert {k for k, c in _REGISTRY.items() if c.known_plan} == {"jira", "github", "zendesk", "shopify"}
    assert all(callable(c.lookup) for c in _REGISTRY.values()) and RecordSource
