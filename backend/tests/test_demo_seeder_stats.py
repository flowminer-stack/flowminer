"""The demo seeder's stored case count matches what the analyses count."""

from app.models.event_log import LogType
from app.services.demo_seeder import DemoLogSpec, _ingest_standard_csv_stats


def _spec() -> DemoLogSpec:
    return DemoLogSpec(
        source_filename="x.csv",
        display_name="x.csv",
        log_type=LogType.standard,
        case_id_column="case_id",
        activity_column="activity",
        timestamp_column="timestamp",
    )


def test_case_named_na_is_counted(tmp_path):
    # A real log can have a case literally named "NA". Pandas reads that as a
    # missing value unless the id column is read verbatim.
    path = tmp_path / "log.csv"
    path.write_text(
        "case_id,activity,timestamp\n"
        "A,Start,2024-01-01 08:00:00\n"
        "A,End,2024-01-01 09:00:00\n"
        "NA,Start,2024-01-02 08:00:00\n"
        "NA,End,2024-01-02 09:00:00\n"
        "B,Start,2024-01-03 08:00:00\n"
    )
    stats = _ingest_standard_csv_stats(str(path), _spec())
    assert stats["total_cases"] == 3
    assert stats["total_events"] == 5


def test_rows_with_empty_case_id_are_left_out(tmp_path):
    path = tmp_path / "log.csv"
    path.write_text(
        "case_id,activity,timestamp\n"
        "A,Start,2024-01-01 08:00:00\n"
        ",Orphan,2024-01-01 08:30:00\n"
        "A,End,2024-01-01 09:00:00\n"
    )
    stats = _ingest_standard_csv_stats(str(path), _spec())
    assert stats["total_cases"] == 1
    assert stats["total_events"] == 2
    assert stats["activities_list"] == ["End", "Start"]
