"""Wave 3: a reference model the user brings (A-108 leftover, R-009).

A BPMN or PNML file uploaded for a log becomes its reference model. The
conformance page, the dashboard widget, the PDF and MCP ``get_conformance``
all check against it and say so. Planted log: 10 cases A, B, C and 5 cases
A, C. The planted model is the sequence A, B, C, so exactly the 5 short
cases deviate, each by a missing B.
"""

from __future__ import annotations

import builtins
import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from mcp.client.client import Client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.mcp import server as mcp_server
from app.models.user import UserRole
from app.services import reference_models as rm
from tests.conftest import auth_header

API = "/api/v1"

SEQUENCE_BPMN = b"""<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL"
    xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI" id="defs" targetNamespace="http://example.com">
  <bpmn:process id="proc" isExecutable="false">
    <bpmn:laneSet id="ls"><bpmn:lane id="lane1" name="Clerk"/></bpmn:laneSet>
    <bpmn:startEvent id="start"><bpmn:outgoing>f1</bpmn:outgoing></bpmn:startEvent>
    <bpmn:task id="ta" name="A"><bpmn:incoming>f1</bpmn:incoming><bpmn:outgoing>f2</bpmn:outgoing>
      <bpmn:dataOutputAssociation id="doa"><bpmn:targetRef>store</bpmn:targetRef></bpmn:dataOutputAssociation>
    </bpmn:task>
    <bpmn:task id="tb" name="B"><bpmn:incoming>f2</bpmn:incoming><bpmn:outgoing>f3</bpmn:outgoing></bpmn:task>
    <bpmn:task id="tc" name="C"><bpmn:incoming>f3</bpmn:incoming><bpmn:outgoing>f4</bpmn:outgoing></bpmn:task>
    <bpmn:endEvent id="end"><bpmn:incoming>f4</bpmn:incoming></bpmn:endEvent>
    <bpmn:sequenceFlow id="f1" sourceRef="start" targetRef="ta"/>
    <bpmn:sequenceFlow id="f2" sourceRef="ta" targetRef="tb"/>
    <bpmn:sequenceFlow id="f3" sourceRef="tb" targetRef="tc"/>
    <bpmn:sequenceFlow id="f4" sourceRef="tc" targetRef="end"/>
    <bpmn:dataStoreReference id="store" name="ERP"/>
    <bpmn:textAnnotation id="note"><bpmn:text>planted</bpmn:text></bpmn:textAnnotation>
  </bpmn:process>
</bpmn:definitions>
"""


