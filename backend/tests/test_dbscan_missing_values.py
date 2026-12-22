"""DBSCAN clustering on a log with events that lack a case id or an activity.

It used to raise TypeError: the activity names were sorted with None among
them. Such an event belongs to no profile, so the answer is the one for the
log without those rows.
"""

import numpy as np
import pandas as pd
import pytest

from app.services.mining import advanced_discovery as AD

CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log() -> pd.DataFrame:
    rng = np.random.default_rng(11)
    rows = []
    for c in range(120):
        t = int(rng.integers(0, 10_000))
        for _ in range(int(rng.integers(2, 9))):
            t += int(rng.integers(1, 600))
            rows.append((f"case-{c:03d}", f"act-{int(rng.integers(0, 5))}", t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, TS])
    df[TS] = pd.to_datetime(df[TS], unit="s", utc=True)
    return df


@pytest.mark.parametrize("missing", [None, np.nan, pd.NA])
def test_events_without_case_or_activity_are_left_out(missing):
    clean = _log()
    dirty = clean.copy()
    dirty.loc[dirty.index[3::17], ACT] = missing
    dirty.loc[dirty.index[5::23], CASE] = missing
    kept = dirty.dropna(subset=[CASE, ACT]).reset_index(drop=True)

    got = AD.cluster_log_dbscan(dirty, eps=0.3, min_samples=3)
    assert got == AD.cluster_log_dbscan(kept, eps=0.3, min_samples=3)
    assert got["total_cases"] == kept[CASE].nunique()
    assert got["clusters"]


def test_a_case_with_no_activity_at_all_is_not_a_profile():
    df = _log()
    df.loc[df[CASE] == "case-007", ACT] = None
    got = AD.cluster_log_dbscan(df, eps=0.3, min_samples=3)
    assert got["total_cases"] == 119
    assert all("case-007" not in c["sample_cases"] for c in got["clusters"])


def test_only_missing_activities_gives_the_empty_answer():
    df = _log()
    df[ACT] = None
    assert AD.cluster_log_dbscan(df) == {"clusters": [], "noise_cases": 0, "method": "dbscan"}
