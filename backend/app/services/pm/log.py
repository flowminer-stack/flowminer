"""Event-log utilities: XES read/write, dataframe formatting, variants,
case overlap, filters, SNA, organizational roles, declarative models.

Owner: misc track. Rust side lives in ``rust_accel/src/misc/``.
"""

from __future__ import annotations

import gzip
import json
import os

import numpy as np
import pandas as pd

import flowminer_accel as _rs

from app.services.pm import encoding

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


def _plain_columns(name: str, cells: pd.Series, nested: np.ndarray) -> dict[str, pd.Series]:
    """Columns of plain values for a column where some cells are the dicts
    Rust makes of nested attributes. Grouping and filtering can't work on a
    dict."""
    own = cells.to_numpy(dtype=object, copy=True)
    inside: dict[str, dict[int, object]] = {}
    for i in np.flatnonzero(nested):
        cell = own[i]
        value, children = cell.get("value"), cell.get("children")
        if value is None or isinstance(value, (dict, list)):
            own[i] = json.dumps(value if children is None else children, default=str, ensure_ascii=False)
            continue
        own[i] = value
        for key, child in (children.items() if isinstance(children, dict) else ()):
            inside.setdefault(f"{name}:{key}", {})[i] = (
                json.dumps(child, default=str, ensure_ascii=False) if isinstance(child, (dict, list)) else child)
    out = {name: pd.Series(own, dtype=object)}
    for key, found in inside.items():
        column = np.full(len(own), np.nan, dtype=object)
        column[list(found)] = list(found.values())
        out[key] = pd.Series(column, dtype=object)
    return out


def read_xes(source) -> pd.DataFrame:
    """Read an XES or gzipped XES file (path or bytes) into a frame.

    One row per event, in file order. Event attributes keep their XES keys
    (``concept:name``, ``time:timestamp``, ``org:resource``,
    ``lifecycle:transition``...); trace attributes come as ``case:<key>``.
    Types follow the XES element: ``date`` is ``datetime64[ns, UTC]``,
    ``int`` is ``int64`` (``float64`` if some events lack it), ``float`` is
    ``float64``, ``boolean`` is ``bool`` (``object`` with NaN if some events
    lack it), ``string``/``id`` are ``object`` with NaN for missing values.
    An attribute with attributes inside keeps its own value, and those inside
    become columns named ``<key>:<inner key>``. A ``list`` or ``container``
    has no value of its own and is kept as JSON text.

    Unlike pm4py 2.7.22.4, a timestamp's UTC offset is applied
    (``10:00+01:00`` reads as 09:00 UTC; pm4py drops the offset) and
    nanoseconds are kept.
    """
    if isinstance(source, (bytes, bytearray, memoryview)):
        parsed = _rs.xes_read(_xes_bytes(source), compact=True)
    else:
        # A file is parsed as it is read and decompressed: the XML text of
        # a big log (2 GB for BPIC 2018) is never held in memory.
        parsed = _rs.xes_read_path(os.fspath(source), compact=True)
    n = parsed["n_rows"]
    data: dict[str, pd.Series] = {}
    for col in parsed["columns"]:
        kind, values = col["kind"], col["data"]
        if "repeat" in col:  # a trace attribute: one value per trace, repeated over its events
            values = np.repeat(values, col["repeat"])
        if kind == "date":
            s = pd.Series(np.asarray(values, dtype="int64").view("datetime64[ns]")).dt.tz_localize("UTC")
        elif kind == "object":
            s = pd.Series(values, dtype=object)
            nested = np.fromiter((type(v) is dict for v in values), dtype=bool, count=len(values))
            if nested.any():
                data.update(_plain_columns(col["name"], s, nested))
                continue
        else:
            s = pd.Series(values)
        data[col["name"]] = s
    del parsed
    # The columns are the arrays Rust made, owned by nothing else: the frame
    # takes them as they are. Copying them into per-dtype blocks would hold
    # every text column twice, 1 GB for the 45 text columns of BPIC 2018.
    return pd.DataFrame(data, index=pd.RangeIndex(n), copy=False)


