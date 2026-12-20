"""Honest numbers: time between visits and the case rule for severity.

The synthetic clinic log has 100 cases Register -> Triage -> Treat ->
Release, an hour or a few hours apart. Thirty cases come back 60 days after
Release ("Return ER") and are released again. The gap Release -> Return ER
is time the patient spent at home, so it must never rank as a wait to cut.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.services import blueprint as bp
from app.services.bottleneck import BottleneckService
from app.services.evidence_rules import (
    CRITICAL_MIN_CASES,
    RETURN_VISIT_LABEL,
    calibrate_bottleneck_severity,
    calibrate_severity,
    classify_edges,
    detect_return_visits,
    is_return_name,
    max_severity,
    sample_label,
)
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.mining_engine import MiningEngine

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def _frame(rows: list[tuple[str, str, datetime]]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL])
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    return df


def _clinic(n: int = 100, returns: int = 30, return_name: str = "Return ER") -> pd.DataFrame:
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        steps = [
            ("Register", t),
            ("Triage", t + timedelta(minutes=30)),
            ("Treat", t + timedelta(hours=2)),
            ("Release", t + timedelta(hours=6 + (i % 5))),
        ]
        if i < returns:
            back = t + timedelta(days=60)
            steps += [(return_name, back), ("Release", back + timedelta(hours=3))]
        rows += [(f"c{i}", a, ts) for a, ts in steps]
    return _frame(rows)


# ─── Time between visits ─────────────────────────────────────────────────────


def test_return_names():
    for name in ["Return ER", "Readmission", "Re-open ticket", "Reopen", "Resubmit claim", "Re-entry", "Patient came back"]:
        assert is_return_name(name), name
    for name in ["Register", "Release A", "Treat", "Retail check"]:
        assert not is_return_name(name), name


def test_detects_return_edge_on_clinic_log():
    visits = detect_return_visits(_clinic())
    assert visits.edges == {("Release", "Return ER")}
    assert visits.activities == {"Return ER"}
    assert "usually ends the case" in visits.reasons[("Release", "Return ER")]


def test_data_signal_without_a_return_name():
    # Same shape, but the step after the gap has a neutral name: the case
    # had ended and the gap is far longer than any step, so it still counts.
    visits = detect_return_visits(_clinic(return_name="Leucocytes"))
    assert ("Release", "Leucocytes") in visits.edges


def test_name_alone_is_not_enough():
    # "Return goods" an hour after "Receive goods" is a normal step.
    rows = []
    for i in range(40):
        t = T0 + timedelta(days=i)
        rows += [(f"p{i}", "Order", t), (f"p{i}", "Receive goods", t + timedelta(hours=5))]
        if i % 2 == 0:
            rows.append((f"p{i}", "Return goods", t + timedelta(hours=6)))
        rows.append((f"p{i}", "Pay invoice", t + timedelta(hours=8)))
    assert not detect_return_visits(_frame(rows))


def test_classify_edges_rule_table():
    end = {"Release": 0.9, "Treat": 0.0}
    med = {("Release", "Return ER"): 100.0, ("Treat", "Return ER"): 5000.0, ("Treat", "Release"): 5000.0,
           ("Release", "Lab"): 5000.0}
    out = classify_edges(med, end, global_median_gap=100.0)
    assert ("Release", "Return ER") in out  # named, case had ended
    assert ("Treat", "Return ER") in out  # named, gap 50x the median
    assert ("Treat", "Release") not in out  # no name, case still open
    assert ("Release", "Lab") in out  # no name, but ended and a long gap


def test_bottlenecks_never_flag_a_return_visit():
    res = BottleneckService().analyze_bottlenecks(_clinic())
    # Left out of the ranking by default and listed on its own.
    assert all(b["activity"] != "Return ER" for b in res["bottlenecks"])
    assert res["include_return_visits"] is False
    [ret] = res["return_visit_activities"]
    assert ret["activity"] == "Return ER"
    assert ret["label"] == RETURN_VISIT_LABEL
    assert "usually ends the case" in ret["reason"]
    assert ret["return_visit"] is True
    assert ret["is_bottleneck"] is False
    # Included on request, still never flagged.
    inc = BottleneckService().analyze_bottlenecks(_clinic(), include_return_visits=True)
    again = next(b for b in inc["bottlenecks"] if b["activity"] == "Return ER")
    assert again["return_visit"] is True
    assert again["is_bottleneck"] is False
    assert inc["include_return_visits"] is True
    wait = next(w for w in res["waiting_times"] if w["source"] == "Release" and w["target"] == "Return ER")
    assert wait["return_visit"] is True
    assert [(r["source"], r["target"]) for r in res["return_visits"]] == [("Release", "Return ER")]
    assert res["return_visits"][0]["label"] == RETURN_VISIT_LABEL
    assert all(s["activity"] != "Return ER" for s in res["dbsm_scores"])


def test_insights_report_return_visits_apart():
    out = MiningEngine().generate_insights(_clinic())
    insights = out["insights"]
    waits = [i for i in insights if i["category"] == "waiting_time"]
    assert all("Return ER" not in i["title"] for i in waits)
    assert all("Return ER" not in (i.get("impact_estimate") or "") for i in insights if i["category"] != "return_visit")
    ret = [i for i in insights if i["category"] == "return_visit"]
    assert len(ret) == 1
    assert ret[0]["severity"] == "info"
    assert "not a queue" in ret[0]["title"]
    assert "30 of 100 cases" in ret[0]["description"]


def _blueprint(df: pd.DataFrame, **kw) -> dict:
    return bp.price(bp.measure(df), event_log_id="log", **kw)


def test_blueprint_leaves_return_visits_out_by_default():
    res = _blueprint(_clinic())
    titles = [i["title"] for i in res["items"]]
    assert not any("Return ER" in t for t in titles)
    assert [(v["source_activity"], v["activity"]) for v in res["return_visits"]] == [("Release", "Return ER")]
    assert res["return_visits"][0]["included"] is False
    assert res["include_return_visits"] is False
    assert any("time between visits" in n for n in res["notes"])
    # The totals don't count them.
    assert res["summary"]["total_hours_per_year"] == pytest.approx(sum(i["hours_per_year"] for i in res["items"]))


def test_blueprint_toggle_puts_them_back_with_the_caveat():
    off = _blueprint(_clinic())
    on = _blueprint(_clinic(), include_return_visits=True)
    item = next(i for i in on["items"] if i["activity"] == "Return ER")
    assert item["return_visit"] is True
    assert "not a queue" in item["title"]
    assert "not a saving" in item["why"]
    assert on["summary"]["total_hours_per_year"] > off["summary"]["total_hours_per_year"]


# ─── Severity needs enough cases ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "cases,total,expected",
    [
        (1, 1050, "info"),
        (4, 10, "info"),
        (5, 1000, "warning"),
        (19, 100, "warning"),
        (20, 100, "critical"),
        (20, 2000, "warning"),  # 1% is under the 2% share for critical
        (6, 6, "warning"),
    ],
)
def test_max_severity(cases, total, expected):
    assert max_severity(cases, total) == expected


def test_calibrate_caps_and_labels():
    assert calibrate_severity("critical", 1, 1050) == ("info", "Based on 1 case of 1,050.")
    assert calibrate_severity("critical", 10, 100) == ("warning", None)
    assert calibrate_severity("critical", 200, 1000) == ("critical", None)
    # Never raises a finding.
    assert calibrate_severity("info", 500, 1000) == ("info", None)
    assert sample_label(3) == "Based on 3 cases."


def test_bottleneck_vocabulary():
    assert calibrate_bottleneck_severity("critical", 6, 6) == "high"
    assert calibrate_bottleneck_severity("medium", 2, 1000) == "low"
    assert calibrate_bottleneck_severity("critical", CRITICAL_MIN_CASES, 100) == "critical"


def test_small_log_has_no_critical_finding():
    rows = []
    for i in range(6):
        t = T0 + timedelta(days=i)
        rows += [(f"r{i}", "register", t), (f"r{i}", "decide", t + timedelta(days=6 + i)),
                 (f"r{i}", "pay", t + timedelta(days=7 + i))]
    insights = MiningEngine().generate_insights(_frame(rows))["insights"]
    assert insights
    assert all(i["severity"] != "critical" for i in insights)


def test_single_case_wait_is_info_with_its_sample():
    # 1,000 quick cases and one with a 30-day wait between B and C.
    rows = []
    for i in range(1000):
        t = T0 + timedelta(hours=i)
        rows += [(f"c{i}", "A", t), (f"c{i}", "B", t + timedelta(minutes=10)), (f"c{i}", "C", t + timedelta(minutes=20))]
    t = T0 + timedelta(days=60)
    rows += [("slow", "A", t), ("slow", "B", t + timedelta(minutes=10)), ("slow", "X", t + timedelta(days=30)),
             ("slow", "C", t + timedelta(days=30, minutes=5))]
    insights = MiningEngine().generate_insights(_frame(rows))["insights"]
    for i in insights:
        if "X" in (i.get("related_activities") or []):
            assert i["severity"] == "info", i["title"]
            assert i["cases"] == 1


def test_blueprint_repeat_after_a_return_is_a_new_visit():
    # On return the patient is released again: that second Release follows
    # "Return ER", not a loop. But a test done again after coming back is
    # also a new visit, so the time at home must not count as rework.
    rows = []
    for i in range(60):
        t = T0 + timedelta(days=i)
        rows += [(f"c{i}", "Register", t), (f"c{i}", "Lab", t + timedelta(hours=1)),
                 (f"c{i}", "Release", t + timedelta(hours=5))]
        if i < 30:
            back = t + timedelta(days=60)
            rows += [(f"c{i}", "Lab", back), (f"c{i}", "Release", back + timedelta(hours=2))]
    res = _blueprint(_frame(rows))
    lab = [i for i in res["items"] if i["kind"] == "rework" and i["activity"] == "Lab"]
    assert not lab, "the 60 days at home were counted as rework"
