"""Regression tests for the wave 2 declarative and discovery fixes.

A-113 to A-122 and A-103 to A-106 in docs/audits/2026-12-15/analytics-scorecard.md.
The proof tests in test_analytics_discovery*.py cover the reported cases;
these pin down the parts of each fix the proofs don't reach.
"""

from __future__ import annotations

import random
from datetime import timedelta

import pandas as pd
import pytest

pm4py = pytest.importorskip("pm4py")

from tests.audit.analytics_discovery_helpers import call, discovered_dfg, get_json, pm4py_frame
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


def _random_log(seed: int, n_cases: int = 150, alphabet: str = "ABCDE") -> pd.DataFrame:
    rng = random.Random(seed)
    return _trace_log({f"c{i}": [rng.choice(alphabet) for _ in range(rng.randint(1, 9))]
                       for i in range(n_cases)})


# ─── DECLARE (A-116, A-117) ──────────────────────────────────────────────────

# pm4py template name -> the name /mining/declare uses.
PM4PY_TEMPLATES = {
    "responded_existence": "RespondedExistence",
    "response": "Response",
    "precedence": "Precedence",
    "succession": "Succession",
    "altresponse": "AlternateResponse",
    "altprecedence": "AlternatePrecedence",
    "altsuccession": "AlternateSuccession",
    "chainresponse": "ChainResponse",
    "chainprecedence": "ChainPrecedence",
    "chainsuccession": "ChainSuccession",
}


@pytest.mark.parametrize("log", ["running", "random"])
def test_declare_pair_templates_match_pm4py(log):
    """Support = pm4py's satisfied cases / all cases; confidence = satisfied /
    activated cases, for every ordered pair and every pair template."""
    from app.services.mining.formal_methods import get_declare

    df = running_example_df() if log == "running" else _random_log(7)
    frame = pm4py_frame(df)
    pm = pm4py.discover_declare(frame, min_support_ratio=0.0, min_confidence_ratio=0.0, **PM4PY_KEYS)
    ours = get_declare(frame, support_threshold=0.0)
    n = ours["total_cases"]
    assert n == frame["case:concept:name"].nunique()
    by_key = {(r["template"], r["activity_a"], r["activity_b"]): r for r in ours["rules"]}
    checked = 0
    for pm_name, name in PM4PY_TEMPLATES.items():
        for (a, b), counts in pm[pm_name].items():
            satisfied, activated = counts["confidence"], counts["support"]
            rule = by_key.get((name, a, b))
            if satisfied == 0:
                assert rule is None, (name, a, b)
                continue
            assert rule is not None, (name, a, b)
            assert rule["support"] == pytest.approx(satisfied / n, abs=1e-4), (name, a, b)
            assert rule["confidence"] == pytest.approx(satisfied / activated, abs=1e-4), (name, a, b)
            checked += 1
    assert checked > 50


def test_declare_succession_counts_cases_where_both_halves_hold():
    """Response holds in c1 and c2, Precedence in c1 and c3. Succession holds
    only in c1, so its support is 1/3, not min(2, 2)/3."""
    from app.services.mining.formal_methods import get_declare

    frame = pm4py_frame(_trace_log({"c1": "AB", "c2": "BAB", "c3": "ABA"}))
    rules = get_declare(frame, support_threshold=0.0)["rules"]
    by_key = {(r["template"], r["activity_a"], r["activity_b"]): r for r in rules}
    assert by_key[("Response", "A", "B")]["support"] == pytest.approx(2 / 3, abs=1e-4)
    assert by_key[("Precedence", "A", "B")]["support"] == pytest.approx(2 / 3, abs=1e-4)
    assert by_key[("Succession", "A", "B")]["support"] == pytest.approx(1 / 3, abs=1e-4)


@pytest.mark.asyncio
async def test_declare_response_reports_threshold_and_respects_it(audit):
    log_id = await audit.add_running_example()
    body = await get_json(audit, f"/mining/declare/{log_id}", {"support_threshold": 0.5})
    assert body["total_cases"] == 6
    assert body["support_threshold"] == 0.5
    assert body["rules"] and all(r["support"] >= 0.5 for r in body["rules"])
    assert all(r["narrative"] for r in body["rules"])