# Whether this build reads Python strings in place (not from Python 3.14 on).
_STR_IN_PLACE = _rs.log_factorize_str(np.array(["a"], dtype=object), False) is not None


# What infer_dtype calls object columns whose cells astype(str) turns into
# str(cell). Not "mixed" or "bytes": astype(str) decodes bytes.
_WRITTEN_IN_PLACE = frozenset({"string", "boolean", "integer", "floating", "mixed-integer-float", "mixed-integer"})


def _column_for_xes(s: pd.Series):
    """(kind, data, missing) for ``_rs.xes_write``."""
    if _STR_IN_PLACE and s.dtype == object and _rs.log_all_str(s.to_numpy()):
        # Text in every cell: nothing is missing and Rust reads the str
        # objects where they are.
        return "obj", s.to_numpy(), None
    missing = s.isna().to_numpy()
    # A plain numpy column is handed over as it is. (fillna and astype
    # copied every numeric column, 20 MB each on 2.5M rows, and all the
    # copies lived until the file was written.)
    plain = isinstance(s.dtype, np.dtype)
    if pd.api.types.is_bool_dtype(s.dtype):
        return "bool", s.to_numpy() if plain else s.fillna(False).astype(bool).to_numpy(), missing
    if pd.api.types.is_integer_dtype(s.dtype):
        if plain:
            return "int", np.ascontiguousarray(s.to_numpy(), dtype="int64"), missing
        return "int", s.fillna(0).astype("int64").to_numpy(), missing
    if pd.api.types.is_float_dtype(s.dtype):
        if plain:
            return "float", np.ascontiguousarray(s.to_numpy(), dtype="float64"), None
        return "float", s.astype("float64").to_numpy(), None
    if pd.api.types.is_datetime64_any_dtype(s.dtype):
        arr = s.array
        if getattr(arr, "unit", None) == "ns" and hasattr(arr, "asi8"):
            # ns since the epoch in UTC, which is what a tz-aware column
            # stores; NaT is the smallest int64 either way.
            return "date", np.ascontiguousarray(arr.asi8), missing
        naive = s.dt.tz_convert("UTC").dt.tz_localize(None) if s.dt.tz is not None else s
        ns = naive.to_numpy(dtype="datetime64[ns]").view("int64")
        return "date", np.ascontiguousarray(ns), missing
    if not _STR_IN_PLACE:
        return "str", s.astype(str).astype(object).where(~missing, None).tolist(), None
    if s.dtype == object and pd.api.types.infer_dtype(s, skipna=True) in _WRITTEN_IN_PLACE:
        # Rust reads the str objects where they are, and writes str(x) for
        # a cell that is a bool or a number, which is what astype(str)
        # would have made of it, without a new str per cell.
        return "obj", s.to_numpy(), missing
    return "obj", s.astype(str).to_numpy(dtype=object), missing


