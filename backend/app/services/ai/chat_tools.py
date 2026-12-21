"""Tools the Ask AI agent calls to answer questions about one event log.

``POST /ai/chat`` runs a tool-use loop (see ``llm.stream_with_tools``). Each
tool computes its answer from the log the chat is about and returns one
envelope:

    summary   one line, for the stream and the logs
    data      the numbers, compact, with units in the key names
    llm       what the model reads back: summary, data, notes and any
              data warning as JSON, capped in size
    render    a chart, table, path or KPI spec (``chat_render``), built from
              ``data``, never from text the model wrote
    sources   evidence links (``chat_sources``) to the page that shows the
              same numbers
    case_links  {case id: path} for every case the tool names, so the panel
              can turn case ids in the answer into links
    error     a readable message when the tool could not answer

Design rules, learned on the MCP server (docs/audits/2026-12-15/mcp-quality.md):
- Durations carry seconds and a readable form; the model quotes the readable one.
- Waiting time is the time from the previous event in the same case to a
  step: "the wait before X", not "X takes".
- Activity names in filters are matched to the log (exact, then any case),
  and a miss comes back with close matches instead of an empty result.
- Names that look like instructions are flagged in ``data_warning``; the
  model is told to quote them and never act on them.

The log id is not a tool argument: the tools only see the log the chat was
opened on.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import UUID

import pandas as pd

from app.services.ai import chat_render as R
from app.services.ai import chat_sources as S
from app.services.mining_engine import mining_engine
from app.services.cache_versions import BOTTLENECKS_CACHE_KEY, REWORK_CACHE_KEY

logger = logging.getLogger(__name__)

_LLM_CAP = 3500  # characters of tool output the model reads per call


class ToolFailure(Exception):
    """A tool could not answer; the message is shown to the model and the user."""


# ── Shared helpers (the MCP server's, so both surfaces agree) ────────


def _mcp():
    from app.mcp import server

    return server


def human(seconds: Any) -> str | None:
    return _mcp()._human(seconds)


def _clean(obj: Any) -> Any:
    return _mcp()._clean(obj)


def _filters_schema() -> dict:
    return json.loads(json.dumps(_mcp()._FILTERS))


@dataclass
class ToolContext:
    """What every tool may use: the log, its frame, and who is asking."""

    log_id: UUID
    df: pd.DataFrame
    file_path: str | None = None
    user: Any = None
    data_warning: str | None = None
    _cache: dict = field(default_factory=dict)


def _cols():
    from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL

    return CASE_COL, ACTIVITY_COL, TIMESTAMP_COL, RESOURCE_COL


def _filtered(ctx: ToolContext, raw: Any) -> tuple[pd.DataFrame, Any, dict | None]:
    """(frame, ProcessFilter or None, echo for the model). Bad activity
    names fail with close matches, like the MCP tools."""
    from app.api._mining_deps import _apply_filters

    m = _mcp()
    try:
        pf, echo = m._build_filter(raw, ctx.df)
    except m.ToolError as e:
        raise ToolFailure(str(e).replace("get_log_summary or get_dfg", "get_overview").replace("get_log_summary", "get_overview")) from e
    if pf is None:
        return ctx.df, None, None
    out = _apply_filters(ctx.df, pf)
    case = _cols()[0]
    n = int(out[case].nunique()) if len(out) else 0
    if n == 0:
        raise ToolFailure(f"No case matches these filters: {json.dumps(echo)}")
    return out, pf, {"filters": echo, "filtered_cases": n, "total_cases": int(ctx.df[case].nunique())}


def _cached(ctx: ToolContext, kind: str, func: Callable, df: pd.DataFrame, pf: Any, *, write: bool = True) -> Any:
    """``func(df)`` through the REST route's result cache when unfiltered,
    so chat and the pages read one result."""
    from app.api._mining_deps import _current_user_ctx, _filter_cache_params, _get_cached, _set_cached

    key = (kind, json.dumps(_filter_cache_params(pf, None), sort_keys=True, default=str))
    if key in ctx._cache:
        return ctx._cache[key]
    if ctx.user is not None:
        _current_user_ctx.set(ctx.user)
    params = _filter_cache_params(pf, None)
    hit = _get_cached(ctx.log_id, kind, params)
    if hit is None:
        hit = func(df)
        if write:
            try:
                _set_cached(ctx.log_id, kind, hit, params)
            except Exception:  # noqa: BLE001 - a cache miss must not fail the answer
                pass
    ctx._cache[key] = hit
    return hit


def _process_filters_query(pf: Any) -> dict | None:
    """The ProcessFilter as the process page's ``?filters=`` JSON."""
    if pf is None:
        return None
    try:
        d = pf.model_dump(exclude_none=True, mode="json")
    except AttributeError:
        d = dict(pf)
    return {k: v for k, v in d.items() if v not in ([], None, "")} or None


def _envelope(summary: str, data: dict, *, render: dict | None = None, sources: list[dict] | None = None,
              notes: list[str] | None = None, case_links: dict | None = None, scope: dict | None = None,
              ctx: ToolContext | None = None) -> dict:
    view: dict[str, Any] = {"summary": summary}
    if scope:
        view.update(scope)
    view.update(data)
    if notes:
        view["notes"] = notes
    if ctx is not None and ctx.data_warning:
        view["data_warning"] = ctx.data_warning
    text = json.dumps(_clean(view), default=str, ensure_ascii=False)
    if len(text) > _LLM_CAP:
        text = text[: _LLM_CAP - 20] + ' ..."(truncated)"'
    return {
        "summary": summary,
        "data": _clean(data),
        "llm": text,
        "render": R.validate(render) if render else None,
        "sources": S.dedupe(sources or [], limit=40),
        "case_links": case_links or {},
    }


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _short_path(acts: list[str], limit: int = 40) -> str:
    if len(acts) <= 3:
        s = " → ".join(acts)
    else:
        s = f"{acts[0]} → … → {acts[-1]}"
    return s if len(s) <= limit else s[: limit - 1] + "…"


# ── Tools ────────────────────────────────────────────────────────────


def _overview(ctx: ToolContext, args: dict) -> dict:
    case, act, ts, _res = _cols()
    df, pf, scope = _filtered(ctx, args.get("filters"))
    stats = _cached(ctx, "statistics", mining_engine.compute_statistics, df, pf)
    per = df.groupby(act, sort=False)[case].agg(["size", "nunique"]).sort_values("nunique", ascending=False)
    n_cases = int(stats.get("total_cases") or 0)
    activities = [
        {"activity": str(a), "events": int(r["size"]), "cases": int(r["nunique"]),
         "case_pct": round(100.0 * r["nunique"] / n_cases, 1) if n_cases else None}
        for a, r in per.head(30).iterrows()
    ]
    times = df[ts] if ts in df.columns and len(df) else None
    data = {
        "cases": n_cases,
        "events": int(stats.get("total_events") or 0),
        "distinct_activities": int(stats.get("total_activities") or 0),
        "case_duration": {
            "average_seconds": _num(stats.get("avg_case_duration")),
            "average": human(stats.get("avg_case_duration")),
            "median_seconds": _num(stats.get("median_case_duration")),
            "median": human(stats.get("median_case_duration")),
            "max": human(stats.get("max_case_duration")),
        },
        "first_event": str(times.min())[:19] if times is not None else None,
        "last_event": str(times.max())[:19] if times is not None else None,
        "start_activities": (stats.get("start_activities") or [])[:3],
        "end_activities": (stats.get("end_activities") or [])[:3],
        "activities_by_cases": activities,
    }
    notes = []
    if len(per) > 30:
        notes.append(f"activities_by_cases lists 30 of {len(per)} activities.")
    render = R.kpis("Log overview", [
        {"label": "Cases", "value": f"{data['cases']:,}"},
        {"label": "Events", "value": f"{data['events']:,}"},
        {"label": "Activities", "value": str(data["distinct_activities"])},
        {"label": "Median case duration", "value": data["case_duration"]["median"] or "n/a",
         "hint": f"average {data['case_duration']['average']}" if data["case_duration"]["average"] else None},
    ])
    summary = (f"{data['cases']:,} cases, {data['events']:,} events, {data['distinct_activities']} activities; "
               f"median case {data['case_duration']['median']}, average {data['case_duration']['average']}.")
    sources = [S.source("process", ctx.log_id, "Process map", filters=_process_filters_query(pf))]
    return _envelope(summary, data, render=render, sources=sources, notes=notes, scope=scope, ctx=ctx)


