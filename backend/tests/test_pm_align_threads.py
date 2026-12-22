"""FLOWMINER_ALIGN_THREADS: how many variants the aligner searches at once."""

import pandas as pd
import pytest

from app.services.pm import conformance as pc
from app.services.pm import discovery as pd_


@pytest.mark.parametrize(
    ("raw", "want"),
    [(None, 0), ("", 0), ("12", 12), (" 3 ", 3), ("0", 0), ("-2", 0), ("many", 0), ("2.5", 0)],
)
def test_env_value(monkeypatch, raw, want):
    if raw is None:
        monkeypatch.delenv(pc.ALIGN_THREADS_ENV, raising=False)
    else:
        monkeypatch.setenv(pc.ALIGN_THREADS_ENV, raw)
    assert pc.align_threads() == want


def _log() -> pd.DataFrame:
    traces = ["abcd", "acbd", "abd", "aed", "abcbd", "ad", "abbd", "aecd"]
    rows = [(f"c{i}", a, j) for i, t in enumerate(traces) for j, a in enumerate(t)]
    df = pd.DataFrame(rows, columns=["case:concept:name", "concept:name", "time:timestamp"])
    df["time:timestamp"] = pd.to_datetime(df["time:timestamp"], unit="s", utc=True)
    return df


def test_same_alignments_for_any_thread_count(monkeypatch):
    df = _log()
    net, im, fm = pd_.discover_petri_net_inductive(df[df["case:concept:name"].isin(["c0", "c1", "c3"])])
    monkeypatch.delenv(pc.ALIGN_THREADS_ENV, raising=False)
    base = pc.conformance_diagnostics_alignments(df, net, im, fm)
    for raw in ("1", "3", "32"):
        monkeypatch.setenv(pc.ALIGN_THREADS_ENV, raw)
        assert pc.conformance_diagnostics_alignments(df, net, im, fm) == base
    # An explicit argument wins over the variable.
    monkeypatch.setenv(pc.ALIGN_THREADS_ENV, "1")
    assert pc.conformance_diagnostics_alignments(df, net, im, fm, threads=2) == base
