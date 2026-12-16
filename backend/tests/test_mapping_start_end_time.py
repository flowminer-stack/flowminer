"""A log with a start and an end time per step maps the end time (R-005).

Disco's CSV export has "Start Timestamp" before "Complete Timestamp". The
mapping heuristic used to take the first time-named column, so a Disco user
moving to FlowMiner got every event at the moment its step started.
"""

from __future__ import annotations

from app.services.ai import mapping_suggester as ms


def _col(name: str, kind: str, nunique: int = 100) -> dict:
    return {"name": name, "dtype": "object", "kind": kind, "nunique": nunique, "null_ratio": 0.0}


def test_disco_export_maps_the_complete_timestamp():
    columns = [
        _col("Case ID", "text", 500),
        _col("Activity", "text", 12),
        _col("Resource", "text", 20),
        _col("Start Timestamp", "datetime"),
        _col("Complete Timestamp", "datetime"),
        _col("Variant", "text", 40),
    ]
    out = ms._heuristic_mapping(columns)
    assert out["timestamp_column"] == "Complete Timestamp"
    assert out["case_id_column"] == "Case ID"
    assert out["activity_column"] == "Activity"


def test_snake_case_start_end_pair_maps_the_end():
    columns = [_col("ticket_id", "text", 500), _col("step", "text", 8),
               _col("start_time", "datetime"), _col("end_time", "datetime")]
    assert ms._heuristic_mapping(columns)["timestamp_column"] == "end_time"


def test_a_single_start_column_is_kept_and_lookalike_words_are_ignored():
    columns = [_col("case", "text", 500), _col("activity", "text", 8),
               _col("start_time", "datetime"), _col("weekend_date", "datetime")]
    assert ms._heuristic_mapping(columns)["timestamp_column"] == "start_time"