def _variants(ctx: ToolContext, args: dict) -> dict:
    df, pf, scope = _filtered(ctx, args.get("filters"))
    top_n = max(1, min(int(args.get("top_n") or 5), 10))
    result = _cached(ctx, "variants", mining_engine.run_variant_analysis, df, pf, write=False)
    rows, data_rows = [], []
    for i, v in enumerate((result.get("variants") or [])[:top_n], start=1):
        acts = [str(a) for a in v.get("activities") or []]
        data_rows.append({
            "rank": i, "cases": int(v.get("frequency") or 0), "case_pct": _num(v.get("percentage")),
            "steps": len(acts), "path": acts[:15] + ([f"... {len(acts) - 15} more steps"] if len(acts) > 15 else []),
            "avg_duration": human(v.get("avg_duration")),
        })
        rows.append({"variant": f"V{i} · {len(acts)} steps · {_short_path(acts, 34)}", "cases": int(v.get("frequency") or 0)})
    total = int(result.get("total_variants") or len(rows))
    coverage = round(sum((r["case_pct"] or 0) for r in data_rows), 1)
    data = {"total_variants": total, "top_variants": data_rows, "top_coverage_pct": coverage}
    render = R.chart("bar", f"Top {len(rows)} variants by cases", rows, "variant", "cases", unit="count",
                     y_label="Cases", horizontal=True)
    summary = (f"{total} variants; the most common covers {data_rows[0]['case_pct']}% of cases "
               f"({data_rows[0]['cases']} cases)." if data_rows else f"{total} variants.")
    return _envelope(summary, data, render=render, sources=[S.source("variants", ctx.log_id, "Variants")],
                     scope=scope, ctx=ctx)


def _waits(ctx: ToolContext, args: dict) -> dict:
    case, _act, _ts, _res = _cols()
    df, pf, scope = _filtered(ctx, args.get("filters"))
    top_n = max(1, min(int(args.get("top_n") or 5), 10))
    result = _cached(ctx, BOTTLENECKS_CACHE_KEY, mining_engine.run_bottleneck_analysis, df, pf)
    n_cases = int(df[case].nunique()) if len(df) else 0
    min_events = max(5, int(n_cases * 0.01))
    acts = [b for b in result.get("bottlenecks") or [] if int(b.get("frequency") or 0) >= min_events]
    acts.sort(key=lambda b: -(_num(b.get("avg_duration")) or 0))
    total_wait = sum((_num(b.get("avg_duration")) or 0) * int(b.get("frequency") or 0) for b in acts) or None
    data_rows = [
        {"activity": str(b.get("activity")), "avg_wait_seconds": _num(b.get("avg_duration")),
         "avg_wait": human(b.get("avg_duration")), "median_wait": human(b.get("median_duration")),
         "p95_wait": human(b.get("p95_duration")), "events": int(b.get("frequency") or 0),
         "share_of_all_waiting_pct": round(100.0 * (_num(b.get("avg_duration")) or 0) * int(b.get("frequency") or 0)
                                           / total_wait, 1) if total_wait else None,
         **({"time_between_visits": True} if b.get("return_visit") else {})}
        for b in acts[:top_n]
    ]
    most = max(acts, key=lambda b: (_num(b.get("avg_duration")) or 0) * int(b.get("frequency") or 0), default=None)
    waits = sorted(result.get("waiting_times") or [], key=lambda w: -(_num(w.get("avg_waiting")) or 0))
    waits = [
        w for w in waits
        if int(w.get("frequency") or 0) >= min_events and w.get("step_role") not in ("routine", "transfer", "end")
    ][:5]
    transitions = [
        {"from": str(w.get("source")), "to": str(w.get("target")), "avg_wait": human(w.get("avg_waiting")),
         "median_wait": human(w.get("median_waiting")), "times": int(w.get("frequency") or 0),
         **({"time_between_visits": True} if w.get("return_visit") else {})}
        for w in waits
    ]
    data = {"steps_by_wait_before": data_rows, "slowest_handovers": transitions}
    if most is not None and total_wait:
        data["most_total_waiting"] = {
            "activity": str(most.get("activity")),
            "share_of_all_waiting_pct": round(100.0 * (_num(most.get("avg_duration")) or 0) * int(most.get("frequency") or 0) / total_wait, 1)}
    notes = [
        "Wait = time from the previous event in the same case to this step (waiting plus any work, "
        "since the log has one timestamp per event). Say 'the wait before X', not 'X takes'.",
        f"Steps seen fewer than {min_events} times are left out.",
        "steps_by_wait_before is ranked by average wait. most_total_waiting is the step where cases spend the "
        "most waiting time in total (average x events); when the two differ, mention both.",
    ]
    if any(r.get("time_between_visits") for r in data_rows + transitions):
        from app.services.evidence_rules import RETURN_VISIT_NOTE

        notes.append("Rows with time_between_visits: " + RETURN_VISIT_NOTE
                     + " Never call that gap a bottleneck or a saving.")
    routine_steps = [str(b.get("activity")) for b in result.get("routine_activities") or []]
    transfer_steps = [str(b.get("activity")) for b in result.get("transfer_activities") or []]
    if routine_steps:
        data["scheduled_or_routine_steps"] = routine_steps
        notes.append(f"The waits before {', '.join(routine_steps)} are left out: they are scheduled or routine "
                     "steps, so the wait is the schedule, not a queue. Don't call them bottlenecks.")
    ending_steps = [str(b.get("activity")) for b in result.get("ending_activities") or []]
    if ending_steps:
        label = str(result.get("ending_label") or "Time until the case ends")
        data["time_until_case_ends"] = {"label": label, "steps": ending_steps}
        notes.append(f"The waits before {', '.join(ending_steps)} are left out. They are '{label.lower()}': "
                     "the step ends most cases, so the long gap before it is the case staying open (part treatment, "
                     "part waiting to be done), not a queue. Call it that, never a bottleneck or a saving.")
    if transfer_steps:
        data["moves_between_units"] = transfer_steps
        notes.append(f"The waits before {', '.join(transfer_steps)} are left out: the team marked them as moves "
                     "between units, not delays. Don't call them bottlenecks.")
    rows = [{"activity": r["activity"], "avg_wait_seconds": r["avg_wait_seconds"]} for r in data_rows]
    links = {r["activity"]: S.href("bottlenecks", ctx.log_id, activity=r["activity"]) for r in data_rows}
    render = R.chart("bar", "Average wait before each step", rows, "activity", "avg_wait_seconds",
                     unit="seconds", y_label="Average wait", horizontal=True, links=links)
    top = data_rows[0] if data_rows else None
    summary = (f"Longest average wait is before {top['activity']}: {top['avg_wait']} over {top['events']} events."
               if top else "No step has enough events to rank waits.")
    named = [r["activity"] for r in data_rows]
    if most is not None and str(most.get("activity")) not in named:
        named.append(str(most.get("activity")))
    for t in transitions:
        named += [n for n in (t["to"], t["from"]) if n not in named]
    sources = []
    for name in named:
        sources.append(S.source("bottlenecks", ctx.log_id, f"Bottlenecks: {name}", subject=name, activity=name))
        sources.append(S.source("process", ctx.log_id, f"Map: {name}", subject=name, activity=name))
    sources.append(S.source("bottlenecks", ctx.log_id, "Bottlenecks"))
    return _envelope(summary, data, render=render, sources=sources, notes=notes, scope=scope, ctx=ctx)


