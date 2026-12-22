"""mine_des_parameters and digital_twin_parameters give the same result
from integer codes as from the pandas route (column_codes forced to None)."""

import numpy as np
import pandas as pd
import pytest

from app.services.mining_engine import MiningEngine
from app.services.pm import encoding

CASE, ACT, TS, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"


def _log(seed: int) -> pd.DataFrame:
    """Few resources per activity, so the most common one is often a tie."""
    rng = np.random.default_rng(seed)
    rows = []
    for c in range(int(rng.integers(40, 200))):
        t = int(rng.integers(0, 10_000))
        for _ in range(int(rng.integers(1, 10))):
            t += int(rng.choice([0, 30, 600, 86_400]))
            a = int(rng.integers(0, 6))
            rows.append((f"c{c}", f"a{a}", f"r{int(rng.integers(0, 3)) + a % 2}", t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, RES, "t"])
    df[TS] = pd.to_datetime(df.pop("t") + 1_600_000_000, unit="s", utc=True)
    if seed % 2:
        df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    return df


@pytest.mark.parametrize("seed", range(8))
def test_coded_route_matches_pandas(seed, monkeypatch):
    df = _log(seed)
    engine = MiningEngine()
    assert encoding.column_codes(df, RES) is not None
    des = engine.mine_des_parameters(df)
    twin = engine.digital_twin_parameters(df)
    monkeypatch.setattr(encoding, "column_codes", lambda df, col: None)
    want = engine.mine_des_parameters(df)
    assert des == want
    assert list(des["act_resource_map"].items()) == list(want["act_resource_map"].items())
    assert list(des["resource_pools"]) == list(want["resource_pools"])
    assert twin == engine.digital_twin_parameters(df)
