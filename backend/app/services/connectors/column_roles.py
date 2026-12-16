"""Guess which preview column is the case, activity, timestamp, resource and
cost, with a confidence for each guess.

It looks at names and at the values: ids (many distinct values that repeat
across rows), low-cardinality text (activities), values that parse as dates,
and numbers. The pick for case, activity, timestamp and resource starts from
the mapping suggester's heuristic (``services.ai.mapping_suggester``), which
the upload flow already uses, so both flows guess the same way.
"""

from __future__ import annotations

import re
import warnings

import pandas as pd

_CASE_WORDS = ("case", "order", "ticket", "issue", "incident", "document", "request", "number", "key", "id")
_ACT_WORDS = ("activity", "status", "event", "state", "stage", "action", "step", "task", "type")
_TIME_WORDS = ("timestamp", "time", "date", "created", "changed", "updated", "occurred", "_at")
_RES_WORDS = ("resource", "user", "owner", "assignee", "agent", "by", "actor", "employee", "clerk")
_COST_WORDS = ("cost", "amount", "price", "total", "value", "fee", "spend")
_SYSTEM_VALUES = {"web", "api", "system", "stripe", "phone", "email", "automation", "bot", "integration"}

ROLE_KEYS = {
    "case": "case_id_column",
    "activity": "activity_column",
    "timestamp": "timestamp_column",
    "resource": "resource_column",
    "cost": "cost_column",
}


def unique_columns(df: pd.DataFrame) -> pd.DataFrame:
    """The frame with repeated column names made unique: the second
    ``order_id`` becomes ``order_id_2``, the third ``order_id_3``, skipping
    names already taken. ``SELECT *`` over a JOIN repeats names, and then
    ``df[name]`` is a frame instead of a column, which breaks profiling and
    Parquet. Returns the same frame when every name is unique."""
    names = [str(c) for c in df.columns]
    if len(set(names)) == len(names):
        return df
    taken = set(names)
    seen: dict[str, int] = {}
    out = []
    for name in names:
        count = seen.get(name, 0) + 1
        seen[name] = count
        if count == 1:
            out.append(name)
            continue
        n = count
        while f"{name}_{n}" in taken:
            n += 1
        new = f"{name}_{n}"
        taken.add(new)
        out.append(new)
    df = df.copy()
    df.columns = out
    return df


def _name_hit(name: str, words: tuple[str, ...]) -> bool:
    low = str(name).lower()
    tokens = set(re.split(r"[^a-z0-9]+", low))
    return any(w in tokens or (len(w) > 3 and w in low) or (w.startswith("_") and low.endswith(w)) for w in words)


def _datetime_ratio(series: pd.Series) -> float:
    if pd.api.types.is_datetime64_any_dtype(series):
        return 1.0
    if pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series):
        return 0.0
    sample = series.dropna().astype(str).head(50)
    if sample.empty:
        return 0.0
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        parsed = pd.to_datetime(sample, errors="coerce", utc=True)
    return float(parsed.notna().mean())


def profile_columns(df: pd.DataFrame) -> list[dict]:
    """Column profiles in the shape the mapping suggester takes."""
    out = []
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_datetime64_any_dtype(s):
            kind = "datetime"
        elif pd.api.types.is_bool_dtype(s):
            kind = "boolean"
        elif pd.api.types.is_numeric_dtype(s):
            kind = "numeric"
        elif _datetime_ratio(s) > 0.8:
            kind = "datetime_like"
        else:
            kind = "text"
        try:
            nunique = int(s.nunique())
        except TypeError:  # unhashable values (dicts from JSON APIs)
            nunique = int(s.astype(str).nunique())
        out.append({
            "name": str(col),
            "dtype": str(s.dtype),
            "kind": kind,
            "nunique": nunique,
            "null_ratio": round(float(s.isna().mean()), 3) if len(s) else 0.0,
        })
    return out


def _level(conf: float) -> str:
    return "high" if conf >= 0.8 else "review" if conf >= 0.5 else "low"


