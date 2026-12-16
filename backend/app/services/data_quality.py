"""
Data quality service.

Pure computation logic for the event-log data-quality report, extracted out
of ``app.api.mining`` (the ``GET /mining/quality/{event_log_id}`` route still
owns access checks, caching, and event-log loading and calls into here).

Checks for missing values, duplicate events, timestamp anomalies,
single-event cases, high-frequency catch-all activities, and rare activities,
then returns a scored summary with individual issues.

The returned ``issues`` are plain ``dict`` payloads (already ``model_dump``-ed)
so the result dict is JSON-serializable for caching and can be fed straight
into ``DataQualityResponse(**result)`` by the caller.

The loader drops rows without a case id and sorts every case by timestamp,
so the frame the checks see is already clean. ``file_load_report`` reads the
case and timestamp columns of the source file again and counts what the
loader cleans away, so the report can show dropped rows and events that were
out of order in the file (A-215). It is a separate read rather than a field
on the loaded frame: ``DataFrame.attrs`` is deep-copied on every pandas
operation, which slowed per-case loops by about 60%.
"""

import logging
import os
import threading
from collections import OrderedDict

import pandas as pd

from app.schemas.discovery import DataQualityIssue
from app.services.ingestion import CASE_COL, ACTIVITY_COL, TIMESTAMP_COL

logger = logging.getLogger(__name__)

# Score: start at 100, subtract per severity.
_DEDUCTIONS = {"error": 20, "warning": 10, "info": 5}

_REPORT_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_REPORT_CACHE_LOCK = threading.Lock()
_REPORT_CACHE_MAX = 32


def load_report(df: pd.DataFrame, case_col: str = CASE_COL, ts_col: str = TIMESTAMP_COL) -> dict:
    """What the loader cleans away, from the raw rows in file order.

    Returns ``rows_read``, ``blank_case_rows`` (rows without a case id, which
    the loader drops) and ``out_of_file_order``: events that come after a
    later event of the same case in the file.
    """
    case = df[case_col]
    blank = case.isna() | (case.astype(str).str.strip() == "")
    kept = df.loc[~blank, [case_col, ts_col]]
    out_of_order = 0
    if not kept.empty:
        ts = kept[ts_col]
        if not pd.api.types.is_datetime64_any_dtype(ts):
            ts = pd.to_datetime(ts, utc=True, errors="coerce")
        by_case = kept[case_col].astype(str)
        latest_before = ts.groupby(by_case, sort=False).cummax().groupby(by_case, sort=False).shift(1)
        out_of_order = int((ts < latest_before).sum())
    return {
        "rows_read": int(len(df)),
        "blank_case_rows": int(blank.sum()),
        "out_of_file_order": out_of_order,
    }


def _read_key_columns(file_path: str, case_col: str, ts_col: str) -> pd.DataFrame:
    """The case and timestamp columns of the source file, in file order."""
    from app.services.ingestion import IngestionService

    svc = IngestionService()
    if svc._detect_file_type(file_path) == ".csv":
        # Two columns only: much cheaper than the loader's full read.
        for encoding in ("utf-8", "latin-1", "cp1252"):
            try:
                return pd.read_csv(
                    file_path, encoding=encoding, usecols=[case_col, ts_col], converters={case_col: str}
                )
            except UnicodeDecodeError:
                continue
    return svc._load_raw_dataframe(file_path, preserve_str_cols=[case_col])


