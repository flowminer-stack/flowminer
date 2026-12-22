"""Process discovery for sources that answer with records instead of tables.

An API returns nested JSON: an order holds its supplier as an object and its
approvals as a list. Here every kind of record becomes a table, objects
become columns (``supplier.name``) and lists become tables of their own that
point back at the record they came from.

A search for some ids goes to the server where it can filter. The answer is
always checked, because APIs ignore or misread a filter without saying so.
When it doesn't fit, the ids are looked for in a larger piece of the data.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from typing import ClassVar

import httpx
import pandas as pd

from app.services.connectors.http_base import http_error_message

logger = logging.getLogger(__name__)

# Keys that hold technical links, not data.
_NOISE = {"__metadata", "__deferred", "@odata.etag", "@odata.context", "links", "@context", "attributes"}
_KEY_NAMES = ("id", "sys_id", "uuid", "guid", "key", "number", "code")
_MAX_DEPTH = 3
_AT_ONCE = 4
# A full read, for a pager that wants a number.
ALL = 10**9


def flatten(record: dict, prefix: str = "", depth: int = 0) -> tuple[dict, dict[str, list[dict]]]:
    """One record as a flat row, and the lists of records inside it."""
    row: dict = {}
    lists: dict[str, list[dict]] = {}
    for key, value in record.items():
        name = f"{prefix}{key}"
        if key in _NOISE:
            continue
        if isinstance(value, dict):
            if "__deferred" in value:
                continue
            if set(value) == {"results"} and isinstance(value["results"], list):  # OData V2
                value = value["results"]
            elif depth < _MAX_DEPTH:
                inner, more = flatten(value, f"{name}.", depth + 1)
                row.update(inner)
                lists.update(more)
                continue
        if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
            lists[name] = value
        elif isinstance(value, (list, dict)):
            row[name] = json.dumps(value, ensure_ascii=False, default=str) if value else None
        else:
            row[name] = value
    return row, lists


def key_of(df: pd.DataFrame) -> str | None:
    """The column that identifies a record."""
    def fits(c):  # noqa: E306
        return df[c].notna().all() and df[c].map(lambda v: isinstance(v, (str, int))).all() and df[c].is_unique

    if df.empty:
        return None
    named = [c for n in _KEY_NAMES for c in df.columns if c.lower() == n]
    ending = [c for c in df.columns if c.lower().endswith(("id", "number", "_no", "key")) and "." not in c]
    return next((c for c in [*named, *ending] if fits(c)), None)


def parent_column(columns: list, key: str) -> str:
    name = f"parent_{key}"
    while name in columns:
        name += "_"
    return name


def split_records(name: str, records: list[dict], key: str | None = None) -> tuple[dict[str, pd.DataFrame], dict[str, dict]]:
    """The tables in some records of one kind, and for each table made from a
    list ``{column, ref_table, ref_column}``, its link to the record. ``key``
    keeps the choice of an earlier look at the same records."""
    flat = [flatten(r) for r in records if isinstance(r, dict)]
    main = pd.DataFrame([row for row, _ in flat])
    tables, links = {name: main}, {}
    key = key if key in main.columns else key_of(main)
    if key is None:
        return tables, links
    for field in dict.fromkeys(f for _, lists in flat for f in lists):
        rows, owners = [], []
        for row, lists in flat:
            for item in lists.get(field, []):
                rows.append(flatten(item)[0])
                owners.append(row.get(key))
        child = pd.DataFrame(rows)
        link = parent_column(list(child.columns), key)
        child.insert(0, link, owners)
        # No dot: "orders.lines" would read as a column of orders.
        table = f"{name}_{field.replace('.', '_')}"
        tables[table] = child
        links[table] = {"column": link, "ref_table": name, "ref_column": key}
    return tables, links


def _type_of(col: pd.Series) -> str:
    kinds = {type(v).__name__ for v in col.dropna().head(50)}
    return {"str": "text", "int": "number", "float": "number", "bool": "yes/no"}.get(kinds.pop(), "text") if len(kinds) == 1 else "text"


class RecordSource:
    """Mixin for a connector. It gives ``resources`` and ``read_records``;
    the tables, lookups and full reads follow from those."""

    supports_discovery: ClassVar[bool] = True
    # Rows for a first look, and to search in when the server can't filter.
    # None for the latter reads everything.
    peek_rows: ClassVar[int] = 200
    search_rows: ClassVar[int | None] = 2000
    # Ids in one filtered request. 0 when the server can't filter.
    ids_per_request: ClassVar[int] = 0

    def __init__(self):
        super().__init__()
        # A connector object serves one search or one sync.
        self._peeked: dict[str, dict[str, pd.DataFrame]] = {}
        self._wider: dict[str, dict[str, pd.DataFrame]] = {}
        self._full: tuple[str, dict[str, pd.DataFrame]] | None = None
        self._key: dict[str, str] = {}
        self._home: dict[str, str] = {}  # table -> the resource it is read from
        self._links: dict[str, dict] = {}
        self._no_filter: set[tuple[str, str]] = set()
        self._lock = asyncio.Lock()

    async def resources(self, config: dict) -> list[dict]:
        """Kinds of records: ``{name, label, row_count}``."""
        raise NotImplementedError

    async def read_records(self, config: dict, resource: str, *, limit: int | None = None,
                           where: tuple[str, list] | None = None) -> list[dict]:
        """Records of one kind (or a DataFrame), all of them without a limit.
        ``where`` asks the server for the records with one of these values in
        a field."""
        raise NotImplementedError

    async def declared(self, config: dict) -> list[dict] | None:
        """The tables, for a source that can say what it has without being
        read. ``columns`` may be None there."""
        return None

    # read_records also takes ``columns`` and then reads only those.
    picks_columns: ClassVar[bool] = False

    def _split(self, resource: str, records) -> dict[str, pd.DataFrame]:
        if isinstance(records, pd.DataFrame):
            self._home.setdefault(resource, resource)
            return {resource: records}
        tables, links = split_records(resource, records, self._key.get(resource))
        for table, link in links.items():
            self._key.setdefault(resource, link["ref_column"])
            self._links.setdefault(table, link)
        for table in tables:
            self._home.setdefault(table, resource)
        return tables

    async def list_objects(self, config: dict) -> list[dict]:
        declared = await self.declared(config)
        if declared is not None:
            self._home.update({t["name"]: t["name"] for t in declared})
            return declared
        found = await self.resources(config)
        gate = asyncio.Semaphore(_AT_ONCE)
        errors: list[Exception] = []

        async def peek(resource: dict) -> None:
            async with gate:
                try:
                    records = await self.read_records(config, resource["name"], limit=self.peek_rows)
                except (httpx.HTTPError, ValueError) as e:
                    # Not every account may read every kind of record, and not
                    # every company uses all of them.
                    logger.info("Discovery skips %s: %s", resource["name"], type(e).__name__)
                    errors.append(e)
                    return
            self._peeked[resource["name"]] = self._split(resource["name"], records)

        await asyncio.gather(*(peek(r) for r in found))
        if errors and not self._peeked:
            e = errors[0]
            raise ConnectionError(http_error_message(e) if isinstance(e, httpx.HTTPError) else str(e)) from e
        out = []
        for resource in found:
            for table, df in self._peeked.get(resource["name"], {}).items():
                if df.empty:
                    continue
                own = table == resource["name"]
                count = resource.get("row_count") if own else None
                if count is None and own and len(df) < self.peek_rows:
                    count = len(df)
                out.append({
                    "name": table, "label": resource.get("label") if own else None, "row_count": count,
                    "columns": [{"name": str(c), "type": _type_of(df[c])} for c in df.columns],
                    "foreign_keys": [self._links[table]] if table in self._links else [],
                })
        return out

    async def _known(self, config: dict, table: str) -> str:
        if table not in self._home:
            await self.list_objects(config)
        if table not in self._home:
            raise ValueError(f"There is no table {table!r} in this source.")
        return self._home[table]

    async def _peek(self, config: dict, resource: str) -> dict[str, pd.DataFrame]:
        if resource not in self._peeked:
            self._peeked[resource] = self._split(
                resource, await self.read_records(config, resource, limit=self.peek_rows))
        return self._peeked[resource]

    async def describe_object(self, config: dict, table: str) -> list[dict]:
        if await self._known(config, table) == table and await self.declared(config) is not None:
            df = (await self._peek(config, table))[table]
            return [{"name": str(c), "type": _type_of(df[c])} for c in df.columns]
        found = next((t for t in await self.list_objects(config) if t["name"] == table), None)
        if found is None:
            raise ValueError(f"There is no table {table!r} in this source.")
        return found["columns"]

    async def _filtered(self, config: dict, resource: str, table: str, column: str, values: list) -> pd.DataFrame | None:
        """The rows the server finds, or None when it can't be relied on."""
        link = self._links.get(table)
        field = column
        if link:
            if column != link["column"]:
                return None  # inside a list, where no API searches
            field = link["ref_column"]
        if not self.ids_per_request or not values or (resource, field) in self._no_filter:
            return None
        records: list[dict] = []
        try:
            for i in range(0, len(values), self.ids_per_request):
                records += await self.read_records(
                    config, resource, limit=5000, where=(field, values[i : i + self.ids_per_request]))
        except (httpx.HTTPStatusError, ValueError) as e:
            logger.info("%s can't be filtered by %s: %s", resource, field, type(e).__name__)
            self._no_filter.add((resource, field))
            return None
        df = self._split(resource, records).get(table)
        found = _matching(df, column, values)
        if df is not None and len(found) < len(df):
            # The filter was ignored: these are just the first records.
            self._no_filter.add((resource, field))
            return None
        return found if len(found) else None

    async def lookup(self, config: dict, table: str, columns: list[dict], *, column: str | None = None,
                     values: list | None = None, contains: bool = False, limit: int = 1000) -> pd.DataFrame:
        names = [c["name"] for c in columns]
        resource = await self._known(config, table)
        if column is None:
            df = (await self._peek(config, resource)).get(table)
        else:
            values = values or []
            df = None if contains else await self._filtered(config, resource, table, column, values)
            if df is None:
                wide = (await self._wide(config, resource)).get(table)
                df = _containing(wide, column, values) if contains else _matching(wide, column, values)
        return (pd.DataFrame() if df is None else df).reindex(columns=names).head(limit).reset_index(drop=True)

    async def _wide(self, config: dict, resource: str) -> dict[str, pd.DataFrame]:
        async with self._lock:
            if resource not in self._wider:
                if self.search_rows is not None and self.search_rows <= self.peek_rows:
                    self._wider[resource] = await self._peek(config, resource)
                else:
                    self._wider[resource] = self._split(
                        resource, await self.read_records(config, resource, limit=self.search_rows))
            return self._wider[resource]

    async def read_table(self, config: dict, table: str, columns: list[str]) -> str:
        from app.services.connectors.sync_runner import _write_parquet

        resource = await self._known(config, table)
        if self.picks_columns:
            self._full = resource, self._split(resource, await self.read_records(config, resource, columns=columns))
        elif self._full is None or self._full[0] != resource:
            self._full = None  # let go of the last one first
            self._full = resource, self._split(resource, await self.read_records(config, resource))
        df = self._full[1].get(table, pd.DataFrame()).reindex(columns=columns)
        folder = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"records_{uuid.uuid4().hex}.parquet")
        await asyncio.to_thread(_write_parquet, df, path)
        return path


