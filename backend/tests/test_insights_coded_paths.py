"""The findings helpers that work on integer codes give what their pandas
versions give. Forcing ``column_codes`` to None takes the pandas path."""

import numpy as np
import pandas as pd
import pytest

from app.services import evidence_rules
from app.services.mining import insights
from app.services.pm import encoding

CASE, ACT, TS, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"


def _log(seed: int) -> pd.DataFrame:
    """A few hundred cases with many equal timestamps; some seeds shuffle
    the rows, some keep them by case, one has a missing time."""
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(int(rng.integers(20, 300))):
        t = int(rng.integers(0, 50))
        for _ in range(int(rng.integers(1, 12))):
            t += int(rng.choice([0, 0, 1, 5, -2]))
            rows.append((f"c{c}", f"a{int(rng.integers(0, 6))}", f"r{int(rng.integers(0, 9))}", t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, RES, "t"])
    df[TS] = pd.to_datetime(df.pop("t") + 1000, unit="s", utc=True)
    if seed % 3 == 0:
        df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    if seed % 4 == 1:
        df.loc[df.index[::17], TS] = pd.NaT
    return df


def _pandas_path(monkeypatch):
    monkeypatch.setattr(encoding, "column_codes", lambda df, col: None)
    monkeypatch.setattr(insights, "_by_case_and_time", lambda df: None)
    monkeypatch.setattr(evidence_rules, "_by_case_and_time", lambda df: None)


@pytest.mark.parametrize("seed", range(12))
def test_coded_helpers_match_pandas(seed, monkeypatch):
    df = _log(seed)
    rework = set(df[CASE].unique()[::3].tolist())
    with encoding.shared(df):
        assert encoding.column_codes(df, CASE) is not None
        by_resource = insights._rework_by_primary_resource(df, rework)
        starts, ends = insights._start_end_counts(df)
        ties = insights._ties_and_inversions(df, df[TS])
        grouped, plain = encoding.groupby(df, [ACT, RES])
        pairs = plain(grouped.size()).reset_index(name="count")
        span = encoding.case_span(df, CASE, TS).copy()
        counts = encoding.value_counts(df, RES)
        n_cases = encoding.nunique(df, CASE)

    _pandas_path(monkeypatch)
    assert by_resource == insights._rework_by_primary_resource(df, rework)
    want_starts, want_ends = insights._start_end_counts(df)
    pd.testing.assert_series_equal(starts, want_starts)
    pd.testing.assert_series_equal(ends, want_ends)
    assert ties == insights._ties_and_inversions(df, df[TS])
    pd.testing.assert_frame_equal(pairs, df.groupby([ACT, RES]).size().reset_index(name="count"))
    pd.testing.assert_frame_equal(span, df.groupby(CASE)[TS].agg(["min", "max"]))
    pd.testing.assert_series_equal(counts, df[RES].value_counts())
    assert n_cases == df[CASE].nunique()


def test_ties_and_inversions_are_counted():
    df = pd.DataFrame({
        CASE: ["a", "b", "a", "a", "b"],
        ACT: ["x", "x", "y", "z", "y"],
        TS: pd.to_datetime([5, 1, 5, 3, 2], unit="s", utc=True),
    })
    # Case a in time order is 3, 5, 5: one tie. In row order it is 5, 5, 3: one step back.
    assert insights._ties_and_inversions(df, df[TS]) == (1, 1)
