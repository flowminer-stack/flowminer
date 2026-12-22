"""Process discovery on a data warehouse. The two differ only in how they
quote, bind and run, so the questions are written once here."""

from __future__ import annotations

import asyncio
import os
import uuid
from typing import ClassVar

import pandas as pd

from app.services.connectors.column_roles import looks_like_event_log, unique_columns


class WarehouseTables:
    """Mixin. A connector gives the four methods below."""

    supports_discovery: ClassVar[bool] = True

    def _catalog(self, config: dict) -> tuple[list[tuple], list[tuple]]:
        """``(table, rows)`` and ``(table, column, type)`` of the schema."""
        raise NotImplementedError

    def _links(self, config: dict) -> list[tuple]:
        """``(table, column, other table, other column)``. A warehouse rarely
        has them."""
        return []

    def _quoted(self, name: str) -> str:
        raise NotImplementedError

    def _from(self, config: dict, table: str) -> str:
        """The full name of a table of the catalog, quoted."""
        raise NotImplementedError

    def _where_in(self, column: str, values: list[str]) -> tuple[str, object]:
        """A condition on a quoted column compared as text, and its values as
        the driver takes them."""
        raise NotImplementedError

    def _where_contains(self, column: str, values: list[str]) -> tuple[str, object]:
        raise NotImplementedError

    def _query(self, config: dict, sql: str, params=None) -> pd.DataFrame:
        raise NotImplementedError

    def _batches(self, config: dict, sql: str):
        """Arrow tables or batches of the whole result."""
        raise NotImplementedError

    async def _check(self, config: dict) -> None:
        """The network policy, for a connector that names a host."""

    def __init__(self):
        super().__init__()
        self._found: list[dict] | None = None

    async def list_objects(self, config: dict) -> list[dict]:
        if self._found is None:
            await self._check(config)
            self._found = await asyncio.to_thread(self._list, config)
        return self._found

    def _list(self, config: dict) -> list[dict]:
        tables, columns = self._catalog(config)
        of: dict[str, list[dict]] = {}
        for table, column, kind in columns:
            of.setdefault(table, []).append({"name": column, "type": str(kind)})
        links: dict[str, list[dict]] = {}
        for table, column, other, other_column in self._links(config):
            links.setdefault(table, []).append({"column": column, "ref_table": other, "ref_column": other_column})
        return [{"name": name, "row_count": None if rows is None or pd.isna(rows) else int(rows), "columns": of[name],
                 "looks_like_event_log": looks_like_event_log(of[name]), "foreign_keys": links.get(name, [])}
                for name, rows in tables if of.get(name)]

    async def _columns_of(self, config: dict, table: str) -> list[str]:
        found = next((t for t in await self.list_objects(config) if t["name"] == table), None)
        if found is None:
            raise ValueError(f"There is no table {table!r} in this warehouse.")
        return [c["name"] for c in found["columns"]]

    async def _select(self, config: dict, table: str, columns: list[str]) -> str:
        known = set(await self._columns_of(config, table))
        wrong = next((c for c in columns if c not in known), None)
        if wrong:
            raise ValueError(f"There is no column {wrong!r} in {table}.")
        return f"SELECT {', '.join(map(self._quoted, columns))} FROM {self._from(config, table)}"

    async def describe_object(self, config: dict, table: str) -> list[dict]:
        await self._columns_of(config, table)
        return next(t["columns"] for t in self._found if t["name"] == table)

    async def lookup(self, config: dict, table: str, columns: list[dict], *, column: str | None = None,
                     values: list | None = None, contains: bool = False, limit: int = 1000) -> pd.DataFrame:
        names = [c["name"] for c in columns]
        sql, params = await self._select(config, table, names), None
        if column is not None:
            await self._select(config, table, [column])
            if not values:
                return pd.DataFrame(columns=names)
            make = self._where_contains if contains else self._where_in
            condition, params = make(self._quoted(column), [str(v) for v in values])
            sql += f" WHERE {condition}"
        await self._check(config)
        return unique_columns(await asyncio.to_thread(self._query, config, f"{sql} LIMIT {int(limit)}", params))

    async def read_table(self, config: dict, table: str, columns: list[str]) -> str:
        sql = await self._select(config, table, columns)
        folder = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{uuid.uuid4().hex}_table.parquet")
        await self._check(config)
        await asyncio.to_thread(self._write, config, sql, columns, path)
        return path

    def _write(self, config: dict, sql: str, columns: list[str], path: str) -> None:
        """Piece by piece, so a large table never sits in memory whole."""
        import pyarrow as pa
        import pyarrow.parquet as pq

        writer = None
        try:
            for part in self._batches(config, sql):
                part = (part if isinstance(part, pa.Table) else pa.Table.from_batches([part])).rename_columns(columns)
                writer = writer or pq.ParquetWriter(path, part.schema)
                writer.write_table(part.cast(writer.schema))
        finally:
            if writer is not None:
                writer.close()
        if writer is None:
            pd.DataFrame(columns=columns).to_parquet(path, index=False)
