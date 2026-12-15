"""Extra planted logs for the performance and time analytics (Track 1, fork B).

Same conventions as ``synthetic.py``: each generator returns ``(df, expected)``
with plain columns and exact, deterministic answers.
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd

from tests.audit.ground_truth.synthetic import DAY, HOUR, T0, _frame


def tied_timestamps_log(n_items: int = 20) -> tuple[pd.DataFrame, dict]:
    """One case from an ERP extract with date-only timestamps.

    "Create" on day 1, then ``n_items`` line-item events all stamped with the
    same instant on day 2, then "Close" on day 3. The file order of the tied
    events is the business order (Item 01, Item 02, ...). Tools that sort
    stably keep it; an unstable sort scrambles it once a case has more than
    16 tied rows.
    """
    rows = [{"case": "po-1", "activity": "Create", "timestamp": T0, "resource": "r1"}]
    for i in range(1, n_items + 1):
        rows.append({"case": "po-1", "activity": f"Item {i:02d}",
                     "timestamp": T0 + timedelta(days=1), "resource": "r1"})
    rows.append({"case": "po-1", "activity": "Close", "timestamp": T0 + timedelta(days=2), "resource": "r1"})
    order = tuple(r["activity"] for r in rows)
    return _frame(rows), {"order": order, "case": "po-1"}


def variant_duration_log() -> tuple[pd.DataFrame, dict]:
    """Three variants where the most frequent one is not the fastest.

    A -> B -> C   10 cases, 10 days each (most frequent)
    A -> C         3 cases, 1 hour each (fastest)
    A -> B -> B -> C  2 cases, 40 days each (slowest)
    """
    rows = []
    n = 0

    def add(seq, total_seconds):
        nonlocal n
        cid = f"c{n:03d}"
        start = T0 + timedelta(days=n)
        step = total_seconds / (len(seq) - 1)
        for j, act in enumerate(seq):
            rows.append({"case": cid, "activity": act,
                         "timestamp": start + timedelta(seconds=step * j), "resource": "r1"})
        n += 1

    for _ in range(10):
        add(["A", "B", "C"], 10 * DAY)
    for _ in range(3):
        add(["A", "C"], HOUR)
    for _ in range(2):
        add(["A", "B", "B", "C"], 40 * DAY)
    return _frame(rows), {
        "fastest_seconds": HOUR,
        "slowest_seconds": 40 * DAY,
        "most_frequent_seconds": 10 * DAY,
        "true_ratio": 40 * DAY / HOUR,
    }


def truncated_stationary_log(n_cases: int = 100, case_days: int = 30) -> tuple[pd.DataFrame, dict]:
    """A process that never changes, cut off by the extraction date.

    One case starts per day. Every case is A (day 0) -> B (day 15) -> C
    (day 30). The extract ends on day ``n_cases``: events after that are not
    in the file, so the last 30 cases are incomplete. Every complete case
    takes exactly 30 days.
    """
    cutoff = T0 + timedelta(days=n_cases)
    rows = []
    for i in range(n_cases):
        start = T0 + timedelta(days=i)
        for act, d in (("A", 0), ("B", case_days // 2), ("C", case_days)):
            ts = start + timedelta(days=d)
            if ts <= cutoff:
                rows.append({"case": f"c{i:03d}", "activity": act, "timestamp": ts, "resource": "r1"})
    return _frame(rows), {"complete_case_seconds": case_days * DAY, "cutoff": cutoff}


def many_cases_log(n_cases: int, events_per_case: int = 4) -> tuple[pd.DataFrame, dict]:
    """``n_cases`` identical short cases, one starting every hour."""
    rows = []
    acts = [f"S{j}" for j in range(events_per_case)]
    for i in range(n_cases):
        start = T0 + timedelta(hours=i)
        for j, act in enumerate(acts):
            rows.append({"case": f"k{i:05d}", "activity": act,
                         "timestamp": start + timedelta(minutes=10 * j), "resource": f"r{j}"})
    return _frame(rows), {"n_cases": n_cases, "n_events": n_cases * events_per_case}


def blank_case_id_log() -> tuple[pd.DataFrame, dict]:
    """Ten rows, three of them with an empty case id."""
    rows = []
    for i in range(10):
        rows.append({"case": "" if i in (2, 5, 8) else f"c{i % 3}", "activity": f"A{i % 4}",
                     "timestamp": T0 + timedelta(hours=i), "resource": "r1"})
    return _frame(rows), {"rows": 10, "blank_case_rows": 3}


def special_chars_log() -> tuple[pd.DataFrame, dict]:
    """Activity names that need escaping in HTML."""
    acts = ["R&D <review>", "Approve", "<b>Pay</b>"]
    rows = []
    for i in range(3):
        for j, a in enumerate(acts):
            rows.append({"case": f"c{i}", "activity": a, "timestamp": T0 + timedelta(days=i, hours=j),
                         "resource": "r1"})
    return _frame(rows), {"activities": acts}
