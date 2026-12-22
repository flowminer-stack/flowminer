"""The agent that looks through a source and suggests an event log.

It can only read, and only through the tools below: it names tables and
columns from the source's own list and never writes a query. A suggestion
counts once it was tried on real cases, so what the user sees always works.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable

import pandas as pd
from pydantic import ValidationError

from app.services.ai import llm
from app.services.ai.prompt_safety import with_data_rule, wrap_log_data
from app.services.process_finder.hints import find_hints
from app.services.process_finder.plan import Evidence, Plan, Proposal, split_ref
from app.services.process_finder.source import LIST_IDS, Source, ids_in, rows_with
from app.services.process_finder.trial import try_plan
from app.services.infra.id_lists import LIST_SEP, readable

MAX_TURNS = 40
MAX_RESULT_CHARS = 14_000
TOOL_SECONDS = 180
# Writing down a plan of several tables takes a model longer than a chat answer.
ANSWER_SECONDS = 240
# After this long the model is told to finish, and later its last working plan
# is used.
HURRY_AFTER = 150
STOP_AFTER = 270
_TABLES_SHOWN = 80
_LINK_SAMPLE = 100

_PERSONAL_NAME = re.compile(
    r"e_?mail|phone|mobile|fax|first_?name|last_?name|full_?name|sur_?name|birth|ssn|passport|iban|"
    r"street|address|password|secret|token|salary|credit_?card", re.I)
_PERSONAL_VALUE = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)
HIDDEN = "(hidden)"
_WORD = re.compile(r"[^\W\d_]{4,}")

SYSTEM = with_data_rule("""\
You turn the tables of a business system into an event log for process mining. The person you work for \
connected the system and clicked one button. They may not know the tables, so find out yourself.

An event log has a case id (which order, ticket, claim), a step name and a time. One case should be one thing \
that goes through the process from start to end.

How to work:
1. List the tables. Search by word if there are many. Skip master data, settings and logs of the system itself.
2. Describe the tables that look like they hold steps: history or status-change tables, documents with dates, \
line items. A table can hold steps as rows (a history: use name_column) or as date columns (created_at, \
shipped_at: one event each with a fixed name).
3. Pick the case. Prefer the thing the business follows from start to end. Its id has to be reachable from every \
table you use, directly or through joins. Check links with check_link before you rely on them.
4. Read the values of a step column with column_values. Codes need labels; look for a table that explains them. \
If none does, keep the codes and ask in a question. Do not keep searching.
5. Call try_plan. Read the example cases like a person would: does the order make sense, is something missing, \
does one step appear where it should not? Fix it and try again.
6. The answer of try_plan has hints: tables with the same cases that you don't use, and tables that explain codes. \
Look at each one. Use it, or have a reason not to.
7. Call submit when it is right.