def _rework(ctx: ToolContext, args: dict) -> dict:
    df, pf, scope = _filtered(ctx, args.get("filters"))
    top_n = max(1, min(int(args.get("top_n") or 5), 10))
    r = _cached(ctx, REWORK_CACHE_KEY, mining_engine.get_rework, df, pf)
    acts = sorted(r.get("activities") or [], key=lambda a: -(a.get("cases_with_rework") or 0))
    acts = [a for a in acts if (a.get("cases_with_rework") or 0) > 0][:top_n]
    data_rows = [
        {"activity": str(a.get("activity")), "cases_with_repeat": int(a.get("cases_with_rework") or 0),
         "case_pct": _num(a.get("rework_rate")), "avg_times_per_repeat_case": _num(a.get("avg_repetitions"))}
        for a in acts
    ]
    data = {
        "cases_with_any_repeat_pct": _num(r.get("overall_rework_rate")),
        "cases_with_any_repeat": int(r.get("cases_with_rework") or 0),
        "cases": int(r.get("total_cases") or 0),
        "steps_repeated_most": data_rows,
    }
    notes = ["Rework = the same activity happens more than once in a case. case_pct is the share of all cases."]
    routine = [str(a.get("activity")) for a in r.get("routine_repeats") or []]
    if routine:
        data["repeated_by_design"] = routine
        data["cases_with_any_repeat_pct_including_routine"] = _num(r.get("overall_rework_rate_with_routine"))
        notes.append(
            f"{', '.join(routine)} repeat by design (a regular measurement or check), so they are left out of "
            "the rework figures. Say so, and don't call them rework."
        )
    transfers = [str(a.get("activity")) for a in r.get("transfers") or []]
    if transfers:
        data["moves_between_units"] = transfers
        notes.append(
            f"{', '.join(transfers)} are moves between units (set by the team in the log's step roles), so "
            "repeating them is not rework. They are left out of the rework figures."
        )
    rows = [{"activity": d["activity"], "case_pct": d["case_pct"]} for d in data_rows]
    links = {d["activity"]: S.href("rework", ctx.log_id, activity=d["activity"]) for d in data_rows}
    render = R.chart("bar", "Share of cases that repeat each step", rows, "activity", "case_pct", unit="percent",
                     y_label="Cases with a repeat", horizontal=True, links=links)
    summary = (f"{data['cases_with_any_repeat_pct']}% of cases ({data['cases_with_any_repeat']} of {data['cases']}) "
               "repeat at least one step.")
    sources = [S.source("rework", ctx.log_id, f"Rework: {d['activity']}", subject=d["activity"], activity=d["activity"])
               for d in data_rows]
    sources.append(S.source("rework", ctx.log_id, "Rework"))
    return _envelope(summary, data, render=render, sources=sources, notes=notes, scope=scope, ctx=ctx)


async def _conformance(ctx: ToolContext, args: dict) -> dict:
    from app.api._conformance_deps import conformance_result
    from app.api._mining_deps import _current_user_ctx
    from app.services import reference_models

    if ctx.user is not None:
        _current_user_ctx.set(ctx.user)
    reference, stored = reference_models.resolve_model(ctx.file_path, "auto") if ctx.file_path else (None, None)
    result = await conformance_result(ctx.log_id, ctx.df, reference, "auto", stored=stored)
    devs = result.get("deviations") or []
    total = int(result.get("total_cases") or 0)
    conf = int(result.get("conformant_cases") or 0)
    fitness = _num(result.get("fitness"))
    precision = _num(result.get("precision"))
    dev_rows = []
    for d in devs[:8]:
        label = d.get("activity") or d.get("description") or d.get("type") or "deviation"
        count = d.get("count") or d.get("cases") or d.get("frequency")
        dev_rows.append({"deviation": str(label)[:80], "type": d.get("type"), "count": _num(count),
                         "detail": str(d.get("description") or "")[:140] or None})
    data = {
        "fitness_pct": round(fitness * 100, 1) if fitness is not None else None,
        "precision_pct": round(precision * 100, 1) if precision is not None else None,
        "conformant_cases": conf, "cases": total,
        "conformant_pct": round(100.0 * conf / total, 1) if total else None,
        "method": result.get("method"),
        "model": "reference model stored with the log" if reference else "model discovered from this log",
        "top_deviations": dev_rows,
    }
    notes = ["Fitness: how much of the log's behaviour the model can replay (100% = all)."]
    if not reference:
        notes.append("No reference model is stored, so the model was discovered from the log itself.")
    if result.get("note"):
        notes.append(str(result["note"])[:200])
    rows = [{"deviation": r["deviation"], "count": r["count"]} for r in dev_rows if r["count"] is not None]
    render = (R.chart("bar", "Most frequent deviations", rows[:8], "deviation", "count", unit="count",
                      y_label="Times", horizontal=True) if rows else
              R.kpis("Conformance", [{"label": "Fitness", "value": f"{data['fitness_pct']}%"},
                                     {"label": "Conformant cases", "value": f"{conf:,} of {total:,}"}]))
    summary = (f"Fitness {data['fitness_pct']}%; {conf:,} of {total:,} cases ({data['conformant_pct']}%) fit the model.")
    return _envelope(summary, data, render=render, sources=[S.source("conformance", ctx.log_id, "Conformance")],
                     notes=notes, ctx=ctx)


def _case_table(ctx: ToolContext, df: pd.DataFrame) -> pd.DataFrame:
    case, act, ts, _res = _cols()
    d = df.sort_values([case, ts], kind="stable")
    g = d.groupby(case, sort=False)
    t = pd.DataFrame({"start": g[ts].min(), "end": g[ts].max(), "events": g.size(), "last": g[act].last()})
    t["duration"] = (t["end"] - t["start"]).dt.total_seconds()
    return t


