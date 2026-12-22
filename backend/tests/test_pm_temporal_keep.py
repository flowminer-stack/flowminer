"""compute_temporal_profile(keep=n) returns the n most severe deviations in
the order sorting all of them would give."""

import numpy as np
import pandas as pd
import pytest

from app.services import rust_accel as ra


def _log(seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(300):
        t = 0
        for a in rng.integers(0, 4, int(rng.integers(2, 9))):
            # Whole seconds from a small set: many deviations tie on severity.
            t += int(rng.choice([1, 1, 1, 2, 60, 3600]))
            rows.append((f"c{c:03d}", f"a{a}", t))
    df = pd.DataFrame(rows, columns=["case:concept:name", "concept:name", "t"])
    df["time:timestamp"] = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    return df


@pytest.mark.parametrize("seed", range(6))
def test_keep_is_the_head_of_the_sorted_deviations(seed):
    df = _log(seed)
    full = ra.compute_temporal_profile(df)
    assert "deviations_total" not in full
    devs = full["deviations"]
    assert len(devs) > 20
    want = sorted(devs, key=lambda d: abs(d["actual"] - d["expected"]), reverse=True)
    for keep in (1, 7, len(devs) - 1):
        got = ra.compute_temporal_profile(df, keep=keep)
        assert got["deviations"] == want[:keep]
        assert got["deviations_total"] == len(devs)
        assert got["profiles"] == full["profiles"]
    for keep in (len(devs), len(devs) + 5):
        assert ra.compute_temporal_profile(df, keep=keep) == full
