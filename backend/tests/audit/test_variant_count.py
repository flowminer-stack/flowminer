"""The light variant count and the single-flight log load (sweep item 1).

The scope bar and the project page only need the number of variants. They
used to call the full variants analysis; ``/mining/variant-count`` counts
without building the variant list. ``count_variants`` must agree with the
full analysis, ties and all, or the header and the Variants tab disagree.

Opening a log page fires several analyses at once. On a cold cache each one
parsed the same file in its own thread, which on BPIC 2019 took the worker
past its memory limit. ``load_event_log`` now parses a log once and makes
the other callers wait for that frame.
"""

from __future__ import annotations

import json
import shutil
import threading
import time

import pandas as pd
import pytest

from app.services import mining_engine as engine_module
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.mining_engine import mining_engine
from app.services.variant_analysis import VariantAnalysisService, count_variants
from tests.audit.analytics_support import EXAMPLES
from tests.audit.ground_truth import synthetic as syn


def _frame(rows):
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL])
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    return df


def _full(df):
    r = VariantAnalysisService().analyze_variants(df)
    return {"total_cases": r["total_cases"], "total_variants": r["total_variants"]}


def test_count_matches_the_full_analysis_on_sepsis(tmp_path):
    # Sepsis has many events that share a timestamp within a case, so the
    # tie order matters here.
    path = tmp_path / "sepsis.csv"
    shutil.copy(EXAMPLES / "sepsis.csv", path)
    df = mining_engine.load_event_log(
        file_path=str(path), case_id_col="case_id", activity_col="activity",
        timestamp_col="timestamp", resource_col="resource",
    )
    assert count_variants(df) == _full(df)


def test_count_matches_the_full_analysis_on_a_shuffled_frame():
    df, _ = syn.drift_log()
    df = df.rename(columns={"case": CASE_COL, "activity": ACTIVITY_COL, "timestamp": TIMESTAMP_COL})
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    shuffled = df.sample(frac=1, random_state=7).reset_index(drop=True)
    assert count_variants(shuffled) == _full(shuffled) == {"total_cases": 240, "total_variants": 2}


def test_rows_out_of_time_order_are_ordered_by_timestamp():
    # c1 and c2 hold the same path; c2's rows are stored backwards.
    df = _frame([
        ("c1", "A", "2024-01-01 08:00"), ("c1", "B", "2024-01-01 09:00"),
        ("c2", "B", "2024-01-02 09:00"), ("c2", "A", "2024-01-02 08:00"),
        ("c3", "B", "2024-01-03 08:00"), ("c3", "A", "2024-01-03 09:00"),
    ])
    assert count_variants(df) == {"total_cases": 3, "total_variants": 2}


def test_equal_timestamps_keep_row_order():
    # Same instant, different row order: two different variants, as in the
    # full analysis.
    df = _frame([
        ("c1", "A", "2024-01-01 08:00"), ("c1", "B", "2024-01-01 08:00"),
        ("c2", "B", "2024-01-02 08:00"), ("c2", "A", "2024-01-02 08:00"),
    ])
    assert count_variants(df) == _full(df) == {"total_cases": 2, "total_variants": 2}


def test_a_prefix_is_its_own_variant():
    df = _frame([
        ("c1", "A", "2024-01-01 08:00"),
        ("c2", "A", "2024-01-02 08:00"), ("c2", "A", "2024-01-02 09:00"),
    ])
    assert count_variants(df) == {"total_cases": 2, "total_variants": 2}


def test_empty_frame():
    assert count_variants(_frame([])) == {"total_cases": 0, "total_variants": 0}


@pytest.mark.asyncio
async def test_endpoint_agrees_with_the_variants_endpoint(audit):
    log_id = await audit.add_running_example()
    full = await audit.get(f"/mining/variants/{log_id}")
    count = await audit.get(f"/mining/variant-count/{log_id}")
    assert count == {"total_cases": full["total_cases"], "total_variants": full["total_variants"]}


@pytest.mark.asyncio
async def test_endpoint_applies_filters(audit):
    df, _ = syn.drift_log()
    log_id = await audit.add_log(df, name="drift.csv")
    assert await audit.get(f"/mining/variant-count/{log_id}") == {"total_cases": 240, "total_variants": 2}
    only_x = json.dumps({"activities_include": ["X"]})
    assert await audit.get(f"/mining/variant-count/{log_id}", filters=only_x) == {
        "total_cases": 120, "total_variants": 1,
    }


def test_concurrent_cold_loads_parse_the_log_once(tmp_path, monkeypatch):
    path = tmp_path / "running-example.csv"
    shutil.copy(EXAMPLES / "running-example.csv", path)
    load = dict(
        file_path=str(path), case_id_col="case:concept:name", activity_col="Activity",
        timestamp_col="time:timestamp", resource_col="Resource", cost_col="Costs",
    )
    parses = []
    real = mining_engine.ingestion_service.load_event_log

    def slow_parse(**kwargs):
        parses.append(1)
        time.sleep(0.2)  # long enough for the other threads to arrive
        return real(**kwargs)

    monkeypatch.setattr(mining_engine.ingestion_service, "load_event_log", slow_parse)
    frames = []
    errors = []

    def worker():
        try:
            frames.append(mining_engine.load_event_log(**load))
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(parses) == 1
    assert len(frames) == 4
    assert all(f.equals(frames[0]) for f in frames)
    assert engine_module._DF_LOAD_LOCKS == {}
