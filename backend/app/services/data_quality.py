"""
Data quality service.

Pure computation logic for the event-log data-quality report, extracted out
of ``app.api.mining`` (the ``GET /mining/quality/{event_log_id}`` route still
owns access checks, caching, and event-log loading and calls into here).

Checks for missing values, duplicate events, timestamp anomalies,
single-event cases, high-frequency catch-all activities, and rare activities,
then returns a scored summary with individual issues.

``imperfection_pattern_issues`` adds checks for four of the event-log
imperfection patterns in Suriadi et al., "Event log imperfection patterns
for process mining" (Information Systems 64, 2017) that a flat event log
shows reliably: form-based event capture (events of a case that share one
timestamp), coarse or mixed timestamp precision (dates without a time of
day), and polluted and synonymous labels (instance ids inside activity
names, one activity spelled several ways). Elusive cases (rows without a
case id) are the dropped-rows check. Patterns that need outside knowledge,
such as typos between two real activities or clock errors, are left out:
on a flat log they can't be told apart from real behaviour.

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
import re
import threading
from collections import OrderedDict

import pandas as pd

from app.schemas.discovery import DataQualityIssue
from app.services.infra.tabular import csv_separator, parse_times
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
    the loader drops), ``bad_time_rows`` (rows without a readable time, dropped
    too) and ``out_of_file_order``: events that come after a
    later event of the same case in the file.
    """
    case = df[case_col]
    blank = case.isna() | (case.astype(str).str.strip() == "")
    kept = df.loc[~blank, [case_col, ts_col]]
    out_of_order = bad_times = 0
    if not kept.empty:
        ts = parse_times(kept[ts_col])
        bad_times = int(ts.isna().sum())
        by_case = kept[case_col].astype(str)
        latest_before = ts.groupby(by_case, sort=False).cummax().groupby(by_case, sort=False).shift(1)
        out_of_order = int((ts < latest_before).sum())
    return {
        "rows_read": int(len(df)),
        "blank_case_rows": int(blank.sum()),
        "bad_time_rows": bad_times,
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
                    file_path, encoding=encoding, usecols=[case_col, ts_col], converters={case_col: str},
                    sep=csv_separator(file_path),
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
                pattern="elusive case",
                fix="Fill in the case id for these rows in the source file and import the log again.",
            )
        )

    bad_times = int(report.get("bad_time_rows") or 0)
    if bad_times:
        issues.append(
            DataQualityIssue(
                severity="warning",
                category="missing_values",
                message=(
                    f"{bad_times} of {rows_read} rows have no readable timestamp "
                    "and were left out of every analysis"
                ),
                affected_count=bad_times,
                affected_percentage=round(100.0 * bad_times / rows_read, 2) if rows_read else 0.0,
                fix="Fill in or correct the timestamp for these rows in the source file and import the log again.",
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
                pattern="collateral events",
                fix=(
                    "If the source records one action twice, remove the copies before import. "
                    "Rework and activity counts include them until then."
                ),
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
                    pattern="inadvertent time travel",
                    fix=(
                        "Check a few of these cases in the source. If the file order is the real order, "
                        "Repair timestamps swaps each out-of-order pair."
                    ),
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
                        f"Activity '{activity}' appears in {pct:.1f}% of events. "
                        "It may be a catch-all category"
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

    # --- 7. Event-log imperfection patterns (Suriadi et al. 2017) ---
    issues.extend(imperfection_pattern_issues(df))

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


# Thresholds for the imperfection-pattern checks. A share of tied events
# above TIE_WARNING_PCT changes process maps enough to warn about.
TIE_WARNING_PCT = 5.0
# A log with hour precision puts about 4% of its events at 00:00 by chance,
# so a date-only mix needs a clearly larger share, and a few events.
MIDNIGHT_MIX_PCT = 10.0
MIDNIGHT_MIX_MIN_EVENTS = 20
# Labels that differ only in a number of 3+ digits are one activity with an
# id in its name once at least this many of them exist.
POLLUTED_MIN_LABELS = 3
_ID_DIGITS = re.compile(r"\d{3,}")
_NOT_ALNUM = re.compile(r"[^0-9a-z]+")


def _pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 2) if whole else 0.0


def imperfection_pattern_issues(df: pd.DataFrame) -> list[DataQualityIssue]:
    """Issues for the imperfection patterns a flat log shows reliably.

    Vectorised over the events, then per distinct activity label, so it stays
    under a second on BPIC 2019 (1.6M events, 42 labels).
    """
    issues: list[DataQualityIssue] = []
    total = len(df)
    if not total or TIMESTAMP_COL not in df.columns or CASE_COL not in df.columns:
        return issues

    keys = df[[CASE_COL, TIMESTAMP_COL]]
    keys = keys[keys[TIMESTAMP_COL].notna()]

    # Form-based event capture: events of one case that share a timestamp.
    # Their order in every analysis is the order of the rows, not a
    # recorded order. Three or more at once usually means one form or batch
    # wrote them together.
    try:
        tied_rows = keys[keys.duplicated(keep=False)]
        tied = len(tied_rows)
        if tied:
            group_size = tied_rows.groupby([CASE_COL, TIMESTAMP_COL], sort=False)[CASE_COL].transform("size")
            batch = int((group_size >= 3).sum())
            share = _pct(tied, total)
            cases = int(tied_rows[CASE_COL].nunique())
            message = (
                f"{tied} events share their exact timestamp with another event of the same case "
                f"({cases} cases), so the order of those events is a guess"
            )
            if batch:
                message += f". {batch} of them come in groups of three or more, which usually means one form or batch job recorded them together"
            issues.append(
                DataQualityIssue(
                    severity="warning" if share >= TIE_WARNING_PCT else "info",
                    category="timestamps",
                    message=message,
                    affected_count=tied,
                    affected_percentage=share,
                    pattern="form-based event capture",
                    fix=(
                        "Process maps, variants and rework count these events in the order of the rows in the "
                        "file. If the file lists each case's events in the order they happened, Repair "
                        "timestamps keeps that order by spacing tied events 1 ms apart. Otherwise re-import "
                        "with a more precise timestamp or a sequence column."
                    ),
                )
            )
    except Exception as exc:  # noqa: BLE001 — one check must not sink the report
        logger.warning("Same-timestamp check failed: %s", exc)

    # Coarse or mixed timestamp precision: a date with no time of day. The
    # loader stores timestamps in UTC; a date-only value lands on 00:00:00.
    try:
        t = keys[TIMESTAMP_COL]
        if t.dt.tz is not None:
            t = t.dt.tz_convert("UTC")
        # Nanoseconds since the epoch, in UTC: a multiple of a day is 00:00:00.
        ns = t.to_numpy(dtype="datetime64[ns]").view("int64")
        at_midnight = int((ns % 86_400_000_000_000 == 0).sum())
        n = len(t)
        if n and at_midnight == n:
            issues.append(
                DataQualityIssue(
                    severity="info",
                    category="timestamps",
                    message=(
                        "Every timestamp is a date without a time of day. Durations are whole days, and "
                        "events of a case on the same day have no recorded order"
                    ),
                    affected_count=at_midnight,
                    affected_percentage=_pct(at_midnight, total),
                    pattern="coarse timestamps",
                    fix="If the source system keeps the time of day, export it and import the log again.",
                )
            )
        elif at_midnight >= MIDNIGHT_MIX_MIN_EVENTS and _pct(at_midnight, n) >= MIDNIGHT_MIX_PCT:
            issues.append(
                DataQualityIssue(
                    severity="warning",
                    category="timestamps",
                    message=(
                        f"{at_midnight} events have a date but no time of day (00:00:00), while the others "
                        "have times. Those events sort before everything else on their day, so durations "
                        "and order around them can be off by up to a day"
                    ),
                    affected_count=at_midnight,
                    affected_percentage=_pct(at_midnight, total),
                    pattern="mixed timestamp precision",
                    fix=(
                        "Find which activities or source systems record dates only, and add the time of day "
                        "there, or filter those activities out of time-based analyses."
                    ),
                )
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Timestamp precision check failed: %s", exc)

    if ACTIVITY_COL not in df.columns:
        return issues
    try:
        counts = df[ACTIVITY_COL].value_counts()
        counts.index = counts.index.astype(str)
        counts = counts.groupby(level=0).sum()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Label checks failed: %s", exc)
        return issues

    # Synonymous labels: one activity written several ways (case, spaces,
    # punctuation). Each spelling becomes its own node on the map.
    spellings: dict[str, list[str]] = {}
    for label in counts.index:
        key = _NOT_ALNUM.sub(" ", label.lower()).strip()
        if key:
            spellings.setdefault(key, []).append(label)
    variant_groups = [labels for labels in spellings.values() if len(labels) > 1]
    if variant_groups:
        labels = [label for group in variant_groups for label in group]
        affected = int(counts[labels].sum())
        examples = [" / ".join(f"'{x}'" for x in group[:3]) for group in variant_groups[:5]]
        issues.append(
            DataQualityIssue(
                severity="warning",
                category="labels",
                message=(
                    f"{len(variant_groups)} activities are written in more than one way (differing only in "
                    f"capital letters, spaces or punctuation), so each spelling shows up as its own step"
                ),
                affected_count=affected,
                affected_percentage=_pct(affected, total),
                pattern="synonymous labels",
                fix="Make the spellings the same in the source file or the log builder, then import the log again.",
                examples=examples,
            )
        )

    # Polluted labels: an id or number inside the activity name, so one
    # activity splits into many ("Call customer 4711", "Call customer 4712").
    shapes: dict[str, list[str]] = {}
    for label in counts.index:
        if _ID_DIGITS.search(label):
            shapes.setdefault(_ID_DIGITS.sub("#", label), []).append(label)
    polluted = {shape: labels for shape, labels in shapes.items() if len(labels) >= POLLUTED_MIN_LABELS}
    if polluted:
        labels = [label for group in polluted.values() for label in group]
        affected = int(counts[labels].sum())
        examples = [shape.replace("#", "<number>") for shape in sorted(polluted, key=lambda k: -len(polluted[k]))[:5]]
        issues.append(
            DataQualityIssue(
                severity="warning",
                category="labels",
                message=(
                    f"{len(labels)} activity names differ only by a number of three or more digits "
                    f"({len(polluted)} pattern{'s' if len(polluted) != 1 else ''}). An id or amount inside "
                    "the name splits one activity into many"
                ),
                affected_count=affected,
                affected_percentage=_pct(affected, total),
                pattern="polluted label",
                fix=(
                    "Move the number into its own column and keep the activity name the same for every "
                    "case, then import the log again."
                ),
                examples=examples,
            )
        )

    return issues