def _matching(df: pd.DataFrame | None, column: str, values: list) -> pd.DataFrame:
    from app.services.process_finder.source import rows_with

    if df is None or column not in df.columns:
        return pd.DataFrame()
    return rows_with(df, column, values)


def _containing(df: pd.DataFrame | None, column: str, values: list) -> pd.DataFrame:
    if df is None or column not in df.columns:
        return pd.DataFrame()
    text = df[column].astype("string").fillna("")
    return df[text.map(lambda t: any(str(v) in t for v in values)).astype(bool)]


class EventSource(RecordSource):
    """Mixin for a connector that already makes events out of a system it
    knows, such as Jira. Its log needs no search: the plan is known."""

    # What one case is, as people say it.
    case_label: ClassVar[str] = "case"
    known_plan: ClassVar[bool] = True
    # Every record costs a request or more, and its events are complete.
    peek_rows: ClassVar[int] = 40
    search_rows: ClassVar[int | None] = 0

    async def resources(self, config: dict) -> list[dict]:
        return [{"name": f"{self.meta.id}_events", "label": f"{self.meta.label} events"}]

    async def read_records(self, config: dict, resource: str, *, limit: int | None = None,
                           where: tuple[str, list] | None = None) -> pd.DataFrame:
        from app.services.log_builder import _load_dataframe

        config = {**config, **({k: limit for k in self.limit_fields} if limit else {})}
        path = await self.fetch_data(config=config, column_mapping={})
        try:
            df = await asyncio.to_thread(_load_dataframe, path)
        finally:
            if os.path.exists(path):
                os.remove(path)
        return df

    def ready_plan(self, config: dict) -> dict:
        """The plan the discovery agent would otherwise have to find."""
        mapping = self.get_default_column_mapping(config) or {}
        return {
            "name": self.plan_name(config), "case_label": self.case_label,
            "summary": f"Every {self.case_label} with the steps it went through.",
            "tables": [{
                "table": f"{self.meta.id}_events", "case_id_column": mapping["case_id_column"],
                "resource_column": mapping.get("resource_column"),
                "why": f"What happened to each {self.case_label}, as {self.meta.label} recorded it.",
                "events": [{"name_column": mapping["activity_column"], "time_column": mapping["timestamp_column"]}],
            }],
        }

    def plan_name(self, config: dict) -> str:
        return f"{self.meta.label} {self.case_label}s"
