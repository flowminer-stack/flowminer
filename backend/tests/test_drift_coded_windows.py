"""Drift detection from integer codes gives what the frame-per-window
route gives, down to the order of ties."""

import numpy as np
import pandas as pd
import pytest

from app.services.drift import DriftDetector

CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log(seed: int) -> pd.DataFrame:
    """Cases spread over a year whose mix of paths changes half way; equal
    timestamps inside a case and across cases; some seeds shuffle rows."""
    rng = np.random.default_rng(seed)
    rows = []
    n_cases = int(rng.integers(30, 250))
    for c in range(n_cases):
        day = int(rng.integers(0, 365))
        t = day * 86400 + int(rng.integers(0, 4)) * 3600
        late = day > 180
        for _ in range(int(rng.integers(1, 9))):
            t += int(rng.choice([0, 0, 60, 7200]))
            a = int(rng.integers(0, 5)) + (2 if late else 0)
            rows.append((f"c{c}" if seed % 2 else f"c{c:04d}", f"a{a}", t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, "t"])
    df[TS] = pd.to_datetime(df.pop("t") + 1_600_000_000, unit="s", utc=seed % 5 != 0)
    if seed % 3 == 0:
        df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    return df


@pytest.mark.parametrize("seed", range(10))
@pytest.mark.parametrize("window", ["auto", "day", "week", "month", "quarter", "1cases", "7cases", "40cases"])
def test_coded_windows_match_frames(seed, window, monkeypatch):
    df = _log(seed)
    detector = DriftDetector()
    assert detector._windows_from_codes(df, detector._resolve_window(df, window)) is not None
    got = detector.detect_drifts(df, window, sensitivity=0.05)
    monkeypatch.setattr(DriftDetector, "_windows_from_codes", lambda self, df, window: None)
    want = detector.detect_drifts(df, window, sensitivity=0.05)
    assert got == want
    assert len(got["windows"]) >= 2


def test_arrow_in_an_activity_name_takes_the_frame_route():
    df = _log(1)
    df.loc[0, ACT] = "a → b"
    detector = DriftDetector()
    assert detector._windows_from_codes(df, "month") is None
    assert detector.detect_drifts(df, "month")["summary"]["total_windows"] >= 2
