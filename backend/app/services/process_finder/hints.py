"""What a plan leaves out, found by looking instead of by asking the model.

A small model tends to stop at the first table that works. These checks point
at the other tables that hold the same cases, and at tables that explain the
codes in the step names.
"""

from __future__ import annotations

import re

import pandas as pd

from app.services.process_finder.plan import Plan, split_ref
from app.services.process_finder.source import Source

_MAX_CHECKS = 25
_CASES = 20
_CODE = re.compile(r"^(?=.*[\d_])[^\s]+$")


def _names_a_case(column: str, used: set[str]) -> bool:
    """The same column name, or the same kind of id in a list."""
    kinds = {u.rsplit(": ", 1)[1] for u in used if ": " in u}
    return column in used or (": " in column and column.rsplit(": ", 1)[1] in kinds)


def _time_columns(df: pd.DataFrame) -> list[str]:
    from app.services.connectors.column_roles import profile_columns

    return [p["name"] for p in profile_columns(df) if p["kind"] in ("datetime", "datetime_like")]


async def find_hints(source: Source, plan: Plan, report: dict) -> list[str]:
    used = {t.table for t in plan.tables} | {j.table for t in plan.tables for j in t.joins}
    others = [t for t in await source.tables()
              if t["name"] not in used and t.get("row_count") != 0 and t.get("columns")]
    return [*await _same_cases(source, plan, report, others), *_codes(plan, report, others),
            *await _repeats(source, plan, report)]


async def _same_cases(source: Source, plan: Plan, report: dict, others: list[dict]) -> list[str]:
    case_columns = {split_ref(t, t.case_id_column)[1] for t in plan.tables}
    cases = [e["case_id"] for e in report["examples"]] or []
    cases = list(dict.fromkeys([*cases, *report.get("case_ids", [])]))[:_CASES]
    has_lists = any(": " in c for c in case_columns)
    out, checks = [], 0
    for t in others:
        stored = [c["name"] for c in t["columns"]]
        if not has_lists and not any(c in case_columns for c in stored):
            continue
        if checks >= _MAX_CHECKS:
            break
        checks += 1
        try:
            sample = await source.sample(t["name"])
            column = next((c for c in sample.columns if _names_a_case(c, case_columns)), None)
            times = _time_columns(sample)
            if column is None or not times:
                continue
            rows = await source.lookup(t["name"], column, cases)
        except (ValueError, ConnectionError):
            continue
        if len(rows):
            out.append(f"{t['name']} is not used, but its column {column!r} has {len(rows)} rows for {len(cases)} of "
                       f"these cases, with times in {', '.join(times[:5])}.")
    return out


async def _repeats(source: Source, plan: Plan, report: dict) -> list[str]:
    """A fixed name for a table with many rows per case hides which step it is."""
    count = {s["step"]: s["events"] / max(1, s["cases"]) for s in report["steps"]}
    out = []
    for t in plan.tables:
        often = [e.name for e in t.events if e.name and not e.name_column and count.get(e.name, 0) >= 3]
        if not often:
            continue
        sample = await source.sample(t.table)
        kinds = [str(c) for c in sample.columns if 2 <= sample[c].astype("string").nunique() <= 150][:12]
        out.append(f"{often[0]!r} happens {count[often[0]]:.0f} times per case. If a column of {t.table} says which "
                   f"step a row is, use it as name_column. Columns with few different values: {', '.join(kinds)}.")
    return out


def _codes(plan: Plan, report: dict, others: list[dict]) -> list[str]:
    raw = [s["label"] for s in report["steps"]]
    codes = [n for n in raw if _CODE.match(n)]
    if len(codes) * 2 <= len(raw):
        return []
    columns = {split_ref(t, e.name_column)[1] for t in plan.tables for e in t.events if e.name_column}
    explain = [f"{t['name']} ({', '.join(c['name'] for c in t['columns'][:12])})" for t in others
               if any(c["name"] in columns for c in t["columns"]) and (t.get("row_count") or 0) <= 20_000]
    return ["The step names look like codes, such as " + ", ".join(codes[:4]) + ". "
            + (f"These tables have the same column and may explain them: {'; '.join(explain[:6])}." if explain
               else "Look for a table that explains them, or give them labels.")]
