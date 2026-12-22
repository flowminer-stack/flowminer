"""The discovery agent: its tools, the trial of a plan, runs and the build."""

import asyncio
import json
import sqlite3
import uuid

import pandas as pd
import pytest

from app.config import settings
from app.services.ai import llm
from app.services.process_finder import agent as agent_module
from app.services.process_finder.agent import HIDDEN, DiscoveryFailed, Toolbox, discover
from app.services.process_finder.extract import build_from, extract_log
from app.services.process_finder.plan import Plan
from app.services.process_finder.source import ConnectorSource, StagedSource, staging_dir
from app.services.process_finder.trial import try_plan

ORDERS = 30


@pytest.fixture
def shop(tmp_path, monkeypatch):
    """Orders with a history of codes, a table that explains them, shipments
    that know the order only through the delivery, and invoices with lists."""
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    path = f"{staging_dir()}/shop.sqlite"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_email TEXT, created_at TEXT, due_date TEXT);
        CREATE TABLE order_history (id INTEGER, order_id INTEGER REFERENCES orders(id), field TEXT, code TEXT, at TEXT, who TEXT);
        CREATE TABLE codes (code TEXT, meaning TEXT);
        CREATE TABLE deliveries (delivery_id TEXT, order_id INTEGER REFERENCES orders(id));
        CREATE TABLE shipments (shipment TEXT, delivery_id TEXT, shipped_at TEXT);
        CREATE TABLE invoices (invoice TEXT, refs TEXT, invoiced_at TEXT);
        CREATE TABLE unused (id INTEGER);
    """)
    con.executemany("INSERT INTO codes VALUES (?,?)", [("A1", "Approve order"), ("A2", "Pick goods")])
    for i in range(1, ORDERS + 1):
        day = f"2024-01-{i:02d}"
        con.execute("INSERT INTO orders VALUES (?,?,?,?)", (i, f"p{i}@example.com", f"{day} 08:00:00", "2099-01-01"))
        con.execute("INSERT INTO order_history VALUES (?,?,'status','A1',?,'eva')", (i, i, f"{day} 09:00:00"))
        con.execute("INSERT INTO order_history VALUES (?,?,'status','A2',?,'jan')", (i, i, f"{day} 10:00:00"))
        con.execute("INSERT INTO order_history VALUES (?,?,'note','hello',?,'jan')", (i, i, f"{day} 10:30:00"))
        con.execute("INSERT INTO deliveries VALUES (?,?)", (f"D{i}", i))
        con.execute("INSERT INTO shipments VALUES (?,?,?)", (f"S{i}", f"D{i}", f"{day} 11:00:00"))
        con.execute("INSERT INTO invoices VALUES (?,?,?)", (f"I{i}", json.dumps([f"SO-{i}", f"INV-{i}"]), f"{day} 12:00:00"))
    con.commit()
    con.close()
    return path


def source():
    return StagedSource([{"path": "shop.sqlite", "name": "shop.sqlite"}])


HISTORY = {
    "table": "order_history", "case_id_column": "order_id", "resource_column": "who",
    "joins": [{"table": "codes", "left_on": "code", "right_on": "code"}],
    "events": [{"name_column": "codes.meaning", "time_column": "at", "where_column": "field", "where_values": ["status"]}],
}
SHIPMENTS = {
    "table": "shipments", "case_id_column": "deliveries.order_id",
    "joins": [{"table": "deliveries", "left_on": "delivery_id", "right_on": "delivery_id"}],
    "events": [{"name": "Ship goods", "time_column": "shipped_at"}],
}


def plan(*tables, **more):
    return Plan.model_validate({"name": "Orders", "case_label": "order", "tables": list(tables), **more})


def run(coro):
    return asyncio.run(coro)


def test_a_trial_follows_whole_cases_through_every_table(shop):
    report = run(try_plan(source(), plan(HISTORY, SHIPMENTS, labels={"Ship goods": "Send"})))
    assert [(s["step"], s["label"]) for s in report["steps"]] == [
        ("Approve order", "Approve order"), ("Pick goods", "Pick goods"), ("Ship goods", "Send")]
    assert report["cases_found"] == report["cases_tried"] == ORDERS
    assert [t["cases_found"] for t in report["tables"]] == [ORDERS, ORDERS]
    first = report["examples"][0]["events"]
    assert [e["resource"] for e in first] == ["eva", "jan", None]
    assert report["warnings"] == []


def test_the_full_log_is_what_the_trial_promised(shop, tmp_path):
    out = str(tmp_path / "log.csv")
    built = run(build_from(source(), plan(HISTORY, SHIPMENTS, labels={"Ship goods": "Send"}, hidden_steps=["Pick goods"]), out))
    assert (built["total_events"], built["total_cases"]) == (2 * ORDERS, ORDERS)
    assert set(pd.read_csv(out)["activity"]) == {"Approve order", "Send"}
    import os
    assert os.listdir(staging_dir()) == ["shop.sqlite"]  # nothing left behind


@pytest.mark.parametrize("change, says", [
    ({"table": "order_histori"}, "no table 'order_histori'"),
    ({"case_id_column": "orderid"}, "no column 'orderid' in order_history"),
    ({"events": [{"time_column": "at"}]}, "needs a name"),
    ({"joins": [{"table": "codes", "left_on": ["code", "id"], "right_on": "code"}]}, "same number of columns"),
])
def test_a_wrong_plan_says_what_is_wrong(shop, change, says):
    with pytest.raises(ValueError, match=says):
        run(try_plan(source(), plan({**HISTORY, **change})))


def test_warnings(shop):
    planned = {"table": "orders", "case_id_column": "id", "events": [{"name": "Due", "time_column": "due_date"}]}
    text = " ".join(run(try_plan(source(), plan(planned)))["warnings"])
    assert "future" in text and "single step" in text and "no time of day" in text


def test_personal_values_never_reach_the_model(shop):
    for share in (True, False):
        box = Toolbox(source(), share_values=share)
        answers = [run(box.call(*c)) for c in (
            ("list_tables", {}), ("describe_table", {"table": "orders"}),
            ("column_values", {"table": "orders", "column": "customer_email"}),
            ("find_rows", {"table": "orders", "column": "id", "value": "3"}),
            ("try_plan", {"plan": plan(HISTORY).model_dump()}))]
        assert "@example.com" not in json.dumps(answers)
        assert ("Approve order" in json.dumps(answers)) is share
    assert HIDDEN in json.dumps(answers)


def test_check_link_and_tables(shop):
    box = Toolbox(source())
    tables = run(box.call("list_tables", {}))
    assert tables["empty"] == 1 and "unused" not in [t["name"] for t in tables["tables"]]
    assert run(box.call("list_tables", {"search": "order"}))["note"]  # it has seen them all
    link = {"table": "shipments", "column": "delivery_id", "other_table": "deliveries", "other_column": "delivery_id"}
    assert run(box.call("check_link", link))["share"] == 1
    assert run(box.call("check_link", {**link, "other_table": "invoices", "other_column": "invoice"}))["share"] == 0
    assert "no table" in run(box.call("describe_table", {"table": "users; DROP TABLE orders"}))["error"]


def test_hints_point_at_what_is_missing(shop):
    codes = {**HISTORY, "joins": [], "events": [{"name_column": "code", "time_column": "at"}]}
    hints = " ".join(run(Toolbox(source()).call("try_plan", {"plan": plan(codes).model_dump()}))["hints"])
    assert "look like codes" in hints and "codes (code, meaning)" in hints
    vague = {**HISTORY, "joins": [], "events": [{"name": "Change", "time_column": "at"}]}
    hints = " ".join(run(Toolbox(source()).call("try_plan", {"plan": plan(vague).model_dump()}))["hints"])
    assert "3 times per case" in hints and "field" in hints


@pytest.fixture
def model(monkeypatch):
    """A model that makes the given calls, one after another."""
    def script(*calls):
        def loop(system, user, tools, *, tool_runner, **_):
            loop.user, loop.answers = user, []
            for name, args in calls:
                loop.answers.append(tool_runner(name, args))
            return {"text": "done"}
        monkeypatch.setattr(agent_module.llm, "call_with_tools", loop)
        monkeypatch.setattr(agent_module.llm, "is_llm_configured", lambda: True)
        return loop
    return script


def test_a_submission_that_skips_a_table_is_sent_back_once(shop, model):
    history_only = {"plan": plan({**HISTORY, "joins": [], "events": [{"name_column": "code", "time_column": "at"}]}).model_dump()}
    loop = model(("submit", history_only), ("submit", history_only), ("list_tables", {}))
    proposal, report = run(discover(Toolbox(source())))
    assert "Not shown to the user yet" in loop.answers[0]["error"]
    assert len(loop.answers) == 1  # the second one ended the loop
    assert report["cases_found"] == ORDERS and proposal.plan.name == "Orders"


def test_the_last_working_plan_counts_when_it_never_submits(shop, model):
    model(("try_plan", {"plan": plan(HISTORY).model_dump()}))
    assert run(discover(Toolbox(source())))[0].plan.tables[0].table == "order_history"
    model(("list_tables", {}))
    with pytest.raises(DiscoveryFailed, match="found no process"):
        run(discover(Toolbox(source())))


def test_no_model_is_a_clear_message(shop, monkeypatch):
    monkeypatch.setattr(agent_module.llm, "is_llm_configured", lambda: False)
    with pytest.raises(DiscoveryFailed, match="No AI model"):
        run(discover(Toolbox(source())))


# ── A connected system ──────────────────────────────────────────────────────


@pytest.fixture
def database(shop, monkeypatch):
    from sqlalchemy import create_engine

    from app.services.connectors import database_connector as module

    async def engine(config):
        return create_engine(f"sqlite:///{shop}")

    monkeypatch.setattr(module, "checked_engine", engine)
    monkeypatch.setattr(module, "UPLOAD_DIR", settings.UPLOAD_DIR)
    return module.DatabaseConnector()


def test_a_database_connection_gives_the_same_log(database):
    src = ConnectorSource(database, {})
    keys = {t["name"]: t["foreign_keys"] for t in run(src.tables())}
    assert keys["deliveries"] == [{"column": "order_id", "ref_table": "orders", "ref_column": "id"}]
    p = plan(HISTORY, SHIPMENTS)
    assert run(try_plan(src, p))["cases_found"] == ORDERS
    log = pd.read_csv(run(extract_log({}, database, p.model_dump())))
    assert (len(log), log["case_id"].nunique()) == (3 * ORDERS, ORDERS)


def test_a_database_connection_reads_id_lists(database):
    p = plan({"table": "invoices", "case_id_column": "refs: SO", "events": [{"name": "Invoice", "time_column": "invoiced_at"}]})
    src = ConnectorSource(database, {})
    # SO-1 is also inside SO-10.
    assert run(src.lookup("invoices", "refs: SO", ["SO-1"]))["invoice"].tolist() == ["I1"]
    assert run(try_plan(src, p))["cases_found"] == 25
    link = {"table": "invoices", "column": "refs: SO", "other_table": "invoices", "other_column": "refs: SO"}
    assert run(Toolbox(src).call("check_link", link))["share"] == 1
    assert len(pd.read_csv(run(extract_log({}, database, p.model_dump())))) == ORDERS


def test_ids_are_compared_in_the_type_of_the_other_table():
    from app.services.connectors.database_connector import _as_type

    assert _as_type([1, 2], "VARCHAR(10)") == ["1", "2"]
    assert _as_type(["1", "x"], "BIGINT") == [1]


def test_salesforce(monkeypatch, tmp_path):
    import httpx

    from app.services.connectors import salesforce_connector as module

    asked = []
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(module, "UPLOAD_DIR", str(tmp_path))
    history = [{"attributes": {}, "Id": f"h{i}", "OpportunityId": f"o{i % 3}", "StageName": s, "CreatedDate": f"2024-01-0{i + 1}T08:00:00.000+0000"}
               for i, s in enumerate(["New", "New", "New", "Quote", "Quote", "Won"])]

    def answer(request):
        path, q = request.url.path, request.url.params.get("q", "")
        if path.endswith("/sobjects"):
            names = ["OpportunityHistory", "OpportunityShare", "Opportunity"]
            return httpx.Response(200, json={"sobjects": [{"name": n, "label": n, "queryable": True} for n in names]})
        if path.endswith("/recordCount"):
            return httpx.Response(200, json={"sObjects": [{"name": "OpportunityHistory", "count": 6}]})
        if path.endswith("/describe"):
            return httpx.Response(200, json={"fields": [
                {"name": "Id", "type": "id"}, {"name": "OpportunityId", "type": "reference", "referenceTo": ["Opportunity"]},
                {"name": "StageName", "type": "picklist"}, {"name": "CreatedDate", "type": "datetime"}, {"name": "Where", "type": "address"}]})
        asked.append(q)
        rows = [r for r in history if " IN " not in q or f"'{r['OpportunityId']}'" in q]
        wanted = q.split("SELECT ")[1].split(" FROM")[0].split(", ")
        return httpx.Response(200, json={"records": [{k: r[k] for k in wanted} for r in rows]})

    monkeypatch.setattr(module, "guarded_client", lambda **k: httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    config = {"instance_url": "https://x.my.salesforce.com", "access_token": "t"}
    src = ConnectorSource(module.SalesforceConnector(), config)
    assert [t["name"] for t in run(src.tables())] == ["OpportunityHistory", "Opportunity"]
    box = Toolbox(src)
    described = run(box.call("describe_table", {"table": "OpportunityHistory"}))["columns"]
    assert described[2] == {**described[2], "name": "OpportunityId", "links_to": "Opportunity"} and len(described) == 4
    p = plan({"table": "OpportunityHistory", "case_id_column": "OpportunityId",
              "events": [{"name_column": "StageName", "time_column": "CreatedDate"}]})
    report = run(try_plan(src, p))
    assert (report["cases_found"], report["events"]) == (3, 6)
    log = pd.read_csv(run(extract_log(config, src.service, p.model_dump())))
    assert len(log) == 6 and "LIMIT" not in asked[-1]
    assert module._literal("O'Neil\\", "string") == "'O\\'Neil\\\\'"


def test_a_guessed_name_needs_evidence_in_the_data(monkeypatch):
    rows = pd.DataFrame({
        "id": range(12), "st": ["10", "20", "30", "40"] * 3, "at": ["2026-01-01"] * 12,
        "why": [None, "NO_SHOW", None, None] * 3, "site": ["A"] * 12})

    class One:
        async def sample(self, table):
            return rows

    box = Toolbox(One())
    box._read, box.said = {"goods received"}, "call 40 weigh the crate please"
    plan = Plan.model_validate({"name": "x", "tables": [{"table": "t", "case_id_column": "id", "events": [
        {"name_column": "st", "time_column": "at"}]}], "labels": {
        "10": "Goods received", "20": "Miss visit", "30": "Close visit", "40": "Weigh the crate", "order_paid": "Pay order"},
        "guessed": {"20": {"column": "why", "value": "no_show"}, "30": {"column": "site", "value": "A"},
                    "10": {"column": "site", "value": "A"}}})
    # Every code has site A, so that says nothing about 30.
    assert run(box._check_names(plan)) == ["30"]
    assert set(plan.labels) == {"10", "20", "40", "order_paid"} and set(plan.guessed) == {"20"}
