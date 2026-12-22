"""
ETL Pipeline executor: applies a sequence of transformation steps to a pandas DataFrame.

Supported step types:
    - filter_rows: {"type": "filter_rows", "column": str, "operator": "eq"|"ne"|"gt"|"lt"|"contains"|"not_null", "value": any}
    - rename_column: {"type": "rename_column", "old_name": str, "new_name": str}
    - drop_column: {"type": "drop_column", "column": str}
    - derive_column: {"type": "derive_column", "name": str, "expression": str}  # e.g., "col_a + col_b"
    - cast_type: {"type": "cast_type", "column": str, "dtype": "str"|"int"|"float"|"datetime"}
    - fill_missing: {"type": "fill_missing", "column": str, "value": any}
    - deduplicate: {"type": "deduplicate", "columns": list[str]}  # drop duplicate rows by columns
    - sort: {"type": "sort", "column": str, "ascending": bool}
    - limit_rows: {"type": "limit_rows", "limit": int}
    - join_table: {"type": "join_table", "right_event_log_id": str (UUID),
                   "left_on": list[str], "right_on": list[str],
                   "how": "left"|"inner"|"right"|"outer", "suffixes": [str, str]}
                   # merge another event log of the same project (header+line+
                   # status ERP joins) onto the working DataFrame. The API checks
                   # access to the log and loads it; this module never opens a
                   # path or URL taken from a step.
"""

import logging
import uuid
from collections.abc import Mapping

import pandas as pd

from app.services.infra.tabular import plain_ids

from app.services.infra.safe_expression import UnsafeExpressionError, safe_eval

logger = logging.getLogger(__name__)

_VALID_JOIN_HOW = {"left", "inner", "right", "outer"}