def file_load_report(file_path: str, case_col: str, ts_col: str) -> dict | None:
    """``load_report`` for an event-log file, cached per file version.

    Returns None when the file can't be read; the quality report then
    falls back to checks on the loaded frame.
    """
    try:
        key = (file_path, os.path.getmtime(file_path), case_col, ts_col)
    except OSError:
        return None
    with _REPORT_CACHE_LOCK:
        if key in _REPORT_CACHE:
            _REPORT_CACHE.move_to_end(key)
            return _REPORT_CACHE[key]
    try:
        report = load_report(_read_key_columns(file_path, case_col, ts_col), case_col, ts_col)
    except Exception as exc:  # noqa: BLE001 — the report is best-effort
        logger.warning("Could not read %s for the data-quality load report: %s", file_path, exc)
        return None
    with _REPORT_CACHE_LOCK:
        _REPORT_CACHE[key] = report
        while len(_REPORT_CACHE) > _REPORT_CACHE_MAX:
            _REPORT_CACHE.popitem(last=False)
    return report


def compute_data_quality(df: pd.DataFrame, file_report: dict | None = None) -> dict:
    """Run the data-quality checks on an event-log DataFrame.

    ``file_report`` (from ``file_load_report``) describes the source file
    before the loader cleaned it; without it the dropped-rows check is
    skipped and file order can't be checked.

    Returns a dict shaped exactly like the ``DataQualityResponse`` payload:
    ``{"overall_score", "total_events", "rows_read", "issues"}`` where
    ``issues`` is a list of ``DataQualityIssue.model_dump()`` payloads.
    """
    total_events = len(df)
    issues: list[DataQualityIssue] = []
    report = file_report or {}
    rows_read = int(report.get("rows_read") or total_events)

    # --- 0. Rows the loader dropped (blank case id) ---
    dropped = int(report.get("blank_case_rows") or 0)
    if dropped:
        issues.append(
            DataQualityIssue(
                severity="warning",
                category="missing_values",
                message=(
                    f"{dropped} of {rows_read} rows have no case id and were left out of every analysis"
                ),
                affected_count=dropped,
                affected_percentage=round(100.0 * dropped / rows_read, 2) if rows_read else 0.0,
            )
        )

    # --- 1. Missing values in key columns ---
    for col_name, col_const in [
        ("case_id", CASE_COL),
        ("activity", ACTIVITY_COL),
        ("timestamp", TIMESTAMP_COL),
    ]:
        if col_const not in df.columns:
            continue
        null_count = int(df[col_const].isna().sum())
        if null_count > 0:
            pct = round(100.0 * null_count / total_events, 2) if total_events else 0.0
            issues.append(
                DataQualityIssue(
                    severity="error",
                    category="missing_values",
                    message=f"Missing values in '{col_name}' column: {null_count} events affected",
                    affected_count=null_count,
                    affected_percentage=pct,
                )
            )

    # --- 2. Duplicate events (same case_id + activity + timestamp) ---
    dup_mask = df.duplicated(subset=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL], keep=False)
    dup_count = int(dup_mask.sum())
    if dup_count > 0:
        pct = round(100.0 * dup_count / total_events, 2) if total_events else 0.0
        issues.append(
            DataQualityIssue(
                severity="warning",
                category="duplicates",
                message=f"{dup_count} duplicate events (same case, activity, timestamp)",
                affected_count=dup_count,
                affected_percentage=pct,
            )
        )

    # --- 3. Timestamp issues ---
    ts_col = df[TIMESTAMP_COL].dropna()

    # Future timestamps
    try:
        now = pd.Timestamp.now(tz="UTC")
        ts_utc = ts_col
        if ts_utc.dt.tz is None:
            ts_utc = ts_utc.dt.tz_localize("UTC")
        else:
            ts_utc = ts_utc.dt.tz_convert("UTC")
        future_count = int((ts_utc > now).sum())
        if future_count > 0:
            pct = round(100.0 * future_count / total_events, 2)
            issues.append(
                DataQualityIssue(
                    severity="warning",
                    category="timestamps",
                    message=f"{future_count} events have timestamps in the future",
                    affected_count=future_count,
                    affected_percentage=pct,
                )
            )
    except Exception:
        pass

    # Pre-2000 timestamps
    try:
        cutoff = pd.Timestamp("2000-01-01", tz="UTC")
        ts_utc2 = ts_col
        if ts_utc2.dt.tz is None:
            ts_utc2 = ts_utc2.dt.tz_localize("UTC")
        else:
            ts_utc2 = ts_utc2.dt.tz_convert("UTC")
        old_count = int((ts_utc2 < cutoff).sum())
        if old_count > 0:
            pct = round(100.0 * old_count / total_events, 2)
            issues.append(
                DataQualityIssue(
                    severity="info",
                    category="timestamps",
                    message=f"{old_count} events have timestamps before year 2000",
                    affected_count=old_count,
                    affected_percentage=pct,
                )
            )
    except Exception:
        pass

    # Out-of-order events within a case. The loader sorts each case by
    # timestamp, so the order in the file only survives in the load report.
    # Without one (a frame not built by the loader), check the frame itself.
    try:
        if "out_of_file_order" in report:
            out_of_order = int(report["out_of_file_order"])
        else:
            ts = df[TIMESTAMP_COL]
            latest_before = ts.groupby(df[CASE_COL], sort=False).cummax().groupby(df[CASE_COL], sort=False).shift(1)
            out_of_order = int((ts < latest_before).sum())
        if out_of_order > 0:
            pct = round(100.0 * out_of_order / total_events, 2) if total_events else 0.0
            issues.append(
                DataQualityIssue(
                    severity="warning",
                    category="timestamps",
                    message=(
                        f"{out_of_order} events come after a later event of the same case in the file. "
                        "Analyses order each case by timestamp; if the file order is the real order, "
                        "these timestamps are wrong"
                    ),
                    affected_count=out_of_order,
                    affected_percentage=pct,
                )
            )
    except Exception:
        pass

    # --- 4. Single-event cases ---
    case_sizes = df.groupby(CASE_COL).size()
    single_event_cases = int((case_sizes == 1).sum())
    total_cases = int(case_sizes.shape[0])
    if single_event_cases > 0:
        pct = round(100.0 * single_event_cases / total_cases, 2) if total_cases else 0.0
        issues.append(
            DataQualityIssue(
                severity="warning",
                category="outliers",
                message=f"{single_event_cases} cases contain only 1 event (cannot mine a process from them)",
                affected_count=single_event_cases,
                affected_percentage=pct,
            )
        )

    # --- 5. High-frequency activities (>90% of events) ---
    activity_counts = df[ACTIVITY_COL].value_counts()
    for activity, count in activity_counts.items():
        pct = 100.0 * count / total_events if total_events else 0.0
        if pct > 90.0:
            issues.append(
                DataQualityIssue(
                    severity="info",
                    category="outliers",
                    message=(
                        f"Activity '{activity}' appears in {pct:.1f}% of events — "
                        "may be a catch-all category"
                    ),
                    affected_count=int(count),
                    affected_percentage=round(pct, 2),
                )
            )

    # --- 6. Rare activities (<1% of events) ---
    rare_activities = [
        (act, cnt)
        for act, cnt in activity_counts.items()
        if (100.0 * cnt / total_events if total_events else 0.0) < 1.0
    ]
    if rare_activities:
        rare_count = sum(cnt for _, cnt in rare_activities)
        pct = round(100.0 * rare_count / total_events, 2) if total_events else 0.0
        issues.append(
            DataQualityIssue(
                severity="info",
                category="outliers",
                message=(
                    f"{len(rare_activities)} activities appear in <1% of events "
                    f"({rare_count} total events affected)"
                ),
                affected_count=rare_count,
                affected_percentage=pct,
            )
        )

    # --- Score: start at 100, subtract per severity ---
    score = 100.0
    for issue in issues:
        score -= _DEDUCTIONS.get(issue.severity, 0)
    score = max(0.0, score)

    return {
        "overall_score": round(score, 1),
        "total_events": total_events,
        "rows_read": rows_read,
        "issues": [i.model_dump() for i in issues],
    }
