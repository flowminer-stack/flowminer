"""The DP benchmark reads the mean case duration compute_statistics returns."""

import pandas as pd

from app.api.scorecards import _mean_case_duration_seconds
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.mining_engine import mining_engine


def test_reads_the_duration_compute_statistics_returns():
    df = pd.DataFrame({
        CASE_COL: ["a", "a", "b", "b"],
        ACTIVITY_COL: ["Start", "End", "Start", "End"],
        TIMESTAMP_COL: pd.to_datetime([
            "2024-01-01 08:00", "2024-01-01 10:00", "2024-01-02 08:00", "2024-01-02 12:00",
        ]),
    })
    stats = mining_engine.compute_statistics(df)
    # Two cases of 2 h and 4 h.
    assert _mean_case_duration_seconds(stats) == 3 * 3600


def test_falls_back_to_the_old_key():
    assert _mean_case_duration_seconds({"avg_case_duration_seconds": 42}) == 42
    assert _mean_case_duration_seconds({}) == 0