# ─── DCR (A-118) ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_dcr_rules_match_a_per_case_reference(seed):
    from app.services.mining.formal_methods import discover_dcr_rules

    df = _random_log(seed, n_cases=60, alphabet="ABCD")
    traces = list(ref.traces(df).values())
    acts = sorted({a for t in traces for a in t})
    exp_cond, exp_resp = set(), set()
    for a in acts:
        for b in acts:
            if a == b:
                continue
            with_b = [t for t in traces if b in t]
            if with_b and all(all(a in t[:i] for i, x in enumerate(t) if x == b) for t in with_b):
                exp_cond.add((b, a))
            with_a = [t for t in traces if a in t]
            if with_a and all(all(b in t[i + 1:] for i, x in enumerate(t) if x == a) for t in with_a):
                exp_resp.add((a, b))
    got = discover_dcr_rules(pm4py_frame(df))
    assert {(c["trigger"], c["condition"]) for c in got["conditions"]} == exp_cond
    assert {(r["trigger"], r["response"]) for r in got["responses"]} == exp_resp
    assert got["total_conditions"] == len(exp_cond)
    assert got["total_responses"] == len(exp_resp)


# ─── LTL (A-119) ─────────────────────────────────────────────────────────────


async def _ltl(audit, log_id, formula, expect=200):
    r = await call(audit, "POST", f"/mining/ltl-check/{log_id}", params={"formula": formula})
    assert r.status_code == expect, r.text
    return r.json()


@pytest.mark.asyncio
async def test_ltl_operators_and_precedence(audit):
    df, _ = syn.four_eyes_log()  # Request -> Approve -> Pay, 10 cases
    log_id = await audit.add_log(df, name="fe.csv")
    cases = {
        "Request BEFORE Approve": 1.0,
        "Approve BEFORE Request": 0.0,
        "Pay AFTER Approve": 1.0,
        "Pay EXACTLY_ONCE": 1.0,
        "Request ALWAYS_WITH Pay": 1.0,
        "Request NEVER_WITH Pay": 0.0,
        "NOT Refund": 1.0,
        "not Refund and pay at_least_once": 0.0,  # 'pay' is not 'Pay'
        "NOT Refund AND Pay AT_LEAST_ONCE": 1.0,
        # AND binds tighter than OR: Refund OR (Request AND Pay).
        "Refund OR Request AND Pay": 1.0,
        "(Refund OR Request) AND Refund": 0.0,
    }
    for formula, rate in cases.items():
        assert (await _ltl(audit, log_id, formula))["compliance_rate"] == rate, formula


@pytest.mark.asyncio
async def test_ltl_names_with_spaces_quotes_and_operator_words(audit):
    df = _trace_log({"c1": ["Order intake", "Pay and close", "Archive"],
                     "c2": ["Order intake", "Archive"]})
    log_id = await audit.add_log(df, name="quoted.csv")
    assert (await _ltl(audit, log_id, "Order intake BEFORE Archive"))["compliance_rate"] == 1.0
    assert (await _ltl(audit, log_id, '"Pay and close" BEFORE Archive'))["compliance_rate"] == 0.5
    assert (await _ltl(audit, log_id, "'Pay and close' AT_LEAST_ONCE"))["compliance_rate"] == 0.5


@pytest.mark.asyncio
async def test_ltl_reports_unknown_activities_and_rejects_bad_formulas(audit):
    df, _ = syn.four_eyes_log()
    log_id = await audit.add_log(df, name="fe.csv")
    body = await _ltl(audit, log_id, "Request BEFORE Refund")
    assert body["unknown_activities"] == ["Refund"]
    assert (await _ltl(audit, log_id, "Request BEFORE Pay"))["unknown_activities"] == []
    for bad in ("Request BEFORE", "(Request", "Request Pay)", '"Request', "AND Pay", ""):
        await _ltl(audit, log_id, bad, expect=400)


# ─── Log skeleton (A-114) ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_log_skeleton_activity_frequencies_are_integers(audit):
    log_id = await audit.add_running_example()
    c = (await audit.get(f"/mining/log-skeleton/{log_id}"))["constraints"]
    assert c["activ_freq"]["register request"] == [1]
    assert all(isinstance(n, int) for counts in c["activ_freq"].values() for n in counts)
    for key in ("equivalence", "always_after", "always_before", "never_together", "directly_follows"):
        assert c[key] == sorted(c[key])