def _list_cases(ctx: ToolContext, args: dict) -> dict:
    df, pf, scope = _filtered(ctx, args.get("filters"))
    sort = str(args.get("sort") or "slowest")
    if sort not in ("slowest", "fastest", "recent", "most_events"):
        raise ToolFailure("sort must be slowest, fastest, recent or most_events")
    limit = max(1, min(int(args.get("limit") or 5), 10))
    t = _case_table(ctx, df)
    by = {"slowest": ("duration", False), "fastest": ("duration", True), "recent": ("end", False),
          "most_events": ("events", False)}[sort]
    t = t.sort_values(by[0], ascending=by[1]).head(limit)
    cases = [
        {"case_id": str(cid), "duration_seconds": _num(r["duration"]), "duration": human(r["duration"]),
         "events": int(r["events"]), "start": str(r["start"])[:16], "last_activity": str(r["last"])}
        for cid, r in t.iterrows()
    ]
    links = {c["case_id"]: S.case_href(ctx.log_id, c["case_id"]) for c in cases}
    render = R.table(f"{len(cases)} {sort.replace('_', ' ')} cases",
                     [{"key": "case_id", "label": "Case"}, {"key": "duration_seconds", "label": "Duration", "unit": "seconds"},
                      {"key": "events", "label": "Events", "unit": "count"}, {"key": "last_activity", "label": "Last step"}],
                     cases, link_key="case_id", links=links)
    summary = f"{len(cases)} {sort} cases" + (f"; first is {cases[0]['case_id']} at {cases[0]['duration']}." if cases else ".")
    sources = [S.source("process", ctx.log_id, "Case explorer", tab="cases", filters=_process_filters_query(pf))]
    return _envelope(summary, {"sort": sort, "cases": cases}, render=render, sources=sources, case_links=links,
                     scope=scope, ctx=ctx)


def _get_case(ctx: ToolContext, args: dict) -> dict:
    case, act, ts, res = _cols()
    want = str(args.get("case_id") or "").strip()
    if not want:
        raise ToolFailure("case_id is required")
    ids = ctx.df[case]
    rows = ctx.df[ids.astype(str) == want] if ids.dtype != object else ctx.df[ids == want]
    if rows.empty:
        lower = ids.astype(str)
        rows = ctx.df[lower.str.lower() == want.lower()]
    if rows.empty:
        sample = [str(c) for c in ids.drop_duplicates().head(5)]
        raise ToolFailure(f"No case {want!r} in this log. Example case ids: {sample}. Use list_cases to find cases.")
    rows = rows.sort_values(ts, kind="stable")
    cid = str(rows[case].iloc[0])
    times = rows[ts].tolist()
    events = []
    for i, (_, r) in enumerate(rows.iterrows()):
        wait = (times[i] - times[i - 1]).total_seconds() if i else None
        events.append({"activity": str(r[act]), "at": str(r[ts])[:16], "wait_before": human(wait) if wait is not None else None,
                       "resource": (str(r[res]) if res in rows.columns and pd.notna(r[res]) else None)})
    total = (times[-1] - times[0]).total_seconds() if len(times) > 1 else 0.0
    data = {"case_id": cid, "events": len(events), "duration_seconds": total, "duration": human(total),
            "steps": events[:40]}
    notes = [f"steps lists 40 of {len(events)} events."] if len(events) > 40 else []
    render = R.path(f"Case {cid} · {len(events)} events · {human(total)}",
                    [{"activity": e["activity"], "wait": e["wait_before"], "at": e["at"]} for e in events])
    href = S.case_href(ctx.log_id, cid)
    from app.mcp.server import _data_warning, _flag_names

    warn = _data_warning(_flag_names({e["activity"] for e in events}))
    env = _envelope(f"Case {cid}: {len(events)} events over {human(total)}.", data, render=render,
                    sources=[{"label": f"Case {cid}", "href": href}], notes=notes, case_links={cid: href}, ctx=ctx)
    if warn and not ctx.data_warning:
        env["llm"] = env["llm"][:-1] + f', "data_warning": {json.dumps(warn)}}}'
    return env


def _bucket(span_days: float, asked: str) -> str:
    if asked in ("day", "week", "month"):
        return asked
    return "day" if span_days <= 45 else "week" if span_days <= 300 else "month"


def _trend(ctx: ToolContext, args: dict) -> dict:
    case, _act, ts, _res = _cols()
    df, pf, scope = _filtered(ctx, args.get("filters"))
    metric = str(args.get("metric") or "cases_started")
    if metric not in ("cases_started", "cases_completed", "events", "median_case_duration"):
        raise ToolFailure("metric must be cases_started, cases_completed, events or median_case_duration")
    t = _case_table(ctx, df)
    span = (df[ts].max() - df[ts].min()).total_seconds() / 86400 if len(df) else 0
    unit = _bucket(span, str(args.get("interval") or "auto"))
    freq = {"day": "D", "week": "W", "month": "M"}[unit]

    def per(s: pd.Series) -> pd.PeriodIndex:
        s = s.dt.tz_convert(None) if getattr(s.dt, "tz", None) is not None else s
        return s.dt.to_period(freq)

    if metric == "cases_started":
        series = per(t["start"]).value_counts().sort_index()
    elif metric == "cases_completed":
        series = per(t["end"]).value_counts().sort_index()
    elif metric == "events":
        series = per(df[ts]).value_counts().sort_index()
    else:
        series = t.groupby(per(t["end"]))["duration"].median().sort_index()
    if len(series):
        full = pd.period_range(series.index.min(), series.index.max(), freq=freq)
        series = series.reindex(full, fill_value=0 if metric != "median_case_duration" else None)
    notes = []
    if len(series) > R.MAX_POINTS:
        notes.append(f"Showing the last {R.MAX_POINTS} of {len(series)} {unit}s.")
        series = series.iloc[-R.MAX_POINTS:]
    is_dur = metric == "median_case_duration"
    def _val(v: Any) -> float | int | None:
        f = _num(v)
        return None if f is None else (f if is_dur else int(round(f)))

    points = [{"period": str(p), "value": _val(v)} for p, v in series.items()]
    vals = [p["value"] for p in points if p["value"] is not None]
    label = {"cases_started": "Cases started", "cases_completed": "Cases completed", "events": "Events",
             "median_case_duration": "Median case duration"}[metric]
    stats: dict[str, Any] = {}
    if vals:
        hi = max(points, key=lambda p: p["value"] if p["value"] is not None else -1)
        lo = min((p for p in points if p["value"] is not None), key=lambda p: p["value"])
        stats = {"peak": {"period": hi["period"], "value": human(hi["value"]) if is_dur else hi["value"]},
                 "lowest": {"period": lo["period"], "value": human(lo["value"]) if is_dur else lo["value"]},
                 "first": {"period": points[0]["period"], "value": human(points[0]["value"]) if is_dur else points[0]["value"]},
                 "last": {"period": points[-1]["period"], "value": human(points[-1]["value"]) if is_dur else points[-1]["value"]}}
        half = len(vals) // 2
        if half >= 2:
            a, b = sum(vals[:half]) / half, sum(vals[half:]) / (len(vals) - half)
            stats["second_half_vs_first_half_pct"] = round(100.0 * (b - a) / a, 1) if a else None
    if len(points) >= 2 and points[0]["value"] is not None and len(t):
        notes.append("The first and last periods may be partial because the log starts and ends inside them.")
    llm_points = points if len(points) <= 24 else points[-24:]
    data = {"metric": metric, "interval": unit, "periods": len(points), **stats,
            "series": [[p["period"], human(p["value"]) if is_dur else p["value"]] for p in llm_points]}
    if len(points) > 24:
        notes.append(f"series shows the last 24 of {len(points)} {unit}s; peak and lowest cover all of them.")
    render = R.chart("line", f"{label} per {unit}", points, "period", "value",
                     unit="seconds" if is_dur else "count", y_label=label)
    summary = (f"{label} per {unit} over {len(points)} {unit}s; peak {stats['peak']['value']} in {stats['peak']['period']}."
               if stats else f"No {label.lower()} to plot.")
    return _envelope(summary, data, render=render, sources=[S.source("health", ctx.log_id, "Process health")],
                     notes=notes, scope=scope, ctx=ctx)