def join_right_log_ids(steps: list[dict] | None, *, strict: bool = True) -> list[str]:
    """The event log ids the pipeline's ``join_table`` steps read, in order.

    With ``strict`` (before a run), raises ValueError for a join step that
    still names a ``right_source`` (paths and URLs are no longer accepted) or
    has no ``right_event_log_id``. Without it (when a pipeline is saved), such
    steps are skipped: they are inert and fail when the pipeline runs. A
    ``right_event_log_id`` that is not a UUID raises either way.
    """
    ids: list[str] = []
    for i, step in enumerate(steps or []):
        if not isinstance(step, dict) or step.get("type") != "join_table":
            continue
        if not strict and step.get("right_event_log_id") in (None, ""):
            continue
        if "right_source" in step and strict:
            raise ValueError(
                f"ETL step {i} (join_table): 'right_source' is no longer supported. "
                "Pick the table to join as an event log of this project with "
                "'right_event_log_id'."
            )
        raw = step.get("right_event_log_id")
        try:
            log_id = str(uuid.UUID(str(raw)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError(
                f"ETL step {i} (join_table) needs 'right_event_log_id' (an event log id)"
            ) from None
        if log_id not in ids:
            ids.append(log_id)
    return ids


def _right_table(step: dict, right_tables: Mapping[str, pd.DataFrame] | None) -> pd.DataFrame:
    if "right_source" in step:
        raise ValueError(
            "'right_source' is no longer supported; use 'right_event_log_id'"
        )
    raw = step.get("right_event_log_id")
    try:
        key = str(uuid.UUID(str(raw)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("join_table requires a 'right_event_log_id'") from None
    table = (right_tables or {}).get(key)
    if table is None:
        raise ValueError(f"join_table event log {key} was not loaded")
    return table


def execute_pipeline(
    df: pd.DataFrame,
    steps: list[dict],
    right_tables: Mapping[str, pd.DataFrame] | None = None,
) -> pd.DataFrame:
    """Apply a sequence of transformation steps to a DataFrame.

    ``right_tables`` maps each ``right_event_log_id`` named by a ``join_table``
    step (see ``join_right_log_ids``) to that log's DataFrame. The caller loads
    them after checking access.

    Returns a new DataFrame (does not modify the input).
    Raises ValueError on invalid step configuration.
    """
    result = df.copy()

    for i, step in enumerate(steps):
        step_type = step.get("type")
        try:
            if step_type == "filter_rows":
                result = _filter_rows(result, step)
            elif step_type == "rename_column":
                result = result.rename(columns={step["old_name"]: step["new_name"]})
            elif step_type == "drop_column":
                col = step["column"]
                if col in result.columns:
                    result = result.drop(columns=[col])
            elif step_type == "derive_column":
                # Sandboxed AST walker — does NOT use pandas.eval or Python eval.
                # See app/services/safe_expression.py for the allowed grammar.
                try:
                    value = safe_eval(step["expression"], result)
                except UnsafeExpressionError:
                    raise  # bubble up so the user gets a clean 400
                result[step["name"]] = value
            elif step_type == "cast_type":
                col = step["column"]
                dtype = step["dtype"]
                if col in result.columns:
                    if dtype == "datetime":
                        result[col] = pd.to_datetime(result[col], errors="coerce")
                    elif dtype == "int":
                        result[col] = pd.to_numeric(result[col], errors="coerce").astype("Int64")
                    elif dtype == "float":
                        result[col] = pd.to_numeric(result[col], errors="coerce")
                    else:
                        result[col] = result[col].astype(str)
            elif step_type == "fill_missing":
                col = step["column"]
                if col in result.columns:
                    result[col] = result[col].fillna(step["value"])
            elif step_type == "deduplicate":
                cols = step.get("columns")
                result = result.drop_duplicates(subset=cols if cols else None)
            elif step_type == "sort":
                col = step["column"]
                if col in result.columns:
                    result = result.sort_values(col, ascending=step.get("ascending", True))
            elif step_type == "limit_rows":
                limit = step.get("limit", 10000)
                result = result.head(limit)
            elif step_type == "join_table":
                result = _join_table(result, step, _right_table(step, right_tables))
            else:
                logger.warning(f"Unknown ETL step type '{step_type}' at index {i}, skipping")
        except Exception as e:
            raise ValueError(f"ETL step {i} ({step_type}) failed: {e}") from e

    return result


def _filter_rows(df: pd.DataFrame, step: dict) -> pd.DataFrame:
    col = step["column"]
    op = step["operator"]
    val = step.get("value")

    if col not in df.columns:
        return df

    if op == "eq":
        return df[df[col].astype(str) == str(val)]
    elif op == "ne":
        return df[df[col].astype(str) != str(val)]
    elif op == "gt":
        return df[pd.to_numeric(df[col], errors="coerce") > float(val)]
    elif op == "lt":
        return df[pd.to_numeric(df[col], errors="coerce") < float(val)]
    elif op == "contains":
        return df[df[col].astype(str).str.contains(str(val), case=False, na=False)]
    elif op == "not_null":
        return df[df[col].notna()]
    else:
        raise ValueError(f"Unknown filter operator: {op}")


def _join_table(df: pd.DataFrame, step: dict, right_df: pd.DataFrame) -> pd.DataFrame:
    """Merge ``right_df`` onto the working DataFrame (header+line+status joins).

    Does no I/O: the caller loads ``right_df`` (the ETL API from an event log
    it checked access to, the log builder from a validated staging file).
    Validates that the join keys exist on both sides and performs a pandas
    merge. Raises ValueError with a clear message on any misconfiguration.
    """
    if not isinstance(right_df, pd.DataFrame):
        raise ValueError("join_table needs the table to join")

    how = step.get("how", "left")
    if how not in _VALID_JOIN_HOW:
        raise ValueError(
            f"join_table 'how' must be one of {sorted(_VALID_JOIN_HOW)}, got '{how}'"
        )

    left_on = step.get("left_on") or []
    right_on = step.get("right_on") or left_on
    if isinstance(left_on, str):
        left_on = [left_on]
    if isinstance(right_on, str):
        right_on = [right_on]
    if not left_on or not right_on:
        raise ValueError("join_table requires 'left_on' (and optionally 'right_on') join keys")
    if len(left_on) != len(right_on):
        raise ValueError(
            f"join_table left_on ({len(left_on)} keys) and right_on "
            f"({len(right_on)} keys) must have the same length"
        )

    missing_left = [c for c in left_on if c not in df.columns]
    if missing_left:
        raise ValueError(f"join_table left keys not found in source table: {missing_left}")

    missing_right = [c for c in right_on if c not in right_df.columns]
    if missing_right:
        raise ValueError(f"join_table right keys not found in joined table: {missing_right}")

    suffixes = step.get("suffixes") or ["", "_right"]
    if isinstance(suffixes, list):
        suffixes = tuple(suffixes[:2])
    if len(suffixes) != 2:
        raise ValueError("join_table 'suffixes' must be a list/tuple of exactly 2 strings")

    # The canonical ERP join (header onto lines, status onto header, ...) is
    # *-to-one: the right table holds at most one row per join key. A non-unique
    # right key would make pandas fan out into a many-to-many cross product,
    # silently multiplying rows and corrupting the resulting event-log count.
    # Detect that up front and reject it with a clear message instead of
    # producing a wrong log. pandas' validate="many_to_one" enforces exactly
    # this (it raises MergeError when the right key is not unique).
    if how in ("left", "inner"):
        # A row without a key matches nothing (pandas would match it to
        # every row on the left that has none either).
        right_df = right_df.dropna(subset=right_on)
    dup_count = right_df.duplicated(subset=right_on).sum()
    if dup_count:
        raise ValueError(
            f"join_table: the joined table has {int(dup_count)} duplicate row(s) for join "
            f"key(s) {right_on}; a non-unique right key would multiply rows "
            "(many-to-many fan-out). Deduplicate or aggregate the joined table "
            "on its key first."
        )

    # Normalise join-key dtypes across the two sources. A numeric-looking key
    # (e.g. an SAP EBELN / order id) is preserved as a string when it comes from
    # parquet but re-inferred as int64 when the other side is a CSV; pandas then
    # refuses the merge ("merge on object and int64 columns"). When a key pair's
    # dtypes differ, coerce both columns to string so the join is robust to
    # source-format dtype drift (the SAP change-doc path does the same for
    # CHANGENR by hand). Operate on copies so caller frames are untouched.
    mismatched = [
        (lk, rk) for lk, rk in zip(left_on, right_on)
        if df[lk].dtype != right_df[rk].dtype
        # A whole-number key with gaps is read as decimals; pandas compares
        # those with whole numbers by value.
        and not (pd.api.types.is_numeric_dtype(df[lk]) and pd.api.types.is_numeric_dtype(right_df[rk]))
    ]
    if mismatched:
        df = df.copy()
        right_df = right_df.copy()
        for lk, rk in mismatched:
            df[lk] = plain_ids(df[lk]).astype("string").astype(object)
            right_df[rk] = plain_ids(right_df[rk]).astype("string").astype(object)

    return df.merge(
        right_df,
        how=how,
        left_on=left_on,
        right_on=right_on,
        suffixes=suffixes,
        validate="many_to_one",
    )
