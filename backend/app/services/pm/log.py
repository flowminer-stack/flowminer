"""Event-log utilities: XES read/write, dataframe formatting, variants,
case overlap, filters, SNA, organizational roles, declarative models.

Owner: misc track. Rust side lives in ``rust_accel/src/misc/``.
"""

from __future__ import annotations

import gzip
import os

import numpy as np
import pandas as pd

import flowminer_accel as _rs

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"
RESOURCE_COL = "org:resource"

_GZIP_MAGIC = b"\x1f\x8b"


# ── XES ──────────────────────────────────────────────────────────────


def _xes_bytes(source) -> bytes:
    if isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
    else:
        with open(os.fspath(source), "rb") as fh:
            raw = fh.read()
    if raw[:2] == _GZIP_MAGIC:
        raw = gzip.decompress(raw)
    return raw


def read_xes(source) -> pd.DataFrame:
    """Read an XES or gzipped XES file (path or bytes) into a frame.

    One row per event, in file order. Event attributes keep their XES keys
    (``concept:name``, ``time:timestamp``, ``org:resource``,
    ``lifecycle:transition``...); trace attributes come as ``case:<key>``.
    Types follow the XES element: ``date`` is ``datetime64[ns, UTC]``,
    ``int`` is ``int64`` (``float64`` if some events lack it), ``float`` is
    ``float64``, ``boolean`` is ``bool`` (``object`` with NaN if some events
    lack it), ``string``/``id`` are ``object`` with NaN for missing values.
    ``list``, ``container`` and nested attributes come back as dicts
    ``{"value": ..., "children": ...}``.

    Unlike pm4py 2.7.22.4, a timestamp's UTC offset is applied
    (``10:00+01:00`` reads as 09:00 UTC; pm4py drops the offset) and
    nanoseconds are kept.
    """
    parsed = _rs.xes_read(_xes_bytes(source))
    n = parsed["n_rows"]
    data: dict[str, pd.Series] = {}
    for col in parsed["columns"]:
        kind, values = col["kind"], col["data"]
        if kind == "date":
            s = pd.Series(np.asarray(values, dtype="int64").view("datetime64[ns]")).dt.tz_localize("UTC")
        elif kind == "object":
            s = pd.Series(values, dtype=object)
        else:
            s = pd.Series(values)
        data[col["name"]] = s
    return pd.DataFrame(data, index=pd.RangeIndex(n))


def _column_for_xes(s: pd.Series):
    """(kind, data, missing) for ``_rs.xes_write``."""
    missing = s.isna().to_numpy()
    if pd.api.types.is_bool_dtype(s.dtype):
        return "bool", s.fillna(False).astype(bool).to_numpy(), missing
    if pd.api.types.is_integer_dtype(s.dtype):
        return "int", s.fillna(0).astype("int64").to_numpy(), missing
    if pd.api.types.is_float_dtype(s.dtype):
        return "float", s.astype("float64").to_numpy(), None
    if pd.api.types.is_datetime64_any_dtype(s.dtype):
        naive = s.dt.tz_convert("UTC").dt.tz_localize(None) if s.dt.tz is not None else s
        ns = naive.to_numpy(dtype="datetime64[ns]").view("int64")
        return "date", np.ascontiguousarray(ns), missing
    values = s.astype(str).astype(object).where(~missing, None).tolist()
    return "str", values, None


def write_xes(df: pd.DataFrame, path, case_id_key: str = CASE_COL) -> None:
    """Write a frame as IEEE XES.

    Rows are grouped into traces by ``case_id_key`` in order of first
    appearance, keeping row order inside a trace (call
    :func:`format_dataframe` first to sort by case and time). Columns
    starting with ``case:`` become trace attributes; the case id is written
    as the trace's ``concept:name``. Missing values are left out. Columns
    starting with ``@@`` (pm4py helpers) are skipped.
    """
    if case_id_key not in df.columns:
        raise ValueError(f"case id column {case_id_key!r} is missing")
    cases = df[case_id_key].astype(str)
    order = np.argsort(pd.factorize(cases, sort=False)[0], kind="stable")
    frame = df.iloc[order].reset_index(drop=True)
    codes = pd.factorize(frame[case_id_key].astype(str), sort=False)[0]
    starts = np.flatnonzero(np.r_[True, codes[1:] != codes[:-1]]) if len(codes) else np.array([], dtype=int)

    columns = []
    for name in frame.columns:
        if str(name).startswith("@@") or (name == CASE_COL and name != case_id_key):
            continue
        key = CASE_COL if name == case_id_key else str(name)
        s = frame[name].astype(str) if name == case_id_key else frame[name]
        kind, data, missing = _column_for_xes(s)
        columns.append((key, kind, data, missing))
    out = _rs.xes_write(len(frame), [int(x) for x in starts], columns)
    with open(os.fspath(path), "wb") as fh:
        fh.write(out)


def format_dataframe(
    df: pd.DataFrame,
    case_id: str = CASE_COL,
    activity_key: str = ACTIVITY_COL,
    timestamp_key: str = TIMESTAMP_COL,
) -> pd.DataFrame:
    """Add the standard columns and sort, like ``pm4py.format_dataframe``.

    Returns a new frame with ``case:concept:name`` and ``concept:name`` as
    strings and ``time:timestamp`` as UTC datetimes, copied from the given
    columns (which stay as they are; a different column already holding a
    standard name is replaced). Rows missing a case, activity or timestamp
    are dropped, and rows are stable-sorted by case and time. pm4py also
    adds ``@@index`` and ``@@case_index`` helper columns; these are not
    added.
    """
    out = df.copy()
    ts = out[timestamp_key]
    if not pd.api.types.is_datetime64_any_dtype(ts):
        ts = pd.to_datetime(ts, utc=True, errors="coerce", format="mixed")
    elif getattr(ts.dt, "tz", None) is None:
        ts = ts.dt.tz_localize("UTC")
    else:
        ts = ts.dt.tz_convert("UTC")
    keep = out[case_id].notna() & out[activity_key].notna() & ts.notna()
    case_vals = out[case_id].astype(str)
    act_vals = out[activity_key].astype(str)
    out[CASE_COL] = case_vals
    out[ACTIVITY_COL] = act_vals
    out[TIMESTAMP_COL] = ts
    out = out[keep.to_numpy()]
    return out.sort_values([CASE_COL, TIMESTAMP_COL], kind="mergesort").reset_index(drop=True)