def _segment_stats(ctx: ToolContext, df: pd.DataFrame) -> dict:
    case, act, _ts, _res = _cols()
    t = _case_table(ctx, df)
    rep = (df.groupby([case, act]).size() > 1).groupby(level=0).any()
    return {"cases": int(len(t)), "median_duration_seconds": _num(t["duration"].median()),
            "median_duration": human(t["duration"].median()), "average_duration": human(t["duration"].mean()),
            "cases_with_repeat_pct": round(100.0 * float(rep.mean()), 1) if len(rep) else None,
            "avg_events_per_case": round(float(t["events"].mean()), 1) if len(t) else None}


def _compare(ctx: ToolContext, args: dict) -> dict:
    case = _cols()[0]
    a_df, a_pf, a_scope = _filtered(ctx, args.get("segment"))
    if a_pf is None:
        raise ToolFailure("segment needs at least one filter, for example activities_include.")
    other = args.get("compare_to")
    if other in (None, "", "rest", {}):
        ids = set(a_df[case].unique())
        b_df = ctx.df[~ctx.df[case].isin(ids)]
        b_pf = None
        b_label = str(args.get("label_b") or "All other cases")
        if b_df.empty:
            raise ToolFailure("Every case is in the segment, so there is nothing to compare it with.")
    else:
        b_df, b_pf, _ = _filtered(ctx, other)
        b_label = str(args.get("label_b") or "Segment B")
    a_label = str(args.get("label_a") or "Segment")
    a, b = _segment_stats(ctx, a_df), _segment_stats(ctx, b_df)
    diff = None
    if a["median_duration_seconds"] and b["median_duration_seconds"]:
        diff = round(100.0 * (a["median_duration_seconds"] - b["median_duration_seconds"]) / b["median_duration_seconds"], 1)
    data = {"a": {"label": a_label, "filters": a_scope["filters"] if a_scope else None, **a},
            "b": {"label": b_label, **b}, "median_duration_a_vs_b_pct": diff}
    rows = [{"segment": a_label[:40], "median": a["median_duration_seconds"]},
            {"segment": b_label[:40], "median": b["median_duration_seconds"]}]
    render = R.chart("bar", "Median case duration", rows, "segment", "median", unit="seconds",
                     y_label="Median case duration", horizontal=True)
    summary = (f"{a_label}: {a['cases']} cases, median {a['median_duration']}. "
               f"{b_label}: {b['cases']} cases, median {b['median_duration']}.")
    sources = [S.source("process", ctx.log_id, f"Map: {a_label}"[:60], filters=_process_filters_query(a_pf))]
    if b_pf is not None:
        sources.append(S.source("process", ctx.log_id, f"Map: {b_label}"[:60], filters=_process_filters_query(b_pf)))
    return _envelope(summary, data, render=render, sources=sources, ctx=ctx)


async def _improvements(ctx: ToolContext, args: dict) -> dict:
    from app.api.blueprint import blueprint_for_df

    top_n = max(1, min(int(args.get("top_n") or 3), 5))
    result = await blueprint_for_df(ctx.log_id, ctx.df, ctx.user)
    items = []
    sources = []
    for it in (result.get("items") or [])[:top_n]:
        ev = it.get("evidence") or {}
        items.append({
            "rank": it.get("rank"), "title": it.get("title"), "kind": it.get("type"),
            "why": str(it.get("why") or "")[:260], "cases_affected": it.get("cases_affected"),
            "case_share_pct": round(100.0 * float(it.get("case_share") or 0), 1),
            "hours_per_year": _num(it.get("hours_per_year")), "hours_kind": it.get("hours_kind"),
            "saving_per_year": _num(it.get("saving_per_year")), "effort": it.get("effort"),
        })
        route = str(ev.get("route") or "")
        kind = next((k for k, (tpl, _q) in S.ROUTES.items() if route == tpl.format(id=ctx.log_id)), None)
        if kind:
            try:
                sources.append(S.source(kind, ctx.log_id, str(ev.get("label") or kind)[:40] + (
                    f": {it.get('activity')}" if it.get("activity") else ""),
                    subject=it.get("activity") or None, **(ev.get("query") or {})))
            except ValueError:
                pass
    span = result.get("span") or {}
    data = {"items": items, "span_days": span.get("days"),
            "money": "hours only, no cost rate set" if not (result.get("rates") or {}).get("configured") else "priced"}
    notes = ["hours_per_year: case hours (waiting) or staff hours (work) a year, scaled from the log's span, "
             "with Blueprint's default reduction factors."]
    visits = result.get("return_visits") or []
    if visits:
        data["time_between_visits_left_out"] = [
            {"from": v.get("source_activity"), "to": v.get("activity"), "cases": v.get("cases_affected")}
            for v in visits[:5]
        ]
        notes.append(str(result.get("return_visit_note") or "")
                     + " Blueprint leaves these out of the ranking. Don't present them as savings.")
    endings = result.get("case_endings") or []
    if endings:
        data["time_until_case_ends_left_out"] = {
            "label": result.get("case_ending_label"),
            "waits": [
                {"from": v.get("source_activity"), "to": v.get("activity"), "cases": v.get("cases_affected"),
                 "hours_per_year": v.get("hours_per_year")}
                for v in endings[:5]
            ],
        }
        notes.append(str(result.get("case_ending_note") or "")
                     + " Blueprint leaves these out of the ranking and the headline. Name them with their label "
                     "and don't present them as savings.")
    rows = [{"item": f"{i['rank']}. {str(i['title'])[:48]}", "hours": i["hours_per_year"]} for i in items]
    render = R.chart("bar", "What to fix first, hours a year", rows, "item", "hours", unit="count",
                     y_label="Hours a year", horizontal=True)
    sources.insert(0, S.source("process", ctx.log_id, "Blueprint", tab="analysis", analysis="blueprint"))
    summary = (f"Top item: {items[0]['title']} (~{items[0]['hours_per_year']:,.0f} hours a year)."
               if items and items[0]["hours_per_year"] is not None else "Blueprint found nothing to rank.")
    return _envelope(summary, data, render=render, sources=sources, notes=notes, ctx=ctx)


