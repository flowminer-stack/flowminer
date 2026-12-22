"""Uploads as they come from real systems and public log collections:
other separators, mixed date formats, gaps, standard names next to custom
ones, gzip, and logs too small for an analysis."""

import asyncio
import gzip

import pandas as pd
import pytest

from app.services.infra.tabular import csv_separator, parse_times
from app.services.infra.uploads import gunzip_upload
from app.services.ingestion import (
    ACTIVITY_COL, CASE_COL, NO_ACTIVITY, RESOURCE_COL, TIMESTAMP_COL, IngestionService,
)

MAPPING = {"case_id_column": "case", "activity_column": "activity", "timestamp_column": "time"}


def _load(path, case="case", act="activity", ts="time", res=None):
    return IngestionService().load_event_log(str(path), case, act, ts, res)


@pytest.mark.parametrize("sep", [",", ";", "\t", "|"])
def test_every_common_separator(tmp_path, sep):
    f = tmp_path / "log.csv"
    rows = [("case", "activity", "time"), ("1", "a", "2024-01-01 08:00"), ("1", "b", "2024-01-01 09:00")]
    f.write_text("\n".join(sep.join(r) for r in rows))
    assert csv_separator(str(f)) == sep
    assert _load(f)[ACTIVITY_COL].tolist() == ["a", "b"]


def test_commas_inside_a_semicolon_file(tmp_path):
    f = tmp_path / "log.csv"
    f.write_text("case;activity;time;note\n1;a;2024-01-01;x, y, z, w, v\n1;b;2024-01-02;plain\n")
    assert csv_separator(str(f)) == ";"


def test_semicolons_inside_a_comma_file(tmp_path):
    f = tmp_path / "log.csv"
    f.write_text("case,activity,time\n1,\"a;b;c;d\",2024-01-01\n1,b,2024-01-02\n")
    assert csv_separator(str(f)) == ","


def test_single_column_file_falls_back_to_comma(tmp_path):
    f = tmp_path / "log.csv"
    f.write_text("case\n1\n2\n")
    assert csv_separator(str(f)) == ","


def test_mixed_and_padded_dates():
    got = parse_times(pd.Series([" 2024-01-02 08:00:00 ", "2024-01-02 09:00:00", "2024-01-02T10:00:00Z", "?", None]))
    assert got.dt.hour.tolist()[:3] == [8, 9, 10]
    assert got.isna().tolist() == [False, False, False, True, True]
    assert str(got.dt.tz) == "UTC"


def test_day_first_when_a_value_proves_it():
    got = parse_times(pd.Series(["03-02-2013 08:00:00", "25-02-2013 08:00:00"]))
    assert got.dt.month.tolist() == [2, 2]


def test_epoch_numbers():
    want = pd.Timestamp("2024-01-01", tz="UTC")
    for factor in (1, 10**3, 10**6, 10**9):
        assert parse_times(pd.Series([int(want.timestamp()) * factor] * 2)).tolist() == [want, want]


def test_times_without_a_zone_are_utc(tmp_path):
    f = tmp_path / "log.xlsx"
    pd.DataFrame({"case": ["1"], "activity": ["a"], "time": [pd.Timestamp("2024-01-01")]}).to_excel(f, index=False)
    assert str(_load(f)[TIMESTAMP_COL].dt.tz) == "UTC"


def test_rows_without_a_time_are_left_out_and_reported(tmp_path):
    from app.services.data_quality import file_load_report

    f = tmp_path / "log.csv"
    f.write_text("case,activity,time\n1,a,2024-01-01\n1,b,?\n1,,2024-01-03\n")
    df = _load(f)
    assert df[ACTIVITY_COL].tolist() == ["a", NO_ACTIVITY]
    stats = asyncio.run(IngestionService().apply_column_mapping(str(f), MAPPING))
    assert stats["total_events"] == len(df)
    assert stats["total_activities"] == df[ACTIVITY_COL].nunique()
    assert file_load_report(str(f), "case", "time")["bad_time_rows"] == 1


def test_a_column_without_dates_gets_a_clear_message(tmp_path):
    f = tmp_path / "log.csv"
    f.write_text("case,activity,time\n1,a,?\n1,b,?\n")
    with pytest.raises(ValueError, match="doesn't hold dates"):
        _load(f)
    with pytest.raises(ValueError, match="doesn't hold dates"):
        asyncio.run(IngestionService().apply_column_mapping(str(f), MAPPING))


def test_the_mapping_wins_over_standard_names(tmp_path):
    f = tmp_path / "log.csv"
    f.write_text(
        "case:concept:name,concept:name,time,activity,case,org:resource,who\n"
        "x,old,2024-01-01,new,1,r1,w1\nx,old,2024-01-02,newer,1,r2,w2\n"
    )
    df = _load(f, res="who")
    assert df.columns.is_unique
    assert df[ACTIVITY_COL].tolist() == ["new", "newer"]
    assert df[CASE_COL].tolist() == ["1", "1"]
    assert df[RESOURCE_COL].tolist() == ["w1", "w2"]


def test_one_column_in_two_roles(tmp_path):
    f = tmp_path / "log.csv"
    f.write_text("case,activity,time\n1,a,2024-01-01\n")
    df = _load(f, res="activity")
    assert df[RESOURCE_COL].tolist() == df[ACTIVITY_COL].tolist() == ["a"]