# ─── BPMN-Q (A-120) ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_bpmn_q_end_pattern_counts_cases_ending_with_the_activity(audit):
    df = _trace_log({"c1": "ABA", "c2": "BA", "c3": "AB"})
    log_id = await audit.add_log(df, name="ends2.csv")
    body = await audit.post("/competitive/bpmn-q", {"event_log_id": log_id, "pattern": "A -> <end>"})
    assert body["matches"] == [{"source": "A", "target": "<end>", "count": 2}]
    body = await audit.post("/competitive/bpmn-q", {"event_log_id": log_id, "pattern": "A -> ?"})
    assert body["matches"] == [{"source": "A", "target": "B", "count": 2}]


@pytest.mark.asyncio
async def test_bpmn_q_rejects_incomplete_patterns(audit):
    log_id = await audit.add_running_example()
    for pattern in ("decide", "decide ->", "-> decide", "a -> b -> a"):
        r = await call(audit, "POST", "/competitive/bpmn-q", body={"event_log_id": log_id, "pattern": pattern})
        assert r.status_code == 400, pattern


# ─── Compliance matrix (A-121, A-122) ────────────────────────────────────────


@pytest.mark.asyncio
async def test_compliance_matrix_assigns_each_case_its_first_value(audit):
    # c1's first event has no region, so its first non-empty value is
    # "north". c3 has no region at all and is counted as left out.
    df = _trace_log({"c1": "ABC", "c2": "ABC", "c3": "AB"})
    df["region"] = [None, "north", "south", "south", "north", "north", None, None]
    log_id = await audit.add_log(df, name="regions.csv")
    body = await get_json(audit, f"/competitive/compliance-matrix/{log_id}", {"segment_by": "region"})
    assert body["segments"] == ["north", "south"]
    assert body["total_segments"] == 2
    assert body["cases_without_segment"] == 1
    cases = {c["segment"]: c["cases"] for c in body["cells"] if c["rule"].startswith("Has activity")}
    assert cases == {"north": 1, "south": 1}


@pytest.mark.asyncio
async def test_compliance_matrix_numeric_segment_with_gaps_reads_as_integers(audit):
    df = _trace_log({"c1": "AB", "c2": "AB"})
    df["tier"] = [1, None, 2, 2]
    log_id = await audit.add_log(df, name="tiers.csv")
    body = await get_json(audit, f"/competitive/compliance-matrix/{log_id}", {"segment_by": "tier"})
    assert sorted(body["segments"]) == ["1", "2"]


@pytest.mark.asyncio
async def test_compliance_matrix_self_loop_rule_fails_direct_repeats(audit):
    df = _trace_log({"c1": "ABBC", "c2": "ABCB", "c3": "ABC", "c4": "AABC"})
    df["seg"] = "x"
    log_id = await audit.add_log(df, name="loops.csv")
    body = await get_json(audit, f"/competitive/compliance-matrix/{log_id}", {"segment_by": "seg"})
    cells = {c["rule"]: c for c in body["cells"]}
    assert cells["No self-loop rework"]["pass_rate"] == pytest.approx(0.5)


# ─── Model-based process maps (A-103 to A-106) ───────────────────────────────


def _labels(body: dict) -> dict[str, str]:
    return {n["id"]: n["label"] for n in body["nodes"]}


def test_inductive_map_marks_parallel_edges_with_real_frequencies():
    from app.services.discovery import DiscoveryService

    df = running_example_df()
    body = DiscoveryService().discover(pm4py_frame(df), "inductive")
    labels = _labels(body)
    real = ref.dfg(df)
    edges = {(labels[e["source"]], labels[e["target"]]): e for e in body["edges"]}
    # Every directly-follows pair of the log is on the map with its count.
    assert {k: e["frequency"] for k, e in edges.items()} == dict(real)
    assert edges[("examine casually", "check ticket")]["relation"] == "parallel"
    assert edges[("check ticket", "decide")]["relation"] == "sequence"
    assert body["statistics"]["concurrency_check"] == "net structure"
    assert body["statistics"]["concurrent_pairs"] == [
        ["check ticket", "examine casually"], ["check ticket", "examine thoroughly"],
    ]


def test_inductive_map_lists_model_only_paths_instead_of_drawing_them():
    from app.services.discovery import DiscoveryService

    df = _trace_log({"c1": "ABCD", "c2": "ACD", "c3": "ABD", "c4": "ABCD", "c5": "ACD", "c6": "ABD"})
    body = DiscoveryService().discover(pm4py_frame(df), "inductive")
    assert ["A", "D"] in body["statistics"]["model_only_edges"]
    assert all(e["frequency"] > 0 for e in body["edges"])