def _at_risk(ctx: ToolContext, args: dict) -> dict:
    from app.services import blueprint as bp

    kinds = [k for k, _ in bp.trained_outcome_models(ctx.log_id)]
    src = [S.source("cases_at_risk", ctx.log_id, "Cases at risk")]
    if not kinds:
        return _envelope(
            "No SLA risk model is trained for this log, so open cases can't be scored here.",
            {"model_trained": False,
             "how_to_get_it": "Open the Cases at risk page, set the SLA and train the model there."},
            sources=src, ctx=ctx)
    r = bp.cases_at_risk(ctx.df, ctx.log_id, kinds)
    if not r:
        return _envelope("The saved risk model does not match this log's current data.", {"model_trained": False},
                         sources=src, ctx=ctx)
    data = {"model_trained": True, "sla": human(r.get("sla_seconds")), "open_cases": r.get("open_cases"),
            "at_risk": r.get("at_risk"), "as_of": r.get("as_of"),
            "note": "Case ids and probabilities are on the Cases at risk page."}
    render = R.kpis("Cases at risk", [{"label": "Open cases", "value": str(r.get("open_cases"))},
                                      {"label": "At risk (50%+)", "value": str(r.get("at_risk"))},
                                      {"label": "SLA", "value": human(r.get("sla_seconds")) or "n/a"}])
    return _envelope(f"{r.get('at_risk')} of {r.get('open_cases')} open cases are at risk of breaching {human(r.get('sla_seconds'))}.",
                     data, render=render, sources=src, ctx=ctx)


def _propose_filters(ctx: ToolContext, args: dict) -> dict:
    """Validate chips the model proposed and hand them to the panel, which
    shows an Apply button. Nothing changes until the user clicks."""
    _case, act, _ts, res = _cols()
    known = [str(a) for a in ctx.df[act].dropna().unique()]
    lower = {a.lower(): a for a in known}
    validated, problems = [], []
    for raw in (args.get("chips") or [])[:10]:
        if not isinstance(raw, dict):
            continue
        ctype = str(raw.get("type") or "").strip()
        label = str(raw.get("label") or "").strip()[:60]
        payload: dict[str, Any] = {}
        if ctype in ("activity", "activity_exclude"):
            name = str(raw.get("activity") or "").strip()
            match = name if name in known else lower.get(name.lower())
            if not match:
                close = [a for a in known if name.lower() in a.lower() or a.lower() in name.lower()][:3]
                problems.append(f"no activity {name!r}" + (f", close: {close}" if close else ""))
                continue
            payload["activity"] = match
            label = label or (f"Has {match}" if ctype == "activity" else f"Without {match}")
        elif ctype == "duration_range":
            mn, mx = _num(raw.get("min_seconds")), _num(raw.get("max_seconds"))
            if mn is None and mx is None:
                problems.append("duration_range needs min_seconds or max_seconds")
                continue
            if mn is not None:
                payload["min_seconds"] = mn
            if mx is not None:
                payload["max_seconds"] = mx
            label = label or " to ".join(x for x in (human(mn), human(mx)) if x)
        elif ctype == "resource":
            name = str(raw.get("resource") or "").strip()
            if res in ctx.df.columns and name not in set(ctx.df[res].astype(str).unique()):
                problems.append(f"no resource {name!r}")
                continue
            payload["resource"] = name
        else:
            problems.append(f"unknown chip type {ctype!r}")
            continue
        validated.append({"type": ctype, "label": label or ctype, "payload": payload})
    render = {"type": "filter_proposal", "title": "Proposed filters", "chips": validated}
    summary = (f"{len(validated)} filter(s) proposed; the user applies them with one click."
               if validated else "No valid filter could be built.")
    if problems:
        summary += " Skipped: " + "; ".join(problems)
    return _envelope(summary, {"chips": validated}, render=render if validated else None, ctx=ctx)


# ── Catalogue ────────────────────────────────────────────────────────


def _fn(name: str, description: str, properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties or {}, "required": required or []}}}


def _schemas() -> list[dict]:
    f = {**_filters_schema()}
    top = {"type": "integer", "minimum": 1, "maximum": 10, "description": "How many rows (default 5)."}
    return [
        _fn("get_overview", "Headline facts: cases, events, activities, median and average case duration, date "
            "range, start and end steps, and for each activity how many events and cases have it (use this for "
            "'how many cases do X' questions). Optional filters.", {"filters": f}),
        _fn("show_variants", "Most common paths through the process: cases and share per variant, steps, average "
            "duration. Shows a bar chart.", {"top_n": top, "filters": f}),
        _fn("show_waits", "Where cases wait: steps ranked by the average time from the previous event to the step, "
            "plus the slowest handovers between two steps. Use for slow, bottleneck, delay or waiting questions. "
            "Shows a bar chart.", {"top_n": top, "filters": f}),
        _fn("show_rework", "Rework: share of cases that repeat a step, and which steps are repeated most. Shows a bar "
            "chart.", {"top_n": top, "filters": f}),
        _fn("check_conformance", "How well cases follow the process model: fitness, conformant cases and the most "
            "frequent deviations."),
        _fn("list_cases", "List cases with their duration, events and last step, sorted slowest, fastest, most "
            "recent or most events. Shows a table with links to each case.", {
                "sort": {"type": "string", "enum": ["slowest", "fastest", "recent", "most_events"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10}, "filters": f}),
        _fn("get_case", "One case step by step: activities in order, timestamps, wait before each step, total "
            "duration.", {"case_id": {"type": "string"}}, ["case_id"]),
        _fn("show_trend", "A metric over time as a line chart: cases started, cases completed, events, or median "
            "case duration per day, week or month, with peak and lowest periods.", {
                "metric": {"type": "string", "enum": ["cases_started", "cases_completed", "events", "median_case_duration"]},
                "interval": {"type": "string", "enum": ["auto", "day", "week", "month"]}, "filters": f}),
        _fn("compare_segments", "Compare a group of cases (segment, given as filters) with the rest of the log or "
            "with a second group: cases, median and average duration, share with rework.", {
                "segment": f, "compare_to": {"description": "'rest' (default) or a second filters object."},
                "label_a": {"type": "string", "description": "Short name for the segment, e.g. 'With IV Antibiotics'."},
                "label_b": {"type": "string"}}, ["segment"]),
        _fn("top_improvements", "What to fix first (Blueprint): improvement items ranked by hours a year they could "
            "save, with why, cases affected and effort.", {"top_n": {"type": "integer", "minimum": 1, "maximum": 5}}),
        _fn("cases_at_risk", "Open cases at risk of breaching the SLA, if a risk model has been trained for this log. "
            "Says so when no model exists."),
        _fn("propose_filters", "Propose filters the user can apply to the page with one click, for 'show me only "
            "cases that ...' requests.", {"chips": {"type": "array", "items": {"type": "object", "properties": {
                "type": {"type": "string", "enum": ["activity", "activity_exclude", "duration_range", "resource"]},
                "label": {"type": "string"}, "activity": {"type": "string"},
                "min_seconds": {"type": "number"}, "max_seconds": {"type": "number"}, "resource": {"type": "string"}},
                "required": ["type"]}}}, ["chips"]),
    ]


_RUNNERS: dict[str, Callable] = {
    "get_overview": _overview,
    "show_variants": _variants,
    "show_waits": _waits,
    "show_rework": _rework,
    "check_conformance": _conformance,
    "list_cases": _list_cases,
    "get_case": _get_case,
    "show_trend": _trend,
    "compare_segments": _compare,
    "top_improvements": _improvements,
    "cases_at_risk": _at_risk,
    "propose_filters": _propose_filters,
}

# Plain words for the panel while a tool runs.
TOOL_LABELS: dict[str, str] = {
    "get_overview": "Reading the log overview",
    "show_variants": "Counting process variants",
    "show_waits": "Checking waiting times",
    "show_rework": "Looking for rework",
    "check_conformance": "Checking conformance to the model",
    "list_cases": "Finding cases",
    "get_case": "Opening the case",
    "show_trend": "Building the trend over time",
    "compare_segments": "Comparing the two groups",
    "top_improvements": "Ranking what to fix first",
    "cases_at_risk": "Checking cases at risk",
    "propose_filters": "Preparing filters",
}


def tool_schemas() -> list[dict]:
    return _schemas()


async def run_tool(name: str, args: dict, ctx: ToolContext) -> dict:
    """Run one tool; failures come back as a readable ``error`` the model can act on."""
    runner = _RUNNERS.get(name)
    if runner is None:
        msg = f"There is no tool {name!r}. Available: {', '.join(_RUNNERS)}."
        return {"summary": msg, "error": msg, "llm": json.dumps({"error": msg}), "render": None, "data": None,
                "sources": [], "case_links": {}}
    try:
        if asyncio.iscoroutinefunction(runner):
            return await runner(ctx, args or {})
        return await asyncio.to_thread(runner, ctx, args or {})
    except ToolFailure as e:
        msg = str(e)
    except Exception as e:  # noqa: BLE001
        logger.warning("chat tool %s failed: %s", name, e, exc_info=True)
        msg = f"{name} could not run on this log ({type(e).__name__}). Answer without it and say what is missing."
    return {"summary": msg, "error": msg, "llm": json.dumps({"error": msg}), "render": None, "data": None,
            "sources": [], "case_links": {}}


# Kept for callers that import the old names.
CHAT_TOOL_SCHEMAS = _schemas  # noqa: N816


def _fmt_duration(seconds: float | None) -> str:
    """Short duration for prompt context ('4.2d'). Used by ``ai._build_log_context``."""
    if seconds is None:
        return "n/a"
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds / 60:.1f}m"
    if seconds < 86400:
        return f"{seconds / 3600:.1f}h"
    return f"{seconds / 86400:.1f}d"




