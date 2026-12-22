"""The replay's timeline over a whole log: a thinned log keeps complete cases
that cover the full period, where the default keeps only the first events."""

import numpy as np
import pandas as pd

from app.services.mining import case_explorer as C

CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log(cases: int, long_case: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(1)
    rows = []
    for c in range(cases):
        t = c * 3600
        for i in range(int(rng.integers(2, 8)) + (long_case if c == 0 else 0)):
            rows.append((f"c{c:05d}", f"step {i % 9}", t + i * 60))
    df = pd.DataFrame(rows, columns=[CASE, ACT, TS])
    df[TS] = pd.to_datetime(df[TS], unit="s", utc=True)
    return df


def test_small_log_is_complete_either_way():
    df = _log(50)
    for whole in (False, True):
        out = C.get_timeline(df, limit=5000, whole=whole)
        assert len(out["events"]) == len(df)
        assert not out["truncated"]
        assert out["sampled_cases"] == out["total_cases"] == 50


def test_whole_log_keeps_complete_cases_over_the_full_period():
    df = _log(4000)
    first = C.get_timeline(df, limit=2000)
    whole = C.get_timeline(df, limit=2000, whole=True)
    assert first["truncated"] and not whole["truncated"]
    assert len(whole["events"]) <= 2500
    assert whole["total_events"] == len(df) and whole["total_cases"] == 4000
    assert whole["sampled_cases"] == len({e["case_id"] for e in whole["events"]}) > 300

    sizes = df.groupby(CASE).size()
    got = pd.Series([e["case_id"] for e in whole["events"]]).value_counts()
    assert (got == sizes[got.index]).all()

    # The first events stop a tenth of the way in, the sample reaches the end.
    end = pd.Timestamp(whole["end_time"])
    assert pd.Timestamp(first["events"][-1]["timestamp"]) < df[TS].quantile(0.2)
    assert end - pd.Timestamp(whole["events"][-1]["timestamp"]) < pd.Timedelta(hours=12)


def test_every_event_names_the_step_before_it():
    whole = C.get_timeline(_log(4000), limit=2000, whole=True)
    last: dict[str, str] = {}
    for e in whole["events"]:
        assert e["source"] == last.get(e["case_id"])
        last[e["case_id"]] = e["activity"]


def test_one_huge_case_still_stops():
    out = C.get_timeline(_log(3000, long_case=60_000), limit=2000, whole=True)
    assert len(out["events"]) <= 4000