def write_xes(df: pd.DataFrame, path, case_id_key: str = CASE_COL) -> None:
    """Write a frame as IEEE XES.

    Rows are grouped into traces by ``case_id_key`` in order of first
    appearance, keeping row order inside a trace (call
    :func:`format_dataframe` first to sort by case and time). Columns
    starting with ``case:`` become trace attributes; the case id is written
    as the trace's ``concept:name``. Missing values are left out. Columns
    starting with ``@@`` (pm4py helpers) are skipped.

    The file is written as it is produced, straight from the frame's
    columns: neither a reordered copy of the frame nor the document is
    held in memory.
    """
    if case_id_key not in df.columns:
        raise ValueError(f"case id column {case_id_key!r} is missing")
    cases = df[case_id_key].astype(str)
    codes = pd.factorize(cases, sort=False)[0]
    # Output row r is frame row order[r]: the cases one after another.
    order = np.argsort(codes, kind="stable").astype(np.int64)
    grouped = codes[order]
    starts = np.flatnonzero(np.r_[True, grouped[1:] != grouped[:-1]]) if len(codes) else np.array([], dtype=int)
    if len(order) and bool((order[1:] > order[:-1]).all()):
        order = None  # the frame is grouped by case already

    columns = []
    for name in df.columns:
        if str(name).startswith("@@") or (name == CASE_COL and name != case_id_key):
            continue
        key = CASE_COL if name == case_id_key else str(name)
        s = cases if name == case_id_key else df[name]
        kind, data, missing = _column_for_xes(s)
        columns.append((key, kind, data, missing))
    _rs.xes_write(len(df), starts.tolist(), columns, os.fspath(path), order)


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
    ts = df[timestamp_key]
    if not pd.api.types.is_datetime64_any_dtype(ts):
        ts = pd.to_datetime(ts, utc=True, errors="coerce", format="mixed")
    elif getattr(ts.dt, "tz", None) is None:
        ts = ts.dt.tz_localize("UTC")
    else:
        ts = ts.dt.tz_convert("UTC")
    keep = (df[case_id].notna() & df[activity_key].notna() & ts.notna()).to_numpy()
    case_vals = df[case_id].astype(str)
    act_vals = df[activity_key].astype(str)
    # The rows to keep, in their final order (by case, then time, ties in
    # frame order), worked out first: the frame is then copied once, row by
    # row into place, instead of copied, filtered and sorted in three steps.
    rows = np.flatnonzero(keep)
    case_rank = pd.factorize(case_vals.to_numpy()[rows], sort=True)[0]
    stamps = ts.to_numpy(dtype="datetime64[ns]").view(np.int64)[rows]
    rows = rows[np.lexsort((stamps, case_rank))]
    if df.columns.is_unique:
        # Column by column, each array taken once and handed to the new
        # frame as it is. DataFrame.take first gathers the columns of one
        # dtype into a block, a second copy of a wide text log.
        out = pd.DataFrame(
            {name: df[name].array.take(rows) for name in df.columns},
            index=pd.RangeIndex(len(rows)), copy=False,
        )
    else:
        out = df.take(rows).reset_index(drop=True)
    out[CASE_COL] = case_vals.to_numpy()[rows]
    out[ACTIVITY_COL] = act_vals.to_numpy()[rows]
    out[TIMESTAMP_COL] = ts.array[rows]
    return out


# ── encoding helper ──────────────────────────────────────────────────


def _codes(s: pd.Series) -> tuple[np.ndarray, list]:
    """int32 category codes (-1 for missing) and the labels, as strings."""
    cat = s.astype("category")
    return cat.cat.codes.to_numpy().astype(np.int32), [str(x) for x in cat.cat.categories]


def _column(df: pd.DataFrame, col: str) -> tuple[np.ndarray, list]:
    """:func:`_codes` of ``df[col]``, coded in Rust when the column is
    plain str."""
    cc = encoding.column_codes(df, col)
    if cc is None:
        return _codes(df[col])
    return cc.sorted_codes, cc.sorted_uniques.tolist()


def _ts_ns(s: pd.Series) -> np.ndarray:
    if not pd.api.types.is_datetime64_any_dtype(s):
        s = pd.to_datetime(s, utc=True, format="mixed")
    return s.dt.as_unit("ns").astype("int64").to_numpy(np.int64)


def _encode(df: pd.DataFrame) -> dict:
    """Case and activity codes in sorted label order, and ns timestamps.

    An event without a case id or an activity can't be placed in a trace
    and is left out (its code would be -1, which the native functions use
    as an index). ``rows`` is the mask of the rows kept, None for all."""
    return encoding.memo(df, "log", lambda: _encode_frame(df))


def _encode_frame(df: pd.DataFrame) -> dict:
    ts = _ts_ns(df[TIMESTAMP_COL])
    cc = encoding.column_codes(df, CASE_COL)
    ac = encoding.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None:  # plain str columns, coded in Rust
        return {"case_codes": cc.sorted_codes, "act_codes": ac.sorted_codes,
                "act_labels": ac.sorted_uniques.tolist(), "ts_ns": ts, "rows": None}
    case_codes, _ = _codes(df[CASE_COL])
    act_codes, act_labels = _codes(df[ACTIVITY_COL])
    rows = None
    if len(case_codes) and (case_codes.min() < 0 or act_codes.min() < 0):
        rows = (case_codes >= 0) & (act_codes >= 0)
        case_codes, act_codes, ts = case_codes[rows], act_codes[rows], ts[rows]
    return {"case_codes": case_codes, "act_codes": act_codes, "act_labels": act_labels, "ts_ns": ts, "rows": rows}


