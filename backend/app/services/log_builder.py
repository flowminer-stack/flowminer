"""
Event Log Builder — transform a raw table (one row per case with multiple
timestamp columns) into an event log (one row per event).

The canonical use case: the user has a CSV like
  order_id, customer, created_at, approved_at, shipped_at, delivered_at
and wants:
  case_id=order_id, activity="Created",   timestamp=created_at
  case_id=order_id, activity="Approved",  timestamp=approved_at
  ...
"""

import logging
import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.infra.id_lists import LIST_SEP, readable, unpack_id_lists
from app.services.infra.tabular import csv_separator, parse_clock, parse_times, plain_ids

logger = logging.getLogger(__name__)


def _load_dataframe(file_path: str) -> pd.DataFrame:
    """The table, with lists of ids unpacked into columns of their own."""
    return unpack_id_lists(_read_table(file_path))[0]


def _read_table(file_path: str) -> pd.DataFrame:
    ext = Path(file_path).suffix.lower()
    if ext == ".csv":
        try:
            return pd.read_csv(file_path, encoding="utf-8", sep=csv_separator(file_path))
        except UnicodeDecodeError:
            return pd.read_csv(file_path, encoding="latin-1", sep=csv_separator(file_path))
    if ext == ".parquet":
        return pd.read_parquet(file_path)
    if ext in (".xlsx", ".xls"):
        return pd.read_excel(file_path)
    raise ValueError(f"Unsupported file type for builder: {ext}")


def _matches(col: pd.Series, values: list) -> pd.Series:
    """The rows whose value is one of ``values``, compared as text."""
    return plain_ids(col).astype("string").isin([str(v) for v in values]).fillna(False).astype(bool)


def _check_event(ev: dict, df: pd.DataFrame) -> None:
    ts_col, name_col = ev.get("timestamp_column"), ev.get("activity_column")
    if not ts_col or not (ev.get("activity_name") or name_col):
        raise ValueError("Each event needs a timestamp_column and an activity_name or activity_column")
    if ts_col not in df.columns:
        raise ValueError(f"Timestamp column '{ts_col}' not found")
    if name_col and name_col not in df.columns:
        raise ValueError(f"Activity column '{name_col}' not found")
    if ev.get("time_column") and ev["time_column"] not in df.columns:
        raise ValueError(f"Time column '{ev['time_column']}' not found")
    if ev.get("where_column") and ev["where_column"] not in df.columns:
        raise ValueError(f"Filter column '{ev['where_column']}' not found")


def _times(ev: dict, df: pd.DataFrame) -> pd.Series:
    """When each row's event happened. A row without a readable time of day
    keeps its date, at midnight."""
    when = parse_times(df[ev["timestamp_column"]])
    if not ev.get("time_column"):
        return when
    clock = parse_clock(df[ev["time_column"]]).fillna(pd.Timedelta(0))
    return when.dt.normalize() + clock


def _activities(ev: dict, df: pd.DataFrame, index: pd.Index):
    """The event name for the rows at ``index``: one for all, or each row's
    own from ``activity_column`` (missing where the row has none)."""
    if not ev.get("activity_column"):
        return ev["activity_name"]
    names = plain_ids(df.loc[index, ev["activity_column"]]).astype("string").str.strip()
    return names.where(names != "")


_CLOCK = re.compile(r"\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?")
_CLOCK_WORDS = re.compile(r"(^|[^a-z])(time|clock|seconds|hour)([^a-z]|$)|uzeit", re.I)
_TIME_WORDS = re.compile(r"(^|[^a-z])(epoch|unix|time|timestamp|date|day|at|ts|datum|erdat|aedat|budat|bldat|udate)([^a-z]|$)", re.I)


def _is_clock(col: pd.Series) -> bool:
    """A time of day without its date. Bare digits need a name that says so."""
    values = col.dropna().head(50)
    if values.empty:
        return False
    text = values.astype(str).str.strip()
    if not text.map(lambda t: bool(_CLOCK.fullmatch(t))).all():
        # SAP pads the hour with a zero; as a number that zero is gone.
        digits = text.str.fullmatch(r"\d{1,6}(\.0)?").all()
        if not digits or not _CLOCK_WORDS.search(str(col.name)) or text.str.len().max() < 5:
            return False
    return bool(parse_clock(values).notna().all())


def _is_dated_number(col: pd.Series) -> bool:
    """Dates kept as a number: 20230102, or seconds or milliseconds since
    1970. The name has to say so too: an amount can be as large."""
    values = col.dropna().head(50)
    if not _TIME_WORDS.search(str(col.name)) or values.empty or (values < 19000101).any():
        return False
    years = parse_times(values).dt.year
    return bool(years.between(1990, 2100).all())


