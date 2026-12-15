"""Track 1 audit: performance, time and case analytics in the mining router.

Every call goes through the REST endpoint with the ``audit`` fixture. The
expected values come from ``ground_truth/reference.py`` (plain pandas) or
from the answers planted by the generators, never from FlowMiner code.

Tests marked xfail(strict=True) document a wrong result. Their reason starts
with the finding id in docs/audits/2026-12-15/analytics-scorecard.md.

Note on "duration": the bottleneck and activity-detail endpoints measure an
activity's duration as the gap from the previous event in the same case to
that activity (with one timestamp per event, the wait plus the work that ends
with it). They used to charge the gap to the activity before it (A-202). The
running-example test below pins the meaning down.
"""

from __future__ import annotations

import urllib.parse

import numpy as np
import pandas as pd
import pytest

from tests.audit.analytics_support import DAY, HOUR, running_example_df
from tests.audit.ground_truth import performance as perf
from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

pytestmark = pytest.mark.asyncio


def _gap_before(df: pd.DataFrame) -> dict[str, list[float]]:
    """Seconds from the previous event in the case to each event, keyed by the later activity."""
    out: dict[str, list[float]] = {}
    for (_a, b), secs in ref.edge_durations(df).items():
        out.setdefault(b, []).extend(secs)
    return out


# ─── statistics and summary ──────────────────────────────────────────────────


