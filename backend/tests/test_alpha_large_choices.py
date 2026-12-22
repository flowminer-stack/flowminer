"""Alpha miner on wide choices: one place between two choices of 14 has 2^28
sub-pairs, so visiting them all never finishes."""

import time

import pandas as pd

from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.pm.discovery import discover_petri_net_alpha


def test_place_between_two_wide_choices():
    rows = [(f"{i}-{j}", a) for i in range(14) for j in range(14) for a in (f"a{i}", f"b{j}")]
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL])
    df[TIMESTAMP_COL] = pd.Timestamp("2024-01-01", tz="UTC") + pd.to_timedelta(range(len(df)), unit="s")
    began = time.perf_counter()
    net, _, _ = discover_petri_net_alpha(df)
    assert time.perf_counter() - began < 5
    assert len(net.places) == 3
    assert len(net.transitions) == 28
