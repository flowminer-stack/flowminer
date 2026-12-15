"""Synthetic event logs with planted, known answers.

Every generator returns ``(df, expected)``. ``df`` has plain columns
(``case``, ``activity``, ``timestamp``, ``resource`` and sometimes ``cost``
or case attributes) ready for ``AuditApi.add_log``. ``expected`` holds the
planted answer the analytics must recover. Everything is deterministic: no
randomness, so the expected values are exact.

Timestamps are written as ISO 8601 strings. Unless a generator is about time
zones, they are UTC with a ``Z`` suffix.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd

UTC = timezone.utc
T0 = datetime(2024, 1, 1, 8, 0, tzinfo=UTC)  # a Monday
DAY = 86400.0
HOUR = 3600.0


def _iso(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["timestamp"] = df["timestamp"].map(lambda t: _iso(t) if isinstance(t, datetime) else t)
    return df


# ─── Bottleneck ──────────────────────────────────────────────────────────────


def bottleneck_log(n_cases: int = 30) -> tuple[pd.DataFrame, dict]:
    """A -> B -> C -> D. Every wait is 1 hour except B -> C, which is 5 days.

    Cases start one day apart. Each case takes 5 days + 2 hours.
    """
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        steps = [("A", "ann", 0), ("B", "bob", HOUR), ("C", "cat", 5 * DAY), ("D", "dan", HOUR)]
        for act, res, gap in steps:
            t = t + timedelta(seconds=gap)
            rows.append({"case": f"c{i:03d}", "activity": act, "timestamp": t, "resource": res})
    expected = {
        "slowest_edge": ("B", "C"),
        "slowest_edge_seconds": 5 * DAY,
        "other_edge_seconds": HOUR,
        "case_duration_seconds": 5 * DAY + 2 * HOUR,
        "n_cases": n_cases,
        "n_events": 4 * n_cases,
        # Waiting time before C, the activity that "is slow" when durations
        # are derived from the gap to the previous event.
        "slowest_activity_by_wait": "C",
    }
    return _frame(rows), expected


# ─── Rework ──────────────────────────────────────────────────────────────────


def rework_log(n_cases: int = 20, n_rework: int = 5) -> tuple[pd.DataFrame, dict]:
    """Register -> Check -> Approve. The first ``n_rework`` cases do Check twice.

    Case c000 does Check three times, so it has two extra Check events.
    """
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        seq = ["Register", "Check"]
        if i < n_rework:
            seq += ["Check"]
        if i == 0:
            seq += ["Check"]
        seq += ["Approve"]
        for j, act in enumerate(seq):
            rows.append({"case": f"c{i:03d}", "activity": act,
                         "timestamp": t + timedelta(hours=j), "resource": "r1"})
    expected = {
        "rework_cases": n_rework,
        "rework_rate": n_rework / n_cases,
        "rework_activity": "Check",
        "rework_case_ids": [f"c{i:03d}" for i in range(n_rework)],
        "extra_check_events": n_rework + 1,  # one repeat per rework case, plus c000's third Check
        "n_cases": n_cases,
    }
    return _frame(rows), expected


# ─── Drift ───────────────────────────────────────────────────────────────────


def drift_log(n_cases: int = 240, change_day: int = 120) -> tuple[pd.DataFrame, dict]:
    """One case starts per day from 2024-01-01. Before ``change_day`` every
    case is A -> B -> C (2 hours). From then on every case is A -> X -> Y -> C
    (2 days). The process change is at 2024-01-01 + change_day days.
    """
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        if i < change_day:
            seq = [("A", 0), ("B", HOUR), ("C", HOUR)]
        else:
            seq = [("A", 0), ("X", 16 * HOUR), ("Y", 16 * HOUR), ("C", 16 * HOUR)]
        for act, gap in seq:
            t = t + timedelta(seconds=gap)
            rows.append({"case": f"c{i:04d}", "activity": act, "timestamp": t, "resource": "r1"})
    expected = {
        "change_date": (T0 + timedelta(days=change_day)).date().isoformat(),
        "change_ts": T0 + timedelta(days=change_day),
        "before_variant": ("A", "B", "C"),
        "after_variant": ("A", "X", "Y", "C"),
        "n_cases": n_cases,
    }
    return _frame(rows), expected


# ─── SLA ─────────────────────────────────────────────────────────────────────


def sla_log() -> tuple[pd.DataFrame, dict]:
    """Ten cases lasting exactly 1, 2, ..., 10 days (Open -> Close).

    With an SLA of 5 days, cases lasting 6 to 10 days breach (5 cases).
    Exactly-5-day case c05 is on the boundary and does not breach under a
    "longer than" rule.
    """
    rows = []
    for d in range(1, 11):
        start = T0 + timedelta(days=d * 3)
        rows.append({"case": f"c{d:02d}", "activity": "Open", "timestamp": start, "resource": "r1"})
        rows.append({"case": f"c{d:02d}", "activity": "Close",
                     "timestamp": start + timedelta(days=d), "resource": "r2"})
    expected = {
        "sla_days": 5,
        "breaching_cases": [f"c{d:02d}" for d in range(6, 11)],
        "breach_rate": 0.5,
        "boundary_case": "c05",
        "durations_days": {f"c{d:02d}": d for d in range(1, 11)},
        "median_days": 5.5,
        "mean_days": 5.5,
    }
    return _frame(rows), expected


# ─── Batching ────────────────────────────────────────────────────────────────


def batching_log(n_cases: int = 24, batch_size: int = 8) -> tuple[pd.DataFrame, dict]:
    """Every case: Submit (spread out, one per 3 hours), then Approve.

    The first ``batch_size`` cases are approved by "batcher" at the same
    instant (2024-01-10 09:00). All other approvals are by "solo", spread
    one per day, so they never coincide.
    """
    rows = []
    batch_ts = datetime(2024, 1, 10, 9, 0, tzinfo=UTC)
    for i in range(n_cases):
        cid = f"c{i:03d}"
        sub = T0 + timedelta(hours=3 * i)
        rows.append({"case": cid, "activity": "Submit", "timestamp": sub, "resource": "clerk"})
        if i < batch_size:
            rows.append({"case": cid, "activity": "Approve", "timestamp": batch_ts, "resource": "batcher"})
        else:
            rows.append({"case": cid, "activity": "Approve",
                         "timestamp": datetime(2024, 2, 1, 9, 0, tzinfo=UTC) + timedelta(days=i),
                         "resource": "solo"})
    expected = {
        "batch_activity": "Approve",
        "batch_resource": "batcher",
        "batch_size": batch_size,
        "batch_cases": [f"c{i:03d}" for i in range(batch_size)],
        "batch_ts": batch_ts,
    }
    return _frame(rows), expected


# ─── Four eyes (segregation of duties) ───────────────────────────────────────


def four_eyes_log(n_cases: int = 10) -> tuple[pd.DataFrame, dict]:
    """Request -> Approve -> Pay. In cases c000..c002 the same person does
    Request and Approve (violations). Elsewhere two different people do.
    """
    rows = []
    violators = {0: "eve", 1: "eve", 2: "mallory"}
    for i in range(n_cases):
        cid = f"c{i:03d}"
        t = T0 + timedelta(days=i)
        requester = violators.get(i, f"req{i}")
        approver = violators.get(i, "boss")
        rows += [
            {"case": cid, "activity": "Request", "timestamp": t, "resource": requester},
            {"case": cid, "activity": "Approve", "timestamp": t + timedelta(hours=2), "resource": approver},
            {"case": cid, "activity": "Pay", "timestamp": t + timedelta(hours=4), "resource": "payer"},
        ]
    expected = {
        "pair": ("Request", "Approve"),
        "violating_cases": ["c000", "c001", "c002"],
        "violating_resources": {"c000": "eve", "c001": "eve", "c002": "mallory"},
        "n_cases": n_cases,
    }
    return _frame(rows), expected


# ─── Handover (social network) ───────────────────────────────────────────────


def handover_log(n_cases: int = 10) -> tuple[pd.DataFrame, dict]:
    """A (alice) -> B (bob) -> C (carol) in every case; in the first 4 cases a
    D step by alice follows C, adding a carol -> alice handover.
    """
    rows = []
    for i in range(n_cases):
        cid = f"c{i:03d}"
        t = T0 + timedelta(days=i)
        seq = [("A", "alice"), ("B", "bob"), ("C", "carol")]
        if i < 4:
            seq.append(("D", "alice"))
        for j, (act, res) in enumerate(seq):
            rows.append({"case": cid, "activity": act, "timestamp": t + timedelta(hours=j), "resource": res})
    expected = {
        "handovers": {("alice", "bob"): n_cases, ("bob", "carol"): n_cases, ("carol", "alice"): 4},
        "resources": {"alice", "bob", "carol"},
        "activity_counts": {"alice": n_cases + 4, "bob": n_cases, "carol": n_cases},
    }
    return _frame(rows), expected


# ─── Costs ───────────────────────────────────────────────────────────────────


def cost_log() -> tuple[pd.DataFrame, dict]:
    """Four cases with per-event costs. Order (10) -> Ship (25) -> Invoice (5).
    Case c3 also has a Refund (100). Totals: 40, 40, 40, 140 = 260.
    """
    rows = []
    costs = {"Order": 10.0, "Ship": 25.0, "Invoice": 5.0, "Refund": 100.0}
    for i in range(4):
        cid = f"c{i}"
        seq = ["Order", "Ship", "Invoice"] + (["Refund"] if i == 3 else [])
        for j, act in enumerate(seq):
            rows.append({"case": cid, "activity": act, "timestamp": T0 + timedelta(days=i, hours=j),
                         "resource": "r1", "cost": costs[act]})
    expected = {
        "total_cost": 260.0,
        "cost_per_case": 65.0,
        "case_costs": {"c0": 40.0, "c1": 40.0, "c2": 40.0, "c3": 140.0},
        "activity_costs": {"Order": 40.0, "Ship": 100.0, "Invoice": 20.0, "Refund": 100.0},
    }
    return _frame(rows), expected


# ─── Edge cases ──────────────────────────────────────────────────────────────


def single_case_log() -> tuple[pd.DataFrame, dict]:
    """One case, A -> B -> C over 2 hours."""
    rows = [{"case": "only", "activity": a, "timestamp": T0 + timedelta(hours=i), "resource": "r1"}
            for i, a in enumerate(["A", "B", "C"])]
    return _frame(rows), {"n_cases": 1, "n_events": 3, "duration_seconds": 2 * HOUR,
                          "variant": ("A", "B", "C")}


def duplicate_timestamp_log(n_cases: int = 6) -> tuple[pd.DataFrame, dict]:
    """A -> B -> C where B and C share a timestamp. File order is A, B, C.

    A tool that keeps file order on ties sees the variant A, B, C in every
    case. One that sorts unstably may see A, C, B for some cases.
    """
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        rows += [
            {"case": f"c{i}", "activity": "A", "timestamp": t, "resource": "r1"},
            {"case": f"c{i}", "activity": "B", "timestamp": t + timedelta(hours=1), "resource": "r2"},
            {"case": f"c{i}", "activity": "C", "timestamp": t + timedelta(hours=1), "resource": "r3"},
        ]
    return _frame(rows), {"variant": ("A", "B", "C"), "n_cases": n_cases}


def mixed_timezone_log() -> tuple[pd.DataFrame, dict]:
    """Two cases whose events carry different UTC offsets.

    c1: Start 10:00+02:00 (08:00Z), End 09:30Z. True duration 1.5 hours.
        Read naively as wall-clock time, End would look 30 minutes *before*
        Start.
    c2: Start 2024-03-01T23:30-05:00 (2024-03-02T04:30Z),
        End 2024-03-02T06:30+01:00 (05:30Z). True duration 1 hour.
    """
    rows = [
        {"case": "c1", "activity": "Start", "timestamp": "2024-03-01T10:00:00+02:00", "resource": "r1"},
        {"case": "c1", "activity": "End", "timestamp": "2024-03-01T09:30:00Z", "resource": "r1"},
        {"case": "c2", "activity": "Start", "timestamp": "2024-03-01T23:30:00-05:00", "resource": "r1"},
        {"case": "c2", "activity": "End", "timestamp": "2024-03-02T06:30:00+01:00", "resource": "r1"},
    ]
    return pd.DataFrame(rows), {"durations_seconds": {"c1": 1.5 * HOUR, "c2": HOUR},
                                "variant": ("Start", "End")}


def dst_log() -> tuple[pd.DataFrame, dict]:
    """Cases spanning the 2024 European DST changes, written with local offsets.

    c_spring: Start 2024-03-31T01:30+01:00 (00:30Z), End 2024-03-31T03:30+02:00
              (01:30Z). Wall clock says 2 hours, true duration is 1 hour.
    c_autumn: Start 2024-10-27T02:30+02:00 (00:30Z), End 2024-10-27T02:30+01:00
              (01:30Z). Wall clock says 0, true duration is 1 hour.
    """
    rows = [
        {"case": "c_spring", "activity": "Start", "timestamp": "2024-03-31T01:30:00+01:00", "resource": "r1"},
        {"case": "c_spring", "activity": "End", "timestamp": "2024-03-31T03:30:00+02:00", "resource": "r1"},
        {"case": "c_autumn", "activity": "Start", "timestamp": "2024-10-27T02:30:00+02:00", "resource": "r1"},
        {"case": "c_autumn", "activity": "End", "timestamp": "2024-10-27T02:30:00+01:00", "resource": "r1"},
    ]
    return pd.DataFrame(rows), {"durations_seconds": {"c_spring": HOUR, "c_autumn": HOUR}}


def non_ascii_log(n_cases: int = 5) -> tuple[pd.DataFrame, dict]:
    """Activity and resource names in several scripts, plus quotes, commas,
    and an emoji-free symbol, so CSV, JSON and URL paths all get exercised.
    """
    acts = ["Prüfung", "Genehmigung, final", "承認", "Ödeme \"hızlı\"", "Заявка/2"]
    rows = []
    for i in range(n_cases):
        for j, a in enumerate(acts):
            rows.append({"case": f"fall-{i}", "activity": a,
                         "timestamp": T0 + timedelta(days=i, hours=j), "resource": f"José-{j % 2}"})
    return _frame(rows), {"activities": acts, "variant": tuple(acts), "n_cases": n_cases,
                          "resources": {"José-0", "José-1"}}


def handover_free_log() -> tuple[pd.DataFrame, dict]:
    """A log without a resource column, for analytics that need one."""
    df, exp = bottleneck_log(5)
    return df.drop(columns=["resource"]), exp


ALL_GENERATORS = {
    "bottleneck": bottleneck_log,
    "rework": rework_log,
    "drift": drift_log,
    "sla": sla_log,
    "batching": batching_log,
    "four_eyes": four_eyes_log,
    "handover": handover_log,
    "cost": cost_log,
    "single_case": single_case_log,
    "duplicate_timestamps": duplicate_timestamp_log,
    "mixed_timezones": mixed_timezone_log,
    "dst": dst_log,
    "non_ascii": non_ascii_log,
}