def preview_table(file_path: str, limit: int = 20) -> dict:
    """Return columns, sample rows, and inferred column kinds."""
    df, list_kinds = unpack_id_lists(_read_table(file_path))
    sample = df.head(limit).copy()
    for col in list_kinds:
        sample[col] = readable(sample[col])

    # Serialize datetimes
    for col in sample.columns:
        if pd.api.types.is_datetime64_any_dtype(sample[col]):
            sample[col] = sample[col].astype(str)
    # As objects, or a gap in a number column stays NaN, which JSON can't hold.
    sample = sample.astype(object).where(pd.notnull(sample), None)

    # Infer column kind
    columns = []
    for col in df.columns:
        dtype = str(df[col].dtype)
        kind = "text"
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            kind = "datetime"
        elif pd.api.types.is_numeric_dtype(df[col]):
            kind = "clock" if _is_clock(df[col]) else "datetime_like" if _is_dated_number(df[col]) else "numeric"
        elif _is_clock(df[col]):
            kind = "clock"
        else:
            # Try parsing as datetime
            try:
                parsed = pd.to_datetime(df[col].dropna().head(50), errors="coerce")
                non_null_ratio = parsed.notna().mean()
                if non_null_ratio > 0.8:
                    kind = "datetime_like"
            except Exception:
                pass

        columns.append({
            "name": col,
            "dtype": dtype,
            "kind": kind,
            "nunique": int(df[col].nunique()),
            "null_ratio": round(float(df[col].isna().mean()), 3),
            # The kind of id, for a column unpacked from a list of ids.
            "list_of": list_kinds.get(col),
        })

    return {
        "columns": columns,
        "sample_rows": sample.to_dict(orient="records"),
        "total_rows": int(len(df)),
    }


