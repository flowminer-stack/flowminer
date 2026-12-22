"""What the discovery agent suggests, and how it becomes builder arguments.

Columns of a joined table are written ``table.column``. Those are also their
names in the wide table, so nothing collides and nothing is renamed twice.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

# One column, or several that only together find the right row.
Columns = Annotated[list[str], BeforeValidator(lambda v: [v] if isinstance(v, str) else v), Field(min_length=1)]


class PlanJoin(BaseModel):
    table: str = Field(description="The table to look up")
    left_on: Columns = Field(description="Column of this table, or table.column of a table joined before. "
                                         "Several when one alone finds more than one row.")
    right_on: Columns = Field(description="The same number of columns of the table to look up")


class PlanEvent(BaseModel):
    name: str | None = Field(None, description="A fixed step name, for a table with one row per step")
    name_column: str | None = Field(None, description="Or the column that names the step in each row")
    time_column: str = Field(description="When it happened")
    clock_column: str | None = Field(None, description="The time of day, if it is apart from the date")
    where_column: str | None = Field(None, description="Only rows with one of where_values in this column")
    where_values: list[str] | None = None


class PlanTable(BaseModel):
    table: str
    case_id_column: str = Field(description="The case id: a column, or table.column of a joined table")
    joins: list[PlanJoin] = []
    events: list[PlanEvent] = Field(min_length=1)
    resource_column: str | None = Field(None, description="Who did it")
    keep_columns: list[str] = Field([], description="Columns worth analysing: amount, country, product")
    why: str | None = Field(None, description="One short sentence for the user: what this table adds")


class Evidence(BaseModel):
    column: str = Field(description="A column of the table the code is in")
    value: str = Field(description="What it holds in the rows of this code and not in those of most other codes")


class Plan(BaseModel):
    name: str = Field(description="The process in a few words, such as Order to cash")
    summary: str = Field("", description="One or two plain sentences on what the log shows")
    case_label: str = Field("case", description="What one case is, as people say it: sales order, claim. Not a column name.")
    tables: list[PlanTable] = Field(min_length=1)
    labels: dict[str, str] = Field({}, description="Readable names for codes: {'E0002': 'Release order'}")
    guessed: dict[str, Evidence] = Field({}, description="The codes in labels whose name is your guess because no table "
                                         "says it, each with the value in its rows that gave you the name")
    hidden_steps: list[str] = Field([], description="Steps to leave out, by the source's name")


class Question(BaseModel):
    question: str
    options: list[str] = Field(description="Two to four answers, each a short instruction to you")


class OtherProcess(BaseModel):
    name: str
    description: str = ""


class Proposal(BaseModel):
    plan: Plan
    questions: list[Question] = Field([], description="Only what the data can't answer. At most three.")
    other_processes: list[OtherProcess] = Field([], description="Other processes seen in this source")


def split_ref(t: PlanTable, ref: str) -> tuple[str, str]:
    """The table and column a reference means."""
    for j in t.joins:
        if ref.startswith(j.table + "."):
            return j.table, ref[len(j.table) + 1 :]
    if ref.startswith(t.table + "."):
        return t.table, ref[len(t.table) + 1 :]
    return t.table, ref


def wide_name(t: PlanTable, ref: str) -> str:
    table, column = split_ref(t, ref)
    return column if table == t.table else f"{table}.{column}"


def refs(t: PlanTable) -> list[str]:
    """Every column reference of a table's part of the plan."""
    out = [t.case_id_column, *(c for j in t.joins for c in j.left_on),
           *(f"{j.table}.{c}" for j in t.joins for c in j.right_on)]
    for e in t.events:
        out += [e.time_column, e.name_column, e.clock_column, e.where_column]
    return list(dict.fromkeys(r for r in [*out, t.resource_column, *t.keep_columns] if r))


def columns_needed(plan: Plan) -> dict[str, list[str]]:
    need: dict[str, dict] = {}
    for t in plan.tables:
        for ref in refs(t):
            table, column = split_ref(t, ref)
            need.setdefault(table, {})[column] = None
    return {table: list(cols) for table, cols in need.items()}


def builder_args(t: PlanTable, path_of: dict[str, str], extra: list[str] = []) -> dict:
    """The log builder's arguments for one table of the plan. ``path_of``
    holds the file of each table, with the columns of joined tables already
    named ``table.column``."""
    w = lambda ref: wide_name(t, ref) if ref else None  # noqa: E731
    return dict(
        file_path=path_of[t.table],
        case_id_column=w(t.case_id_column),
        resource_column=w(t.resource_column),
        passthrough_columns=[*dict.fromkeys(w(c) for c in t.keep_columns if c != t.case_id_column), *extra],
        additional_sources=[path_of[j.table] for j in t.joins],
        joins=[
            {"right_source": i, "left_on": [w(c) for c in j.left_on],
             "right_on": [f"{j.table}.{c}" for c in j.right_on], "how": "left"}
            for i, j in enumerate(t.joins)
        ],
        events=[
            {
                "activity_name": None if e.name_column else e.name,
                "activity_column": w(e.name_column),
                "timestamp_column": w(e.time_column),
                "time_column": w(e.clock_column),
                "where_column": w(e.where_column),
                "where_values": e.where_values,
            }
            for e in t.events
        ],
    )


def problems(plan: Plan, columns_of: dict[str, list[str]]) -> list[str]:
    """What is wrong with a plan before any data is read."""
    out = []
    for t in plan.tables:
        names = [t.table, *(j.table for j in t.joins)]
        missing = [n for n in names if n not in columns_of]
        if missing:
            out.append(f"There is no table {missing[0]!r}.")
            continue
        if len(set(names)) < len(names):
            out.append(f"{t.table}: a table can be joined only once.")
        if any(len(j.left_on) != len(j.right_on) for j in t.joins):
            out.append(f"{t.table}: left_on and right_on of a join need the same number of columns.")
        for ref in refs(t):
            table, column = split_ref(t, ref)
            if column not in columns_of[table]:
                out.append(f"{t.table}: there is no column {column!r} in {table}.")
        for e in t.events:
            if not (e.name or e.name_column):
                out.append(f"{t.table}: an event needs a name or a name_column.")
            if e.where_column and not e.where_values:
                out.append(f"{t.table}: where_column needs where_values.")
    return list(dict.fromkeys(out))
