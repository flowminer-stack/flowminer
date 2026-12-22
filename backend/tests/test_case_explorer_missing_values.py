"""Timeline and dotted chart on logs with missing values and pandas dtypes.

The dotted chart raised TypeError on an event without a timestamp, and the
timeline raised on a categorical or string column, where the previous
activity of a case's first event is pd.NA and not NaN. An event with no
case id, activity or timestamp is left out of both.
"""

import numpy as np
import pandas as pd
import pytest

from app.services.mining import case_explorer as C

CASE, ACT, TS, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"


def _log() -> pd.DataFrame:
    rng = np.random.default_rng(4)
    rows = []
    for c in range(60):
        t = int(rng.integers(0, 10_000))
        for _ in range(int(rng.integers(2, 9))):
            t += int(rng.integers(0, 600))
            rows.append((f"case-{c:02d}", f"act-{int(rng.integers(0, 6))}", t, f"res-{int(rng.integers(0, 4))}"))
    df = pd.DataFrame(rows, columns=[CASE, ACT, TS, RES])
    df[TS] = pd.to_datetime(df[TS], unit="s", utc=True)
    return df


def _dirty(missing=None) -> pd.DataFrame:
    df = _log()
    df.loc[df.index[3::17], ACT] = missing
    df.loc[df.index[5::23], CASE] = missing
    df.loc[df.index[7::19], TS] = pd.NaT
    df.loc[df.index[2::13], RES] = missing
    return df


@pytest.mark.parametrize("fn", [C.get_timeline, C.get_dotted_chart])
@pytest.mark.parametrize("missing", [None, np.nan])
def test_unplaceable_events_are_left_out(fn, missing):
    dirty = _dirty(missing)
    kept = dirty.dropna(subset=[CASE, ACT, TS]).reset_index(drop=True)
    got = fn(dirty)
    assert got == fn(kept)
    assert got["total_events"] == len(kept)
    assert len(got["events"]) == len(kept)
    assert all(e["timestamp"] and e["activity"] not in ("None", "nan") for e in got["events"])


def test_dotted_chart_with_a_small_limit_on_a_dirty_log():
    dirty = _dirty()
    kept = dirty.dropna(subset=[CASE, ACT, TS]).reset_index(drop=True)
    got = C.get_dotted_chart(dirty, limit=50)
    assert got == C.get_dotted_chart(kept, limit=50)
    assert got["truncated"] and 0 < len(got["events"]) <= 50


def test_missing_resource_is_none():
    got = C.get_dotted_chart(_dirty())
    assert any(e["resource"] is None for e in got["events"])
    assert all(e["resource"] is None or e["resource"].startswith("res-") for e in got["events"])


@pytest.mark.parametrize("fn", [C.get_timeline, C.get_dotted_chart])
@pytest.mark.parametrize("case_dtype", ["category", "string"])
@pytest.mark.parametrize("other_dtype", ["category", "string"])
def test_pandas_dtypes_give_what_object_columns_give(fn, case_dtype, other_dtype):
    plain = _log()
    typed = plain.copy()
    typed[CASE] = typed[CASE].astype(case_dtype)
    typed[ACT] = typed[ACT].astype(other_dtype)
    typed[RES] = typed[RES].astype(other_dtype)
    assert fn(typed) == fn(plain)


@pytest.mark.parametrize("fn", [C.get_timeline, C.get_dotted_chart])
def test_typed_columns_with_missing_values(fn):
    dirty = _dirty()
    typed = dirty.copy()
    for col in (CASE, ACT, RES):
        typed[col] = typed[col].astype("string")
    assert fn(typed) == fn(dirty)


def test_nothing_placeable():
    df = _log()
    df[TS] = pd.NaT
    assert C.get_dotted_chart(df)["events"] == []
    assert C.get_timeline(df)["events"] == []