def _assemble_wide_table(
    file_path: str,
    additional_sources: list[str] | None = None,
    joins: list[dict] | None = None,
    path_validator: Callable[[str], str] | None = None,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Load the primary source and optionally join additional tables into one
    wide DataFrame before the wide->long pivot.

    The canonical multi-table ERP shape is header + line + status tables that
    share a key (e.g. order_id). ``joins`` is a list of join specs in the same
    shape the ETL executor understands::

        {"right_source": <path>, "left_on": [...], "right_on": [...],
         "how": "left"|"inner"|..., "suffixes": [..]}

    A ``right_source`` may either be an explicit path or a 0-based index into
    ``additional_sources`` (when given as an int / numeric string), which lets
    callers reference uploaded staging files by position.

    ``path_validator`` is an optional callback (the API layer's staging-dir
    guard) applied to every resolved string right_source path before it is
    read. This is defense-in-depth: it confines join sources to the allowed
    staging dir even if a caller bypasses the API-level validation, closing the
    path-traversal hole where a string ``right_source`` would otherwise be read
    directly. When ``None`` (the legacy single-source / trusted in-process
    callers) no extra confinement is applied.

    Returns the assembled DataFrame and, for each column that came from a
    joined table, the marker column holding that table's row number. An order
    joined onto its three lines appears three times, and the marker tells
    that it is one order. Without joins this is a plain load of
    ``file_path``.
    """
    df = _load_dataframe(file_path)

    row_of: dict[str, str] = {}
    if not joins:
        return df, row_of

    # Reuse the ETL executor's join step so join semantics stay identical
    # across the builder and the pipeline editor.
    from app.services.etl_executor import _join_table

    additional = additional_sources or []
    for number, spec in enumerate(joins):
        right = spec.get("right_source")
        # Allow referencing an uploaded additional source by index.
        if right is None:
            raise ValueError("Each join needs a 'right_source' (path or source index)")
        if isinstance(right, int) or (isinstance(right, str) and right.isdigit()):
            idx = int(right)
            if idx < 0 or idx >= len(additional):
                raise ValueError(
                    f"join right_source index {idx} is out of range "
                    f"({len(additional)} additional sources provided)"
                )
            right = additional[idx]
        elif path_validator is not None:
            # Explicit string path: confine it to the allowed staging dir.
            right = path_validator(right)
        step = {k: v for k, v in spec.items() if k != "right_source"}
        marker = f"\x00row{number}"
        right_df = _load_dataframe(right)
        right_df[marker] = np.arange(len(right_df))
        before = set(df.columns)
        df = _join_table(df, {**step, "type": "join_table"}, right_df)
        # A custom left suffix renames columns that were there already.
        left_suffix = (spec.get("suffixes") or [""])[0] or ""
        for col in df.columns:
            if col in before:
                continue
            old = col[: -len(left_suffix)] if left_suffix and col.endswith(left_suffix) else None
            if old in before and old not in df.columns:
                if old in row_of:
                    row_of[col] = row_of[old]
            else:
                row_of[col] = marker

    return df, row_of


def build_event_log(
    file_path: str,
    case_id_column: str,
    events: list[dict],
    resource_column: str | None = None,
    passthrough_columns: list[str] | None = None,
    output_path: str = None,
    additional_sources: list[str] | None = None,
    joins: list[dict] | None = None,
    path_validator: Callable[[str], str] | None = None,
    more_tables: list[dict] | None = None,
    activity_labels: dict[str, str] | None = None,
    hidden_activities: list[str] | None = None,
) -> dict:
    """Unpivot a wide table into a long event log.

    Supports both a single source table and multi-table assembly: when
    ``joins`` are supplied the primary ``file_path`` is merged with the
    ``additional_sources`` into one wide table first, then the existing
    wide->long pivot runs unchanged. With no joins the behaviour is identical
    to the original single-source builder (fully backward compatible).

    Args:
        file_path: Primary source table path (CSV/Parquet/Excel)
        case_id_column: Column holding the case identifier (on the wide table)
        events: List of {activity_name or activity_column,
                timestamp_column} (+ optional
                resource_column, cost_column override per event)
        resource_column: Default resource column for every event
        passthrough_columns: Columns copied onto every event row
        output_path: Where to write the resulting CSV
        additional_sources: Extra table paths to join onto the primary source.
                A join's ``right_source`` may reference these by 0-based index.
        joins: Join specs (see ``_assemble_wide_table``) assembling the wide
                table before the pivot.
        path_validator: Optional callback applied to every explicit string
                join ``right_source`` to confine it to the allowed staging dir
                (defense-in-depth against path traversal). See
                ``_assemble_wide_table``.
        more_tables: Further tables with events of their own for the same
                log, each a dict of the arguments above (without
                ``output_path``). Their case ids must be the same ids.
        activity_labels: Names to show in place of the source's own, such as
                {"E0002": "Release order"}
        hidden_activities: Activities to leave out, by the source's name

    Returns:
        dict with total_events, total_cases, output_path
    """
    first = dict(
        file_path=file_path, case_id_column=case_id_column, events=events, resource_column=resource_column,
        passthrough_columns=passthrough_columns, additional_sources=additional_sources, joins=joins,
    )
    parts = [_event_rows(**part, path_validator=path_validator) for part in [first, *(more_tables or [])]]
    if len({part["case_id"].dtype for part in parts}) > 1:
        # 17 in one table and "17" in another are the same case.
        for part in parts:
            part["case_id"] = part["case_id"].astype("string")
    out_df = pd.concat(parts, ignore_index=True)
    if hidden_activities:
        out_df = out_df[~out_df["activity"].astype(str).isin(set(hidden_activities))]
    if activity_labels:
        names = out_df["activity"].astype(str)
        out_df["activity"] = names.map(activity_labels).fillna(names)
    if out_df.empty:
        raise ValueError("No valid events produced: check that the timestamp columns have data")
    out_df = out_df.sort_values(["case_id", "timestamp"], kind="stable").reset_index(drop=True)

    # Reorder so core columns come first
    core = ["case_id", "activity", "timestamp"]
    optional = [c for c in ["resource", "cost"] if c in out_df.columns]
    rest = [c for c in out_df.columns if c not in core + optional]
    out_df = out_df[core + optional + rest]

    if output_path:
        out_df.to_csv(output_path, index=False)

    return {
        "total_events": int(len(out_df)),
        "total_cases": int(out_df["case_id"].nunique()),
        "activities": sorted(out_df["activity"].unique().tolist()),
        "output_path": output_path,
        "columns": out_df.columns.tolist(),
    }


def _event_rows(
    file_path: str,
    case_id_column: str,
    events: list[dict],
    resource_column: str | None = None,
    passthrough_columns: list[str] | None = None,
    additional_sources: list[str] | None = None,
    joins: list[dict] | None = None,
    path_validator: Callable[[str], str] | None = None,
) -> pd.DataFrame:
    """The events of one table, one row each."""
    df, row_of = _assemble_wide_table(file_path, additional_sources, joins, path_validator)
    if case_id_column not in df.columns:
        raise ValueError(f"case_id_column '{case_id_column}' not found")

    if not events:
        raise ValueError("At least one event mapping is required")

    passthrough = passthrough_columns or []
    for col in passthrough:
        if col not in df.columns:
            raise ValueError(f"Passthrough column '{col}' not found")

    rows: list[dict] = []
    for ev in events:
        _check_event(ev, df)
        ts_col = ev["timestamp_column"]

        ev_resource_col = ev.get("resource_column") or resource_column
        ev_cost_col = ev.get("cost_column")

        sub = df[[case_id_column, ts_col] + passthrough].copy()
        # Parse timestamps
        sub[ts_col] = _times(ev, df)
        if ev.get("where_column"):
            sub = sub[_matches(df[ev["where_column"]], ev.get("where_values") or [])]
        sub = sub.dropna(subset=[ts_col])
        sub = sub.rename(columns={case_id_column: "case_id", ts_col: "timestamp"})
        sub["case_id"] = plain_ids(sub["case_id"])
        if not pd.api.types.is_numeric_dtype(sub["case_id"]):
            # A row that lists several cases is an event in each of them.
            several = sub["case_id"].astype("string").str.contains(LIST_SEP, regex=False).fillna(False)
            if several.any():
                sub["case_id"] = sub["case_id"].astype("string").str.split(LIST_SEP, regex=False)
                sub = sub.explode("case_id")
        sub["activity"] = _activities(ev, df, sub.index)
        sub = sub.dropna(subset=["activity"])
        # The app drops events without a case when it reads the log.
        sub = sub.dropna(subset=["case_id"])
        if ts_col in row_of:
            # One event per row of the table the time came from, however many
            # rows of the main table that row was joined to.
            source_row = df.loc[sub.index, row_of[ts_col]]
            sub = sub[~pd.DataFrame({"c": sub["case_id"], "r": source_row}).duplicated()]

        if ev_resource_col and ev_resource_col in df.columns:
            sub["resource"] = df.loc[sub.index, ev_resource_col].values
        if ev_cost_col and ev_cost_col in df.columns:
            sub["cost"] = df.loc[sub.index, ev_cost_col].values

        for col in {*passthrough, "resource"} & set(sub.columns):
            sub[col] = readable(sub[col])
        rows.append(sub)

    return pd.concat(rows, ignore_index=True)


def _merge_rows(sub: pd.DataFrame, source_row: pd.Series, id_columns: list[str]) -> pd.DataFrame:
    """One row per ``source_row``, listing its distinct ids the way
    ``convert_log_to_ocel`` splits them again."""
    if not source_row.duplicated().any():
        return sub
    out = sub.groupby(source_row, sort=False).first()
    for col in id_columns:
        ids = pd.DataFrame({"r": source_row, "id": sub[col]}).dropna().drop_duplicates()
        out[col] = ids.groupby("r")["id"].agg(LIST_SEP.join).reindex(out.index).astype("string")
    return out


def build_ocel(
    file_path: str,
    object_type_columns: list[str],
    events: list[dict],
    output_path: str,
    additional_sources: list[str] | None = None,
    joins: list[dict] | None = None,
    path_validator: Callable[[str], str] | None = None,
    object_type_names: dict[str, str] | None = None,
    more_tables: list[dict] | None = None,
) -> dict:
    """Assemble a wide table (single or multi-table) and emit an OCEL 2.0 log.

    This is the object-centric sibling of :func:`build_event_log`. Instead of
    one *case id* column it takes ``object_type_columns`` — a list of columns
    on the assembled wide table, each of which designates an OBJECT TYPE whose
    id lives in that column. The same wide table is unpivoted (one row per
    event using the ``events`` activity/timestamp mapping) and then handed to
    ``convert_log_to_ocel`` so every event is related to one object of
    each designated type.

    The reuse story matches ``build_event_log`` exactly: the join assembly goes
    through :func:`_assemble_wide_table` (so multi-table ERP shapes — header +
    line + status — work identically), then we pivot wide->long, then convert.

    Args:
        file_path: Primary source table path (CSV/Parquet/Excel).
        object_type_columns: Wide-table columns, each = one OCEL object type.
        events: List of ``{activity_name, timestamp_column}`` event mappings.
        output_path: Where to write the resulting ``.jsonocel`` file (OCEL 2.0).
        additional_sources / joins / path_validator: See
            :func:`_assemble_wide_table`.
        object_type_names: The object type for a column, where it isn't the
            column's own name. Tables call the same thing ``order_id`` and
            ``order_ref``; both can be ``order``.
        more_tables: Further tables with events of their own, each a dict of
            the arguments above (without ``output_path``).

    Returns:
        dict with ``object_types``, ``event_count``, ``object_count``,
        ``activities`` and ``output_path``.
    """
    from app.services.pm import ocel as pm_ocel

    first = dict(
        file_path=file_path, object_type_columns=object_type_columns, events=events,
        additional_sources=additional_sources, joins=joins, object_type_names=object_type_names,
    )
    parts = [_object_event_rows(**part, path_validator=path_validator) for part in [first, *(more_tables or [])]]
    long_df = pd.concat(parts, ignore_index=True)
    if long_df.empty:
        raise ValueError("No valid events produced after parsing timestamps")
    object_type_columns = [c for c in long_df.columns if c not in ("time:timestamp", "concept:name")]
    long_df = long_df.sort_values("time:timestamp", kind="stable").reset_index(drop=True)

    try:
        ocel = pm_ocel.convert_log_to_ocel(
            long_df,
            activity_column="concept:name",
            timestamp_column="time:timestamp",
            object_types=object_type_columns,
            obj_separator=LIST_SEP,
        )
    except Exception as e:
        raise ValueError(f"OCEL conversion failed: {e}") from e

    # Persist as OCEL 2.0 JSON so it is reloadable after a worker restart.
    pm_ocel.write_ocel2_json(ocel, output_path)

    try:
        object_types = list(pm_ocel.ocel_get_object_types(ocel))
    except Exception:
        object_types = list(object_type_columns)

    try:
        event_count = int(len(ocel.events))
    except Exception:
        event_count = int(len(long_df))
    try:
        object_count = int(len(ocel.objects))
    except Exception:
        object_count = 0

    activities = sorted({str(a) for a in long_df["concept:name"].unique().tolist()})

    return {
        "object_types": object_types,
        "event_count": event_count,
        "object_count": object_count,
        "activities": activities,
        "output_path": output_path,
        "ocel": ocel,
    }


def _object_event_rows(
    file_path: str,
    object_type_columns: list[str],
    events: list[dict],
    additional_sources: list[str] | None = None,
    joins: list[dict] | None = None,
    path_validator: Callable[[str], str] | None = None,
    object_type_names: dict[str, str] | None = None,
) -> pd.DataFrame:
    """The events of one table, one row each, with a column of object ids per
    object type."""
    df, row_of = _assemble_wide_table(file_path, additional_sources, joins, path_validator)

    if not object_type_columns:
        raise ValueError("At least one object type column is required for an OCEL build")
    missing_ot = [c for c in object_type_columns if c not in df.columns]
    if missing_ot:
        raise ValueError(f"Object type columns not found on the assembled table: {missing_ot}")

    if not events:
        raise ValueError("At least one event mapping is required")

    # Unpivot the wide table into a long event table, carrying every object-id
    # column onto each event row. The activity/timestamp columns are renamed to
    # the standard names so convert_log_to_ocel can pick them up directly.
    rows: list[pd.DataFrame] = []
    for ev in events:
        _check_event(ev, df)
        ts_col = ev["timestamp_column"]

        sub = df[object_type_columns + [ts_col]].copy()
        # Object ids must be strings (objects are keyed by id value).
        for col in object_type_columns:
            sub[col] = plain_ids(sub[col]).astype("string")
        sub[ts_col] = _times(ev, df)
        sub = sub.dropna(subset=[ts_col])
        # Drop rows where every object id is null — they relate no objects.
        sub = sub.dropna(subset=object_type_columns, how="all")
        sub = sub.rename(columns={ts_col: "time:timestamp"})
        sub["concept:name"] = _activities(ev, df, sub.index)
        sub = sub.dropna(subset=["concept:name"])
        if ts_col in row_of and len(sub):
            # One event per row of the table the time came from, related to
            # the objects of every row it was joined to.
            sub = _merge_rows(sub, df.loc[sub.index, row_of[ts_col]], object_type_columns)
        rows.append(sub)

    out = pd.concat(rows, ignore_index=True)
    ids = pd.DataFrame(index=out.index)
    for col in object_type_columns:
        name = ((object_type_names or {}).get(col) or col).strip()
        if name in ids.columns:  # two columns of one type, such as an order and its parent
            both = out[col].notna() & ids[name].notna()
            ids[name] = (ids[name] + LIST_SEP + out[col]).where(both, ids[name].fillna(out[col]))
        else:
            ids[name] = out[col]
    return ids.assign(**{"time:timestamp": out["time:timestamp"], "concept:name": out["concept:name"]})
