"""Read the tables of a source: a connector, or uploaded files.

Both answer the same questions, so the agent, the trial run and the final
build don't know which one they are talking to. Nothing here writes.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pandas as pd

from app.config import settings
from app.services.infra.id_lists import LIST_SEP, unpack_id_lists

SAMPLE_ROWS = 500
LOOKUP_ROWS = 5000
# Searching for ids inside a list means one condition per id.
LIST_IDS = 25


def _plain(values) -> list:
    """Values as the driver of a database takes them, without repeats."""
    out = {}
    for v in values:
        if v is None or (not isinstance(v, (list, dict)) and pd.isna(v)):
            continue
        v = v.item() if hasattr(v, "item") else v
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        for part in v.split(LIST_SEP) if isinstance(v, str) else [v]:
            out[part] = None
    return list(out)


def ids_in(col: pd.Series) -> list:
    return _plain(col.dropna().unique())


def _text(col: pd.Series) -> pd.Series:
    from app.services.infra.tabular import plain_ids

    return plain_ids(col).astype("string")


def rows_with(df: pd.DataFrame, column: str, values: list) -> pd.DataFrame:
    """The rows whose cell is, or lists, one of the values. Compared as text."""
    wanted = {str(v) for v in values}
    text = _text(df[column])
    if text.str.contains(LIST_SEP, regex=False).fillna(False).any():
        return df[text.map(lambda c: not pd.isna(c) and not wanted.isdisjoint(c.split(LIST_SEP))).astype(bool)]
    return df[text.isin(wanted).fillna(False).astype(bool)]


def base_column(name: str, stored: list[str]) -> str:
    """The stored column an unpacked id list came from (``refs: ORDER`` is
    part of ``refs``), or the name itself."""
    if name in stored:
        return name
    of = [c for c in stored if name.startswith((c + ": ", c + "."))]
    return max(of, key=len) if of else name


def staging_dir() -> str:
    path = os.path.join(settings.UPLOAD_DIR, "_builder_staging")
    os.makedirs(path, exist_ok=True)
    return path


class Source:
    async def tables(self) -> list[dict]:
        """``{name, label, row_count, columns, foreign_keys}``; ``columns`` is
        None where only ``columns()`` knows them."""
        raise NotImplementedError

    async def columns(self, table: str) -> list[dict]:
        raise NotImplementedError

    async def sample(self, table: str) -> pd.DataFrame:
        raise NotImplementedError

    async def lookup(self, table: str, column: str, values: list) -> pd.DataFrame:
        raise NotImplementedError

    async def read(self, table: str, columns: list[str]) -> str:
        """The whole table as a file the caller deletes."""
        raise NotImplementedError

    async def _known(self, table: str) -> dict:
        found = next((t for t in await self.tables() if t["name"] == table), None)
        if found is None:
            raise ValueError(f"There is no table {table!r} in this source.")
        return found


class ConnectorSource(Source):
    def __init__(self, service, config: dict):
        self.service, self.config = service, config
        self._tables: list[dict] | None = None
        self._columns: dict[str, list[dict]] = {}
        self._samples: dict[str, pd.DataFrame] = {}

    async def tables(self) -> list[dict]:
        if self._tables is None:
            self._tables = await self.service.list_objects(self.config)
        return self._tables

    async def columns(self, table: str) -> list[dict]:
        if table not in self._columns:
            known = await self._known(table)
            self._columns[table] = known.get("columns") or await self.service.describe_object(self.config, table)
        return self._columns[table]

    async def sample(self, table: str) -> pd.DataFrame:
        if table not in self._samples:
            df = await self.service.lookup(self.config, table, await self.columns(table), limit=SAMPLE_ROWS)
            self._samples[table] = unpack_id_lists(df)[0]
        return self._samples[table]

    async def lookup(self, table: str, column: str, values: list) -> pd.DataFrame:
        cols = await self.columns(table)
        stored = base_column(column, [c["name"] for c in cols])
        in_list = stored != column
        values = values[:LIST_IDS] if in_list else values
        if not values:
            return (await self.sample(table)).head(0)
        df = await self.service.lookup(
            self.config, table, cols, column=stored, values=values, contains=in_list, limit=LOOKUP_ROWS)
        df = unpack_id_lists(df)[0]
        # "O-1" is also inside "O-10".
        return rows_with(df, column, values) if in_list and column in df.columns else df

    async def read(self, table: str, columns: list[str]) -> str:
        stored = [c["name"] for c in await self.columns(table)]
        return await self.service.read_table(
            self.config, table, list(dict.fromkeys(base_column(c, stored) for c in columns)))


class StagedSource(Source):
    """Uploaded files: SQLite databases and plain tables, by their name in
    the staging folder. ``files`` is ``[{path, name}]``."""

    def __init__(self, files: list[dict]):
        self.files = files
        self._tables: list[dict] | None = None
        self._from: dict[str, tuple[str, str | None]] = {}
        self._data: dict[str, pd.DataFrame] = {}

    def _path(self, name: str) -> str:
        path = os.path.realpath(os.path.join(staging_dir(), os.path.basename(name)))
        if os.path.dirname(path) != os.path.realpath(staging_dir()) or not os.path.isfile(path):
            raise ValueError("The uploaded file is gone. Upload it again.")
        return path

    async def tables(self) -> list[dict]:
        if self._tables is None:
            self._tables = await asyncio.to_thread(self._list)
        return self._tables

    def _list(self) -> list[dict]:
        from app.services.infra.sqlite_tables import SQLITE_EXTENSIONS, list_tables
        from app.services.log_builder import _read_table

        out: dict[str, dict] = {}
        for f in self.files:
            path = self._path(f["path"])
            if path.lower().endswith(SQLITE_EXTENSIONS):
                found = [(t, t["name"]) for t in list_tables(path)]
            else:
                df = _read_table(path)
                name = os.path.splitext(f.get("name") or f["path"])[0]
                found = [({"name": name, "row_count": len(df), "foreign_keys": [],
                           "columns": [{"name": str(c), "type": str(df[c].dtype)} for c in df.columns]}, None)]
            for t, inner in found:
                name, n = t["name"], 2
                while t["name"] in out:
                    t["name"], n = f"{name} ({n})", n + 1
                out[t["name"]] = t
                self._from[t["name"]] = (path, inner)
        return list(out.values())

    def _load(self, table: str) -> pd.DataFrame:
        from app.services.infra.sqlite_tables import copy_table
        from app.services.log_builder import _load_dataframe

        path, inner = self._from[table]
        if inner is None:
            return _load_dataframe(path)
        tmp = os.path.join(staging_dir(), f"{uuid.uuid4().hex}_table.parquet")
        try:
            copy_table(path, inner, tmp)
            return _load_dataframe(tmp)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)

    async def _whole(self, table: str) -> pd.DataFrame:
        await self._known(table)
        if table not in self._data:
            df = await asyncio.to_thread(self._load, table)
            while len(self._data) >= 12:
                self._data.pop(next(iter(self._data)))
            self._data[table] = df
        return self._data[table]

    async def columns(self, table: str) -> list[dict]:
        return (await self._known(table))["columns"]

    async def sample(self, table: str) -> pd.DataFrame:
        return (await self._whole(table)).head(SAMPLE_ROWS)

    async def lookup(self, table: str, column: str, values: list) -> pd.DataFrame:
        df = await self._whole(table)
        if column not in df.columns:
            raise ValueError(f"There is no column {column!r} in {table}.")
        return rows_with(df, column, values).head(LOOKUP_ROWS)

    async def read(self, table: str, columns: list[str]) -> str:
        from app.services.infra.sqlite_tables import copy_table
        from app.services.log_builder import _read_table

        await self._known(table)
        path, inner = self._from[table]
        out = os.path.join(staging_dir(), f"{uuid.uuid4().hex}_table.parquet")
        if inner is not None:
            await asyncio.to_thread(copy_table, path, inner, out)
        else:
            from app.services.connectors.sync_runner import _write_parquet

            await asyncio.to_thread(lambda: _write_parquet(_read_table(path), out))
        return out