def _pnml(*, guard: str = "", final: bool = True, b_name: str = "B") -> bytes:
    """A, then B or a silent skip, then C. The data guard is never read."""
    final_xml = (
        '<finalmarkings><marking><place idref="p3"><text>1</text></place></marking></finalmarkings>'
        if final else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<pnml xmlns="http://www.pnml.org/version-2009/grammar/pnml">
  <net id="n1" type="http://www.pnml.org/version-2009/grammar/pnmlcoremodel">
    <page id="outer"><page id="inner">
      <place id="p0"><initialMarking><text>1</text></initialMarking></place>
      <place id="p1"/><place id="p2"/><place id="p3"/>
      <transition id="tA"><name><text>A</text></name></transition>
      <transition id="tB"><name><text>{b_name}</text></name>
        <toolspecific tool="dpn" guard="{guard}"/></transition>
      <transition id="skip"><name><text>skip</text></name>
        <toolspecific tool="ProM" version="6.4" activity="$invisible$"/></transition>
      <transition id="tC"><name><text>C</text></name></transition>
      <arc id="a1" source="p0" target="tA"/><arc id="a2" source="tA" target="p1"/>
      <arc id="a3" source="p1" target="tB"/><arc id="a4" source="tB" target="p2"/>
      <arc id="a5" source="p1" target="skip"/><arc id="a6" source="skip" target="p2"/>
      <arc id="a7" source="p2" target="tC"/><arc id="a8" source="tC" target="p3"/>
    </page></page>
    {final_xml}
  </net>
</pnml>""".encode()


def _planted_log() -> pd.DataFrame:
    t0 = datetime(2026, 1, 5, 9, tzinfo=timezone.utc)
    rows = []
    for i in range(15):
        acts = ["A", "B", "C"] if i < 10 else ["A", "C"]
        for k, act in enumerate(acts):
            rows.append({
                "case": f"c{i:02d}",
                "activity": act,
                "timestamp": (t0 + timedelta(days=i, hours=k)).isoformat(),
                "resource": "r1",
            })
    return pd.DataFrame(rows)


async def _upload(audit, log_id: str, name: str, data: bytes, token: str | None = None):
    return await audit.client.put(
        f"{API}/mining/reference-model/{log_id}",
        files={"file": (name, data, "application/xml")},
        headers=auth_header(token or audit.token),
    )


@pytest.fixture
async def planted(audit):
    return await audit.add_log(_planted_log(), name="planted.csv")


@pytest.fixture
def mcp(test_engine, monkeypatch, audit):
    Session = async_sessionmaker(test_engine, expire_on_commit=False, class_=AsyncSession)
    monkeypatch.setattr("app.database.async_session", Session)
    monkeypatch.setattr(mcp_server._ctx, "user", audit.user)
    monkeypatch.setattr(mcp_server._ctx, "user_email", audit.user.email)

    async def call(name: str, args: dict) -> dict:
        async with Client(mcp_server.build_server()) as client:
            res = await client.call_tool(name, args)
        payload = json.loads(res.content[0].text)
        assert not res.is_error, payload
        return payload

    return call


# ─── Every surface uses the uploaded model and names it ──────────────────────


@pytest.mark.asyncio
async def test_bpmn_upload_is_the_model_on_page_widget_pdf_and_mcp(audit, planted, mcp):
    r = await _upload(audit, planted, "order.bpmn", SEQUENCE_BPMN)
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["stored"] and info["name"] == "order.bpmn" and info["format"] == "bpmn"
    assert info["activities"] == ["A", "B", "C"]
    assert info["model_activities_not_in_log"] == [] and info["log_activities_not_in_model"] == []
    edges = {(e["source"], e["target"]): e["log_count"] for e in info["graph"]["edges"]}
    assert edges == {("A", "B"): 10, ("B", "C"): 10}
    assert info["graph"]["log_only_edges"] == [{"source": "A", "target": "C", "log_count": 5}]

    page = await audit.get(f"/mining/conformance/{planted}")
    assert page["model_source"] == "reference_model"
    assert page["model_name"] == "order.bpmn" and page["model_format"] == "bpmn"
    assert "order.bpmn" in page["model"]
    # Planted: the 5 short cases deviate, each by a missing B.
    assert page["method"] == "alignment"
    assert (page["conformant_cases"], page["total_cases"]) == (10, 15)
    missing = {(d["case_id"], d["activity"]) for d in page["deviations"] if d["deviation_type"] == "missing_activity"}
    assert missing == {(f"c{i:02d}", "B") for i in range(10, 15)}

    w = (await audit.post("/dashboard-data/widget", {"event_log_id": planted, "kind": "conformance"}))["data"]
    assert w["fitness"] == pytest.approx(page["fitness"])
    assert w["model_source"] == "reference_model" and w["model_name"] == "order.bpmn"
    assert "order.bpmn" in w["model"]

    m = await mcp("get_conformance", {"event_log_id": planted})
    assert m["fitness"] == pytest.approx(page["fitness"], abs=1e-4)
    assert m["reference_model"] is True and m["model_source"] == "reference_model"
    assert m["model_name"] == "order.bpmn" and "order.bpmn" in m["model"]

    pdf = await audit.raw("GET", f"/mining/conformance/{planted}/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"].startswith("application/pdf")

    stochastic = await audit.get(f"/mining/conformance/{planted}/stochastic")
    assert stochastic["model_source"] == "reference_model" and stochastic["model_name"] == "order.bpmn"


@pytest.mark.asyncio
async def test_model_choice_discovered_reference_and_removal(audit, planted):
    none = await audit.get(f"/reference-model/{planted}".replace("/reference", "/mining/reference"))
    assert none["stored"] is False
    r = await audit.raw("GET", f"/mining/conformance/{planted}", model="reference")
    assert r.status_code == 404

    assert (await _upload(audit, planted, "order.bpmn", SEQUENCE_BPMN)).status_code == 200
    discovered = await audit.get(f"/mining/conformance/{planted}", model="discovered")
    assert discovered["model_source"] == "discovered_from_log" and discovered["model_name"] is None
    # The sentence says the stored model was skipped on purpose.
    assert "order.bpmn" in discovered["model"]
    assert discovered["conformant_cases"] == 15  # a model mined from the log fits it

    reference = await audit.get(f"/mining/conformance/{planted}", model="reference")
    assert reference["conformant_cases"] == 10

    bad = await audit.raw("GET", f"/mining/conformance/{planted}", model="nope")
    assert bad.status_code == 400

    gone = await audit.raw("DELETE", f"/mining/reference-model/{planted}")
    assert gone.status_code == 200 and gone.json()["stored"] is False
    after = await audit.get(f"/mining/conformance/{planted}")
    assert after["model_source"] == "discovered_from_log"
    assert (await audit.raw("DELETE", f"/mining/reference-model/{planted}")).status_code == 404


@pytest.mark.asyncio
async def test_new_upload_replaces_cached_widget_result(audit, planted):
    """Widget results are cached per log and filters, not per model; an
    upload must not leave the old model's numbers on the dashboard."""
    body = {"event_log_id": planted, "kind": "conformance"}
    before = (await audit.post("/dashboard-data/widget", body))["data"]
    assert before["model_source"] == "discovered_from_log"
    assert (await _upload(audit, planted, "order.bpmn", SEQUENCE_BPMN)).status_code == 200
    after = (await audit.post("/dashboard-data/widget", body))["data"]
    assert after["model_source"] == "reference_model" and after["fitness"] < 1.0


@pytest.mark.asyncio
async def test_pnml_upload_with_silent_skip_and_nested_pages(audit, planted):
    r = await _upload(audit, planted, "skip.pnml", _pnml())
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["format"] == "pnml" and info["silent_transitions"] == 1
    edges = {(e["source"], e["target"]) for e in info["graph"]["edges"]}
    assert edges == {("A", "B"), ("B", "C"), ("A", "C")}  # the silent skip is passed through
    page = await audit.get(f"/mining/conformance/{planted}")
    assert (page["conformant_cases"], page["total_cases"]) == (15, 15)
    tr = await audit.get(f"/mining/conformance/{planted}", method="token_replay")
    assert tr["fitness"] == pytest.approx(1.0) and tr["model_name"] == "skip.pnml"


@pytest.mark.asyncio
async def test_pnml_without_final_marking_uses_the_sink_place(audit, planted):
    r = await _upload(audit, planted, "nofinal.pnml", _pnml(final=False))
    assert r.status_code == 200, r.text
    page = await audit.get(f"/mining/conformance/{planted}")
    assert page["conformant_cases"] == 15


@pytest.mark.asyncio
async def test_name_mismatches_are_reported(audit, planted):
    r = await _upload(audit, planted, "case.pnml", _pnml(b_name="b"))
    info = r.json()
    assert info["model_activities_not_in_log"] == ["b"]
    assert info["log_activities_not_in_model"] == ["B"]
    assert info["case_mismatches"] == [{"model": "b", "log": "B"}]
    assert info["matched_activities"] == 2


# ─── Uploads are parsed safely ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_pnml_guards_are_never_evaluated(audit, planted, monkeypatch):
    """pm4py's PNML importer eval()s data guards (pm4py #579). The import
    reads PNML itself and must not evaluate anything."""
    payload = _pnml(guard="__import__('os').system('touch /tmp/pwned')")
    calls = []
    real_eval = builtins.eval
    monkeypatch.setattr(builtins, "eval", lambda *a, **k: calls.append(a) or real_eval(*a, **k))
    rm.import_model("guard.pnml", payload)
    assert calls == []
    monkeypatch.setattr(builtins, "eval", real_eval)
    r = await _upload(audit, planted, "guard.pnml", payload)
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    b'<?xml version="1.0"?><!DOCTYPE pnml [<!ENTITY x SYSTEM "file:///etc/passwd">]><pnml>&x;</pnml>',
    b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><pnml>&b;</pnml>',
])
async def test_doctype_and_entities_are_refused(audit, planted, payload):
    r = await _upload(audit, planted, "evil.pnml", payload)
    assert r.status_code == 422
    assert "DOCTYPE" in r.json()["detail"]
    assert "root:" not in r.text


