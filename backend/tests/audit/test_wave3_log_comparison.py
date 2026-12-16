"""U-015: compare two logs at the process level (POST /mining/compare-logs).

Two planted logs:

- log A: 10 cases A -> B -> C, one hour between steps.
- log B: 5 cases A -> B -> C and 5 cases A -> C, two hours between steps.

So, measured by share of cases: A -> C is new in B (0 to 0.5), B -> C and
A -> B drop from 1.0 to 0.5, activity B drops from 1.0 to 0.5, and A and C
stay at 1.0.
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import timedelta

import pandas as pd
import pytest
from sqlalchemy import select

from app.models import EventLog

from tests.audit.analytics_support import AuditApi
from tests.audit.ground_truth.synthetic import HOUR, T0, _frame


def _log(paths: list[tuple[str, list[str]]], gap_hours: float) -> pd.DataFrame:
    rows = []
    for i, (case, acts) in enumerate(paths):
        start = T0 + timedelta(days=i)
        for j, act in enumerate(acts):
            rows.append({
                "case": case, "activity": act, "resource": "r1",
                "timestamp": start + timedelta(hours=gap_hours * j),
            })
    return _frame(rows)


def log_a() -> pd.DataFrame:
    return _log([(f"a{i}", ["A", "B", "C"]) for i in range(10)], 1)


def log_b() -> pd.DataFrame:
    paths = [(f"b{i}", ["A", "B", "C"]) for i in range(5)]
    paths += [(f"b{i}", ["A", "C"]) for i in range(5, 10)]
    return _log(paths, 2)


def _by(items, *keys):
    return {tuple(i[k] for k in keys) if len(keys) > 1 else i[keys[0]]: i for i in items}


async def _compare(audit: AuditApi, a: str, b: str, expect: int = 200):
    return await audit.post("/mining/compare-logs", {"event_log_id_a": a, "event_log_id_b": b}, expect=expect)


@pytest.mark.asyncio
async def test_planted_paths_kpis_and_variants(audit):
    a = await audit.add_log(log_a(), name="a.csv")
    b = await audit.add_log(log_b(), name="b.csv")
    body = await _compare(audit, a, b)

    assert body["log_a"]["id"] == a and body["log_a"]["name"] == "a.csv"
    assert body["log_b"]["project_name"] == "Analytics audit"

    ka, kb = body["kpis_a"], body["kpis_b"]
    assert (ka["cases"], ka["events"], ka["activities"], ka["variants"]) == (10, 30, 3, 1)
    assert (kb["cases"], kb["events"], kb["activities"], kb["variants"]) == (10, 25, 3, 2)
    assert ka["avg_case_duration_seconds"] == 2 * HOUR
    assert ka["median_case_duration_seconds"] == 2 * HOUR
    # B: five cases of 4 h (A, B, C) and five of 2 h (A, C).
    assert kb["avg_case_duration_seconds"] == 3 * HOUR
    assert kb["avg_events_per_case"] == 2.5
    assert ka["start"].startswith("2024-01-01T08:00:00")

    edges = _by(body["edges"], "source", "target")
    assert set(edges) == {("A", "B"), ("B", "C"), ("A", "C")}
    ac = edges[("A", "C")]
    assert ac["status"] == "added"
    assert (ac["cases_a"], ac["cases_b"], ac["case_share_a"], ac["case_share_b"]) == (0, 5, 0.0, 0.5)
    assert ac["avg_seconds_a"] is None and ac["avg_seconds_b"] == 2 * HOUR
    bc = edges[("B", "C")]
    assert bc["status"] == "decreased"
    assert (bc["case_share_a"], bc["case_share_b"], bc["share_diff"]) == (1.0, 0.5, -0.5)
    assert (bc["frequency_a"], bc["frequency_b"]) == (10, 5)
    ab = edges[("A", "B")]
    assert ab["avg_seconds_a"] == HOUR and ab["avg_seconds_b"] == 2 * HOUR

    nodes = _by(body["nodes"], "label")
    assert nodes["B"]["status"] == "decreased"
    assert (nodes["B"]["frequency_a"], nodes["B"]["frequency_b"]) == (10, 5)
    assert nodes["A"]["status"] == nodes["C"]["status"] == "unchanged"

    variants = {tuple(v["activities"]): v for v in body["variants"]}
    abc, a_c = variants[("A", "B", "C")], variants[("A", "C")]
    assert (abc["cases_a"], abc["cases_b"], abc["share_a"], abc["share_b"]) == (10, 5, 1.0, 0.5)
    assert (a_c["cases_a"], a_c["cases_b"], a_c["share_b"]) == (0, 5, 0.5)
    # Combined rank: A, B, C (15 cases) before A, C (5).
    assert body["variants"][0]["activities"] == ["A", "B", "C"]
    assert body["shared_variant_share_a"] == 1.0
    assert body["shared_variant_share_b"] == 0.5
    assert (body["variants_only_in_a"], body["variants_only_in_b"]) == (0, 1)
    assert body["share_change_threshold"] == 0.05


@pytest.mark.asyncio
async def test_same_log_twice_changes_nothing(audit):
    a = await audit.add_log(log_a(), name="a.csv")
    body = await _compare(audit, a, a)
    assert {e["status"] for e in body["edges"]} == {"unchanged"}
    assert {n["status"] for n in body["nodes"]} == {"unchanged"}
    assert body["kpis_a"] == body["kpis_b"]


@pytest.mark.asyncio
async def test_log_in_another_project_the_user_can_open(audit):
    a = await audit.add_log(log_a(), name="a.csv")
    other = AuditApi(client=audit.client, token=audit.token, db_session=audit.db_session,
                     tmp_path=audit.tmp_path, user=audit.user)
    await other.init_project("Second project")
    b = await other.add_log(log_b(), name="b.csv")
    body = await _compare(audit, a, b)
    assert body["log_b"]["project_name"] == "Second project"
    assert body["log_a"]["project_id"] != body["log_b"]["project_id"]
    assert _by(body["edges"], "source", "target")[("A", "C")]["status"] == "added"


@pytest.mark.asyncio
async def test_a_log_the_user_cannot_open_is_not_found(audit, make_user):
    a = await audit.add_log(log_a(), name="a.csv")
    _stranger, token = await make_user()
    theirs = AuditApi(client=audit.client, token=token, db_session=audit.db_session,
                      tmp_path=audit.tmp_path)
    await theirs.init_project("Not yours")
    b = await theirs.add_log(log_b(), name="b.csv")
    r = await audit.raw("POST", "/mining/compare-logs", {"event_log_id_a": a, "event_log_id_b": b})
    assert r.status_code == 404
    r = await audit.raw("POST", "/mining/compare-logs", {"event_log_id_a": b, "event_log_id_b": a})
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_a_new_file_for_log_b_is_not_served_from_the_cache(audit):
    a = await audit.add_log(log_a(), name="a.csv")
    b = await audit.add_log(log_b(), name="b.csv")
    first = await _compare(audit, a, b)
    assert _by(first["edges"], "source", "target")[("A", "C")]["status"] == "added"

    # Replace log B's file with log A's content (a re-upload under the same path).
    row = (await audit.db_session.execute(select(EventLog).where(EventLog.id == uuid.UUID(b)))).scalar_one()
    log_a().to_csv(row.file_path, index=False)
    later = time.time() + 5
    os.utime(row.file_path, (later, later))
    second = await _compare(audit, a, b)
    assert {e["status"] for e in second["edges"]} == {"unchanged"}


def test_the_service_leaves_its_input_frames_alone():
    from app.services.log_comparison import compare_logs

    def pm4py_frame(df: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame({
            "case:concept:name": df["case"].astype(str),
            "concept:name": df["activity"],
            "time:timestamp": pd.to_datetime(df["timestamp"], utc=True),
            "org:resource": df["resource"],
        })

    fa, fb = pm4py_frame(log_a()), pm4py_frame(log_b())
    before_a, before_b = fa.copy(deep=True), fb.copy(deep=True)
    compare_logs(fa, fb)
    pd.testing.assert_frame_equal(fa, before_a)
    pd.testing.assert_frame_equal(fb, before_b)
    assert list(fa.columns) == list(before_a.columns)
