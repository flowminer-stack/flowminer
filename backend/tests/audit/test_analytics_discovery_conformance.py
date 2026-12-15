"""Track 1 audit, fork A: conformance and declarative analytics.

Covers GET /mining/conformance (every method, with and without a reference
model), /mining/conformance/{id}/stochastic, /mining/conformance/{id}/pdf,
/mining/log-skeleton, /mining/declare, /mining/dcr-rules,
POST /mining/ltl-check, POST /compliance/timed-declare and
GET /competitive/compliance-matrix.

Pure-Python path only (no flowminer_accel in the venv). xfail(strict)
tests document wrong behaviour; the reason starts with the finding id in
docs/audits/2026-12-15/analytics-scorecard.md.
"""

from __future__ import annotations

import ast
import base64
import json
import re
import uuid
import zlib
from datetime import timedelta

import pandas as pd
import pm4py
import pytest

from tests.audit.analytics_discovery_helpers import call, get_json, pm4py_frame, sequence_net
from tests.audit.analytics_support import running_example_df
from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

PM4PY_KEYS = dict(case_id_key="case:concept:name", activity_key="concept:name",
                  timestamp_key="time:timestamp")


def _trace_log(traces: dict[str, str | list[str]]) -> pd.DataFrame:
    rows = []
    for i, (case, trace) in enumerate(traces.items()):
        for j, act in enumerate(trace):
            rows.append({"case": case, "activity": act, "resource": "r1",
                         "timestamp": (syn.T0 + timedelta(days=i, hours=j)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return pd.DataFrame(rows)


# Case ids chosen so string order ("1" < "10" < "11" < "2") differs from
# numeric order, to catch case-id/position mix-ups in the deviation lists.
DEVIATING = {"1": "ABC", "10": "AC", "11": "ABBC", "2": "ABC", "3": "ABC", "4": "ABC"}
ABC_NET = sequence_net(["A", "B", "C"])


async def conformance(audit, log_id, method=None, reference_model=None):
    params = {}
    if method:
        params["method"] = method
    if reference_model:
        params["reference_model"] = reference_model
    return await call(audit, "GET", f"/mining/conformance/{log_id}", params=params)


# ─── Conformance ─────────────────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="A-108: without a reference model the log is checked against a model mined from itself, and the response does not say so")
@pytest.mark.asyncio
async def test_conformance_without_reference_discloses_self_discovered_model(audit):
    # A deliberately messy log: every case is a different shuffle.
    df = _trace_log({"c1": "ABCD", "c2": "DCBA", "c3": "BADC", "c4": "CADB", "c5": "ACBD", "c6": "DBAC"})
    log_id = await audit.add_log(df, name="messy.csv")
    r = await conformance(audit, log_id)
    body = r.json()
    # Inductive Miner guarantees a fitting model, so a log with no repeated
    # order still scores 100% fitness and 6 of 6 conformant cases.
    assert body["fitness"] == pytest.approx(1.0)
    assert body["conformant_cases"] == 6
    assert any(k in body for k in ("model_source", "reference_model", "model_discovered_from_log"))


@pytest.mark.xfail(strict=True, reason="A-109: the conformance response drops the method that actually ran")
@pytest.mark.asyncio
async def test_conformance_response_reports_method(audit):
    log_id = await audit.add_running_example()
    body = (await conformance(audit, log_id, "auto")).json()
    assert body.get("method") == "alignment"


@pytest.mark.asyncio
async def test_token_replay_with_reference_model_matches_pm4py(audit):
    df = _trace_log(DEVIATING)
    log_id = await audit.add_log(df, name="dev.csv")
    r = await conformance(audit, log_id, "token_replay", ABC_NET)
    assert r.status_code == 200, r.text
    body = r.json()
    from app.services.conformance import ConformanceService

    net, im, fm = ConformanceService()._reference_model_to_petri_net(json.loads(ABC_NET))
    frame = pm4py_frame(df)
    pm_fit = pm4py.fitness_token_based_replay(frame, net, im, fm, **PM4PY_KEYS)
    assert body["fitness"] == pytest.approx(pm_fit["average_trace_fitness"])
    assert body["conformant_cases"] == 4 and body["total_cases"] == 6
    assert {d["case_id"] for d in body["deviations"]} == {"10", "11"}


@pytest.mark.asyncio
async def test_alignment_with_reference_model_matches_pm4py(audit):
    df = _trace_log(DEVIATING)
    log_id = await audit.add_log(df, name="dev.csv")
    r = await conformance(audit, log_id, "alignment", ABC_NET)
    assert r.status_code == 200, r.text
    body = r.json()
    from app.services.conformance import ConformanceService

    net, im, fm = ConformanceService()._reference_model_to_petri_net(json.loads(ABC_NET))
    pm_fit = pm4py.fitness_alignments(pm4py_frame(df), net, im, fm, **PM4PY_KEYS)
    assert body["fitness"] == pytest.approx(pm_fit["average_trace_fitness"])
    assert body["conformant_cases"] == 4
    devs = {(d["case_id"], d["deviation_type"], d["activity"]) for d in body["deviations"]}
    assert devs == {("10", "missing_activity", "B"), ("11", "unexpected_activity", "B")}


@pytest.mark.asyncio
async def test_reference_model_sidecar_is_used(audit):
    from app.services.log_builder_recipes import write_reference_model_sidecar

    df = _trace_log(DEVIATING)
    path = audit.tmp_path / f"{uuid.uuid4().hex}-dev.csv"
    df.to_csv(path, index=False)
    write_reference_model_sidecar(str(path), json.loads(ABC_NET))
    log_id = await audit.add_log(None, name="dev.csv", csv_path=path)
    body = (await conformance(audit, log_id, "alignment")).json()
    assert body["conformant_cases"] == 4


def _pdf_text(blob: bytes) -> str:
    """Text shown by a ReportLab PDF (ASCII85 + Flate content streams)."""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", blob, re.S):
        raw = m.group(1).strip()
        try:
            data = zlib.decompress(base64.a85decode(raw[:-2] if raw.endswith(b"~>") else raw))
        except Exception:  # noqa: BLE001 - fonts and images are not text
            continue
        out += re.findall(rb"\((.*?)\) Tj", data)
    return " ".join(x.decode("latin-1") for x in out)


@pytest.mark.asyncio
async def test_conformance_pdf_renders(audit):
    log_id = await audit.add_running_example()
    r = await call(audit, "GET", f"/mining/conformance/{log_id}/pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    assert "1.000" in _pdf_text(r.content)


@pytest.mark.xfail(strict=True, reason="A-125: the conformance PDF ignores the log's reference model and reports different numbers from the page")
@pytest.mark.asyncio
async def test_conformance_pdf_uses_same_model_as_page(audit):
    from app.services.log_builder_recipes import write_reference_model_sidecar

    df = _trace_log(DEVIATING)
    path = audit.tmp_path / f"{uuid.uuid4().hex}-dev.csv"
    df.to_csv(path, index=False)
    write_reference_model_sidecar(str(path), json.loads(ABC_NET))
    log_id = await audit.add_log(None, name="dev.csv", csv_path=path)
    page = (await conformance(audit, log_id, "alignment")).json()
    assert page["fitness"] < 0.99
    r = await call(audit, "GET", f"/mining/conformance/{log_id}/pdf", params={"method": "alignment"})
    assert f"{page['fitness']:.3f}" in _pdf_text(r.content)


@pytest.mark.xfail(strict=True, reason="A-110: 'decomposed' never runs; pm4py 2.7.22.4 has no decomp_alignments, so it is token replay")
def test_decomposed_method_runs_decomposed_alignment():
    from app.services.mining_engine import mining_engine

    frame = pm4py_frame(_trace_log(DEVIATING))
    result = mining_engine.run_conformance(frame, method="decomposed")
    assert result["method"] == "decomposed"


@pytest.mark.xfail(strict=True, reason="A-111: method=footprints always fails with HTTP 500 (Variants.PETRI_NET does not exist)")
@pytest.mark.asyncio
async def test_footprints_method_works(audit):
    log_id = await audit.add_running_example()
    r = await conformance(audit, log_id, "footprints")
    assert r.status_code == 200, r.text


@pytest.mark.xfail(strict=True, reason="A-112: method=jsd returns HTTP 500 when any log variant is missing from the model sample")
@pytest.mark.asyncio
async def test_jsd_method_with_unsupported_variants(audit):
    df = _trace_log(DEVIATING)
    log_id = await audit.add_log(df, name="dev.csv")
    r = await conformance(audit, log_id, "jsd", ABC_NET)
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_stochastic_conformance_perfect_match(audit):
    df = _trace_log({f"c{i}": "ABC" for i in range(5)})
    log_id = await audit.add_log(df, name="abc.csv")
    body = await get_json(audit, f"/mining/conformance/{log_id}/stochastic", {"reference_model": ABC_NET})
    assert body["emd_distance"] == pytest.approx(0.0)
    assert body["stochastic_fitness"] == pytest.approx(1.0)
    assert body["log_variants_count"] == 1


@pytest.mark.xfail(strict=True, reason="A-113: stochastic 'EMD' ranks variants alphabetically, so renaming an activity changes the score")
@pytest.mark.asyncio
async def test_stochastic_emd_does_not_depend_on_activity_names(audit):
    # Same structure twice: half the cases follow the model, a quarter skip
    # B, a quarter replace B and C with one other activity. Only the name of
    # that other activity differs ("D" versus "0").
    def log(other: str):
        traces = {}
        for i in range(8):
            traces[f"c{i}"] = ["A", "B", "C"] if i < 4 else (["A", "C"] if i < 6 else ["A", other])
        return _trace_log(traces)

    scores = []
    for other in ("D", "0"):
        log_id = await audit.add_log(log(other), name=f"emd-{other}.csv")
        body = await get_json(audit, f"/mining/conformance/{log_id}/stochastic", {"reference_model": ABC_NET})
        scores.append(body["emd_distance"])
    assert scores[0] == pytest.approx(scores[1])


# ─── Log skeleton ────────────────────────────────────────────────────────────


def _pairs(values) -> set:
    out = set()
    for v in values:
        out.add(tuple(ast.literal_eval(v)) if isinstance(v, str) else tuple(v))
    return out


@pytest.mark.asyncio
async def test_log_skeleton_matches_pm4py(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/log-skeleton/{log_id}")
    pm = pm4py.discover_log_skeleton(pm4py_frame(running_example_df()), **PM4PY_KEYS)
    c = body["constraints"]
    for key in ("equivalence", "always_after", "always_before", "never_together", "directly_follows"):
        assert _pairs(c[key]) == set(pm[key]), key
    assert {a: sorted(int(x) for x in v) for a, v in c["activ_freq"].items()} == {
        a: sorted(v) for a, v in pm["activ_freq"].items()
    }


@pytest.mark.asyncio
async def test_log_skeleton_direction_semantics(audit):
    """Evidence for A-115: in pm4py's log skeleton, always_after (A, B) means
    "B always happens after A" and always_before (A, B) means "B always
    happened before A". The LogSkeleton UI prints these as '"A" always after
    "B"' and '"A" always before "B"', which reverses both."""
    log_id = await audit.add_running_example()
    c = (await audit.get(f"/mining/log-skeleton/{log_id}"))["constraints"]
    assert ("register request", "decide") in _pairs(c["always_after"])
    assert ("pay compensation", "decide") in _pairs(c["always_before"])
    for case, trace in ref.traces(running_example_df()).items():
        assert trace.index("register request") < len(trace) - 1 - trace[::-1].index("decide")
        if "pay compensation" in trace:
            assert trace.index("decide") < trace.index("pay compensation")


@pytest.mark.xfail(strict=True, reason="A-114: log skeleton pairs come back as Python tuple strings, which the UI renders with 'undefined'")
@pytest.mark.asyncio
async def test_log_skeleton_pairs_are_json_arrays(audit):
    log_id = await audit.add_running_example()
    c = (await audit.get(f"/mining/log-skeleton/{log_id}"))["constraints"]
    assert all(isinstance(p, list) and len(p) == 2 for p in c["always_after"])


# ─── DECLARE ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_declare_custom_templates_on_planted_log(audit):
    df, _ = syn.four_eyes_log()
    log_id = await audit.add_log(df, name="four_eyes.csv")
    rules = (await audit.get(f"/mining/declare/{log_id}"))["rules"]
    by_key = {(r["template"], r["activity_a"], r["activity_b"]): r for r in rules}
    assert by_key[("Response", "Request", "Pay")]["support"] == 1.0
    assert by_key[("Response", "Approve", "Pay")]["confidence"] == 1.0
    assert by_key[("Init", "Request", None)]["support"] == 1.0
    assert by_key[("End", "Pay", None)]["support"] == 1.0
    assert by_key[("ExactlyOne", "Approve", None)]["support"] == 1.0


@pytest.mark.xfail(strict=True, reason="A-116: DECLARE mixes in pm4py rules whose 'support' is a case count (6.0 shows as 600%)")
@pytest.mark.asyncio
async def test_declare_supports_are_ratios(audit):
    log_id = await audit.add_running_example()
    rules = (await audit.get(f"/mining/declare/{log_id}"))["rules"]
    assert all(0.0 <= r["support"] <= 1.0 for r in rules)
    assert all(r["confidence"] is None or 0.0 <= r["confidence"] <= 1.0 for r in rules)


@pytest.mark.xfail(strict=True, reason="A-116: DECLARE returns the same rule twice under 'Response' and 'response' with different supports")
@pytest.mark.asyncio
async def test_declare_has_one_rule_per_template_and_pair(audit):
    log_id = await audit.add_running_example()
    rules = (await audit.get(f"/mining/declare/{log_id}"))["rules"]
    keys = [(r["template"].lower(), r["activity_a"], r["activity_b"]) for r in rules]
    assert len(keys) == len(set(keys))


@pytest.mark.xfail(strict=True, reason="A-117: Precedence and Succession are only computed for alphabetically ordered pairs")
@pytest.mark.asyncio
async def test_declare_precedence_in_both_directions(audit):
    df, _ = syn.four_eyes_log()  # Request -> Approve -> Pay in every case
    log_id = await audit.add_log(df, name="four_eyes.csv")
    rules = (await audit.get(f"/mining/declare/{log_id}"))["rules"]
    keys = {(r["template"], r["activity_a"], r["activity_b"]) for r in rules}
    # 'Approve' sorts before 'Request', so only Precedence(Approve, Request)
    # (false, support 0) is ever evaluated.
    assert ("Precedence", "Request", "Approve") in keys
    assert ("Succession", "Request", "Approve") in keys


# ─── DCR ─────────────────────────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="A-118: DCR compares event-pair counts with trace counts, so it reports false conditions")
@pytest.mark.asyncio
async def test_dcr_condition_false_positive(audit):
    # c1 has two A before B; c2 has B with no A. "B requires A" is false.
    df = _trace_log({"c1": "AAB", "c2": "B"})
    log_id = await audit.add_log(df, name="dcr.csv")
    body = await audit.get(f"/mining/dcr-rules/{log_id}")
    assert {"trigger": "B", "condition": "A", "trace_support": 2} not in body["conditions"]
    assert not any(c["trigger"] == "B" and c["condition"] == "A" for c in body["conditions"])


@pytest.mark.xfail(strict=True, reason="A-118: DCR misses true conditions when activities repeat")
@pytest.mark.asyncio
async def test_dcr_condition_missing_when_activities_repeat(audit):
    log_id = await audit.add_running_example()
    body = await audit.get(f"/mining/dcr-rules/{log_id}")
    # Every 'decide' in every case comes after 'register request'.
    for trace in ref.traces(running_example_df()).values():
        assert trace[0] == "register request"
    assert any(c["trigger"] == "decide" and c["condition"] == "register request" for c in body["conditions"])


@pytest.mark.asyncio
async def test_dcr_simple_sequence(audit):
    df = _trace_log({"c1": "AB", "c2": "AB", "c3": "A"})
    log_id = await audit.add_log(df, name="dcr_ok.csv")
    body = await audit.get(f"/mining/dcr-rules/{log_id}")
    assert {"trigger": "B", "condition": "A", "trace_support": 2} in body["conditions"]
    assert not any(r["trigger"] == "A" and r["response"] == "B" for r in body["responses"])


# ─── LTL ─────────────────────────────────────────────────────────────────────


async def ltl(audit, log_id, formula):
    r = await call(audit, "POST", f"/mining/ltl-check/{log_id}", params={"formula": formula})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_ltl_bare_activity_presence(audit):
    df, _ = syn.four_eyes_log()
    log_id = await audit.add_log(df, name="fe.csv")
    assert (await ltl(audit, log_id, "Approve"))["compliance_rate"] == 1.0
    assert (await ltl(audit, log_id, "Refund"))["compliance_rate"] == 0.0


@pytest.mark.xfail(strict=True, reason="A-119: the LTL tokenizer swallows operators into activity names, so every operator scores 0%")
@pytest.mark.asyncio
async def test_ltl_operators(audit):
    df, _ = syn.four_eyes_log()  # Request -> Approve -> Pay, 10 cases
    log_id = await audit.add_log(df, name="fe.csv")
    assert (await ltl(audit, log_id, "Request BEFORE Approve"))["compliance_rate"] == 1.0
    assert (await ltl(audit, log_id, "Pay AT_LEAST_ONCE"))["compliance_rate"] == 1.0
    assert (await ltl(audit, log_id, "Request OR Refund"))["compliance_rate"] == 1.0


@pytest.mark.xfail(strict=True, reason="A-119: activity names starting with 'or', 'and' or 'not' are split into operator tokens")
@pytest.mark.asyncio
async def test_ltl_activity_starting_with_operator_word(audit):
    df = _trace_log({"c1": ["Order", "Ship"], "c2": ["Order", "Ship"]})
    log_id = await audit.add_log(df, name="order.csv")
    assert (await ltl(audit, log_id, "Order"))["compliance_rate"] == 1.0


# ─── Timed DECLARE (SLA) ─────────────────────────────────────────────────────


async def timed(audit, log_id, *constraints):
    return await audit.post(f"/compliance/timed-declare/{log_id}", {"constraints": list(constraints)})


@pytest.mark.asyncio
async def test_timed_response_planted_sla(audit):
    df, exp = syn.sla_log()
    log_id = await audit.add_log(df, name="sla.csv")
    body = await timed(audit, log_id, {"type": "response", "activity_a": "Open", "activity_b": "Close",
                                       "bound_value": 5, "bound_unit": "days"})
    r = body["results"][0]
    assert sorted(r["violating_case_ids"]) == exp["breaching_cases"]
    assert r["violation_rate"] == exp["breach_rate"]
    assert exp["boundary_case"] not in r["violating_case_ids"]
    assert r["time_to_violation"]["max"] == pytest.approx(10.0)
    assert r["time_to_violation"]["count"] == 5


@pytest.mark.asyncio
async def test_timed_precedence_existence_absence(audit):
    df, _ = syn.bottleneck_log(4)  # A, B (+1h), C (+5d), D (+1h)
    log_id = await audit.add_log(df, name="bn.csv")
    body = await timed(
        audit, log_id,
        {"type": "precedence", "activity_a": "B", "activity_b": "C", "bound_value": 4, "bound_unit": "days"},
        {"type": "existence", "activity_a": "D", "bound_value": 6, "bound_unit": "days"},
        {"type": "existence", "activity_a": "D", "bound_value": 5, "bound_unit": "days"},
        {"type": "absence", "activity_a": "B", "bound_value": 30, "bound_unit": "minutes"},
        {"type": "absence", "activity_a": "B", "bound_value": 2, "bound_unit": "hours"},
    )
    rates = [r["violation_rate"] for r in body["results"]]
    assert rates == [1.0, 0.0, 1.0, 0.0, 1.0]


@pytest.mark.asyncio
async def test_timed_business_days(audit):
    # Friday 2024-01-05 17:00Z -> Monday 2024-01-08 09:00Z: 64 wall-clock
    # hours, 16 Monday-to-Friday hours.
    df = pd.DataFrame([
        {"case": "c1", "activity": "A", "timestamp": "2024-01-05T17:00:00Z", "resource": "r"},
        {"case": "c1", "activity": "B", "timestamp": "2024-01-08T09:00:00Z", "resource": "r"},
    ])
    log_id = await audit.add_log(df, name="weekend.csv")
    base = {"type": "response", "activity_a": "A", "activity_b": "B", "bound_value": 1, "bound_unit": "days"}
    body = await timed(audit, log_id, base, {**base, "business_days": True})
    assert [r["violating_cases"] for r in body["results"]] == [1, 0]


@pytest.mark.asyncio
async def test_timed_response_on_running_example_matches_reference(audit):
    log_id = await audit.add_running_example()
    df = ref.normalise(running_example_df())
    expected = set()
    for case, g in df.groupby("case"):
        acts, ts = list(g["activity"]), list(g["timestamp"])
        for i, a in enumerate(acts):
            if a != "register request":
                continue
            nxt = next((ts[j] for j in range(i + 1, len(acts)) if acts[j] == "decide"), None)
            if nxt is None or (nxt - ts[i]).total_seconds() > 5 * 86400:
                expected.add(case)
    body = await timed(audit, log_id, {"type": "response", "activity_a": "register request",
                                       "activity_b": "decide", "bound_value": 5, "bound_unit": "days"})
    assert set(body["results"][0]["violating_case_ids"]) == expected


# ─── Compliance matrix ───────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_compliance_matrix_planted(audit):
    df, _ = syn.rework_log()  # c000..c004 repeat Check
    df["region"] = df["case"].map(lambda c: "north" if int(c[1:]) < 10 else "south")
    log_id = await audit.add_log(df, name="rework.csv")
    body = await get_json(audit, f"/competitive/compliance-matrix/{log_id}", {"segment_by": "region"})
    cells = {(c["rule"], c["segment"]): c for c in body["cells"]}
    assert cells[("No self-loop rework", "north")]["pass_rate"] == pytest.approx(0.5)
    assert cells[("No self-loop rework", "south")]["pass_rate"] == pytest.approx(1.0)
    assert cells[("Has activity: Check", "north")]["pass_rate"] == pytest.approx(1.0)
    assert cells[("Completes within 30 days", "south")]["cases"] == 10


@pytest.mark.xfail(strict=True, reason="A-121: compliance matrix returns no cells when the segment column is numeric")
@pytest.mark.asyncio
async def test_compliance_matrix_numeric_segment(audit):
    df, _ = syn.rework_log()
    df["tier"] = df["case"].map(lambda c: 1 if int(c[1:]) < 10 else 2)
    log_id = await audit.add_log(df, name="tier.csv")
    body = await get_json(audit, f"/competitive/compliance-matrix/{log_id}", {"segment_by": "tier"})
    assert {c["segment"] for c in body["cells"]} == {"1", "2"}


@pytest.mark.xfail(strict=True, reason="A-121: segments come from event values but cases are assigned by their first event, so listed segments have no cells")
@pytest.mark.asyncio
async def test_compliance_matrix_every_listed_segment_has_cells(audit):
    log_id = await audit.add_running_example()
    body = await get_json(audit, f"/competitive/compliance-matrix/{log_id}", {"segment_by": "org:resource"})
    assert {c["segment"] for c in body["cells"]} == set(body["segments"])


@pytest.mark.xfail(strict=True, reason="A-122: 'No self-loop rework' fails any repeated activity, not just self-loops")
@pytest.mark.asyncio
async def test_compliance_matrix_self_loop_rule_label(audit):
    df = _trace_log({"c1": "ABA", "c2": "AB"})  # c1 repeats A, but never A -> A
    df["seg"] = "x"
    log_id = await audit.add_log(df, name="aba.csv")
    body = await get_json(audit, f"/competitive/compliance-matrix/{log_id}", {"segment_by": "seg"})
    cells = {c["rule"]: c for c in body["cells"]}
    assert cells["No self-loop rework"]["pass_rate"] == pytest.approx(1.0)
