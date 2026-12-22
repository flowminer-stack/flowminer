"""The step-role rules give the same answer on integer codes as on strings,
with and without roles set by a person, and so does the drift detector's
mark on an unfinished last window."""

import numpy as np
import pandas as pd
import pytest

from app.services import evidence_rules as E
from app.services.drift import DriftDetector

CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log(seed: int, cases: int = 150) -> pd.DataFrame:
    """Lab tests that repeat, a late release that closes the case, returns."""
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(cases):
        t = float(c * 40_000)
        for a in ("Register", "Triage"):
            rows.append((f"c{c}", a, t))
            t += rng.integers(60, 900)
        for _ in range(int(rng.integers(0, 6))):
            rows.append((f"c{c}", "CRP", t))
            if rng.random() < 0.7:
                rows.append((f"c{c}", "Lactic acid", t))
            t += rng.integers(300, 4000)
            if rng.random() < 0.5:
                rows.append((f"c{c}", "Move ward", t))
                t += rng.integers(60, 900)
        t += rng.integers(400_000, 900_000)
        rows.append((f"c{c}", "Release", t))
        if rng.random() < 0.3:
            t += rng.integers(2_000_000, 9_000_000)
            rows.append((f"c{c}", "Return to ER", t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, TS])
    df[TS] = pd.to_datetime(df[TS], unit="s", utc=True)
    return df.sample(frac=1, random_state=seed).reset_index(drop=True)


ROLES = [
    None,
    {},
    {"CRP": "work", "Move ward": "transfer"},
    {"Move ward": "routine", "Release": "work"},
    {"Triage": "end", "Return to ER": "work"},
    {"Triage": "return", "Lactic acid": "work", "Not in the log": "routine"},
]


@pytest.mark.parametrize("roles", ROLES)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_codes_and_strings_agree(monkeypatch, seed, roles):
    df = _log(seed)
    assert E._by_case_and_time(df) is not None
    fast, fast_rows = E.step_role_sets(df, roles), E.resolve_step_roles(df, roles)
    monkeypatch.setattr(E, "_by_case_and_time", lambda _df: None)
    slow, slow_rows = E.step_role_sets(df, roles), E.resolve_step_roles(df, roles)
    assert fast.visits == slow.visits
    assert fast.endings == slow.endings
    assert fast.transfers == slow.transfers
    assert fast.routine.activities == slow.routine.activities
    assert fast.routine.marked == slow.routine.marked
    assert fast.routine.stats.keys() == slow.routine.stats.keys()
    for a, st in fast.routine.stats.items():
        assert st == pytest.approx(slow.routine.stats[a])
    assert fast_rows == slow_rows


def test_the_fixture_exercises_every_rule():
    sets = E.step_role_sets(_log(1), {})
    assert "CRP" in sets.routine and "Return to ER" in sets.visits.activities and "Release" in sets.endings.activities


@pytest.mark.parametrize("window", ["day", "week", "month", "40cases", "70cases"])
@pytest.mark.parametrize("cases", [90, 118, 150])
def test_partial_last_window_agrees(monkeypatch, window, cases):
    df = _log(5, cases)
    detector = DriftDetector()
    metas, _, _ = detector._windows_from_codes(df, window)
    frames = detector._build_windows(df, window)
    assert bool(metas[-1].get("partial")) == detector._last_window_is_partial(frames[-1], window)
    assert not any(m.get("partial") for m in metas[:-1])
