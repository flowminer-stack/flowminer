"""Events without a case id or an activity.

Their category code is -1, which the native functions index with: every
wrapper used to panic on such a frame ("index out of bounds"). An event
that can't be placed in a trace is left out, so the answer is the one for
the frame without those rows.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.services import rust_accel as ra
from app.services.pm import advanced as A
from app.services.pm import log as L

CASE, ACT, TS, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"


def _log() -> pd.DataFrame:
    rng = np.random.default_rng(4)
    rows = []
    for c in range(60):
        t = int(rng.integers(0, 10_000))
        for _ in range(int(rng.integers(2, 9))):
            t += int(rng.integers(1, 600))
            rows.append((f"case-{c:02d}", f"act-{int(rng.integers(0, 6))}", t, f"res-{int(rng.integers(0, 4))}"))
    df = pd.DataFrame(rows, columns=[CASE, ACT, TS, RES])
    df[TS] = pd.to_datetime(df[TS], unit="s", utc=True)
    return df


@pytest.fixture(scope="module")
def frames():
    clean = _log()
    dirty = clean.copy()
    dirty.loc[dirty.index[3::17], ACT] = None
    dirty.loc[dirty.index[5::23], CASE] = None
    kept = dirty[dirty[CASE].notna() & dirty[ACT].notna()].reset_index(drop=True)
    assert 0 < len(kept) < len(dirty)
    return dirty, kept


WRAPPERS = [
    ("discover_dfg", ()),
    ("discover_performance_dfg", ()),
    ("analyze_variants", ()),
    ("compute_edge_durations", ()),
    ("compute_efg", ()),
    ("compute_activity_durations", ()),
    ("compute_temporal_profile", ()),
    ("compute_rework", ()),
    ("compute_edge_stats", ("act-1", "act-2")),
    ("compute_handover_network", ()),
    ("compute_batches", ()),
]


@pytest.mark.parametrize("name,args", WRAPPERS, ids=[w[0] for w in WRAPPERS])
def test_wrapper_leaves_out_unplaceable_events(frames, name, args):
    dirty, kept = frames
    fn = getattr(ra, name)
    assert fn(dirty, *args) == fn(kept, *args)


def test_prefix_features_leave_out_unplaceable_events(frames):
    dirty, kept = frames
    (a, acts_a), (b, acts_b) = ra.compute_prefix_features(dirty), ra.compute_prefix_features(kept)
    pd.testing.assert_frame_equal(a, b)
    assert acts_a == acts_b


def test_pm_log_functions_leave_out_unplaceable_events(frames):
    dirty, kept = frames
    assert L.get_case_overlap(dirty) == L.get_case_overlap(kept)
    for kind in ("handover", "working_together", "subcontracting"):
        assert L.discover_sna(dirty, kind) == L.discover_sna(kept, kind)


def test_ilp_leaves_out_unplaceable_events(frames):
    dirty, kept = frames

    def sig(model):
        net, im, fm = model
        return (
            sorted(str(p.name) for p in net.places),
            sorted((str(t.name), t.label) for t in net.transitions),
            sorted((str(a.source.name), str(a.target.name)) for a in net.arcs),
        )

    assert sig(A.discover_petri_net_ilp(dirty)) == sig(A.discover_petri_net_ilp(kept))


def test_feature_tables_ignore_events_without_a_case(frames):
    dirty, _ = frames
    with_case = dirty[dirty[CASE].notna()].reset_index(drop=True)
    pd.testing.assert_frame_equal(A.extract_features_dataframe(dirty), A.extract_features_dataframe(with_case))
    ca, na, ma = A.trace_profiles(dirty)
    cb, nb, mb = A.trace_profiles(with_case)
    assert list(ca) == list(cb) and na == nb
    np.testing.assert_array_equal(ma, mb)
