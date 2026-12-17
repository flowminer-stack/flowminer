"""The same quantity must match everywhere FlowMiner shows it.

Surfaces compared, all through their real code paths:

* REST: /mining/statistics, /mining/summary, /mining/variants, /mining/rework,
  /mining/bottlenecks, /mining/conformance, POST /mining/discover;
* dashboard widgets: POST /dashboard-data/widget (what dashboards, shared
  links and the dashboard report email render);
* GET /overview/metrics;
* the MCP tools, through a real MCP client session;
* the legacy scheduled-report email (``app.workers.tasks._render_report``).

The log is planted so every quantity is known (see ``consistency_log``).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from mcp.client.client import Client
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.mcp import server as mcp_server
from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

T0 = datetime(2024, 1, 1, 8, 0, tzinfo=timezone.utc)
DAY = 86400.0

# variant -> (number of cases, gap in hours between consecutive events)
PLAN = [
    (("Receive", "Check", "Approve", "Pay"), 4, 10),
    (("Receive", "Check", "Reject"), 3, 20),
    (("Receive", "Check", "Check", "Approve", "Pay"), 2, 30),   # rework
    (("Receive", "Approve", "Pay"), 2, 5),
    (("Receive", "Check", "Approve", "Check", "Approve", "Pay"), 1, 40),  # rework x2
]


def consistency_log() -> pd.DataFrame:
    rows = []
    n = 0
    for acts, count, gap in PLAN:
        for _ in range(count):
            start = T0 + timedelta(days=3 * n)
            for j, a in enumerate(acts):
                rows.append({
                    "case": f"k{n:02d}",
                    "activity": a,
                    "timestamp": (start + timedelta(hours=gap * j)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "resource": ["ann", "bob", "cy"][j % 3],
                    "cost": 10.0 * (j + 1),
                })
            n += 1
    return pd.DataFrame(rows)


@pytest.fixture
def mcp(test_engine, monkeypatch, audit):
    """Call an MCP tool as the audit user through a real client session."""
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


async def widget(audit, log_id: str, kind: str, params: dict | None = None, filters: dict | None = None) -> dict:
    body = {"event_log_id": log_id, "kind": kind, "params": params, "filters": filters}
    return (await audit.post("/dashboard-data/widget", body))["data"]


async def overview_row(audit, log_id: str) -> dict:
    body = await audit.get("/overview/metrics")
    rows = {r["event_log_id"]: r for r in body["logs"]}
    return rows[log_id]


@pytest.fixture
async def log(audit):
    df = consistency_log()
    log_id = await audit.add_log(df, name="consistency.csv", cost="cost")
    return log_id, df


# ─── Counts and durations ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_counts_and_durations_agree_everywhere(audit, mcp, log):
    log_id, df = log
    durations = ref.case_durations(df)
    expected = {
        "cases": df["case"].nunique(),
        "events": len(df),
        "activities": df["activity"].nunique(),
        "avg": float(durations.mean()),
        "median": float(durations.median()),
    }

    stats = await audit.get(f"/mining/statistics/{log_id}")
    summary = (await audit.get(f"/mining/summary/{log_id}"))["statistics"]
    kpi = {m: (await widget(audit, log_id, "kpi", {"metric": m}))["value"]
           for m in ("total_cases", "total_events", "total_activities",
                     "avg_case_duration", "median_case_duration")}
    over = await overview_row(audit, log_id)
    m_sum = await mcp("get_log_summary", {"event_log_id": log_id})
    m_kpi = await mcp("get_kpis", {"event_log_id": log_id})

    seen = {
        "statistics": (stats["total_cases"], stats["total_events"], stats["total_activities"],
                       stats["avg_case_duration"], stats["median_case_duration"]),
        "summary": (summary["total_cases"], summary["total_events"], summary["total_activities"],
                    summary["avg_case_duration"], summary["median_case_duration"]),
        "widget": (kpi["total_cases"], kpi["total_events"], kpi["total_activities"],
                   kpi["avg_case_duration"], kpi["median_case_duration"]),
        "overview": (over["cases"], expected["events"], expected["activities"],
                     over["avg_cycle_time_s"], over["median_cycle_time_s"]),
        "mcp_summary": (m_sum["cases"], m_sum["events"], m_sum["distinct_activities"],
                        m_sum["case_duration_seconds"]["average"],
                        m_sum["case_duration_seconds"]["median"]),
        "mcp_kpis": (m_kpi["cases"], m_kpi["events"], expected["activities"],
                     m_kpi["avg_cycle_time_seconds"], m_kpi["median_cycle_time_seconds"]),
    }
    want = (expected["cases"], expected["events"], expected["activities"],
            expected["avg"], expected["median"])
    for surface, got in seen.items():
        assert got[:3] == want[:3], (surface, got, want)
        assert got[3] == pytest.approx(want[3], rel=1e-9), (surface, "avg", got[3], want[3])
        assert got[4] == pytest.approx(want[4], rel=1e-9), (surface, "median", got[4], want[4])


def _import_render_report(monkeypatch):
    """app.workers.tasks builds a pooled Postgres engine at import time, which
    SQLite rejects. Swap in a plain create_engine for the import only."""
    import sys

    import sqlalchemy

    if "app.workers.tasks" not in sys.modules:
        real = sqlalchemy.create_engine
        monkeypatch.setattr(sqlalchemy, "create_engine", lambda url, *a, **k: real(url))
    from app.workers.tasks import _render_report

    return _render_report


@pytest.mark.asyncio
async def test_legacy_scheduled_report_matches_statistics(audit, log, monkeypatch):
    from app.services.mining_engine import mining_engine

    _render_report = _import_render_report(monkeypatch)

    log_id, df = log
    stats = await audit.get(f"/mining/statistics/{log_id}")
    frame = mining_engine.load_event_log(
        file_path=str(next(audit.tmp_path.glob("*consistency.csv"))),
        case_id_col="case", activity_col="activity", timestamp_col="timestamp",
        resource_col="resource", cost_col="cost",
    )
    html = _render_report(frame, type("R", (), {"name": "Weekly"})())["html"]
    cells = dict(re.findall(r"<td[^>]*>([^<]+)</td><td[^>]*>([^<]+)</td>", html))
    assert cells["Total cases"] == str(stats["total_cases"])
    assert cells["Total events"] == str(stats["total_events"])
    assert cells["Distinct activities"] == str(stats["total_activities"])
    assert cells["Avg case duration"] == f"{stats['avg_case_duration'] / DAY:.1f} days"


# ─── Rework ──────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_rework_rate_agrees_after_unit_conversion(audit, mcp, log):
    """REST and get_rework report percent (0-100); widgets, Overview and
    get_kpis report a ratio (0-1). The values must agree once converted."""
    log_id, df = log
    expected_cases = len(ref.rework_cases(df))
    n = df["case"].nunique()

    rest = await audit.get(f"/mining/rework/{log_id}")
    w = await widget(audit, log_id, "rework")
    k = await widget(audit, log_id, "kpi", {"metric": "rework_rate"})
    over = await overview_row(audit, log_id)
    m_rw = await mcp("get_rework", {"event_log_id": log_id})
    m_kpi = await mcp("get_kpis", {"event_log_id": log_id})

    assert rest["cases_with_rework"] == w["rework_cases"] == m_rw["cases_with_rework"] == expected_cases
    pct = 100.0 * expected_cases / n
    assert rest["overall_rework_rate"] == pytest.approx(pct, abs=0.01)
    # MCP reports percentages, rounded to two decimals.
    assert m_rw["overall_rework_pct"] == pytest.approx(pct, abs=0.01)
    assert m_kpi["rework_pct"] == pytest.approx(pct, abs=0.01)
    for ratio in (w["rework_rate"], k["value"], over["rework_rate"]):
        assert ratio == pytest.approx(expected_cases / n)


# ─── Variants ────────────────────────────────────────────────────────────────


def _variant_counts(items, acts_key="activities", count_key="frequency"):
    return [(tuple(v[acts_key]), v[count_key]) for v in items]


@pytest.mark.asyncio
async def test_variant_counts_agree(audit, mcp, log):
    log_id, df = log
    expected = ref.variants(df)
    rest = await audit.get(f"/mining/variants/{log_id}")
    w = await widget(audit, log_id, "variants", {"limit": 20})
    m = await mcp("get_variants", {"event_log_id": log_id, "top_n": 20})

    rest_v = _variant_counts(rest["variants"])
    widget_v = _variant_counts(w["items"], count_key="count")
    mcp_v = _variant_counts(m["variants"], count_key="cases")
    assert dict(rest_v) == dict(expected)
    assert dict(widget_v) == dict(expected)
    assert dict(mcp_v) == dict(expected)
    assert rest["total_variants"] == w["total_variants"] == m["total_variants"] == len(expected)


@pytest.mark.asyncio
async def test_tied_variants_are_listed_in_the_same_order(audit, log):
    """Two variants have 3 and 2 tied cases each. The variants page and the
    variant widget must rank ties the same way, because the widget's index is
    what a dashboard variant filter selects."""
    log_id, _df = log
    rest = await audit.get(f"/mining/variants/{log_id}")
    w = await widget(audit, log_id, "variants", {"limit": 20})
    assert [tuple(v["activities"]) for v in rest["variants"]] == [tuple(v["activities"]) for v in w["items"]]


# ─── Directly-follows graph ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_dfg_edges_agree(audit, mcp, log):
    log_id, df = log
    expected = ref.dfg(df)
    durations = {k: sum(v) / len(v) for k, v in ref.edge_durations(df).items()}

    disc = await audit.post("/mining/discover", {"event_log_id": log_id, "algorithm": "dfg"})
    label = {n["id"]: n["label"] for n in disc["nodes"]}
    rest_edges = {(label[e["source"]], label[e["target"]]): e for e in disc["edges"]}
    w = await widget(audit, log_id, "process_map", {"max_nodes": 50, "max_edges": 200})
    widget_edges = {(e["source"], e["target"]): e for e in w["edges"]}
    m = await mcp("get_dfg", {"event_log_id": log_id, "max_edges": 200})
    mcp_edges = {(e["source"], e["target"]): e for e in m["edges"]}

    assert {k: e["frequency"] for k, e in rest_edges.items()} == dict(expected)
    assert {k: e["count"] for k, e in widget_edges.items()} == dict(expected)
    assert {k: e["count"] for k, e in mcp_edges.items()} == dict(expected)
    for k, avg in durations.items():
        assert rest_edges[k]["avg_duration"] == pytest.approx(avg)
        assert widget_edges[k]["avg_duration"] == pytest.approx(avg)
        assert mcp_edges[k]["avg_duration_seconds"] == pytest.approx(avg)


# ─── Bottlenecks ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_bottleneck_lists_agree(audit, mcp, log):
    log_id, _df = log
    rest = (await audit.get(f"/mining/bottlenecks/{log_id}"))["bottlenecks"]
    summary = (await audit.get(f"/mining/summary/{log_id}"))["bottlenecks"]
    w = (await widget(audit, log_id, "bottlenecks", {"limit": 20}))["items"]
    m = [
        {"activity": a["activity"], "avg_duration": a["avg_seconds"], "frequency": a["events"]}
        for a in (await mcp("get_bottlenecks", {"event_log_id": log_id, "top_n": 20}))["activities"]
    ]

    def key(items):
        return [(b["activity"], round(b["avg_duration"], 6), b["frequency"]) for b in items]

    # MCP rounds seconds to one decimal.
    def key1(items):
        return [(b["activity"], round(b["avg_duration"], 1), b["frequency"]) for b in items]

    assert key1(m) == key1(rest)
    assert key(w) == key(rest)[: len(w)]
    # The summary embeds only rows flagged as bottlenecks; each must match REST.
    rest_by_act = {b["activity"]: b for b in rest}
    for b in summary:
        assert round(b["avg_duration"], 6) == round(rest_by_act[b["activity"]]["avg_duration"], 6)


@pytest.mark.asyncio
async def test_map_node_times_match_the_bottlenecks_page(audit, log):
    """A map node's time is the Bottlenecks page's time for that activity:
    from the previous event in the case to the activity (A-202). An
    activity that only starts cases has no previous event and no time."""
    log_id, df = log
    rest = {b["activity"]: b for b in (await audit.get(f"/mining/bottlenecks/{log_id}"))["bottlenecks"]}
    disc = await audit.post("/mining/discover", {"event_log_id": log_id, "algorithm": "dfg"})
    d = ref.normalise(df)
    gaps: dict[str, list[float]] = {}
    for _case, g in d.groupby("case", sort=False):
        acts, ts = list(g["activity"]), list(g["timestamp"])
        for i in range(1, len(acts)):
            gaps.setdefault(acts[i], []).append((ts[i] - ts[i - 1]).total_seconds())
    for node in disc["nodes"]:
        act = node["label"]
        if act not in gaps:
            assert node["avg_duration"] is None, act
            continue
        assert node["avg_duration"] == pytest.approx(sum(gaps[act]) / len(gaps[act])), act
        assert node["median_duration"] == pytest.approx(float(np.median(gaps[act]))), act
        assert node["avg_duration"] == pytest.approx(rest[act]["avg_duration"]), act


# ─── Conformance ─────────────────────────────────────────────────────────────


def _sequence_model(acts: list[str]) -> dict:
    """A strict sequence Petri net acts[0] -> acts[1] -> ... in the sidecar format."""
    places = [{"name": f"p{i}"} for i in range(len(acts) + 1)]
    transitions = [{"name": f"t{i}", "label": a} for i, a in enumerate(acts)]
    arcs = []
    for i in range(len(acts)):
        arcs += [{"source": f"p{i}", "target": f"t{i}"}, {"source": f"t{i}", "target": f"p{i + 1}"}]
    return {"places": places, "transitions": transitions, "arcs": arcs,
            "initial_marking": ["p0"], "final_marking": [f"p{len(acts)}"]}


@pytest.fixture
async def log_with_reference(audit, log):
    from app.services.log_builder_recipes import write_reference_model_sidecar

    log_id, df = log
    csv_path = str(next(audit.tmp_path.glob("*consistency.csv")))
    write_reference_model_sidecar(csv_path, _sequence_model(["Receive", "Check", "Approve", "Pay"]))
    return log_id, df


@pytest.mark.asyncio
async def test_conformance_page_and_widget_agree(audit, log_with_reference):
    log_id, _df = log_with_reference
    rest = await audit.get(f"/mining/conformance/{log_id}")
    w = await widget(audit, log_id, "conformance")
    assert w["fitness"] == pytest.approx(rest["fitness"])
    assert w["method"] == "alignment"  # auto picks alignments under 50k events


@pytest.mark.asyncio
async def test_conformance_page_says_which_method_and_model(audit, log_with_reference):
    log_id, _df = log_with_reference
    rest = await audit.get(f"/mining/conformance/{log_id}")
    assert rest.get("method") == "alignment"
    assert rest.get("model")


@pytest.mark.asyncio
async def test_mcp_conformance_matches_the_page(audit, mcp, log_with_reference):
    log_id, _df = log_with_reference
    rest = await audit.get(f"/mining/conformance/{log_id}")
    m = await mcp("get_conformance", {"event_log_id": log_id})
    # Same method on both surfaces; MCP rounds fitness to four decimals.
    assert m["fitness"] == pytest.approx(rest["fitness"], abs=1e-4), (m["fitness"], rest["fitness"])


# ─── Ordering of tied timestamps ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_tied_timestamps_keep_file_order_in_rest_mcp_and_maps(audit, mcp):
    """B and C share a timestamp in every case; the file lists B first.

    With enough rows a non-stable sort reorders some ties. Every surface must
    keep the file order, so the only variant is A, B, C.
    """
    df, exp = syn.duplicate_timestamp_log(n_cases=400)
    log_id = await audit.add_log(df, name="ties.csv")
    want = {exp["variant"]: 400}

    rest = await audit.get(f"/mining/variants/{log_id}")
    m = await mcp("get_variants", {"event_log_id": log_id, "top_n": 20})
    disc = await audit.post("/mining/discover", {"event_log_id": log_id, "algorithm": "dfg"})
    label = {n["id"]: n["label"] for n in disc["nodes"]}
    pm = await widget(audit, log_id, "process_map")
    case = await audit.get(f"/mining/cases/{log_id}/c5")

    assert dict(_variant_counts(rest["variants"])) == want
    assert dict(_variant_counts(m["variants"], count_key="cases")) == want
    assert {(label[e["source"]], label[e["target"]]) for e in disc["edges"]} == {("A", "B"), ("B", "C")}
    assert {(e["source"], e["target"]) for e in pm["edges"]} == {("A", "B"), ("B", "C")}
    assert [e["activity"] for e in case["events"]] == ["A", "B", "C"]


@pytest.fixture
async def ties_log(audit):
    df, exp = syn.duplicate_timestamp_log(n_cases=400)
    return await audit.add_log(df, name="ties.csv"), exp


@pytest.mark.asyncio
async def test_variant_widget_keeps_file_order_on_ties(audit, ties_log):
    log_id, exp = ties_log
    w = await widget(audit, log_id, "variants", {"limit": 20})
    assert dict(_variant_counts(w["items"], count_key="count")) == {exp["variant"]: 400}


@pytest.mark.asyncio
@pytest.mark.parametrize("filters", [{"end_activities": ["C"]}, {"variants": [0]}], ids=["end_activities", "variants"])
async def test_filters_keep_file_order_on_ties(audit, ties_log, filters):
    """Every case ends with C in file order, and there is one variant, so
    both filters must keep all 400 cases."""
    log_id, _exp = ties_log
    k = await widget(audit, log_id, "kpi", {"metric": "total_cases"}, filters=filters)
    assert k["value"] == 400


# ─── The remaining widget kinds against REST and the reference ───────────────


@pytest.mark.asyncio
async def test_activity_frequency_widget_matches_statistics(audit, log):
    log_id, df = log
    stats = await audit.get(f"/mining/statistics/{log_id}")
    rest = {a["activity"]: a["frequency"] for a in stats["activity_frequencies"]}
    w = await widget(audit, log_id, "activity_frequency", {"limit": 50, "by": "events"})
    assert {i["label"]: i["value"] for i in w["items"]} == rest == dict(ref.activity_counts(df))
    by_case = await widget(audit, log_id, "activity_frequency", {"limit": 50, "by": "cases"})
    assert {i["label"]: i["value"] for i in by_case["items"]} == df.groupby("activity")["case"].nunique().to_dict()


@pytest.mark.asyncio
async def test_case_list_widget_matches_cases_endpoint(audit, log):
    log_id, df = log
    rest = {c["case_id"]: c for c in (await audit.get(f"/mining/cases/{log_id}"))["cases"]}
    w = await widget(audit, log_id, "cases", {"limit": 50})
    durations = ref.case_durations(df)
    assert len(w["items"]) == len(rest) == df["case"].nunique()
    for item in w["items"]:
        assert item["duration"] == pytest.approx(durations[item["case_id"]])
        assert item["events"] == rest[item["case_id"]]["event_count"]
        assert rest[item["case_id"]]["duration_seconds"] == pytest.approx(item["duration"])


@pytest.mark.asyncio
async def test_resource_workload_histogram_and_trend_widgets(audit, log):
    log_id, df = log
    rw = await widget(audit, log_id, "resource_workload", {"limit": 50})
    assert {i["label"]: i["events"] for i in rw["items"]} == df["resource"].value_counts().to_dict()
    assert sum(i["share"] for i in rw["items"]) == pytest.approx(1.0)

    hist = await widget(audit, log_id, "case_duration_histogram")
    durations = ref.case_durations(df)
    assert sum(b["count"] for b in hist["bins"]) == len(durations)
    assert hist["median"] == pytest.approx(durations.median())
    assert hist["mean"] == pytest.approx(durations.mean())

    events = await widget(audit, log_id, "trend", {"metric": "events"})
    assert sum(p["value"] for p in events["series"]) == len(df)
    done = await widget(audit, log_id, "trend", {"metric": "cases_completed"})
    assert sum(p["value"] for p in done["series"]) == df["case"].nunique()


# ─── Numbers the AI assistant is given ───────────────────────────────────────


@pytest.mark.asyncio
async def test_ai_context_and_chat_chart_report_variant_case_counts(audit, log):
    """The chat's context block and its show_variants chart must carry the
    same case counts as /mining/variants (4, 3, 2, 2, 1 here)."""
    import uuid

    from app.api.ai import _build_log_context
    from app.services.ai.chat_tools import ToolContext, _variants
    from app.services.mining_engine import mining_engine

    log_id, _df = log
    rest = (await audit.get(f"/mining/variants/{log_id}"))["variants"]
    context = await _build_log_context(uuid.UUID(log_id), audit.db_session, audit.user)
    top = rest[0]
    assert f"({top['frequency']} cases)" in context, context

    frame = mining_engine.load_event_log(
        file_path=str(next(audit.tmp_path.glob("*consistency.csv"))),
        case_id_col="case", activity_col="activity", timestamp_col="timestamp",
        resource_col="resource", cost_col="cost",
    )
    chart = _variants(ToolContext(log_id=uuid.uuid4(), df=frame), {"top_n": 5})
    assert [row["cases"] for row in chart["render"]["data"]] == [v["frequency"] for v in rest[:5]]