# ── All-logs (workspace) mode ────────────────────────────────────────
#
# Opened outside a log, the chat answers across every log the user can
# see. Workspace tools compare logs with the Overview page's numbers
# (GET /overview/metrics), and every per-log tool takes an event_log_id so
# the agent can drill into one log. Only logs in ``WorkspaceContext.logs``
# (built with the Overview's visibility rule) can be opened, and each is
# loaded through the same access-checked loader as the REST API.


@dataclass
class WorkspaceContext:
    user: Any
    db: Any
    logs: list[dict]  # {id, name, project, log_type, cases, events}
    _per_log: dict = field(default_factory=dict)
    _metrics: dict | None = None


async def visible_logs(db: Any, user: Any) -> list[dict]:
    """Ready, non-hidden logs in the projects ``user`` can see, newest first."""
    from sqlalchemy import select

    from app.api.overview import _visible_project_filter
    from app.models.event_log import EventLog, EventLogStatus
    from app.models.project import Project

    pf = _visible_project_filter(user)
    q = select(Project)
    if pf is not None:
        q = q.where(pf)
    projects = {p.id: p for p in (await db.execute(q)).scalars().all()}
    if not projects:
        return []
    rows = (await db.execute(select(EventLog).where(EventLog.project_id.in_(list(projects))))).scalars().all()
    out = []
    for lg in sorted(rows, key=lambda r: str(r.created_at or ""), reverse=True):
        if lg.status != EventLogStatus.ready or getattr(lg, "hidden", False):
            continue
        out.append({"id": str(lg.id), "name": lg.name, "project": projects[lg.project_id].name,
                    "project_id": str(lg.project_id), "log_type": lg.log_type or "standard",
                    "cases": lg.total_cases, "events": lg.total_events})
    return out


def _resolve_log(ws: WorkspaceContext, raw: Any) -> dict:
    want = str(raw or "").strip()
    if not want:
        raise ToolFailure("event_log_id is required: use an id from the log list.")
    for lg in ws.logs:
        if lg["id"] == want:
            return lg
    sq = _mcp()._squash(want)
    named = [lg for lg in ws.logs if sq and (sq == _mcp()._squash(lg["name"]) or sq in _mcp()._squash(lg["name"]))]
    if len(named) == 1:
        return named[0]
    names = [f"{lg['name']} ({lg['id']})" for lg in ws.logs[:12]]
    raise ToolFailure(f"No log {want!r} is visible to this user. Visible logs: {names}")


async def _log_ctx(ws: WorkspaceContext, lg: dict) -> ToolContext:
    from app.api._mining_deps import _load_event_log_and_df
    from app.mcp.server import _data_warning, _flag_names

    if lg["id"] in ws._per_log:
        return ws._per_log[lg["id"]]
    if lg["log_type"] != "standard":
        raise ToolFailure(f"{lg['name']} is an object-centric log; open it in the app to analyse it.")
    event_log, df = await _load_event_log_and_df(UUID(lg["id"]), ws.db, ws.user)
    act = _cols()[1]
    warning = _data_warning(_flag_names(df[act].dropna().unique())) if len(df) else None
    ctx = ToolContext(log_id=UUID(lg["id"]), df=df, file_path=event_log.file_path, user=ws.user, data_warning=warning)
    ws._per_log[lg["id"]] = ctx
    return ctx


async def _metrics(ws: WorkspaceContext) -> dict:
    if ws._metrics is None:
        from app.api.overview import get_overview_metrics

        # Each log against its own target, like the Overview's default.
        ws._metrics = await get_overview_metrics(sla_days=None, log_sla=None, db=ws.db, current_user=ws.user)
    return ws._metrics


_COMPARE = {
    # metric: (entry key, label, unit, scale, higher is worse, evidence kind)
    "median_case_duration": ("median_cycle_time_s", "Median case duration", "seconds", 1, True, "process"),
    "rework": ("rework_rate", "Cases with rework", "percent", 100, True, "rework"),
    "sla_breach": ("sla_breach_rate", "Cases over the log's target", "percent", 100, True, "health"),
    "cases": ("cases", "Cases", "count", 1, False, "process"),
    "health": ("health_score", "Health score", "count", 1, False, "health"),
}


