"""Planted logs for the org, prediction and simulation audit (Track 1, area C).

Each generator returns ``(df, expected)`` like ``synthetic.py``. All of them
are deterministic: random draws use a fixed numpy seed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

UTC = timezone.utc
T0 = datetime(2024, 1, 1, 8, 0, tzinfo=UTC)
DAY = 86400.0
HOUR = 3600.0


def _frame(rows: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    df["timestamp"] = df["timestamp"].map(
        lambda t: t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(t, datetime) else t
    )
    return df


def outcome_log(n_cases: int = 60) -> tuple[pd.DataFrame, dict]:
    """A -> (Fast | Slow) -> End. One case starts per day at 08:00.

    Even-numbered cases take the Slow branch and End comes 10 days later;
    odd cases take Fast and End comes 1 hour later. So the second activity
    fully decides the outcome: a 5-day SLA is breached by every Slow case.

    At ``as_of`` = 2024-02-10 12:00 (day 40, 4 hours after that day's start)
    the open cases are the Slow cases started on days 31..40. Each of them
    has already done A (08:00) and Slow (09:00), so each one's in-progress
    trace is [A, Slow] and its breach is certain.
    """
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        slow = i % 2 == 0
        rows += [
            {"case": f"c{i:03d}", "activity": "A", "timestamp": t, "resource": "r1"},
            {"case": f"c{i:03d}", "activity": "Slow" if slow else "Fast",
             "timestamp": t + timedelta(hours=1), "resource": "r2"},
            {"case": f"c{i:03d}", "activity": "End",
             "timestamp": t + timedelta(hours=2) + (timedelta(days=10) if slow else timedelta(0)),
             "resource": "r3"},
        ]
    as_of = T0 + timedelta(days=40, hours=4)
    open_cases = [f"c{i:03d}" for i in range(31, 41) if i % 2 == 0]
    return _frame(rows), {
        "sla_hours": 5 * 24,
        "as_of": as_of,
        "open_cases": open_cases,
        "open_trace": ["A", "Slow"],
        "elapsed_at_as_of": {f"c{i:03d}": (as_of - (T0 + timedelta(days=i))).total_seconds()
                             for i in range(31, 41) if i % 2 == 0},
    }


def first_event_attribute_log(n_cases: int = 20) -> tuple[pd.DataFrame, dict]:
    """Open -> Review -> Close. ``region`` is written only on the first event
    of each case, the way case attributes arrive in many CSV exports (and in
    the sepsis sample's ``diagnose``). South cases take 10 days, north 1 day.

    ``channel`` is the same split but repeated on every event.
    """
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        south = i % 2 == 0
        region = "south" if south else "north"
        dur = timedelta(days=10 if south else 1)
        rows += [
            {"case": f"c{i:02d}", "activity": "Open", "timestamp": t, "resource": "r1",
             "region": region, "channel": region},
            {"case": f"c{i:02d}", "activity": "Review", "timestamp": t + dur / 2, "resource": "r2",
             "region": None, "channel": region},
            {"case": f"c{i:02d}", "activity": "Close", "timestamp": t + dur, "resource": "r3",
             "region": None, "channel": region},
        ]
    return _frame(rows), {
        "n_per_group": n_cases // 2,
        "edges": {("Open", "Review"), ("Review", "Close")},
        "south_seconds": 10 * DAY,
        "north_seconds": 1 * DAY,
    }


def resource_effect_log(n_cases: int = 20) -> tuple[pd.DataFrame, dict]:
    """Open -> Close. Cases whose Open is done by "slowpoke" take 8 days,
    the rest ("quick") take 1 day. No other attribute varies."""
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        slow = i % 2 == 0
        rows += [
            {"case": f"c{i:02d}", "activity": "Open", "timestamp": t,
             "resource": "slowpoke" if slow else "quick"},
            {"case": f"c{i:02d}", "activity": "Close",
             "timestamp": t + timedelta(days=8 if slow else 1), "resource": "closer"},
        ]
    return _frame(rows), {"slow_resource": "slowpoke"}


def two_cluster_log(n_each: int = 15) -> tuple[pd.DataFrame, dict]:
    """Two behaviour groups with no activity in common: A-B-C and X-Y-Z-W."""
    rows = []
    for i in range(2 * n_each):
        t = T0 + timedelta(days=i)
        seq = ["A", "B", "C"] if i < n_each else ["X", "Y", "Z", "W"]
        for j, a in enumerate(seq):
            rows.append({"case": f"k{i:02d}", "activity": a, "timestamp": t + timedelta(hours=j), "resource": "r1"})
    return _frame(rows), {
        "groups": [{f"k{i:02d}" for i in range(n_each)}, {f"k{i:02d}" for i in range(n_each, 2 * n_each)}],
        "variants": [("A", "B", "C"), ("X", "Y", "Z", "W")],
    }


def decision_log(n_cases: int = 60, rejoin: bool = False) -> tuple[pd.DataFrame, dict]:
    """Check -> Approve if amount <= 1000, else Escalate. ``amount`` is on
    every event. With ``rejoin`` both branches continue to Pay."""
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        amt = 200 + i * 30
        nxt = "Escalate" if amt > 1000 else "Approve"
        rows += [
            {"case": f"d{i:02d}", "activity": "Check", "timestamp": t, "resource": "r1", "amount": amt},
            {"case": f"d{i:02d}", "activity": nxt, "timestamp": t + timedelta(hours=1), "resource": "r2", "amount": amt},
        ]
        if rejoin:
            rows.append({"case": f"d{i:02d}", "activity": "Pay", "timestamp": t + timedelta(hours=2),
                         "resource": "r3", "amount": amt})
    return _frame(rows), {"decision_point": "Check", "attribute": "amount", "threshold": 1000}


def causal_log(n_cases: int = 300) -> tuple[pd.DataFrame, dict]:
    """A -> B -> C -> D. The time spent after A is ``a`` (uniform 1-10 h).
    The time after B is ``2a`` plus uniform noise. The time after C is
    independent. So A's dwell drives B's dwell and nothing else is linked.
    Uniform (non-Gaussian) noise is what DirectLiNGAM needs."""
    rng = np.random.default_rng(7)
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(hours=10 * i)
        a = rng.uniform(1, 10) * HOUR
        b = 2 * a + rng.uniform(0, 4) * HOUR
        c = rng.uniform(1, 10) * HOUR
        for act, gap in [("A", 0.0), ("B", a), ("C", b), ("D", c)]:
            t = t + timedelta(seconds=gap)
            rows.append({"case": f"q{i:03d}", "activity": act, "timestamp": t, "resource": "r1"})
    return _frame(rows), {"edge": ("A", "B")}


def rare_deviation_log(n_cases: int = 30) -> tuple[pd.DataFrame, dict]:
    """A -> B -> C in every case except ``dev``, which skips B (A -> C)."""
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        cid = "dev" if i == 0 else f"c{i:02d}"
        seq = ["A", "C"] if i == 0 else ["A", "B", "C"]
        for j, a in enumerate(seq):
            rows.append({"case": cid, "activity": a, "timestamp": t + timedelta(hours=j), "resource": "r1"})
    return _frame(rows), {"deviating_case": "dev", "missing": "B"}


def self_handover_log() -> tuple[pd.DataFrame, dict]:
    """Five cases: A and B by alice, then C by bob. One real handover per
    case (alice -> bob) and one alice -> alice step that is not a handover."""
    rows = []
    for i in range(5):
        t = T0 + timedelta(days=i)
        for j, (a, r) in enumerate([("A", "alice"), ("B", "alice"), ("C", "bob")]):
            rows.append({"case": f"s{i}", "activity": a, "timestamp": t + timedelta(hours=j), "resource": r})
    return _frame(rows), {"handovers": {("alice", "bob"): 5}}


def varied_duration_log(n_cases: int = 40) -> tuple[pd.DataFrame, dict]:
    """Start -> End with case i lasting (i + 1) hours, so durations vary and
    any subsample has a different mean from the full log."""
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(days=i)
        rows += [
            {"case": f"v{i:02d}", "activity": "Start", "timestamp": t, "resource": "r1"},
            {"case": f"v{i:02d}", "activity": "End", "timestamp": t + timedelta(hours=i + 1), "resource": "r2"},
        ]
    mean = float(np.mean([(i + 1) * HOUR for i in range(n_cases)]))
    return _frame(rows), {"mean_seconds": mean, "n_cases": n_cases}


def noise_outcome_log(n_cases: int = 120) -> tuple[pd.DataFrame, dict]:
    """A -> B -> C. Whether a case is slow is decided by a coin flip on the
    B -> C gap (5 days or 1 hour), so nothing visible in the prefixes A or
    A, B predicts it. An honest out-of-sample AUC is about 0.5."""
    rng = np.random.default_rng(0)
    rows = []
    for i in range(n_cases):
        t = T0 + timedelta(hours=7 * i)
        slow = rng.random() < 0.5
        rows += [
            {"case": f"n{i:03d}", "activity": "A", "timestamp": t, "resource": "r1"},
            {"case": f"n{i:03d}", "activity": "B", "timestamp": t + timedelta(hours=1), "resource": "r1"},
            {"case": f"n{i:03d}", "activity": "C",
             "timestamp": t + timedelta(hours=2) + (timedelta(days=5) if slow else timedelta(0)),
             "resource": "r1"},
        ]
    return _frame(rows), {"honest_auc_max": 0.65}
