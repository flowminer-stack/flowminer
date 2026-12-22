"""Try a plan on a few whole cases.

The first rows of two tables rarely belong to the same orders, so a sample of
each says nothing about how they fit. A trial takes some cases from the first
table and looks up everything about them, then runs the same builder that
makes the real log.
"""

from __future__ import annotations

import asyncio
import os
import tempfile

import pandas as pd

from app.services.process_finder.plan import Plan, PlanTable, builder_args, columns_needed, problems, split_ref
from app.services.process_finder.source import LIST_IDS, Source, base_column, ids_in, rows_with
from app.services.log_builder import build_event_log

CASES = 60
EXAMPLES = 5
_FROM = "source_table"


async def known_columns(source: Source, plan: Plan) -> dict[str, list[str]]:
    """The columns of the plan's tables, id lists unpacked."""
    exists = {t["name"] for t in await source.tables()}
    out = {}
    for table in {t.table for t in plan.tables} | {j.table for t in plan.tables for j in t.joins}:
        if table in exists:
            stored = [c["name"] for c in await source.columns(table)]
            out[table] = list(dict.fromkeys([*stored, *(await source.sample(table)).columns]))
    return out


async def _rows_for(source: Source, t: PlanTable, ref: str, values: list) -> pd.DataFrame:
    """The rows of the main table that belong to these values of ``ref``,
    following the joins backwards when the column is in a joined table."""
    table, column = split_ref(t, ref)
    if table == t.table:
        return await source.lookup(table, column, values)
    join = next(j for j in t.joins if j.table == table)
    found = await source.lookup(table, column, values)
    if join.right_on[0] not in found.columns or found.empty:
        return (await source.sample(t.table)).head(0)
    return await _rows_for(source, t, join.left_on[0], ids_in(found[join.right_on[0]]))


async def _joined(source: Source, t: PlanTable, main: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict[str, float]]:
    """The rows each join looks up, and the share of ids that found one."""
    frames, matched = {t.table: main}, {}
    for j in t.joins:
        # The first column finds the rows; the builder compares all of them.
        table, column = split_ref(t, j.left_on[0])
        left = frames[table]
        ids = ids_in(left[column]) if column in left.columns else []
        right = await source.lookup(j.table, j.right_on[0], ids)
        frames[j.table] = right
        found = {str(v) for v in ids_in(right[j.right_on[0]])} if j.right_on[0] in right.columns else set()
        matched[j.table] = round(sum(str(v) in found for v in ids) / len(ids), 3) if ids else 0.0
    return frames, matched