Rules for a good log:
- Use every table that adds real steps of the process, not only the first one that works.
- In a history of field changes, keep only the field that is the status, with where_column and where_values.
- Leave out dates that are plans or deadlines, and technical dates such as updated_at or imported_at.
- Step names are short and start with a verb: "Approve order". Use the language of the data's readable names.
- When a table explains the codes, join it and use its readable column as name_column. Otherwise use labels.
- When no table explains a code, you may name it only from evidence in its rows: a reason, a place, a document that \
the other codes of that table mostly don't have. Read such rows with find_rows. Put the code in guessed with that column \
and value. It is checked against the data, and a name without such evidence is removed. The person sees the names as \
guesses. The name of the table and the order of the codes are not evidence. Leave the other codes as they are and ask \
what they mean. A wrong name is worse than a code.
- What the person says about their company tells you which process matters, what one case is and which words they use. \
It does not change what is in the data. If the two disagree, follow the data and say so in the summary.
- Write for the person, not for a database administrator. No jargon in name, summary, why and questions.
- Ask at most three questions, only where the answer would change the log. Suggest the best log anyway. Every option \
is a button, so it must be something you can do right away without more input.
- If codes stay unexplained, say so in the summary. The person can rename steps on the page.
- List other processes you noticed in other_processes. Do not build them.
""")

_COL = {"type": "string"}
TOOLS = [
    {"name": "list_tables", "description": "Tables of the source with row counts and links. With search, only those "
     "whose table or column names contain one of the words.",
     "input_schema": {"type": "object", "properties": {"search": {"type": "string"}}}},
    {"name": "describe_table", "description": "Columns of one table with type, how full they are, how many different "
     "values the sample has, and examples. A column of id lists also shows as one column per kind of id.",
     "input_schema": {"type": "object", "properties": {"table": _COL}, "required": ["table"]}},
    {"name": "column_values", "description": "The most common values of a column in the sample.",
     "input_schema": {"type": "object", "properties": {"table": _COL, "column": _COL}, "required": ["table", "column"]}},
    {"name": "find_rows", "description": "A few rows where a column has a value. Use it to read what a code means or to "
     "follow one case through a table.",
     "input_schema": {"type": "object", "properties": {"table": _COL, "column": _COL, "value": {"type": "string"}},
                      "required": ["table", "column", "value"]}},
    {"name": "check_link", "description": "How many ids of table.column exist in other_table.other_column, checked in "
     "the source.",
     "input_schema": {"type": "object", "properties": {"table": _COL, "column": _COL, "other_table": _COL,
                      "other_column": _COL}, "required": ["table", "column", "other_table", "other_column"]}},
    {"name": "try_plan", "description": "Build the log for a few real cases and see the result.",
     "input_schema": {"type": "object", "properties": {"plan": Plan.model_json_schema()}, "required": ["plan"]}},
    {"name": "submit", "description": "Show the plan to the user. It is tried once more first.",
     "input_schema": Proposal.model_json_schema()},
]


class Cancelled(Exception):
    pass


class OutOfTime(Exception):
    pass


class DiscoveryFailed(Exception):
    """The message is for the user."""


def _is_personal(name: str) -> bool:
    return bool(_PERSONAL_NAME.search(str(name)))


def _show(value, name: str) -> str | None:
    if value is None or pd.isna(value):
        return None
    if _is_personal(name) or _PERSONAL_VALUE.search(str(value)):
        return HIDDEN
    text = str(value).replace(LIST_SEP, ", ")
    return text if len(text) <= 80 else text[:77] + "..."


class Toolbox:
    """The tools, for one source. ``share_values`` off keeps every value of
    the source out of the answers: only names, types and counts are left."""

    def __init__(self, source: Source, *, share_values: bool = True,
                 on_step: Callable[[str], Awaitable[None]] | None = None):
        self.source, self.share_values = source, share_values
        self._on_step = on_step
        self.tried: tuple[Plan, dict] | None = None
        self.result: tuple[Proposal, dict] | None = None
        self._sent_back = False
        self._saw_all = False
        self._read: set[str] = set()  # every value the model was shown
        self._by_code: dict[tuple[str, str], pd.DataFrame] = {}
        # Names the person gave: in a request, or left in the plan as they are.
        self.said = ""
        self.confirmed: dict[str, str] = {}
        self._started = time.monotonic()

    async def step(self, text: str) -> None:
        if self._on_step:
            await self._on_step(text)

    async def call(self, name: str, args: dict) -> dict:
        tool = getattr(self, f"_tool_{name}", None)
        if tool is None:
            return {"error": f"There is no tool {name!r}."}
        spent = time.monotonic() - self._started
        if spent > STOP_AFTER and self.tried and name != "submit":
            raise OutOfTime
        try:
            result = await tool(**args)
            return {"hurry": "Time is nearly up. Submit your best plan now.", **result} if spent > HURRY_AFTER else result
        except (ValidationError, TypeError) as e:
            return {"error": f"The arguments don't fit: {str(e)[:1500]}"}
        except (ValueError, ConnectionError) as e:
            return {"error": str(e)[:1500]}

    async def _tool_list_tables(self, search: str = "") -> dict:
        tables = await self.source.tables()
        if self._saw_all:
            return {"note": f"You already have all {len(tables)} tables with all their columns. Nothing else is there. "
                            "What no table explains, ask the user in a question."}
        words = [w.lower() for w in re.split(r"[\s,;|]+", search or "") if w]
        def fits(t):  # noqa: E306
            names = [t["name"], t.get("label") or "", *(c["name"] for c in t.get("columns") or [])]
            return not words or any(w in n.lower() for w in words for n in names)
        found = [t for t in tables if fits(t)]
        await self.step(f"Looked for {search!r} in the tables: {len(found)} found" if words
                        else f"Read the list of {len(tables)} tables")
        full = [t for t in found if t.get("row_count") != 0]
        # All columns of all tables when they fit in one answer.
        whole = len(full) <= _TABLES_SHOWN and sum(
            len(c["name"]) + 2 for t in full for c in t.get("columns") or []) < MAX_RESULT_CHARS - 4000
        self._saw_all = whole and not words and all(t.get("columns") for t in full)
        full.sort(key=lambda t: (not t.get("looks_like_event_log"), -(t.get("row_count") or 0)))
        out = []
        for t in full[:_TABLES_SHOWN]:
            row = {"name": t["name"], "rows": t.get("row_count")}
            if t.get("label") and t["label"] != t["name"]:
                row["label"] = t["label"]
            if t.get("columns"):
                row["columns"] = ", ".join(c["name"] for c in t["columns"][: None if whole else 12])
            if t.get("foreign_keys"):
                row["links"] = [f"{k['column']} -> {k['ref_table']}.{k['ref_column']}" for k in t["foreign_keys"][:8]]
            out.append(row)
        return {"tables": out, "found": len(found), "shown": len(out), "empty": len(found) - len(full),
                **({"note": "Search by word to see the others."} if len(full) > len(out) else {})}

    async def _tool_describe_table(self, table: str) -> dict:
        df = await self.source.sample(table)
        info = {c["name"]: c for c in await self.source.columns(table)}
        await self.step(f"Looked at {table}")
        columns = []
        for name in list(df.columns)[:120]:
            values = df[name].dropna()
            known = info.get(name, {})
            col = {"name": name, "type": known.get("type") or "ids from a list",
                   "filled": round(len(values) / max(1, len(df)), 2), "different": int(values.astype(str).nunique())}
            if known.get("label") and known["label"] != name:
                col["label"] = known["label"]
            if known.get("ref_table"):
                col["links_to"] = known["ref_table"]
            if self.share_values:
                seen = dict.fromkeys(_show(v, name) for v in values.head(50))
                self._read.update(v.casefold() for v in list(seen)[:4] if v)
                col["examples"] = [v for v in seen if v][:4]
            columns.append(col)
        return {"table": table, "rows_in_sample": len(df), "columns": columns}

    async def _column(self, table: str, column: str) -> pd.Series:
        df = await self.source.sample(table)
        if column not in df.columns:
            raise ValueError(f"There is no column {column!r} in {table}.")
        return df[column]

    async def _tool_column_values(self, table: str, column: str) -> dict:
        counts = readable(await self._column(table, column)).dropna().astype(str).value_counts()
        await self.step(f"Read the values of {column} in {table}")
        if not self.share_values:
            return {"different": len(counts), "note": "The user doesn't share values. Use names and counts only."}
        shown = {}
        for value, n in counts.head(60).items():
            key = _show(value, column)
            shown[key] = shown.get(key, 0) + int(n)
        self._read.update(k.casefold() for k in shown if k)
        return {"different": len(counts), "values": shown}

    async def _tool_find_rows(self, table: str, column: str, value: str) -> dict:
        if not self.share_values:
            return {"error": "The user doesn't share values."}
        await self._column(table, column)
        sample = rows_with(await self.source.sample(table), column, [value])
        rows = sample if len(sample) >= 5 else await self.source.lookup(table, column, [value])
        await self.step(f"Looked up {column} {value} in {table}" if not _is_personal(column) else f"Looked up a row in {table}")
        out = [{k: s for k, v in r.items() if (s := _show(v, k)) is not None} for r in rows.head(8).to_dict("records")]
        self._read.update(v.casefold() for r in out for v in r.values())
        return {"found": len(rows), "rows": out}

    async def _tool_check_link(self, table: str, column: str, other_table: str, other_column: str) -> dict:
        ids = ids_in(await self._column(table, column))
        # A source looks for only so many ids inside lists at a time.
        ids = ids[: LIST_IDS if ": " in other_column else _LINK_SAMPLE]
        await self._column(other_table, other_column)
        if not ids:
            return {"error": f"{column} is empty in the sample of {table}."}
        rows = await self.source.lookup(other_table, other_column, ids)
        there = [str(v) for v in ids_in(rows[other_column])] if len(rows) else []
        hit = sum(str(v) in set(there) for v in ids)
        await self.step(f"Checked {table}.{column} against {other_table}.{other_column}: {hit / len(ids):.0%} match")
        return {"ids_checked": len(ids), "found": hit, "share": round(hit / len(ids), 2),
                "rows_per_id": round(len(rows) / max(1, len(there)), 1)}

    def _backed(self, code: str, name: str) -> bool:
        """The data, the code itself or the person gives this name."""
        words = {w[:4] for w in _WORD.findall(name.casefold())}
        return (name.casefold() in self._read or name.casefold() in self.said or self.confirmed.get(code) == name
                or code.casefold() in name.casefold() or bool(words & {w[:4] for w in _WORD.findall(code.casefold())}))

    async def _check_names(self, plan: Plan) -> list[str]:
        """Keep a guessed name only with evidence that holds in the data.
        Returns the codes that lost theirs. A model says that it guesses, but
        not always, and not always for a reason."""
        guesses = {c: n for c, n in plan.labels.items() if n != c and not self._backed(c, n)}
        plan.guessed = {c: e for c, e in plan.guessed.items() if c in guesses}
        dropped = []
        for code in guesses:
            if code not in plan.guessed or not await self._holds(plan, code, plan.guessed[code]):
                plan.guessed.pop(code, None)
                del plan.labels[code]
                dropped.append(code)
        return dropped

    async def _holds(self, plan: Plan, code: str, evidence: Evidence) -> bool:
        for t in plan.tables:
            for column in {e.name_column for e in t.events if e.name_column}:
                table, column = split_ref(t, column)
                rows = await self._rows_by_code(table, column, code)
                _, of = split_ref(t, evidence.column)
                if table != t.table or of not in rows.columns or column not in rows.columns:
                    continue
                has = rows[of].astype("string").str.casefold() == evidence.value.casefold()
                share = has.fillna(False).astype(float).groupby(rows[column].astype("string")).mean()
                if code in share.index and share[code] >= 0.5:
                    others = share.drop(code)
                    return not len(others) or (others >= 0.5).mean() <= 0.5
        return False

    async def _rows_by_code(self, table: str, column: str, code: str) -> pd.DataFrame:
        """Rows of every code of a table, the given one included."""
        rows = self._by_code.get((table, column))
        if rows is None:
            rows = await self.source.sample(table)
        if column in rows.columns and code not in set(rows[column].astype("string")):
            found = await self.source.lookup(table, column, [code])
            rows = pd.concat([rows, found.head(200)], ignore_index=True)
        self._by_code[(table, column)] = rows
        return rows

    async def _try(self, plan: Plan) -> dict:
        dropped = await self._check_names(plan)
        report = await try_plan(self.source, plan)
        await self.step(f"Tried it on {report['cases_found']} cases: {report['step_count']} steps, "
                        f"{report['events_per_case']} events per case")
        report["unnamed"] = dropped
        self.tried = plan, report
        return report

    def _for_model(self, report: dict) -> dict:
        out = {k: v for k, v in report.items() if k not in ("case_ids", "unnamed")}
        if report.get("unnamed"):
            out["names_removed"] = {"codes": report["unnamed"], "why": "guessed has no column and value that sets them apart. "
                                    "Find better evidence, or leave them as codes and ask."}
        out.update(steps=report["steps"][:80], examples=report["examples"][:3])
        if not self.share_values:
            out.pop("examples")
            out["steps"] = [{**s, "step": HIDDEN, "label": HIDDEN} for s in out["steps"]]
            return out
        out["examples"] = [
            {"case_id": e["case_id"], "events": [f"{x['time']} {_show(x['label'], '')}" for x in e["events"]]}
            for e in out["examples"]]
        return out

    async def _tool_try_plan(self, plan: dict | str) -> dict:
        plan = json.loads(plan) if isinstance(plan, str) else plan
        plan = Plan.model_validate(plan)
        report = self._for_model(await self._try(plan))
        hints = await find_hints(self.source, plan, self.tried[1])
        return {**report, "hints": hints} if hints else report

    async def _tool_submit(self, **args) -> dict:
        if isinstance(args.get("plan"), str):
            args["plan"] = json.loads(args["plan"])
        proposal = Proposal.model_validate(args)
        report = await self._try(proposal.plan)
        empty = [t["table"] for t in report["tables"] if not t["cases_found"]]
        if empty:
            return {"error": f"Not shown to the user: {', '.join(empty)} has nothing for the cases that were tried. "
                             "Fix the link or leave the table out.", "report": self._for_model(report)}
        if not self._sent_back:
            hints = await find_hints(self.source, proposal.plan, report)
            if hints:
                self._sent_back = True
                return {"error": "Not shown to the user yet. Look at these first, then submit again.", "hints": hints}
        proposal.questions = proposal.questions[:3]
        self.result = proposal, report
        return {"ok": True}


def _user_message(goal: str | None, current: dict | None, request: str | None, business: str | None = None) -> str:
    parts = [f"What the person says about their company: {business}"] if business else []
    parts += [f"The user would like to see: {goal}" if goal else "The user gave no goal. Pick the most useful process."]
    if current:
        parts.append("You suggested this plan before:\n" + wrap_log_data(json.dumps(current, ensure_ascii=False)))
    if request:
        parts.append(f"The user now asks: {request}\nChange what they ask for and keep the rest.")
    return "\n\n".join(parts)


async def discover(box: Toolbox, *, goal: str | None = None, current: dict | None = None,
                   request: str | None = None, business: str | None = None) -> tuple[Proposal, dict]:
    """Let the model work until it submits. Returns the proposal and what the
    trial of its plan showed."""
    if not llm.is_llm_configured():
        raise DiscoveryFailed("No AI model is set up. Add one under Settings, or map the tables yourself.")
    box.said = (request or "").casefold()
    if current:
        box.confirmed = {c: n for c, n in current.get("labels", {}).items() if c not in (current.get("guessed") or {})}
    loop = asyncio.get_running_loop()

    def run_tool(name: str, args: dict) -> dict:
        future = asyncio.run_coroutine_threadsafe(box.call(name, args or {}), loop)
        try:
            result = future.result(TOOL_SECONDS)
        except TimeoutError:
            future.cancel()
            return {"error": f"This took longer than {TOOL_SECONDS} seconds. Try a smaller table."}
        except (Cancelled, OutOfTime) as e:
            raise llm.StopToolLoop from e
        if box.result:
            raise llm.StopToolLoop
        return result

    try:
        await asyncio.to_thread(
            llm.call_with_tools, SYSTEM, _user_message(goal, current, request, business), TOOLS,
            temperature=0.1, max_turns=MAX_TURNS, tool_runner=run_tool,
            model=llm.model_for("discovery"),  # the main model unless one is set for this
            max_result_chars=MAX_RESULT_CHARS, max_tokens=8000,
            timeout=ANSWER_SECONDS)
    except llm.StopToolLoop as e:
        if isinstance(e.__cause__, Cancelled):
            raise e.__cause__
    if box.result:
        return box.result
    if box.tried:
        # It ran out of turns, but what it tried last works.
        plan, report = box.tried
        return Proposal(plan=plan), report
    raise DiscoveryFailed("The AI model found no process in this source. Say what you are looking for, or try a stronger model.")