async def _compare_logs(ws: WorkspaceContext, args: dict) -> dict:
    metric = str(args.get("metric") or "median_case_duration")
    if metric not in _COMPARE:
        raise ToolFailure(f"metric must be one of {list(_COMPARE)}")
    key, label, unit, scale, worse_high, kind = _COMPARE[metric]
    m = await _metrics(ws)
    entries = [e for e in m.get("logs") or [] if e.get(key) is not None]
    entries.sort(key=lambda e: -(e[key] or 0))
    rows, llm_rows, links, sources = [], [], {}, []
    for e in entries[:12]:
        v = float(e[key]) * scale
        name = f"{e['name']}"
        rows.append({"log": name, "value": v})
        links[name] = S.href(kind, e["event_log_id"])
        llm_rows.append({
            "event_log_id": e["event_log_id"], "log": e["name"], "project": e.get("project_name"),
            "cases": e.get("cases"), "median_case_duration": human(e.get("median_cycle_time_s")),
            "rework_pct": round(100 * e["rework_rate"], 1) if e.get("rework_rate") is not None else None,
            "sla_breach_pct": round(100 * e["sla_breach_rate"], 1) if e.get("sla_breach_rate") is not None else None,
            "sla_target": e.get("sla_label"),
            "health_score": e.get("health_score"), "health_band": e.get("health_band"),
        })
    for e in entries[:12]:
        sources.append(S.source(kind, e["event_log_id"], f"{e['name']}"[:40], subject=e["name"]))
    skipped = [f"{s.get('name')}: {s.get('reason')}" for s in (m.get("skipped") or [])][:8]
    notes = ["Logs are sorted by the metric, highest first. Health score is 0-100, higher is better.",
             "Each log's SLA target is in sla_target. Unless the user set one, it comes from the log's own "
             "typical duration, so say so when you quote a breach share."]
    if skipped:
        notes.append("Not measured (object-centric, failed or beyond the 25 newest): " + "; ".join(skipped))
    render = R.chart("bar", f"{label} by log", rows, "log", "value", unit=unit, y_label=label, horizontal=True, links=links)
    top = llm_rows[0] if llm_rows else None
    summary = (f"{len(llm_rows)} logs compared on {label.lower()}; highest is {top['log']}." if top else "No log could be measured.")
    return _envelope(summary, {"metric": metric, "logs": llm_rows}, render=render, sources=sources, notes=notes)


async def _fix_first_across(ws: WorkspaceContext, args: dict) -> dict:
    from app.api.blueprint import blueprint_for_df

    items, sources, skipped = [], [], []
    for lg in [x for x in ws.logs if x["log_type"] == "standard"][:8]:
        try:
            ctx = await _log_ctx(ws, lg)
            res = await blueprint_for_df(ctx.log_id, ctx.df, ws.user)
        except Exception as e:  # noqa: BLE001 - one log must not sink the list
            skipped.append(f"{lg['name']}: {str(e)[:80]}")
            continue
        for it in (res.get("items") or [])[:2]:
            items.append({"event_log_id": lg["id"], "log": lg["name"], "title": it.get("title"),
                          "hours_per_year": _num(it.get("hours_per_year")), "hours_kind": it.get("hours_kind"),
                          "cases_affected": it.get("cases_affected"), "effort": it.get("effort")})
    items.sort(key=lambda i: -(i["hours_per_year"] or 0))
    items = items[: max(1, min(int(args.get("top_n") or 5), 8))]
    for i in items:
        sources.append(S.source("process", i["event_log_id"], f"Blueprint: {i['log']}"[:50], subject=i["log"],
                                tab="analysis", analysis="blueprint"))
    rows = [{"item": f"{i['log'][:18]} · {str(i['title'])[:40]}", "hours": i["hours_per_year"]} for i in items]
    render = R.chart("bar", "What to fix first across logs, hours a year", rows, "item", "hours", unit="count",
                     y_label="Hours a year", horizontal=True)
    notes = ["Hours a year from each log's Blueprint with default factors; case hours (waiting) and staff hours "
             "(work) are different kinds, so compare within a kind."]
    if skipped:
        notes.append("Skipped: " + "; ".join(skipped))
    summary = (f"Top item: {items[0]['title']} in {items[0]['log']}." if items else "No Blueprint items found.")
    return _envelope(summary, {"items": items}, render=render, sources=sources, notes=notes)


_WS_RUNNERS = {"compare_logs": _compare_logs, "fix_first_across_logs": _fix_first_across}
TOOL_LABELS.update({"compare_logs": "Comparing your logs", "fix_first_across_logs": "Ranking fixes across logs"})

_LOG_ID_PROP = {"type": "string", "description": "id of the log from the log list (a log name also works)."}


def workspace_tool_schemas() -> list[dict]:
    out = [
        _fn("compare_logs", "Compare all logs the user can see on one metric (from the Overview page): median case "
            "duration, rework, share over a 7 day SLA, cases or health score. Shows a bar chart. Use for 'which "
            "process is slowest / has most rework' questions.",
            {"metric": {"type": "string", "enum": list(_COMPARE)}}),
        _fn("fix_first_across_logs", "What to fix first across processes: the top Blueprint items of each log, "
            "ranked by hours a year.", {"top_n": {"type": "integer", "minimum": 1, "maximum": 8}}),
    ]
    for s in _schemas():
        s = json.loads(json.dumps(s))
        fn = s["function"]
        if fn["name"] == "propose_filters":
            continue  # filters apply to a page, and no log page is open
        fn["description"] = "For one log (event_log_id). " + fn["description"]
        fn["parameters"]["properties"] = {"event_log_id": _LOG_ID_PROP, **fn["parameters"]["properties"]}
        fn["parameters"]["required"] = ["event_log_id", *fn["parameters"].get("required", [])]
        out.append(s)
    return out


async def run_workspace_tool(name: str, args: dict, ws: WorkspaceContext) -> dict:
    args = dict(args or {})
    try:
        if name in _WS_RUNNERS:
            return await _WS_RUNNERS[name](ws, args)
        if name not in _RUNNERS or name == "propose_filters":
            raise ToolFailure(f"There is no tool {name!r} in all-logs mode.")
        lg = _resolve_log(ws, args.pop("event_log_id", None))
        ctx = await _log_ctx(ws, lg)
    except ToolFailure as e:
        msg = str(e)
        return {"summary": msg, "error": msg, "llm": json.dumps({"error": msg}), "render": None, "data": None,
                "sources": [], "case_links": {}}
    except Exception as e:  # noqa: BLE001
        logger.warning("workspace chat tool %s failed: %s", name, e, exc_info=True)
        msg = f"{name} could not run ({type(e).__name__}). Answer without it and say what is missing."
        return {"summary": msg, "error": msg, "llm": json.dumps({"error": msg}), "render": None, "data": None,
                "sources": [], "case_links": {}}
    out = await run_tool(name, args, ctx)
    if not out.get("error"):
        out["summary"] = f"[{lg['name']}] {out['summary']}"
        out["llm"] = json.dumps({"log": lg["name"], "event_log_id": lg["id"]})[:-1] + ", " + out["llm"][1:]
        if out.get("render") and out["render"].get("title"):
            out["render"]["title"] = f"{lg['name']}: {out['render']['title']}"[:90]
    return out


def workspace_context_text(ws: WorkspaceContext) -> str:
    lines = [f"The user is in all-logs mode and can see {len(ws.logs)} event logs:"]
    for lg in ws.logs[:40]:
        kind = "" if lg["log_type"] == "standard" else " (object-centric, per-log tools don't apply)"
        lines.append(f"- {lg['name']} | project {lg['project']} | id {lg['id']} | "
                     f"{lg['cases'] or 0:,} cases, {lg['events'] or 0:,} events{kind}")
    if len(ws.logs) > 40:
        lines.append(f"({len(ws.logs) - 40} more logs not listed.)")
    return "\n".join(lines)


__all__ = ["TOOL_LABELS", "ToolContext", "WorkspaceContext", "human", "run_tool", "run_workspace_tool",
           "tool_schemas", "visible_logs", "workspace_context_text", "workspace_tool_schemas"]