async def _pick_cases(source: Source, t: PlanTable, n: int) -> list:
    main = await source.sample(t.table)
    frames, _ = await _joined(source, t, main)
    table, column = split_ref(t, t.case_id_column)
    frame = frames[table]
    ids = ids_in(frame[column]) if column in frame.columns else []
    # Spread over the sample: the first rows are often all test data.
    step = max(1, len(ids) // n)
    return ids[::step][:n]


def _write(frames: dict[str, pd.DataFrame], main: str, folder: str, i: int) -> dict[str, str]:
    from app.services.connectors.sync_runner import _write_parquet

    paths = {}
    for k, (table, df) in enumerate(frames.items()):
        paths[table] = os.path.join(folder, f"{i}_{k}.parquet")
        # The unpacked id lists are made again when the builder reads the file.
        df = df.assign(**{_FROM: main}) if table == main else df.add_prefix(f"{table}.")
        _write_parquet(df.reset_index(drop=True), paths[table])
    return paths


async def try_plan(source: Source, plan: Plan) -> dict:
    """What the log of a few cases looks like. Raises ``ValueError`` with a
    sentence that says what to change when the plan doesn't work."""
    columns_of = await known_columns(source, plan)
    wrong = problems(plan, columns_of)
    if wrong:
        raise ValueError(" ".join(wrong[:6]))

    stored = {t: [c["name"] for c in await source.columns(t)] for t in columns_of}
    lists = any(base_column(c, stored[t]) != c for t, cols in columns_needed(plan).items() for c in cols)
    cases = await _pick_cases(source, plan.tables[0], LIST_IDS if lists else CASES)
    if not cases:
        raise ValueError(f"{plan.tables[0].case_id_column!r} has no values in {plan.tables[0].table}.")

    parts, tables = [], []
    with tempfile.TemporaryDirectory(prefix="fm_trial_") as folder:
        for i, t in enumerate(plan.tables):
            main = _used_rows(t, await _rows_for(source, t, t.case_id_column, cases))
            frames, matched = await _joined(source, t, main)
            tables.append({"table": t.table, "joins": [{"table": k, "matched": v} for k, v in matched.items()]})
            if len(main):
                own = {table: _only(df, stored[table]) for table, df in frames.items()}
                paths = await asyncio.to_thread(_write, own, t.table, folder, i)
                parts.append(builder_args(t, paths, extra=[_FROM]))
        if not parts:
            raise ValueError("None of the tables has rows for the cases that were tried.")
        out = os.path.join(folder, "log.csv")
        await asyncio.to_thread(
            lambda: build_event_log(**parts[0], more_tables=parts[1:], output_path=out,
                                    hidden_activities=plan.hidden_steps))
        log = pd.read_csv(out, dtype={"case_id": "string", "activity": "string"}, parse_dates=["timestamp"])
    wanted = {str(c) for c in cases}
    log = log[log["case_id"].isin(wanted)]
    if log.empty:
        raise ValueError("The plan gives no events for the cases that were tried.")
    return _report(log, plan, tables, len(cases))


def _used_rows(t: PlanTable, main: pd.DataFrame) -> pd.DataFrame:
    """Without the rows no event takes, so they don't count as ids that found
    nothing."""
    keep = pd.Series(False, index=main.index)
    for e in t.events:
        table, column = split_ref(t, e.where_column or "")
        if not e.where_column or table != t.table or column not in main.columns:
            return main
        keep |= main.index.isin(rows_with(main, column, e.where_values or []).index)
    return main[keep]


def _only(df: pd.DataFrame, stored: list[str]) -> pd.DataFrame:
    return df[[c for c in df.columns if c in stored]]


def _report(log: pd.DataFrame, plan: Plan, tables: list[dict], tried: int) -> dict:
    shown = log["activity"].map(plan.labels).fillna(log["activity"])
    steps = [
        {"step": name, "label": plan.labels.get(name, name), "events": int(len(g)),
         "cases": int(g["case_id"].nunique()), "tables": sorted(g[_FROM].unique().tolist())}
        for name, g in log.groupby("activity", sort=False)
    ]
    # In the order a case goes through them.
    place = log.assign(at=log.groupby("case_id").cumcount()).groupby("activity")["at"].median()
    steps.sort(key=lambda s: (place[s["step"]], s["step"]))
    for t in tables:
        own = log[log[_FROM] == t["table"]]
        t["cases_found"], t["events"] = int(own["case_id"].nunique()), int(len(own))
    sizes = log.groupby("case_id").size()
    # Cases with a usual number of steps say more than the longest one.
    usual = (sizes - sizes.median()).abs().sort_values(kind="stable").index[:EXAMPLES]
    has_resource = "resource" in log.columns
    examples = []
    for case in usual:
        rows = log.assign(shown=shown)[log["case_id"] == case].head(40)
        examples.append({
            "case_id": str(case),
            "total": int(sizes[case]),
            "events": [
                {"time": r.timestamp.isoformat(sep=" ", timespec="seconds"), "step": r.activity, "label": r.shown, "table": getattr(r, _FROM),
                 "resource": None if not has_resource or pd.isna(r.resource) else str(r.resource)}
                for r in rows.itertuples(index=False)
            ],
        })
    return {
        "cases_tried": tried, "cases_found": int(len(sizes)), "events": int(len(log)),
        "events_per_case": round(float(sizes.mean()), 1), "steps": steps[:200], "step_count": len(steps),
        "case_ids": [str(c) for c in sizes.index[:20]],
        "tables": tables, "examples": examples, "warnings": _warnings(log, sizes, steps, tables, tried),
    }


def _warnings(log: pd.DataFrame, sizes: pd.Series, steps: list, tables: list, tried: int) -> list[str]:
    out = []
    for t in tables:
        if not t["cases_found"]:
            out.append(f"{t['table']} has nothing for the {tried} cases tried. Its case id may be a different id.")
        out += [f"Only {j['matched']:.0%} of the ids in {t['table']} were found in {j['table']}."
                for j in t["joins"] if j["matched"] < 0.8]
    if (sizes == 1).mean() > 0.5:
        out.append(f"{(sizes == 1).mean():.0%} of the cases have a single step. The case id may be too fine.")
    if len(steps) > 100:
        out.append(f"{len(steps)} different steps in {len(sizes)} cases. The column for the step may hold free text or ids.")
    times = pd.to_datetime(log["timestamp"], utc=True, errors="coerce")
    if len(times) > 1 and (times == times.dt.normalize()).all():
        out.append("The times have no time of day, so the order of steps on the same day is a guess.")
    if (times > pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=1)).any():
        out.append("Some steps are in the future. A column may hold a planned date.")
    return out
