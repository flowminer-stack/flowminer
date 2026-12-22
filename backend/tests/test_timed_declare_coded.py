"""Timed Declare on arrays gives what the list-per-case route gives.

The array route replaces a Python loop over every case per constraint. The
seconds have to be the same floats: ``Timedelta.total_seconds`` cuts below a
microsecond, and the business-day formula is float arithmetic whose order
matters.
"""

import numpy as np
import pandas as pd
import pytest

from app.services.mining import formal_methods as F

CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log(seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n_acts = int(rng.integers(2, 7))
    rows = []
    for c in range(int(rng.integers(1, 300))):
        # Starts spread over weeks, so weekends fall inside and between events.
        t = int(rng.integers(0, 40 * 86400)) * 10**9 + int(rng.integers(0, 10**9))
        for _ in range(int(rng.integers(1, 12))):
            t += int(rng.choice([0, 0, 1, 999, 60 * 10**9, 3 * 3600 * 10**9, 2 * 86400 * 10**9])) * int(rng.integers(1, 4))
            rows.append((f"c{c}" if seed % 2 else f"c{c:04d}", f"a{int(rng.integers(0, n_acts))}", t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, "t"])
    df[TS] = pd.to_datetime(df.pop("t") + 1_600_000_000 * 10**9, unit="ns", utc=seed % 5 != 0)
    if seed % 3 == 0:
        df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    return df


def _constraints(seed: int) -> list[dict]:
    rng = np.random.default_rng(1000 + seed)
    out = []
    for kind in ("response", "precedence", "existence", "absence"):
        for business in (False, True):
            for _ in range(3):
                out.append({
                    "type": kind,
                    "activity_a": f"a{int(rng.integers(0, 7))}",
                    "activity_b": f"a{int(rng.integers(0, 7))}",
                    "bound_value": float(rng.choice([0, 0.001, 1, 5, 36, 100])),
                    "bound_unit": str(rng.choice(["minutes", "hours", "days", "weeks"])),
                    "business_days": business,
                    "label": f"{kind}-{business}",
                })
    out.append({"type": "response", "activity_a": "a0", "activity_b": "a0", "bound_value": 1, "bound_unit": "hours"})
    out.append({"type": "precedence", "activity_a": "a1", "activity_b": "a1", "bound_value": 1, "bound_unit": "days"})
    out.append({"type": "response", "activity_a": "a0", "bound_value": 1})
    out.append({"type": "response", "activity_a": "a0", "activity_b": "never", "bound_value": 2})
    out.append({"type": "precedence", "activity_a": "never", "activity_b": "a0", "bound_value": 2})
    out.append({"type": "existence", "activity_a": "never", "bound_value": 2, "business_days": True})
    out.append({"type": "chain", "activity_a": "a0", "activity_b": "a1", "bound_value": 2})
    out.append({})
    return out


@pytest.mark.parametrize("seed", range(40))
def test_coded_matches_the_list_per_case_route(seed):
    df = _log(seed)
    constraints = _constraints(seed)
    coded = F._timed_declare_coded(df, constraints)
    assert coded is not None
    assert coded == F._timed_declare_frames(df, constraints)
    assert F.check_timed_declare(df, constraints) == coded


def test_something_is_violated_and_something_is_not():
    out = F.check_timed_declare(_log(1), _constraints(1))
    rates = [r["violation_rate"] for r in out["results"]]
    assert any(0 < r < 1 for r in rates)
    assert any(r["time_to_violation"]["count"] for r in out["results"])


def test_more_violating_cases_than_the_sample():
    rows = [(f"c{c:04d}", "x", c * 10) for c in range(500)]
    df = pd.DataFrame(rows, columns=[CASE, ACT, "t"])
    df[TS] = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    constraints = [{"type": "existence", "activity_a": "y", "bound_value": 1}, {"type": "response", "activity_a": "x", "activity_b": "y", "bound_value": 1}]
    coded = F._timed_declare_coded(df, constraints)
    assert coded == F._timed_declare_frames(df, constraints)
    assert [len(r["violating_case_ids"]) for r in coded["results"]] == [200, 200]


def test_elapsed_many_is_pair_elapsed():
    rng = np.random.default_rng(3)
    start = rng.integers(0, 2 * 10**18, 5000)
    end = start + rng.integers(-10**12, 30 * 86400 * 10**9, 5000) * rng.integers(0, 2, 5000)
    for business in (False, True):
        many = F._elapsed_many(start, end, business)
        for k in range(len(start)):
            one = F._pair_elapsed(pd.Timestamp(int(start[k]), tz="UTC"), pd.Timestamp(int(end[k]), tz="UTC"), business)
            assert many[k] == one, (int(start[k]), int(end[k]), business)


@pytest.mark.parametrize("change", ["missing_activity", "missing_time", "int_case", "microseconds", "category"])
def test_logs_the_coded_route_declines(change):
    df = _log(1)
    if change == "missing_activity":
        df.loc[3, ACT] = None
    elif change == "missing_time":
        df.loc[3, TS] = pd.NaT
    elif change == "int_case":
        df[CASE] = pd.factorize(df[CASE])[0]
    elif change == "microseconds":
        df[TS] = df[TS].astype("datetime64[us, UTC]")
    elif change == "category":
        df[ACT] = df[ACT].astype("category")
    assert F._timed_declare_coded(df, _constraints(1)) is None
    assert len(F.check_timed_declare(df, _constraints(1))["results"]) == len(_constraints(1))
