"""Track 1 audit: the ``competitive`` router (app/api/process_analytics.py).

Every test calls the real REST endpoint through the ASGI test client. Expected
values come from planted logs (tests/audit/ground_truth/synthetic.py) or from
plain pandas (tests/audit/ground_truth/reference.py), never from FlowMiner's
own code.

The venv has no Rust accelerator, so the endpoints take their pandas
fallback. The shared stack takes the accelerated path. Tests marked
"accelerated path" swap in a numpy copy of the Rust ``compute_transitions``
contract (analytics_competitive_fake_accel.py) to cover that branch.

Wrong results are xfail(strict) with a finding id A-5NN.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.audit.analytics_competitive_fake_accel import enable_fake_accel
from tests.audit.analytics_support import DAY, HOUR, running_example_df
from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

pytestmark = pytest.mark.asyncio


def _rows(cases: dict[str, list[tuple[str, float, str]]]) -> pd.DataFrame:
    """Build a log from {case: [(activity, hours since T0, resource), ...]}."""
    t0 = pd.Timestamp("2024-01-01T08:00:00Z")
    rows = []
    for cid, events in cases.items():
        for act, hours, res in events:
            rows.append({"case": cid, "activity": act,
                         "timestamp": (t0 + pd.Timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "resource": res})
    return pd.DataFrame(rows)


def _dwell_before(df: pd.DataFrame) -> dict[str, list[float]]:
    """Reference: seconds from the previous event in its case to each event,
    keyed by the later activity (the Bottlenecks page measure since A-202)."""
    d = ref.normalise(df)
    out: dict[str, list[float]] = {}
    for _c, g in d.groupby("case", sort=False):
        acts, ts = list(g["activity"]), list(g["timestamp"])
        for i in range(1, len(acts)):
            out.setdefault(acts[i], []).append((ts[i] - ts[i - 1]).total_seconds())
    return out


def _dwell_after(df: pd.DataFrame) -> dict[str, list[float]]:
    """Reference: seconds from each event to the next event in its case."""
    d = ref.normalise(df)
    out: dict[str, list[float]] = {}
    for _c, g in d.groupby("case", sort=False):
        acts, ts = list(g["activity"]), list(g["timestamp"])
        for i in range(len(acts) - 1):
            out.setdefault(acts[i], []).append((ts[i + 1] - ts[i]).total_seconds())
    return out


# ─── What-if bottleneck ──────────────────────────────────────────────────────


async def test_whatif_planted_bottleneck(audit):
    df, exp = syn.bottleneck_log(30)
    lid = await audit.add_log(df, name="bottleneck.csv")
    body = await audit.post("/competitive/whatif-bottleneck",
                            {"event_log_id": lid, "activity": "C", "speedup_pct": 50})
    orig = exp["case_duration_seconds"]
    assert body["original_case_avg_seconds"] == pytest.approx(orig)
    # C comes after the 5-day wait, which is what "dwell" measures: the gap
    # from the previous event to the activity, as on the Bottlenecks page
    # (A-202). Until wave 2 it was the gap after, so this test used B.
    assert body["activity_avg_dwell_seconds"] == pytest.approx(5 * DAY)
    assert body["activity_new_dwell_seconds"] == pytest.approx(2.5 * DAY)
    assert body["saving_per_case_seconds"] == pytest.approx(2.5 * DAY)
    assert body["new_case_avg_seconds"] == pytest.approx(orig - 2.5 * DAY)
    assert body["total_saving_seconds"] == pytest.approx(30 * 2.5 * DAY)
    assert body["pct_improvement"] == pytest.approx(2.5 * DAY / orig * 100)
    assert body["activity_occurrences"] == 30
    assert body["cases_affected"] == body["cases_total"] == 30


async def test_whatif_unknown_activity_is_404(audit):
    df, _ = syn.bottleneck_log(3)
    lid = await audit.add_log(df)
    r = await audit.raw("POST", "/competitive/whatif-bottleneck",
                        {"event_log_id": lid, "activity": "nope", "speedup_pct": 50})
    assert r.status_code == 404


async def test_whatif_dwell_matches_bottlenecks_page(audit):
    """The Bottlenecks page preselects its top activity into the what-if
    slider, so both must use the same per-activity duration."""
    lid = await audit.add_running_example()
    bn = await audit.get(f"/mining/bottlenecks/{lid}")
    decide = next(b for b in bn["bottlenecks"] if b["activity"] == "decide")
    body = await audit.post("/competitive/whatif-bottleneck",
                            {"event_log_id": lid, "activity": "decide", "speedup_pct": 10})
    assert body["activity_avg_dwell_seconds"] == pytest.approx(decide["avg_duration"])
    expected = np.mean(_dwell_before(running_example_df())["decide"])
    assert body["activity_avg_dwell_seconds"] == pytest.approx(expected)


# Since A-202 an activity's dwell is the gap from the previous event, so the
# events without one are those that start a case (A-502 was the same bug for
# case-ending events under the old gap-after measure).
_PARTIAL_FIRST = {
    # B comes 2 h after A in four cases and starts the case in four.
    **{f"x{i}": [("A", 0, "r"), ("B", 2, "r"), ("C", 3, "r")] for i in range(4)},
    **{f"y{i}": [("B", 0, "r"), ("C", 1, "r")] for i in range(4)},
}


async def test_whatif_dwell_ignores_first_events_python_path(audit):
    lid = await audit.add_log(_rows(_PARTIAL_FIRST))
    body = await audit.post("/competitive/whatif-bottleneck",
                            {"event_log_id": lid, "activity": "B", "speedup_pct": 50})
    assert body["activity_avg_dwell_seconds"] == pytest.approx(2 * HOUR)
    assert body["activity_occurrences"] == 8 and body["cases_affected"] == 8


async def test_whatif_dwell_ignores_first_events_accelerated_path(audit, monkeypatch):
    enable_fake_accel(monkeypatch)
    lid = await audit.add_log(_rows(_PARTIAL_FIRST))
    body = await audit.post("/competitive/whatif-bottleneck",
                            {"event_log_id": lid, "activity": "B", "speedup_pct": 50})
    # Counting the four case-starting B events as 0 s would give 1 h.
    assert body["activity_avg_dwell_seconds"] == pytest.approx(2 * HOUR)


# ─── Transition cache used by the accelerated path ──────────────────────────


def _frame(gap_hours: float, n_cases: int = 4) -> pd.DataFrame:
    rows = []
    for i in range(n_cases):
        for j, a in enumerate("ABC"):
            rows.append({"case:concept:name": f"c{i}", "concept:name": a,
                         "time:timestamp": pd.Timestamp("2024-01-01", tz="UTC")
                         + pd.Timedelta(hours=gap_hours * j + i)})
    return pd.DataFrame(rows)


def test_transition_cache_survives_address_reuse(monkeypatch):
    """``get_transitions`` caches by ``id(df)`` and never checks that the
    cached entry belongs to the frame it is handed. CPython reuses the address
    of a freed object, so a later request's frame can hit a dead frame's
    entry. Replaying the request pattern (shallow copy of a long-lived cached
    frame, use, drop) in a loop returned another frame's durations in 184 of
    300 lookups. Here ``id`` is pinned to one value so the reuse is
    deterministic.
    """
    from app.services import transition_cache

    enable_fake_accel(monkeypatch)
    monkeypatch.setattr(transition_cache, "id", lambda _obj: 4242, raising=False)
    first = transition_cache.get_transitions(_frame(1))
    assert np.allclose(first.duration_secs[~first.is_last], HOUR)
    second_df = _frame(2)
    second = transition_cache.get_transitions(second_df)
    assert np.allclose(second.duration_secs[~second.is_last], 2 * HOUR)


async def test_accelerated_path_parity_running_example(audit, monkeypatch):
    """Competitive endpoints that use the transition cache return the same
    numbers on both code paths. The transition cache and the result cache
    are cleared before every call, so each path computes its own answer."""
    from app.api._mining_deps import _clear_cache_for_event_log
    from app.services import transition_cache

    lid = await audit.add_running_example()
    calls = [
        ("GET", f"/competitive/automation-candidates/{lid}", None, {}),
        ("GET", f"/competitive/activity-treemap/{lid}", None, {"activity": "decide"}),
        ("GET", f"/competitive/app-team-heatmap/{lid}", None, {"app_column": "concept:name"}),
        ("POST", "/competitive/hierarchy", {"event_log_id": lid, "rules": [{"pattern": "^exam", "bucket": "E"}]}, {}),
    ]

    async def run_all():
        out = []
        for method, path, body, params in calls:
            transition_cache.clear_cache()
            _clear_cache_for_event_log(lid)
            r = await audit.raw(method, path, body, **params)
            assert r.status_code == 200, r.text
            out.append(r.json())
        return out

    python_path = await run_all()
    enable_fake_accel(monkeypatch)
    accelerated = await run_all()
    assert accelerated == python_path


# ─── Automation candidates ───────────────────────────────────────────────────


async def test_automation_candidates_formula(audit):
    """Savings are priced on work time only (A-503). The planted log has one
    timestamp per event, so it records no work time. Nothing is priced until
    the caller gives the hands-on minutes per run, and B's 5-day wait before
    C is reported as a gap, never as work."""
    df, _ = syn.bottleneck_log(30)
    lid = await audit.add_log(df)
    body = await audit.get(f"/competitive/automation-candidates/{lid}",
                           hourly_cost=50, automation_rate=0.7)
    assert body["work_time_source"] == "none"
    assert body["total_cases"] == 30
    by_act = {c["activity"]: c for c in body["candidates"]}
    b = by_act["B"]
    assert b["frequency"] == 30 and b["cases"] == 30
    assert b["avg_gap_to_next_seconds"] == pytest.approx(5 * DAY)
    assert b["work_time_basis"] is None
    assert b["estimated_hours_saved"] is None and b["estimated_cost_saved"] is None
    # D ends every case. It still runs 30 times (A-515) and has no gap.
    assert by_act["D"]["frequency"] == 30
    assert by_act["D"]["avg_gap_to_next_seconds"] is None

    priced = await audit.get(f"/competitive/automation-candidates/{lid}",
                             hourly_cost=50, automation_rate=0.7, minutes_per_run=6)
    assert priced["minutes_per_run_used"] == 6
    assert {c["activity"] for c in priced["candidates"]} == {"A", "B", "C", "D"}
    for c in priced["candidates"]:
        # 30 runs x 6 min = 3 h of work; 70 % automatable; 50 per hour.
        assert c["work_time_basis"] == "assumed"
        assert c["total_work_seconds"] == pytest.approx(30 * 360)
        assert c["estimated_hours_saved"] == pytest.approx(3 * 0.7)
        assert c["estimated_cost_saved"] == pytest.approx(3 * 0.7 * 50)


def test_readiness_score_penalises_rework():
    from app.api.process_analytics import _compute_readiness_score

    freqs = pd.Series({"A": 10, "B": 10}, name="frequency")
    durs = pd.Series({"A": 60.0, "B": 60.0}, name="avg_duration")
    common = dict(freq=10, avg_dur=60.0, total_time=600.0, all_freqs=freqs, all_durs=durs,
                  case_count=10, total_cases=20, variant_breadth=10)
    no_rework = _compute_readiness_score(rework_rates={"A": 0.0}, **common)
    heavy_rework = _compute_readiness_score(rework_rates={"A": 100.0}, **common)
    # Docstring: 0 % rework scores 1.0 on that signal, 50 %+ scores 0, weight 0.25.
    assert no_rework - heavy_rework == pytest.approx(25.0)


# ─── Variant evolution ───────────────────────────────────────────────────────


async def test_variant_evolution_running_example(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/competitive/variant-evolution/{lid}", granularity="month")
    starts = ref.normalise(running_example_df()).groupby("case")["timestamp"].min()
    per_month = starts.dt.strftime("%Y-%m").value_counts().to_dict()
    assert {b["period"]: b["total_cases"] for b in body["buckets"]} == per_month


async def test_variant_evolution_planted_drift(audit):
    df, exp = syn.drift_log()
    lid = await audit.add_log(df, name="drift.csv")
    body = await audit.get(f"/competitive/variant-evolution/{lid}", granularity="month")
    buckets = {b["period"]: b for b in body["buckets"]}
    assert sum(b["total_cases"] for b in body["buckets"]) == exp["n_cases"]
    assert buckets["2024-01"]["top_variants"][0]["signature"] == "A → B → C"
    # The change lands on 2024-04-30: April holds 29 old cases and 1 new one.
    april = buckets["2024-04"]
    assert april["total_cases"] == 30
    assert april["top_variants"][0] == {"rank": 1, "signature": "A → B → C", "case_count": 29}
    assert april["top_variants"][1]["signature"] == "A → X → Y → C"
    assert buckets["2024-05"]["top_variants"][0]["signature"] == "A → X → Y → C"


# ─── Attribute histogram ─────────────────────────────────────────────────────


async def test_attribute_histogram_numeric_counts_events(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/competitive/attribute-histogram/{lid}", attribute="cost:total", bins=4)
    costs = running_example_df()["cost"]
    assert body["is_numeric"] is True
    assert body["min"] == costs.min() and body["max"] == costs.max()
    counts, _edges = np.histogram(costs.astype(float), bins=4)
    assert [b["count"] for b in body["buckets"]] == counts.tolist()
    # Event counts, as the popover tooltip says ("N events").
    assert sum(b["count"] for b in body["buckets"]) == len(costs)


async def test_attribute_histogram_categorical(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/competitive/attribute-histogram/{lid}", attribute="org:resource", bins=3)
    top3 = running_example_df()["resource"].value_counts().head(3)
    assert body["is_numeric"] is False
    assert [(b["label"], b["count"]) for b in body["buckets"]] == list(top3.items())


async def test_attribute_histogram_unknown_attribute_404(audit):
    lid = await audit.add_running_example()
    r = await audit.raw("GET", f"/competitive/attribute-histogram/{lid}", attribute="nope")
    assert r.status_code == 404


# ─── Activity treemap ────────────────────────────────────────────────────────


async def test_activity_treemap_split_by_resource(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/competitive/activity-treemap/{lid}", activity="check ticket")
    df = running_example_df()
    d = ref.normalise(df)
    d["_next"] = d.groupby("case")["timestamp"].shift(-1)
    d["_dwell"] = (d["_next"] - d["timestamp"]).dt.total_seconds()
    sub = d[d["activity"] == "check ticket"]
    expected = {r: (len(g), g["_dwell"].mean()) for r, g in sub.groupby("resource")}
    got = {c["label"]: (c["value"], c["avg_duration_seconds"]) for c in body["cells"]}
    assert set(got) == set(expected)
    for res, (n, avg) in expected.items():
        assert got[res][0] == n
        assert got[res][1] == pytest.approx(avg)


# ─── Case Gantt ──────────────────────────────────────────────────────────────


async def test_case_gantt_running_example(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/competitive/case-gantt/{lid}", limit=200)
    traces = ref.traces(running_example_df())
    assert body["total"] == 6
    assert {c["case_id"]: tuple(e["activity"] for e in c["events"]) for c in body["cases"]} == traces
    for case in body["cases"]:
        ev = case["events"]
        for a, b in zip(ev, ev[1:]):
            assert a["end"] == b["start"]
        assert ev[-1]["start"] == ev[-1]["end"] == case["end"]


async def test_case_gantt_keeps_file_order_on_tied_timestamps(audit):
    df, exp = syn.duplicate_timestamp_log()
    lid = await audit.add_log(df)
    body = await audit.get(f"/competitive/case-gantt/{lid}", limit=50)
    assert all(tuple(e["activity"] for e in c["events"]) == exp["variant"] for c in body["cases"])


# ─── Cohort significance ─────────────────────────────────────────────────────


async def test_cohort_significance_duration_matches_scipy(audit):
    from scipy import stats

    df, exp = syn.sla_log()
    lid = await audit.add_log(df)
    a = [f"c{d:02d}" for d in range(1, 6)]
    b = [f"c{d:02d}" for d in range(6, 11)]
    body = await audit.post("/competitive/cohort-significance",
                            {"event_log_id": lid, "cohort_a_cases": a, "cohort_b_cases": b})
    dur = next(r for r in body["results"] if r["metric"] == "avg_case_duration_seconds")
    durations = ref.case_durations(df)
    assert dur["cohort_a_value"] == pytest.approx(durations[a].mean())
    assert dur["cohort_b_value"] == pytest.approx(durations[b].mean())
    p = stats.mannwhitneyu(durations[a], durations[b], alternative="two-sided").pvalue
    assert dur["p_value"] == pytest.approx(p)
    assert dur["p_value"] == pytest.approx(2 / 252)  # exact test, complete separation
    assert dur["significant"] is True


async def test_cohort_significance_rework_matches_scipy(audit):
    from scipy.stats import chi2_contingency

    df, exp = syn.rework_log(n_cases=20, n_rework=5)
    lid = await audit.add_log(df)
    a = [f"c{i:03d}" for i in range(10)]       # 5 of 10 rework
    b = [f"c{i:03d}" for i in range(10, 20)]   # 0 of 10
    body = await audit.post("/competitive/cohort-significance",
                            {"event_log_id": lid, "cohort_a_cases": a, "cohort_b_cases": b})
    rw = next(r for r in body["results"] if r["metric"] == "rework_rate")
    assert rw["cohort_a_value"] == 0.5 and rw["cohort_b_value"] == 0.0
    assert rw["p_value"] == pytest.approx(chi2_contingency([[5, 5], [0, 10]])[1])


async def test_cohort_significance_ignores_unknown_case_ids(audit):
    df, _ = syn.rework_log(n_cases=20, n_rework=5)
    lid = await audit.add_log(df)
    a = [f"c{i:03d}" for i in range(5)] + [f"ghost{i}" for i in range(5)]
    b = [f"c{i:03d}" for i in range(10, 20)]
    body = await audit.post("/competitive/cohort-significance",
                            {"event_log_id": lid, "cohort_a_cases": a, "cohort_b_cases": b})
    rw = next(r for r in body["results"] if r["metric"] == "rework_rate")
    # All five real cases in cohort A have rework. Today: 5 / 10 = 0.5.
    assert rw["cohort_a_value"] == 1.0


# ─── Inter-app graph and app x team heatmap ──────────────────────────────────


async def test_inter_app_graph_counts_switches(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/competitive/inter-app-graph/{lid}", app_column="org:resource")
    got = {(e["source_app"], e["target_app"]): e["count"] for e in body["edges"]}
    assert got == dict(ref.handovers(running_example_df()))


async def test_inter_app_graph_dwell_is_time_on_source_app(audit):
    df = _rows({"c1": [("open", 0, "Excel"), ("edit", 1, "Excel"), ("save", 2, "Excel"), ("send", 3, "Outlook")]})
    df["application"] = df["resource"]
    lid = await audit.add_log(df)
    body = await audit.get(f"/competitive/inter-app-graph/{lid}")
    edge = body["edges"][0]
    assert (edge["source_app"], edge["target_app"], edge["count"]) == ("Excel", "Outlook", 1)
    # Docstring and UI: "avg dwell = time spent on the source app segment
    # before switching". The Excel segment runs 0 h -> 3 h. Today: 1 h.
    assert edge["avg_dwell_seconds"] == pytest.approx(3 * HOUR)


async def test_app_team_heatmap_sums_dwell(audit):
    lid = await audit.add_running_example()
    body = await audit.get(f"/competitive/app-team-heatmap/{lid}", app_column="concept:name")
    d = ref.normalise(running_example_df())
    d["_dwell"] = (d.groupby("case")["timestamp"].shift(-1) - d["timestamp"]).dt.total_seconds()
    expected = d.dropna(subset=["_dwell"]).groupby(["resource", "activity"])["_dwell"].sum()
    got = {(c["team"], c["app"]): c["seconds"] for c in body["cells"]}
    assert got == pytest.approx(expected.to_dict())


async def test_inter_app_graph_needs_the_column(audit):
    lid = await audit.add_running_example()
    r = await audit.raw("GET", f"/competitive/inter-app-graph/{lid}")
    assert r.status_code == 404


# ─── Filter expression ───────────────────────────────────────────────────────


def _cases_with(df: pd.DataFrame, activity: str) -> set[str]:
    return {c for c, t in ref.traces(df).items() if activity in t}


async def test_filter_expression_basics(audit):
    lid = await audit.add_running_example()
    df = running_example_df()
    dur = ref.case_durations(df)

    async def run(expr):
        body = await audit.post("/competitive/filter-expression", {"event_log_id": lid, "expression": expr})
        assert body["total_in_log"] == 6
        return set(body["case_ids"]), body["warnings"]

    assert await run('activity = "reject request"') == (_cases_with(df, "reject request"), [])
    assert await run('activity != "reject request"') == (set(dur.index) - _cases_with(df, "reject request"), [])
    assert await run("case.duration > 10d") == (set(dur[dur > 10 * DAY].index), [])
    assert await run('case.start >= "2011-01-01"') == ({"4", "5", "6"}, [])
    assert await run('resource = "Sue"') == ({c for c, g in ref.normalise(df).groupby("case") if "Sue" in set(g["resource"])}, [])
    combo, warn = await run('(activity = "reject request" or activity = "pay compensation") and case.duration < 9d')
    assert combo == set(dur[dur < 9 * DAY].index) and warn == []
    assert await run("attr.cost:total > 300") == (set(), [])  # first event of every case costs 50


async def test_filter_expression_typo_warns(audit):
    lid = await audit.add_running_example()
    body = await audit.post("/competitive/filter-expression", {"event_log_id": lid, "expression": 'activty = "decide"'})
    # Unknown metrics match every case, with a warning the bar shows.
    assert body["total_matched"] == 6
    assert any("Unknown metric" in w for w in body["warnings"])


async def test_filter_expression_activity_contains(audit):
    lid = await audit.add_running_example()
    body = await audit.post("/competitive/filter-expression",
                            {"event_log_id": lid, "expression": 'activity contains "examine"'})
    # Every case has "examine casually" or "examine thoroughly".
    assert set(body["case_ids"]) == {"1", "2", "3", "4", "5", "6"}


async def test_filter_expression_non_ascii(audit):
    df, exp = syn.non_ascii_log()
    lid = await audit.add_log(df)
    body = await audit.post("/competitive/filter-expression", {"event_log_id": lid, "expression": 'activity = "承認"'})
    assert body["total_matched"] == exp["n_cases"] and body["warnings"] == []


# ─── Hierarchy ───────────────────────────────────────────────────────────────


async def test_hierarchy_buckets(audit):
    lid = await audit.add_running_example()
    rules = [{"pattern": "^examine", "bucket": "Examine"}, {"pattern": "^(decide|reinitiate)", "bucket": "Decide"}]
    body = await audit.post("/competitive/hierarchy", {"event_log_id": lid, "rules": rules})
    df = running_example_df()
    dwell = _dwell_after(df)

    def bucket(a):
        return "Examine" if a.startswith("examine") else "Decide" if a in ("decide", "reinitiate request") else "other"

    got = {b["bucket"]: b for b in body["buckets"]}
    for name in ("Examine", "Decide", "other"):
        acts = {a for a in df["activity"].unique() if bucket(a) == name}
        assert got[name]["activity_count"] == len(acts)
        assert got[name]["total_events"] == int(df["activity"].isin(acts).sum())
        vals = [v for a in acts for v in dwell.get(a, [])]
        assert got[name]["avg_duration_seconds"] == pytest.approx(np.mean(vals))


# ─── Edge-case logs: no endpoint may fail ────────────────────────────────────


_EDGE = ["single_case", "duplicate_timestamps", "mixed_timezones", "dst", "non_ascii"]


@pytest.mark.parametrize("kind", _EDGE)
async def test_competitive_endpoints_survive_edge_logs(audit, kind):
    df, exp = syn.ALL_GENERATORS[kind]()
    lid = await audit.add_log(df, name=f"{kind}.csv")
    first_act = str(ref.normalise(df)["activity"].iloc[0])
    cases = sorted(ref.traces(df))
    calls = [
        ("POST", "/competitive/whatif-bottleneck", {"event_log_id": lid, "activity": first_act, "speedup_pct": 30}, {}),
        ("GET", f"/competitive/automation-candidates/{lid}", None, {}),
        ("GET", f"/competitive/variant-evolution/{lid}", None, {"granularity": "week"}),
        ("GET", f"/competitive/attribute-histogram/{lid}", None, {"attribute": "org:resource"}),
        ("GET", f"/competitive/activity-treemap/{lid}", None, {"activity": first_act}),
        ("GET", f"/competitive/case-gantt/{lid}", None, {}),
        ("POST", "/competitive/cohort-significance", {"event_log_id": lid, "cohort_a_cases": cases[:1], "cohort_b_cases": cases[1:]}, {}),
        ("GET", f"/competitive/app-team-heatmap/{lid}", None, {"app_column": "concept:name"}),
        ("POST", "/competitive/filter-expression", {"event_log_id": lid, "expression": "case.duration >= 0s"}, {}),
        ("POST", "/competitive/hierarchy", {"event_log_id": lid, "rules": [{"pattern": ".", "bucket": "all"}]}, {}),
    ]
    for method, path, body, params in calls:
        r = await audit.raw(method, path, body, **params)
        assert r.status_code == 200, f"{kind} {path}: {r.status_code} {r.text[:300]}"
    fe = await audit.post("/competitive/filter-expression", {"event_log_id": lid, "expression": "case.duration >= 0s"})
    assert fe["total_matched"] == len(cases)


async def test_whatif_uses_true_durations_across_offsets(audit):
    """Mixed offsets and DST: durations are true elapsed time, not wall clock.

    The Start -> End gap belongs to End (the gap before it, A-202)."""
    for gen in (syn.mixed_timezone_log, syn.dst_log):
        df, exp = gen()
        lid = await audit.add_log(df)
        body = await audit.post("/competitive/whatif-bottleneck",
                                {"event_log_id": lid, "activity": "End", "speedup_pct": 100})
        expected = np.mean(list(exp["durations_seconds"].values()))
        assert body["original_case_avg_seconds"] == pytest.approx(expected)
        assert body["activity_avg_dwell_seconds"] == pytest.approx(expected)