def infer_column_roles(df: pd.DataFrame) -> dict:
    """Return ``{role: {column, confidence, level, reason}}`` for the five roles.

    ``column`` is None when nothing fits. ``confidence`` is 0 to 1; ``level``
    is ``high`` (0.8 and up), ``review`` (0.5 to 0.8) or ``low``.
    """
    from app.services.ai.mapping_suggester import _heuristic_mapping

    profiles = profile_columns(df)
    by_name = {p["name"]: p for p in profiles}
    n = max(len(df), 1)
    base = _heuristic_mapping(profiles) if profiles else {}
    roles: dict[str, dict] = {}

    def put(role: str, col: str | None, conf: float, reason: str) -> None:
        conf = round(max(0.0, min(conf, 0.99)), 2) if col else 0.0
        roles[role] = {"column": col, "confidence": conf, "level": _level(conf) if col else "none", "reason": reason}

    # Timestamp: a column that parses as dates, a time-like name helps.
    ts = base.get("timestamp_column")
    if ts:
        p = by_name[ts]
        ratio = 1.0 if p["kind"] == "datetime" else _datetime_ratio(df[ts])
        conf = 0.6 + 0.3 * ratio + (0.09 if _name_hit(ts, _TIME_WORDS) else 0)
        put("timestamp", ts, conf, "Values parse as dates and times.")
    else:
        put("timestamp", None, 0, "No column holds dates and times.")

    # Case: many distinct values that still repeat (several events per case).
    case = base.get("case_id_column")
    if case:
        p = by_name[case]
        distinct = p["nunique"] / n
        conf = 0.45
        if _name_hit(case, _CASE_WORDS):
            conf += 0.3
        if 0 < distinct < 1:
            conf += 0.2  # values repeat, as case ids in an event log do
        if p["kind"] == "numeric" and not _name_hit(case, _CASE_WORDS):
            conf -= 0.2
        put("case", case, conf, "Looks like an id that repeats across rows.")
    else:
        put("case", None, 0, "No id-like column found.")

    # Activity: short text with few distinct values.
    act = base.get("activity_column")
    if act and act != case:
        p = by_name[act]
        distinct = p["nunique"]
        conf = 0.45
        if _name_hit(act, _ACT_WORDS):
            conf += 0.3
        if 1 < distinct <= max(50, n // 5 if n >= 10 else n):
            conf += 0.2
        put("activity", act, conf, "Text with a small set of repeating values.")
    else:
        put("activity", None, 0, "No column with a small set of repeating text values.")

    # Resource: name hint, then a check that values look like people.
    res = base.get("resource_column")
    if res and res not in (case, act, ts):
        values = {str(v).strip().lower() for v in df[res].dropna().unique()[:200]}
        system_share = len(values & _SYSTEM_VALUES) / max(len(values), 1)
        conf = 0.85 - 0.3 * system_share
        reason = "Names who or what did each step."
        if system_share:
            reason = "Some values look like systems, not people."
        put("resource", res, conf, reason)
    else:
        put("resource", None, 0, "No column names who did each step.")

    # Cost: a numeric column with a money-like name.
    cost = next(
        (p["name"] for p in profiles if p["kind"] == "numeric" and _name_hit(p["name"], _COST_WORDS)
         and p["name"] not in (case, act, ts)),
        None,
    )
    if cost:
        put("cost", cost, 0.75, "A number column with a money-like name.")
    else:
        put("cost", None, 0, "No money column found.")
    return roles


def roles_to_mapping(roles: dict) -> dict:
    return {ROLE_KEYS[r]: v["column"] for r, v in roles.items() if v.get("column")}


def looks_like_event_log(columns: list[dict]) -> bool:
    """A cheap guess from column names and types alone (no rows): an id, a
    date or time column, and a status or activity column."""
    names = [str(c.get("name", "")) for c in columns]
    types = [str(c.get("type", "")).lower() for c in columns]
    has_time = any(("date" in t or "time" in t) for t in types) or any(_name_hit(n, _TIME_WORDS) for n in names)
    has_act = any(_name_hit(n, _ACT_WORDS) for n in names)
    has_id = any(_name_hit(n, _CASE_WORDS) for n in names)
    return has_time and has_act and has_id
