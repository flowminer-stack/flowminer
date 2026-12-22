"""The Declare and DCR miners take their case counts from Rust
(flowminer_accel.declare_counts). With the native path switched off they
count in Python, as they always did. Both must give the same rules."""

import numpy as np
import pandas as pd
import pytest

from app.services.mining import formal_methods as fm


def _log(seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    n_acts = int(rng.integers(1, 9))
    rows = []
    for c in range(int(rng.integers(1, 120))):
        length = int(rng.integers(1, 14))
        # Runs, repeats and alternations, so the alternate and chain templates get both answers.
        style = rng.integers(0, 3)
        for j in range(length):
            a = j % n_acts if style == 0 else (int(rng.integers(0, n_acts)) if style == 1 else (j // 2) % n_acts)
            rows.append((f"c{c:03d}", f"act {a}", c * 100 + j))
    df = pd.DataFrame(rows, columns=["case:concept:name", "concept:name", "t"])
    df["time:timestamp"] = pd.to_datetime(df.pop("t"), unit="s", utc=True)
    return df


@pytest.mark.parametrize("seed", range(25))
def test_native_counts_give_the_rules_of_the_python_loops(seed, monkeypatch):
    df = _log(seed)
    native = (fm.get_declare(df, 0.0), fm.get_declare(df), fm.discover_dcr_rules(df))
    monkeypatch.setattr(fm, "_NATIVE_COUNT_MAX_ACTIVITIES", 0)
    assert (fm.get_declare(df, 0.0), fm.get_declare(df), fm.discover_dcr_rules(df)) == native


def test_empty_log():
    df = _log(0).iloc[:0]
    assert fm.get_declare(df)["rules"] == []
    assert fm.discover_dcr_rules(df)["total_cases"] == 0


@pytest.mark.parametrize("seed", range(25))
def test_native_log_skeleton_is_the_python_one(seed, monkeypatch):
    df = _log(seed)
    if seed % 3 == 0:
        df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)  # traces are read in frame order
    native = fm.get_log_skeleton(df)
    monkeypatch.setattr(fm, "_NATIVE_COUNT_MAX_ACTIVITIES", -1)
    assert fm.get_log_skeleton(df) == native
    # Same key order too: activ_freq lists activities as they first appear.
    assert list(fm.get_log_skeleton(df)["constraints"]["activ_freq"]) == list(native["constraints"]["activ_freq"])


def test_log_skeleton_of_an_empty_log(monkeypatch):
    df = _log(0).iloc[:0]
    native = fm.get_log_skeleton(df)
    monkeypatch.setattr(fm, "_NATIVE_COUNT_MAX_ACTIVITIES", -1)
    assert fm.get_log_skeleton(df) == native