@pytest.mark.asyncio
@pytest.mark.parametrize("name,payload,needle", [
    ("model.txt", b"hello", "BPMN 2.0"),
    ("model.pnml", b"<pnml><net", "not valid XML"),
    ("model.bpmn", b"<definitions/>", "no <process>"),
    ("model.pnml", b"<pnml><net id='n'><place id='p'/></net></pnml>", "no transitions"),
    ("weights.pnml", _pnml().replace(b'<arc id="a1" source="p0" target="tA"/>',
                                     b'<arc id="a1" source="p0" target="tA"><inscription><text>2</text></inscription></arc>'),
     "weights"),
])
async def test_unusable_models_get_a_reason(audit, planted, name, payload, needle):
    r = await _upload(audit, planted, name, payload)
    assert r.status_code == 422, r.text
    assert needle in r.json()["detail"]
    assert (await audit.get(f"/mining/reference-model/{planted}"))["stored"] is False


@pytest.mark.asyncio
async def test_oversized_upload_is_refused(audit, planted):
    big = b"<pnml>" + b" " * rm.MAX_MODEL_BYTES + b"</pnml>"
    r = await _upload(audit, planted, "big.pnml", big)
    assert r.status_code == 413


@pytest.mark.asyncio
async def test_viewers_and_strangers_cannot_upload(audit, planted, make_user):
    _viewer, viewer_token = await make_user(role=UserRole.viewer)
    r = await _upload(audit, planted, "order.bpmn", SEQUENCE_BPMN, token=viewer_token)
    assert r.status_code == 403
    _other, other_token = await make_user()
    r = await _upload(audit, planted, "order.bpmn", SEQUENCE_BPMN, token=other_token)
    assert r.status_code == 404
    r = await audit.client.get(f"{API}/mining/reference-model/{planted}", headers=auth_header(other_token))
    assert r.status_code == 404