def test_structural_and_reachable_concurrency_agree_on_inductive_nets():
    from app.services.discovery import _reachable_concurrency, _structural_concurrency

    rng = random.Random(3)
    traces = {}
    for i in range(80):
        middle = ["B", "C", "D"]
        rng.shuffle(middle)  # B, C and D in any order: a parallel block
        traces[f"c{i}"] = ["A", *middle, rng.choice("EF")]
    frame = pm4py_frame(_trace_log(traces))
    net, im, _fm = pm4py.discover_petri_net_inductive(frame, **PM4PY_KEYS)

    def pairs(conc):
        return {frozenset((t.label, u.label)) for t, us in conc.items() for u in us
                if t.label and u.label and t.label != u.label}

    structural = pairs(_structural_concurrency(net, im))
    assert structural == pairs(_reachable_concurrency(net, im))
    assert structural == {frozenset("BC"), frozenset("BD"), frozenset("CD")}


def test_alpha_map_does_not_change_the_shared_frame_or_the_heuristic_map():
    """pm4py's Alpha Miner adds a start_timestamp column to the frame it is
    given. The cached frame then sent the Heuristic map down the start-time
    path, which labelled every edge 'choice'."""
    from app.services.discovery import DiscoveryService

    svc = DiscoveryService()
    frame = pm4py_frame(running_example_df())
    columns = list(frame.columns)
    before = svc.discover(frame, "heuristic")
    svc.discover(frame, "alpha")
    assert list(frame.columns) == columns
    after = svc.discover(frame, "heuristic")
    assert after["statistics"]["algorithm"] == before["statistics"]["algorithm"] == "split_miner_approx"
    assert after["edges"] == before["edges"]


@pytest.mark.asyncio
async def test_heuristic_statistics_describe_the_filtered_graph(audit):
    log_id = await audit.add_running_example()
    r = await call(audit, "POST", "/mining/discover",
                   body={"event_log_id": log_id, "algorithm": "heuristic", "parameters": {"threshold": 0.4}})
    body = r.json()
    stats = body["statistics"]
    labels = {n["label"] for n in body["nodes"]}
    assert stats["threshold"] == 0.4
    assert stats["total_edges"] == len(body["edges"]) < 12
    assert stats["total_activities"] == len(body["nodes"])
    assert set(stats["start_activities"]) <= labels and set(stats["end_activities"]) <= labels
    assert discovered_dfg(body)  # node ids still resolve to labels


# ─── Stochastic conformance (A-113) ──────────────────────────────────────────


def _lev(a, b) -> int:
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (x != y))
            prev = cur
    return d[len(b)]


def test_vectorised_levenshtein_matches_the_textbook_recurrence():
    from app.services.mining.stochastic_emd import _normalized_levenshtein

    rng = random.Random(11)
    for _ in range(200):
        a = [rng.randint(0, 3) for _ in range(rng.randint(0, 8))]
        others = [[rng.randint(0, 3) for _ in range(rng.randint(0, 8))] for _ in range(4)]
        expected = [_lev(a, b) / max(len(a), len(b)) if max(len(a), len(b)) else 0.0 for b in others]
        assert list(_normalized_levenshtein(a, others)) == pytest.approx(expected)


def test_variant_emd_on_planted_distributions():
    from app.services.mining.stochastic_emd import variant_emd

    abc = ("A", "B", "C")
    assert variant_emd({abc: 1.0}, {abc: 1.0}) == pytest.approx(0.0)
    # Half the log skips B (distance 1/3), the model only allows ABC.
    assert variant_emd({abc: 0.5, ("A", "C"): 0.5}, {abc: 1.0}) == pytest.approx(0.5 / 3)
    # Moving to a trace with nothing in common costs the full distance.
    assert variant_emd({("X", "Y"): 1.0}, {abc: 1.0}) == pytest.approx(1.0)
    # Renaming activities consistently on both sides changes nothing.
    log = {abc: 0.4, ("A", "C"): 0.3, ("A", "D", "C"): 0.3}
    model = {abc: 0.7, ("A", "D", "B", "C"): 0.3}
    rename = {"A": "zz", "B": "0", "C": "m", "D": "a"}
    renamed = lambda dist: {tuple(rename[x] for x in v): p for v, p in dist.items()}  # noqa: E731
    assert variant_emd(renamed(log), renamed(model)) == pytest.approx(variant_emd(log, model))