async def test_statistics_running_example_matches_reference(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    s = await audit.get(f"/mining/statistics/{lid}")
    durs = ref.case_durations(df)
    assert s["total_cases"] == 6 and s["total_events"] == 42 and s["total_activities"] == 8
    assert s["avg_case_duration"] == pytest.approx(durs.mean())
    assert s["median_case_duration"] == pytest.approx(durs.median())
    assert s["min_case_duration"] == pytest.approx(durs.min())
    assert s["max_case_duration"] == pytest.approx(durs.max())
    assert s["avg_events_per_case"] == 7.0
    starts, ends = ref.start_end(df)
    assert {a["activity"]: a["frequency"] for a in s["start_activities"]} == dict(starts)
    assert {a["activity"]: a["frequency"] for a in s["end_activities"]} == dict(ends)
    freqs = {a["activity"]: a["frequency"] for a in s["activity_frequencies"]}
    assert freqs == dict(ref.activity_counts(df))
    assert sum(p["count"] for p in s["cases_over_time"]) == 6


async def test_statistics_time_zones_dst_single_case_and_non_ascii(audit):
    for gen in (syn.mixed_timezone_log, syn.dst_log):
        df, exp = gen()
        lid = await audit.add_log(df, name=f"{gen.__name__}.csv")
        cases = {c["case_id"]: c["duration_seconds"] for c in (await audit.get(f"/mining/cases/{lid}"))["cases"]}
        assert cases == exp["durations_seconds"]
    df, exp = syn.single_case_log()
    lid = await audit.add_log(df, name="single.csv")
    s = await audit.get(f"/mining/statistics/{lid}")
    assert s["total_cases"] == 1 and s["avg_case_duration"] == exp["duration_seconds"]
    df, exp = syn.non_ascii_log()
    lid = await audit.add_log(df, name="na.csv")
    s = await audit.get(f"/mining/statistics/{lid}")
    assert {a["activity"] for a in s["activity_frequencies"]} == set(exp["activities"])


async def test_summary_is_consistent_with_statistics_and_bottlenecks(audit):
    lid = await audit.add_running_example()
    summary = await audit.get(f"/mining/summary/{lid}")
    stats = await audit.get(f"/mining/statistics/{lid}")
    bn = await audit.get(f"/mining/bottlenecks/{lid}")
    assert summary["statistics"] == stats
    flagged = [b for b in bn["bottlenecks"] if b["is_bottleneck"]]
    assert summary["bottlenecks"] == flagged
    assert len(summary["top_variants"]) == 6  # all six variants, cap is 10
    assert summary["process_map"]["algorithm"] == "dfg"


async def test_empty_log_returns_empty_results_not_errors(audit):
    """Every row has a blank case id, so the loader drops all of them."""
    df, _ = syn.single_case_log()
    df["case"] = ""
    lid = await audit.add_log(df, name="empty.csv")
    for ep in ("statistics", "summary", "cases", "timeline", "bottlenecks", "queue-mining", "rework",
               "quality", "batches", "case-overlap", "performance-spectrum", "dotted-chart", "drift",
               "report"):
        await audit.get(f"/mining/{ep}/{lid}")
    s = await audit.get(f"/mining/statistics/{lid}")
    assert s["total_cases"] == 0 and s["total_events"] == 0


# ─── cases, case detail, timeline ────────────────────────────────────────────


async def test_cases_running_example_matches_reference(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    body = await audit.get(f"/mining/cases/{lid}")
    assert body["total_cases"] == 6
    durs = ref.case_durations(df)
    tr = ref.traces(df)
    for c in body["cases"]:
        assert c["duration_seconds"] == pytest.approx(durs[c["case_id"]])
        assert tuple(c["variant"].split(" → ")) == tr[c["case_id"]]
        assert c["event_count"] == len(tr[c["case_id"]])


async def test_cases_keep_file_order_for_small_ties(audit):
    df, exp = syn.duplicate_timestamp_log()
    lid = await audit.add_log(df, name="dup.csv")
    body = await audit.get(f"/mining/cases/{lid}")
    assert {tuple(c["variant"].split(" → ")) for c in body["cases"]} == {exp["variant"]}


@pytest.mark.xfail(strict=True, reason="A-211: /mining/cases re-sorts each case with an unstable sort, scrambling >16 tied events")
async def test_cases_keep_file_order_for_many_tied_events(audit):
    df, exp = perf.tied_timestamps_log()
    lid = await audit.add_log(df, name="ties.csv")
    body = await audit.get(f"/mining/cases/{lid}")
    assert tuple(body["cases"][0]["variant"].split(" → ")) == exp["order"]


@pytest.mark.xfail(strict=True, reason="A-211: /mining/cases/{id}/{case} re-sorts with an unstable sort, scrambling >16 tied events")
async def test_case_detail_keeps_file_order_for_many_tied_events(audit):
    df, exp = perf.tied_timestamps_log()
    lid = await audit.add_log(df, name="ties.csv")
    body = await audit.get(f"/mining/cases/{lid}/{exp['case']}")
    assert tuple(e["activity"] for e in body["events"]) == exp["order"]


async def test_case_detail_running_example_and_unknown_case(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    body = await audit.get(f"/mining/cases/{lid}/3")
    assert tuple(e["activity"] for e in body["events"]) == ref.traces(df)["3"]
    ts = df[df["case"] == "3"]["timestamp"].tolist()
    gaps = [(b - a).total_seconds() for a, b in zip(ts, ts[1:])] + [None]
    assert [e["duration_to_next"] for e in body["events"]] == gaps
    assert body["total_duration"] == pytest.approx(ref.case_durations(df)["3"])
    await audit.get(f"/mining/cases/{lid}/no-such-case", expect=404)
    # Non-ASCII ids in the URL path.
    df, _ = syn.non_ascii_log()
    nid = await audit.add_log(df, name="na.csv")
    body = await audit.get(f"/mining/cases/{nid}/fall-0")
    assert body["events"][2]["activity"] == "承認"


async def test_timeline_is_time_ordered_with_previous_activity(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    body = await audit.get(f"/mining/timeline/{lid}")
    assert body["total_events"] == 42 and len(body["events"]) == 42
    ts = pd.to_datetime([e["timestamp"] for e in body["events"]], utc=True)
    assert ts.is_monotonic_increasing
    tr = ref.traces(df)
    seen: dict[str, int] = {}
    for e in body["events"]:
        i = seen.get(e["case_id"], 0)
        assert e["activity"] == tr[e["case_id"]][i]
        assert e["source"] == (tr[e["case_id"]][i - 1] if i else None)
        seen[e["case_id"]] = i + 1


# ─── bottlenecks and queue mining ────────────────────────────────────────────


async def test_bottleneck_duration_is_gap_from_previous_event(audit):
    """Pins down what avg_duration means: seconds from the previous event to the activity.

    Until wave 2 this was the gap from the activity to the next event, which
    blamed the activity before a wait (A-202): "decide" averaged 244,933 s,
    the time until pay compensation, reinitiate or reject happened. Now each
    activity owns the gap that ends with it, so "decide" averages the time
    from the checks before it, and "register request", which only ever starts
    a case, has no previous event and is not listed.
    """
    lid = await audit.add_running_example()
    gaps = _gap_before(running_example_df())
    body = await audit.get(f"/mining/bottlenecks/{lid}")
    got = {b["activity"]: b for b in body["bottlenecks"]}
    for act, secs in gaps.items():
        assert got[act]["avg_duration"] == pytest.approx(np.mean(secs))
        assert got[act]["median_duration"] == pytest.approx(np.median(secs))
        assert got[act]["p95_duration"] == pytest.approx(np.percentile(secs, 95))
        assert got[act]["max_duration"] == pytest.approx(max(secs))
        assert got[act]["frequency"] == len(secs)
    assert set(got) == set(gaps) and "register request" not in got
    assert {"pay compensation", "reject request"} <= set(got)
    waits = {(w["source"], w["target"]): w for w in body["waiting_times"]}
    for edge, secs in ref.edge_durations(running_example_df()).items():
        assert waits[edge]["avg_waiting"] == pytest.approx(np.mean(secs))
        assert waits[edge]["max_waiting"] == pytest.approx(max(secs))


async def test_bottleneck_waiting_time_finds_planted_edge(audit):
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/bottlenecks/{lid}")
    top = body["waiting_times"][0]
    assert (top["source"], top["target"]) == exp["slowest_edge"]
    assert top["avg_waiting"] == exp["slowest_edge_seconds"]


async def test_bottleneck_activity_is_the_one_that_waits(audit):
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/bottlenecks/{lid}")
    flagged = [b["activity"] for b in body["bottlenecks"] if b["is_bottleneck"]]
    assert flagged == [exp["slowest_activity_by_wait"]]
    insights = await audit.get(f"/mining/insights/{lid}")
    titles = [i["title"] for i in insights["insights"] if i["category"] == "bottleneck"]
    assert titles == ['"C" is your biggest bottleneck']


@pytest.mark.xfail(strict=True, reason="A-203: queue mining counts each gap twice (processing of A and wait of B) and invents 60 s")
async def test_queue_mining_does_not_double_count_gaps(audit):
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/queue-mining/{lid}")
    acts = {a["activity"]: a for a in body["per_activity"]}
    per_case = sum(a["actual_avg_wait_time_s"] + a["wait_decomposition"]["processing_s"] for a in acts.values())
    # Wait plus processing over all four steps cannot exceed the case duration.
    assert per_case <= exp["case_duration_seconds"] * 1.01
    # bob only ever completes B; nothing in the data shows a queue at B.
    assert acts["B"]["queue_health"] != "saturated"


async def test_queue_mining_wait_into_activity_matches_reference(audit):
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/queue-mining/{lid}")
    acts = {a["activity"]: a for a in body["per_activity"]}
    assert acts["C"]["actual_avg_wait_time_s"] == exp["slowest_edge_seconds"]
    assert acts["A"]["actual_avg_wait_time_s"] == 0.0
    assert body["summary"]["system_throughput_cases_per_hour"] == pytest.approx(
        exp["n_cases"] / ((29 * DAY + exp["case_duration_seconds"]) / HOUR), rel=1e-3)


# ─── rework ──────────────────────────────────────────────────────────────────


async def test_rework_planted_and_running_example(audit):
    df, exp = syn.rework_log()
    lid = await audit.add_log(df, name="rw.csv")
    body = await audit.get(f"/mining/rework/{lid}")
    assert body["cases_with_rework"] == exp["rework_cases"]
    assert body["total_cases"] == exp["n_cases"]
    assert body["overall_rework_rate"] == exp["rework_rate"] * 100  # percent, not a ratio
    check = next(a for a in body["activities"] if a["activity"] == "Check")
    assert check["cases_with_rework"] == 5 and check["total_occurrences"] == 26
    assert check["avg_repetitions"] == pytest.approx(2.2)
    assert body["self_loops"] == [{"activity": "Check", "count": 6}]

    lid = await audit.add_running_example()
    body = await audit.get(f"/mining/rework/{lid}")
    rc = ref.rework_cases(running_example_df())
    assert body["cases_with_rework"] == len(rc) == 2
    per_act = {a["activity"]: a["cases_with_rework"] for a in body["activities"]}
    for act in {a for acts in rc.values() for a in acts}:
        assert per_act[act] == sum(act in acts for acts in rc.values())


# ─── activity detail ─────────────────────────────────────────────────────────


async def test_activity_detail_running_example(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    body = await audit.get(f"/mining/activity-detail/{lid}/decide")
    assert body["frequency"] == 9 and body["case_count"] == 6
    assert body["avg_duration"] == pytest.approx(np.mean(_gap_before(df)["decide"]))
    dfg = ref.dfg(df)
    assert {s["activity"]: s["frequency"] for s in body["successors"]} == {
        b: n for (a, b), n in dfg.items() if a == "decide"}
    assert {p["activity"]: p["frequency"] for p in body["predecessors"]} == {
        a: n for (a, b), n in dfg.items() if b == "decide"}
    assert body["is_start"] is False and body["is_end"] is False
    assert sum(b["count"] for b in body["duration_histogram"]) == 9
    start = await audit.get(f"/mining/activity-detail/{lid}/" + urllib.parse.quote("register request"))
    assert start["is_start"] is True
    await audit.get(f"/mining/activity-detail/{lid}/nope", expect=404)


async def test_activity_detail_non_ascii_names(audit):
    df, exp = syn.non_ascii_log()
    lid = await audit.add_log(df, name="na.csv")
    for act in ("Prüfung", "承認", "Genehmigung, final", 'Ödeme "hızlı"'):
        body = await audit.get(f"/mining/activity-detail/{lid}/" + urllib.parse.quote(act, safe=""))
        assert body["activity"] == act and body["frequency"] == exp["n_cases"]


@pytest.mark.xfail(strict=True, reason="A-210: an activity name containing '/' cannot be opened in activity detail (404)")
async def test_activity_detail_name_with_slash(audit):
    df, exp = syn.non_ascii_log()
    lid = await audit.add_log(df, name="na.csv")
    # The frontend sends encodeURIComponent(name), which turns "/" into %2F.
    body = await audit.get(f"/mining/activity-detail/{lid}/" + urllib.parse.quote("Заявка/2", safe=""))
    assert body["frequency"] == exp["n_cases"]


# ─── data quality ────────────────────────────────────────────────────────────


async def test_quality_running_example_is_clean(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/mining/quality/{lid}")
    assert body["total_events"] == 42 and body["overall_score"] == 100.0 and body["issues"] == []


@pytest.mark.xfail(strict=True, reason="A-215: quality runs after cleaning, so dropped blank-case rows are never reported")
async def test_quality_reports_rows_dropped_by_the_loader(audit):
    df, exp = perf.blank_case_id_log()
    lid = await audit.add_log(df, name="blank.csv")
    body = await audit.get(f"/mining/quality/{lid}")
    assert body["total_events"] == exp["rows"] or any(
        i["affected_count"] == exp["blank_case_rows"] for i in body["issues"])


@pytest.mark.xfail(strict=True, reason="A-215: the out-of-order check runs on a frame the loader already sorted, so it never fires")
async def test_quality_reports_events_out_of_file_order(audit):
    df, _ = syn.single_case_log()
    df = df.iloc[[0, 2, 1]]  # file says A, C, B; timestamps say A, B, C
    lid = await audit.add_log(df, name="ooo.csv")
    body = await audit.get(f"/mining/quality/{lid}")
    assert any(i["category"] == "timestamps" for i in body["issues"])


# ─── batches and case overlap ────────────────────────────────────────────────


async def test_batches_find_planted_batch(audit):
    df, exp = syn.batching_log()
    lid = await audit.add_log(df, name="batch.csv")
    body = await audit.get(f"/mining/batches/{lid}")
    assert len(body["batches"]) == 1
    b = body["batches"][0]
    assert (b["activity"], b["resource"], b["num_cases"]) == (exp["batch_activity"], exp["batch_resource"], exp["batch_size"])
    assert b["batch_type"] == "Simultaneous"
    assert pd.Timestamp(b["start_time"]) == exp["batch_ts"]


async def test_batches_need_a_resource_column(audit):
    df, _ = syn.handover_free_log()
    lid = await audit.add_log(df, name="nores.csv", resource=None)
    assert (await audit.get(f"/mining/batches/{lid}")) == {"batches": []}


async def test_case_overlap_matches_pm4py_per_case_count(audit):
    """FlowMiner returns pm4py's per-case overlap count (the case itself included)."""
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/case-overlap/{lid}")
    starts = [i * DAY for i in range(exp["n_cases"])]
    span = exp["case_duration_seconds"]
    expected = [sum(1 for t in starts if abs(t - s) <= span) for s in starts]
    assert body["overlaps"] == expected
    assert body["max_overlap"] == 11 and body["avg_overlap"] == 10.0


@pytest.mark.xfail(strict=True, reason="A-208: 'concurrent cases' is a per-case overlap count; true peak concurrency is 6, API says 11")
async def test_case_overlap_peak_is_true_concurrency(audit):
    df, exp = syn.bottleneck_log()
    lid = await audit.add_log(df, name="bn.csv")
    body = await audit.get(f"/mining/case-overlap/{lid}")
    # A new case starts every day and lasts 5 days 2 hours, so at most 6 are open at once.
    assert body["max_overlap"] == 6


# ─── performance spectrum and dotted chart ───────────────────────────────────


async def test_performance_spectrum_running_example(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/mining/performance-spectrum/{lid}")
    tr = ref.traces(running_example_df())
    assert {c["case_id"]: tuple(e["activity"] for e in c["events"]) for c in body["cases"]} == tr


@pytest.mark.xfail(strict=True, reason="A-209: performance spectrum silently keeps the first 100 case ids and says nothing")
async def test_performance_spectrum_discloses_truncation(audit):
    df, exp = perf.many_cases_log(150)
    lid = await audit.add_log(df, name="many.csv")
    body = await audit.get(f"/mining/performance-spectrum/{lid}")
    assert len(body["cases"]) == exp["n_cases"] or body.get("total_cases") == exp["n_cases"]


async def test_dotted_chart_running_example(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    body = await audit.get(f"/mining/dotted-chart/{lid}")
    assert len(body["events"]) == 42 and body["case_count"] == 6
    assert set(body["activities"]) == set(df["activity"])
    assert set(body["resources"]) == set(df["resource"])
    ts = pd.to_datetime([e["timestamp"] for e in body["events"]], utc=True)
    assert ts.is_monotonic_increasing
    assert pd.Timestamp(body["time_range"]["start"]) == df["timestamp"].min()


@pytest.mark.xfail(strict=True, reason="A-209: dotted chart caps at 10,000 events but reports the full case count and range")
async def test_dotted_chart_discloses_truncation(audit):
    df, exp = perf.many_cases_log(2600)  # 10,400 events
    lid = await audit.add_log(df, name="big.csv")
    body = await audit.get(f"/mining/dotted-chart/{lid}")
    shown = len(body["events"])
    assert shown == exp["n_events"] or body.get("total_events") == exp["n_events"]