# ─── Filters reach conformance (A-007) ───────────────────────────────────────


@pytest.mark.asyncio
async def test_conformance_applies_filters(audit, planted):
    assert (await _upload(audit, planted, "order.bpmn", SEQUENCE_BPMN)).status_code == 200
    only_short = json.dumps({"variant_paths": [["A", "C"]]})
    filtered = await audit.get(f"/mining/conformance/{planted}", filters=only_short)
    assert (filtered["conformant_cases"], filtered["total_cases"]) == (0, 5)
    full = await audit.get(f"/mining/conformance/{planted}")
    assert (full["conformant_cases"], full["total_cases"]) == (10, 15)
    job = await audit.get(f"/mining/conformance/{planted}/alignment", filters=only_short)
    # The page result for these filters was an inline alignment, which the
    # job panel shows as done for the same filters only.
    assert job["status"] == "done" and job["result"]["total_cases"] == 5
    stochastic = await audit.get(f"/mining/conformance/{planted}/stochastic", filters=only_short)
    assert stochastic["log_variants_count"] == 1


@pytest.mark.asyncio
async def test_data_quality_applies_filters(audit, planted):
    full = await audit.get(f"/mining/quality/{planted}")
    assert full["total_events"] == 40 and full["rows_read"] == 40
    only_short = json.dumps({"variant_paths": [["A", "C"]]})
    filtered = await audit.get(f"/mining/quality/{planted}", filters=only_short)
    assert filtered["total_events"] == 10
    # Rows the loader dropped are a fact about the whole file, not the filter.
    assert filtered["rows_read"] == 10


# ─── The import service on its own ──────────────────────────────────────────


def test_whitespace_in_bpmn_task_names_matches_the_log():
    wrapped = SEQUENCE_BPMN.replace(b'name="B"', b'name="  B\n"')
    model = rm.import_model("wrapped.bpmn", wrapped)
    assert rm.model_activities(model) == ["A", "B", "C"]


def test_describe_model_for_a_recipe_model():
    recipe = {"places": [], "transitions": [], "arcs": []}
    d = rm.describe_model(recipe)
    assert d["model_source"] == "reference_model" and d["model_format"] == "recipe"
    assert "recipe" in d["model"]