# ── organisational mining ────────────────────────────────────────────


def discover_organizational_roles(
    df: pd.DataFrame,
    activity_key: str = ACTIVITY_COL,
    resource_key: str = RESOURCE_COL,
    threshold: float = 0.65,
) -> list[dict]:
    """Roles: groups of activities done by a similar mix of resources.

    Same roles as ``pm4py.discover_organizational_roles`` (activity sets and
    per-resource event counts). Events without a resource are ignored.
    Returns ``[{"activities": [...], "resources": {name: events}}]`` with
    the roles ordered by event count, largest first; pm4py's order is an
    artefact of its internals.
    """
    if resource_key not in df.columns or df.empty:
        return []
    acts, act_labels = _column(df, activity_key)
    res, res_labels = _column(df, resource_key)
    roles = list(_rs.discover_roles(acts, act_labels, res, res_labels, threshold))
    roles.sort(key=lambda r: (-sum(r["resources"].values()), r["activities"]))
    return roles


def discover_sna(df: pd.DataFrame, network_type: str = "handover") -> dict:
    """Social network matrix: ``{"resources", "matrix", "network_type"}``.

    ``handover`` is pm4py's handover-of-work share (consecutive steps by
    the row resource and then the column resource, over all consecutive
    steps). ``working_together`` is the share of cases in which both worked
    and ``subcontracting`` counts every A -> B -> A run per case; pm4py
    divides those by events and counts a resource's first run only. Events
    without a resource are dropped first (pm4py raised on them).
    """
    if network_type not in ("handover", "working_together", "subcontracting"):
        raise ValueError(f"Unknown network_type: {network_type}")
    empty = {"resources": [], "matrix": [], "network_type": network_type}
    if RESOURCE_COL not in df.columns:
        return empty
    rc = encoding.column_codes(df, RESOURCE_COL)
    if rc is not None:
        # Every event has a resource and it is a plain str: no rows to drop,
        # nothing to convert, and the codes come from Rust.
        sub = df
        if sub.empty:
            return empty
        res_codes, res_labels = rc.sorted_codes, rc.sorted_uniques.tolist()
    else:
        has_res = df[RESOURCE_COL].notna()
        sub = df if bool(has_res.all()) else df[has_res.to_numpy()]
        if sub.empty:
            return empty
        sub = sub.assign(**{RESOURCE_COL: sub[RESOURCE_COL].astype(str)})
        res_codes, res_labels = _codes(sub[RESOURCE_COL])
    p = _encode(sub)
    if p["rows"] is not None:
        res_codes = res_codes[p["rows"]]
    raw = _rs.compute_sna(p["case_codes"], p["act_codes"], res_codes, res_labels, p["ts_ns"], network_type)
    result = {
        "resources": list(raw["resources"]),
        "matrix": [list(row) for row in raw["matrix"]],
        "network_type": raw["network_type"],
    }
    if network_type != "handover" and len(sub) != len(df):
        # Per-case shares: the divisor is every case of the log, not only
        # the cases with a resource.
        scale = sub[CASE_COL].nunique() / max(df[CASE_COL].nunique(), 1)
        result["matrix"] = [[v * scale for v in row] for row in result["matrix"]]
    return result


def get_case_overlap(df: pd.DataFrame) -> list[int]:
    """For each case (sorted by case id), how many cases (itself included)
    were open at some point of its lifetime, like ``pm4py.get_case_overlap``."""
    if df.empty:
        return []
    p = _encode(df)
    return [int(x) for x in _rs.compute_case_overlap(p["case_codes"], p["ts_ns"])["overlaps"]]