def test_xes_export_with_both_name_sets(tmp_path):
    from app.api.event_logs import _build_xes_file
    from app.services.pm.log import read_xes

    f = tmp_path / "log.csv"
    f.write_text(
        "case,activity,time,concept:name,Resource,org:resource\n1,a,2024-01-01,A,r,R\n1,b,2024-01-02,B,r,R\n"
    )
    out = _build_xes_file(str(f), "case", "activity", "time", "Resource")
    back = read_xes(out)
    assert back[ACTIVITY_COL].tolist() == ["a", "b"]
    assert back[RESOURCE_COL].tolist() == ["r", "r"]


def test_repairing_an_xes_log_keeps_it_readable(tmp_path):
    from app.services.pm.log import read_xes, write_xes

    f = tmp_path / "log.xes"
    t = pd.Timestamp("2024-01-01", tz="UTC")
    write_xes(pd.DataFrame({CASE_COL: ["1", "1"], ACTIVITY_COL: ["a", "b"], TIMESTAMP_COL: [t, t]}), str(f))
    assert IngestionService().repair_timestamps(str(f), CASE_COL, TIMESTAMP_COL)["ties_fixed"] == 1
    back = read_xes(str(f))
    assert back[ACTIVITY_COL].tolist() == ["a", "b"]
    assert back[TIMESTAMP_COL].is_unique


def test_gunzip_upload(tmp_path, monkeypatch):
    f = tmp_path / "log.csv.gz"
    f.write_bytes(gzip.compress(b"case,activity\n" * 100))
    plain = gunzip_upload(str(f))
    assert plain.endswith("log.csv") and not f.exists()
    f.write_bytes(gzip.compress(b"x" * 1000))
    monkeypatch.setenv("FLOWMINER_MAX_DECOMPRESSED_BYTES", "100")
    with pytest.raises(ValueError, match="expands past"):
        gunzip_upload(str(f))
    assert not f.exists() and not (tmp_path / "log.csv").exists()
    monkeypatch.delenv("FLOWMINER_MAX_DECOMPRESSED_BYTES")
    f.write_bytes(gzip.compress(b"x" * 1000)[:15])
    with pytest.raises(ValueError, match="damaged"):
        gunzip_upload(str(f))


def test_clustering_fewer_cases_than_clusters():
    from app.services.mining.advanced_discovery import cluster_log

    t = pd.Timestamp("2024-01-01", tz="UTC")
    df = pd.DataFrame({CASE_COL: ["1", "1"], ACTIVITY_COL: ["a", "b"], TIMESTAMP_COL: [t, t]})
    assert [c["case_count"] for c in cluster_log(df, 3)["clusters"]] == [1]


def test_case_ids_with_slashes_match_the_routes():
    from app.api.mining import router

    paths = {r.path for r in router.routes}
    assert any(p.endswith("/cases/{event_log_id}/{case_id:path}") for p in paths)
    assert any(p.endswith("/predict/explain/{event_log_id}/{case_id:path}") for p in paths)


def _small_log():
    t = pd.Timestamp("2024-01-01", tz="UTC")
    rows = [("1", "a"), ("1", "b"), ("1", "a"), ("2", "a"), ("2", "b")]
    return pd.DataFrame(
        [(c, a, t + pd.Timedelta(hours=i)) for i, (c, a) in enumerate(rows)],
        columns=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL],
    )


def test_rework_alert_agrees_with_the_rework_page():
    from app.services.alert_engine import AlertEngine
    from app.services.mining.discovery_views import get_rework

    df = _small_log()
    want = get_rework(df)["overall_rework_rate"]
    assert want == 50.0
    assert AlertEngine()._compute_rework_rate(df) == want
    assert AlertEngine()._compute_rework_rate(df.iloc[:0]) == 0.0


def test_treemap_says_what_it_can_split_by():
    from fastapi import HTTPException

    from app.api.process_analytics import _activity_treemap

    with pytest.raises(HTTPException) as e:
        _activity_treemap(_small_log().assign(region="x"), "a", RESOURCE_COL)
    assert e.value.detail == "This log has no resource column. Split by one of: region."


@pytest.mark.parametrize("ext", [".csv", ".xes", ".parquet", ".xlsx"])
def test_time_column_is_checked_when_it_is_mapped(tmp_path, ext):
    from app.services.pm.log import write_xes

    t = pd.Timestamp("2024-01-01", tz="UTC")
    df = pd.DataFrame({CASE_COL: ["1", "1"], ACTIVITY_COL: ["a", "b"], "when": [t, t], "junk": ["?", "?"], "gap": [None, None]})
    f = str(tmp_path / f"log{ext}")
    if ext == ".csv":
        df.to_csv(f, index=False)
    elif ext == ".xes":
        write_xes(df, f)
    elif ext == ".parquet":
        df.to_parquet(f)
    else:
        df.assign(when=df["when"].dt.tz_localize(None)).to_excel(f, index=False)
    svc = IngestionService()
    svc.check_time_column(f, "when")
    svc.check_time_column(f, "gap")
    svc.check_time_column(f, "not there")
    with pytest.raises(ValueError, match="doesn't hold dates"):
        svc.check_time_column(f, "junk")
