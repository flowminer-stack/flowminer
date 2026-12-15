"""Track 1 audit: the ``analytics`` router (app/api/analytics.py).

Sustainability, agent mining, benchmark, SQL sandbox, calendar heatmap and
the text-to-widget keyword router (regex path only, no LLM calls). Every
test goes through the real REST endpoint. Expected values come from planted
logs or plain pandas.

Wrong results are xfail(strict) with a finding id A-5NN.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from tests.audit.analytics_support import DAY, running_example_df
from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

pytestmark = pytest.mark.asyncio


def _by_activity(body: dict) -> dict:
    return {a["activity"]: a for a in body["by_activity"]}


# ─── Sustainability ──────────────────────────────────────────────────────────


async def test_sustainability_default_factors(audit):
    df, exp = syn.bottleneck_log(5)
    lid = await audit.add_log(df)
    body = await audit.post("/analytics/sustainability", {"event_log_id": lid})
    # Per case the gaps are 1 h + 5 d + 1 h = 7320 minutes.
    minutes = 5 * 7320
    t = body["totals"]
    assert t["co2_g"] == pytest.approx(minutes * 8.5)
    assert t["co2_kg"] == pytest.approx(minutes * 8.5 / 1000)
    assert t["energy_wh"] == pytest.approx(minutes * 0.5)
    assert t["water_l"] == pytest.approx(minutes / 60 * 0.03)
    assert t["energy_cost"] == pytest.approx(minutes * 0.5 / 1000 * 0.15, abs=0.01)
    assert t["co2_per_case_g"] == pytest.approx(7320 * 8.5)
    acts = _by_activity(body)
    assert acts["D"]["co2_g"] == 0  # last event, no gap
    assert acts["B"]["share_pct"] == pytest.approx(round(7200 / 7320 * 100, 1))
    assert body["methodology"]["estimate"] is True


async def test_sustainability_factor_overrides(audit):
    df, _ = syn.bottleneck_log(5)
    lid = await audit.add_log(df)
    body = await audit.post("/analytics/sustainability", {
        "event_log_id": lid,
        "factors": {"co2_g_per_minute": 1.0},
        "activity_overrides": {"D": {"co2_g_per_activity": 100.0}},
    })
    acts = _by_activity(body)
    assert acts["A"]["co2_g"] == pytest.approx(5 * 60)
    assert acts["B"]["co2_g"] == pytest.approx(5 * 5 * 1440)
    assert acts["D"]["co2_g"] == pytest.approx(5 * 100)
    assert body["factors"]["co2_g_per_minute"] == 1.0


@pytest.mark.xfail(strict=True, reason="A-508: sustainability says 'not wall-clock' but bills the wall-clock gap")
async def test_sustainability_basis_matches_calculation(audit):
    df, _ = syn.bottleneck_log(5)
    lid = await audit.add_log(df)
    body = await audit.post("/analytics/sustainability", {"event_log_id": lid})
    b = _by_activity(body)["B"]
    # B is billed for the full 5-day calendar gap to C (nights and weekends
    # included): 5 cases x 7200 min x 8.5 g.
    assert b["co2_g"] == pytest.approx(5 * 7200 * 8.5)
    assert "not wall-clock" not in body["methodology"]["basis"]


# ─── Agent mining ────────────────────────────────────────────────────────────


async def test_agent_mining_detects_planted_bot(audit):
    t0 = datetime(2024, 1, 1, 9, tzinfo=timezone.utc)
    rows = []
    for i in range(10):
        t = t0 + timedelta(days=i)
        rows += [
            {"case": f"c{i}", "activity": "Receive", "timestamp": t, "resource": "invoice_bot"},
            {"case": f"c{i}", "activity": "Review", "timestamp": t + timedelta(seconds=2), "resource": f"clerk{i % 3}"},
            {"case": f"c{i}", "activity": "Approve", "timestamp": t + timedelta(hours=5 + i), "resource": "boss"},
            {"case": f"c{i}", "activity": "Archive", "timestamp": t + timedelta(hours=30 + 2 * i), "resource": "boss"},
        ]
    df = pd.DataFrame(rows)
    df["timestamp"] = df["timestamp"].map(lambda x: x.strftime("%Y-%m-%dT%H:%M:%SZ"))
    lid = await audit.add_log(df)
    body = await audit.get(f"/analytics/agent-mining/{lid}")
    kinds = {r["resource"]: r["kind"] for r in body["resources"]}
    assert kinds["invoice_bot"] == "bot"
    assert kinds["boss"] == "human"
    assert body["bot_events"] == 10
    assert body["human_events"] == 30
    assert body["automation_ratio"] == pytest.approx(0.25)


@pytest.mark.xfail(strict=True, reason="A-509: people who only do the closing step are classed as bots")
async def test_agent_mining_closing_step_is_not_a_bot(audit):
    df, _ = syn.bottleneck_log(30)  # "dan" does D, the last step, 30 times
    lid = await audit.add_log(df)
    body = await audit.get(f"/analytics/agent-mining/{lid}")
    kinds = {r["resource"]: r["kind"] for r in body["resources"]}
    # dan's "duration" is 0 for every event only because D ends the case.
    assert kinds["dan"] == "human"


@pytest.mark.xfail(strict=True, reason="A-510: a team named 'Customer Service' is classed as a bot")
async def test_agent_mining_service_team_is_not_a_bot(audit):
    df, _ = syn.handover_log()
    df["resource"] = df["resource"].replace({"bob": "Customer Service"})
    lid = await audit.add_log(df)
    body = await audit.get(f"/analytics/agent-mining/{lid}")
    kinds = {r["resource"]: r["kind"] for r in body["resources"]}
    # Same work pattern as alice and carol (hour-long steps), only the name differs.
    assert kinds["Customer Service"] == "human"


@pytest.mark.xfail(strict=True, reason="A-511: agent-mining 'handoffs' count steps that stay with the same resource")
async def test_agent_mining_handoffs_need_a_change_of_hands(audit):
    df, _ = syn.rework_log()  # r1 does every step of every case
    lid = await audit.add_log(df)
    body = await audit.get(f"/analytics/agent-mining/{lid}")
    assert sum(h["count"] for h in body["handoffs"]) == sum(ref.handovers(df).values()) == 0


# ─── Benchmark: same numbers as the rest of the app ──────────────────────────


async def test_benchmark_matches_statistics_variants_and_widget(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    dur = ref.case_durations(df)
    body = await audit.post("/analytics/benchmark", {"event_log_ids": [lid]})
    k = body["processes"][0]["kpis"]
    assert (k["cases"], k["events"], k["activities"], k["resources"]) == (6, 42, 8, 6)
    assert k["variants"] == len(ref.variants(df))
    assert k["avg_case_duration_sec"] == pytest.approx(dur.mean())
    assert k["median_case_duration_sec"] == pytest.approx(dur.median())
    assert k["p95_case_duration_sec"] == pytest.approx(dur.quantile(0.95))
    assert k["top_variant_share"] == pytest.approx(round(max(ref.variants(df).values()) / 6, 3))

    stats = await audit.get(f"/mining/statistics/{lid}")
    assert k["avg_case_duration_sec"] == pytest.approx(stats["avg_case_duration"])
    assert k["median_case_duration_sec"] == pytest.approx(stats["median_case_duration"])
    variants = await audit.get(f"/mining/variants/{lid}")
    assert k["variants"] == variants["total_variants"]
    for metric, key in (("avg_case_duration", "avg_case_duration_sec"),
                        ("median_case_duration", "median_case_duration_sec")):
        w = await audit.post("/dashboard-data/widget",
                             {"event_log_id": lid, "kind": "kpi", "params": {"metric": metric}})
        assert w["data"]["value"] == pytest.approx(k[key])


async def test_benchmark_summary_and_inaccessible_log(audit):
    a = await audit.add_running_example()
    df, _ = syn.sla_log()
    b = await audit.add_log(df)
    ghost = "00000000-0000-0000-0000-000000000000"
    body = await audit.post("/analytics/benchmark", {"event_log_ids": [a, b, ghost]})
    assert body["total_processes"] == 2
    assert body["processes"][2] == {"event_log_id": ghost, "name": None, "error": "not accessible"}
    avg = [p["kpis"]["avg_case_duration_sec"] for p in body["processes"][:2]]
    assert body["benchmark"]["avg_case_duration_sec"]["min"] == pytest.approx(min(avg))
    assert body["benchmark"]["avg_case_duration_sec"]["avg"] == pytest.approx(sum(avg) / 2)
    sla = body["processes"][1]["kpis"]
    assert sla["avg_case_duration_sec"] == pytest.approx(5.5 * DAY)


async def test_benchmark_edge_logs(audit):
    for gen in (syn.mixed_timezone_log, syn.dst_log, syn.duplicate_timestamp_log):
        df, exp = gen()
        lid = await audit.add_log(df)
        body = await audit.post("/analytics/benchmark", {"event_log_ids": [lid]})
        k = body["processes"][0]["kpis"]
        assert k["avg_case_duration_sec"] == pytest.approx(ref.case_durations(df).mean())
        assert k["variants"] == len(ref.variants(df))


# ─── SQL sandbox (results only; the security track owns escapes) ─────────────


async def test_sql_sandbox_counts_match_reference(audit):
    lid = await audit.add_running_example()
    body = await audit.post("/analytics/sql-sandbox", {
        "event_log_id": lid,
        "query": 'SELECT "concept:name" AS a, COUNT(*) AS n FROM log GROUP BY 1',
    })
    assert {r["a"]: r["n"] for r in body["rows"]} == dict(ref.activity_counts(running_example_df()))
    assert body["truncated"] is False


async def test_sql_sandbox_limit_and_timestamps(audit):
    lid = await audit.add_running_example()
    body = await audit.post("/analytics/sql-sandbox", {
        "event_log_id": lid, "limit": 5,
        "query": 'SELECT "case:concept:name" AS c, "time:timestamp" AS t FROM log ORDER BY t',
    })
    assert body["row_count"] == 5 and body["truncated"] is True
    # DuckDB renders TIMESTAMPTZ in the server's time zone (A-514), so compare
    # instants, not strings.
    assert pd.Timestamp(body["rows"][0]["t"]) == pd.Timestamp("2010-12-30T10:02:00Z")


async def test_sql_sandbox_non_ascii(audit):
    df, exp = syn.non_ascii_log()
    lid = await audit.add_log(df)
    body = await audit.post("/analytics/sql-sandbox", {
        "event_log_id": lid,
        "query": """SELECT COUNT(*) AS n FROM log WHERE "concept:name" = 'Genehmigung, final'""",
    })
    assert body["rows"] == [{"n": exp["n_cases"]}]


# ─── Calendar heatmap ────────────────────────────────────────────────────────


async def test_calendar_heatmap_weekday_and_hour_utc(audit):
    df, exp = syn.bottleneck_log(7)  # cases start 2024-01-01 (Mon) 08:00Z, one per day
    lid = await audit.add_log(df)
    body = await audit.get(f"/analytics/calendar-heatmap/{lid}")
    assert body["days"] == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    assert body["total_events"] == 28
    cells = {(row["day"], v["hour"]): v["count"] for row in body["matrix"] for v in row["values"]}
    assert sum(cells.values()) == 28
    d = ref.normalise(df)
    expected = d.groupby([d["timestamp"].dt.dayofweek, d["timestamp"].dt.hour]).size()
    for (dow, hour), n in expected.items():
        assert cells[(body["days"][dow], hour)] == n
    # A is at 08:00, B at 09:00 every day; C and D at 09:00 and 10:00.
    assert body["off_hours_events"] == 0


@pytest.mark.xfail(strict=True, reason="A-512: calendar heatmap buckets by UTC, not the log's local time")
async def test_calendar_heatmap_uses_local_time(audit):
    rows = []
    for i in range(10):
        day = f"2024-06-{3 + i % 5:02d}"  # Mon-Fri
        rows += [
            {"case": f"c{i}", "activity": "Start", "timestamp": f"{day}T09:00:00+02:00", "resource": "r"},
            {"case": f"c{i}", "activity": "End", "timestamp": f"{day}T17:30:00+02:00", "resource": "r"},
        ]
    lid = await audit.add_log(pd.DataFrame(rows))
    body = await audit.get(f"/analytics/calendar-heatmap/{lid}")
    hours = {v["hour"] for row in body["matrix"] for v in row["values"] if v["count"]}
    # The office works 09:00-17:30 local time (+02:00). Today: hours {7, 15}.
    assert hours == {9, 17}


# ─── Text-to-widget (keyword router, no LLM) ────────────────────────────────


@pytest.mark.parametrize("question,kind", [
    ("Where are the bottlenecks?", "bottleneck"),
    ("show me rework", "rework"),
    ("top variants", "variants"),
    ("how many total cases", "case_count"),
    ("how long do cases take", "case_duration"),
    ("who is the busiest resource", "resource_top"),
    ("most frequent activity", "activity_frequency"),
    ("co2 emissions", "sustainability"),
    ("trend over time", "trend"),
    ("something unrelated", "case_duration"),
])
async def test_text_to_widget_routing(audit, question, kind):
    lid = await audit.add_running_example()
    body = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": question})
    assert body["kind"] == kind


async def test_text_to_widget_kpi_values(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    cases = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": "total cases"})
    assert cases["value"] == 6
    dur = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": "cycle time"})
    assert dur["median"] == pytest.approx(ref.case_durations(df).median())
    res = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": "busiest resource"})
    counts = df["resource"].value_counts()
    assert dict(zip(res["x"], res["y"])) == counts.to_dict()


@pytest.mark.xfail(strict=True, reason="A-513: text-to-widget variants chart reads a missing key, every bar is 0")
async def test_text_to_widget_variants_counts(audit):
    lid = await audit.add_running_example()
    body = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": "top variants"})
    assert sorted(body["y"], reverse=True) == sorted(ref.variants(running_example_df()).values(), reverse=True)


@pytest.mark.xfail(strict=True, reason="A-513: text-to-widget rework chart reads missing keys, comes back empty")
async def test_text_to_widget_rework_counts(audit):
    lid = await audit.add_running_example()
    body = await audit.post("/analytics/text-to-widget", {"event_log_id": lid, "question": "show rework"})
    # Cases 3 and 5 repeat activities (check ticket, decide, ...).
    assert set(body["x"]) >= {"check ticket", "decide"}


# ─── Edge-case logs: no endpoint may fail ────────────────────────────────────


@pytest.mark.parametrize("kind", ["single_case", "duplicate_timestamps", "mixed_timezones", "dst", "non_ascii"])
async def test_analytics_endpoints_survive_edge_logs(audit, kind):
    df, _ = syn.ALL_GENERATORS[kind]()
    lid = await audit.add_log(df, name=f"{kind}.csv")
    calls = [
        ("POST", "/analytics/sustainability", {"event_log_id": lid}, {}),
        ("GET", f"/analytics/agent-mining/{lid}", None, {}),
        ("POST", "/analytics/benchmark", {"event_log_ids": [lid]}, {}),
        ("POST", "/analytics/sql-sandbox", {"event_log_id": lid, "query": "SELECT COUNT(*) AS n FROM log"}, {}),
        ("GET", f"/analytics/calendar-heatmap/{lid}", None, {}),
        ("POST", "/analytics/text-to-widget", {"event_log_id": lid, "question": "how long"}, {}),
    ]
    for method, path, body, params in calls:
        r = await audit.raw(method, path, body, **params)
        assert r.status_code == 200, f"{kind} {path}: {r.status_code} {r.text[:300]}"
    sql = await audit.post("/analytics/sql-sandbox", {"event_log_id": lid, "query": "SELECT COUNT(*) AS n FROM log"})
    assert sql["rows"] == [{"n": len(df)}]
