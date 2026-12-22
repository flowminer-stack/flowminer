"""
Snowflake connector: query event data from Snowflake data warehouse.

Config keys:
    - account: str — Snowflake account identifier (e.g., "xy12345.us-east-1")
    - user: str — Snowflake username
    - password: str — Snowflake password
    - warehouse: str — Warehouse name
    - database: str — Database name
    - schema: str — Schema name (default: "PUBLIC")
    - query: str — SQL query to extract event data
    - table: str — or a table to read whole (the pick step saves it here)
"""

import logging
import os
import re
import uuid

import pandas as pd

from app.services.connectors.base import BaseConnector, ConnectorMeta
from app.services.connectors.column_roles import unique_columns
from app.services.connectors.warehouse_tables import WarehouseTables

logger = logging.getLogger(__name__)
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")


# Snowflake account identifiers: org-account or locator.region(.cloud).
_ACCOUNT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9][A-Za-z0-9_-]*){0,3}$")


def _account(config: dict) -> str:
    account = config.get("account")
    if not isinstance(account, str) or not _ACCOUNT_RE.match(account):
        raise ValueError(f"Invalid Snowflake account identifier: {account!r}")
    return account


# A Snowflake identifier as SHOW TABLES returns it. Quoted as is, so the
# case Snowflake stored it in is kept.
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _ident(value, kind: str) -> str:
    if not isinstance(value, str) or not _IDENT_RE.match(value):
        raise ValueError(f"Invalid Snowflake {kind}: {value!r}")
    return f'"{value}"'


def table_sql(config: dict, table: str) -> str:
    """``SELECT *`` from a picked table. The connection already opens in
    the config's database and schema, where discovery listed the table, so a
    bare name is read from there. The name is quoted as SHOW TABLES gave it."""
    if not isinstance(table, str) or not table or len(table.split(".")) > 3:
        raise ValueError(f"Invalid Snowflake table name: {table!r}")
    return "SELECT * FROM " + ".".join(_ident(p, "table name") for p in table.split("."))


def source_sql(config: dict) -> str:
    """The SQL a sync runs: the query, or the whole picked table."""
    query = (config.get("query") or "").strip()
    if query:
        return query
    if config.get("table"):
        return table_sql(config, config["table"])
    raise ValueError("Pick a table or write a query for this Snowflake source.")


def preview_sql(config: dict, *, table: str | None, query: str | None, limit: int) -> str:
    """The picked table or the query, wrapped so Snowflake stops after
    ``limit`` rows instead of returning the whole result."""
    from app.services.connectors.database_connector import check_read_only_query

    table = table or (None if query else config.get("table"))
    query = query or (None if table else config.get("query"))
    if query:
        inner = check_read_only_query(query)
    elif table:
        inner = table_sql(config, table)
    else:
        raise ValueError("Pick a table or write a query to preview.")
    return f"SELECT * FROM ({inner}) AS fm_preview LIMIT {int(limit)}"


def _schema(config: dict) -> str:
    """As Snowflake stores it: capitals, unless someone quoted it."""
    name = config.get("schema") or "PUBLIC"
    return name.upper() if name.islower() else name


async def _check_account_host(config: dict) -> None:
    """The driver connects to ``<account>.snowflakecomputing.com``; check it."""
    from app.services.connectors.net_policy import acheck_host

    await acheck_host(f"{_account(config)}.snowflakecomputing.com")


# A search looks at tables nobody indexed. It should stop by itself.
_LOOKUP_SECONDS = 60


class SnowflakeConnector(WarehouseTables, BaseConnector):

    meta = ConnectorMeta(id="snowflake", label="Snowflake", category="warehouse", mapping_mode="manual")
    object_field = "table"

    def validate_config(
        self, config: dict, *, project_id=None, at_create: bool = False
    ) -> dict:
        from app.services.connectors.net_policy import check_host

        config = super().validate_config(config, project_id=project_id, at_create=at_create)
        if config.get("account") not in (None, ""):
            check_host(f"{_account(config)}.snowflakecomputing.com", at_create=at_create)
        return config

    async def _check(self, config: dict) -> None:
        await _check_account_host(config)

    def _open(self, config: dict):
        import snowflake.connector

        return snowflake.connector.connect(
            account=config["account"], user=config["user"], password=config["password"],
            warehouse=config.get("warehouse"), database=config.get("database"), schema=_schema(config))

    def _rows(self, conn, sql: str, params=None) -> tuple[list[str], list[tuple]]:
        cur = conn.cursor()
        cur.execute(sql, params)
        return [d[0] for d in cur.description], cur.fetchall()

    def _catalog(self, config: dict) -> tuple[list[tuple], list[tuple]]:
        conn = self._open(config)
        try:
            _, tables = self._rows(conn, "SELECT table_name, row_count FROM information_schema.tables "
                                         "WHERE table_schema = %s ORDER BY table_name", (_schema(config),))
            _, columns = self._rows(conn, "SELECT table_name, column_name, data_type FROM information_schema.columns "
                                          "WHERE table_schema = %s ORDER BY table_name, ordinal_position", (_schema(config),))
            return tables, columns
        finally:
            conn.close()

    def _links(self, config: dict) -> list[tuple]:
        conn = self._open(config)
        try:
            names, rows = self._rows(conn, "SHOW IMPORTED KEYS IN SCHEMA")
            at = [[n.lower() for n in names].index(n) for n in ("fk_table_name", "fk_column_name", "pk_table_name", "pk_column_name")]
            return [tuple(r[i] for i in at) for r in rows]
        except Exception as e:  # they only help, so do without
            logger.info("Snowflake links unavailable: %s", type(e).__name__)
            return []
        finally:
            conn.close()

    def _quoted(self, name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    def _from(self, config: dict, table: str) -> str:
        return f"{self._quoted(_schema(config))}.{self._quoted(table)}"

    def _where_in(self, column: str, values: list[str]):
        return f"CAST({column} AS VARCHAR) IN ({', '.join(['%s'] * len(values))})", tuple(values)

    def _where_contains(self, column: str, values: list[str]):
        return " OR ".join([f"CONTAINS(CAST({column} AS VARCHAR), %s)"] * len(values)), tuple(values)

    def _query(self, config: dict, sql: str, params=None) -> pd.DataFrame:
        conn = self._open(config)
        try:
            cur = conn.cursor()
            cur.execute(sql, params, timeout=_LOOKUP_SECONDS)
            return pd.DataFrame(cur.fetchall(), columns=[d[0] for d in cur.description])
        finally:
            conn.close()

    def _batches(self, config: dict, sql: str):
        conn = self._open(config)
        try:
            cur = conn.cursor()
            cur.execute(sql)
            yield from cur.fetch_arrow_batches()
        finally:
            conn.close()

    async def test_connection(self, config: dict) -> dict:
        try:
            import snowflake.connector
            await _check_account_host(config)
            conn = snowflake.connector.connect(
                account=config["account"],
                user=config["user"],
                password=config["password"],
                warehouse=config.get("warehouse"),
                database=config.get("database"),
                schema=config.get("schema", "PUBLIC"),
            )
            conn.cursor().execute("SELECT 1")
            conn.close()
            return {"success": True, "message": "Connected to Snowflake"}
        except ImportError:
            return {"success": False, "message": "snowflake-connector-python not installed. Install with: pip install snowflake-connector-python"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    async def preview(self, config: dict, *, table: str | None = None, query: str | None = None,
                      limit: int = 20):
        """Up to ``limit`` rows, with the LIMIT in the SQL Snowflake runs."""
        import asyncio

        import snowflake.connector

        sql = preview_sql(config, table=table, query=query, limit=limit)
        await _check_account_host(config)

        def _run():
            conn = snowflake.connector.connect(
                account=config["account"],
                user=config["user"],
                password=config["password"],
                warehouse=config.get("warehouse"),
                database=config.get("database"),
                schema=config.get("schema", "PUBLIC"),
            )
            try:
                return unique_columns(pd.read_sql(sql, conn))
            finally:
                conn.close()

        return await asyncio.to_thread(_run)

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        import snowflake.connector

        await _check_account_host(config)
        conn = snowflake.connector.connect(
            account=config["account"],
            user=config["user"],
            password=config["password"],
            warehouse=config.get("warehouse"),
            database=config.get("database"),
            schema=config.get("schema", "PUBLIC"),
        )
        try:
            query = source_sql(config)
        except ValueError:
            conn.close()
            raise

        df = pd.read_sql(query, conn)
        conn.close()

        df = unique_columns(df)
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        file_path = os.path.join(UPLOAD_DIR, f"snowflake_{uuid.uuid4().hex[:8]}.parquet")
        df.to_parquet(file_path, index=False)
        logger.info(f"Snowflake: fetched {len(df)} rows → {file_path}")
        return file_path

    async def get_schema(self, config: dict) -> dict:
        import snowflake.connector

        await _check_account_host(config)
        conn = snowflake.connector.connect(
            account=config["account"],
            user=config["user"],
            password=config["password"],
            warehouse=config.get("warehouse"),
            database=config.get("database"),
            schema=config.get("schema", "PUBLIC"),
        )
        cursor = conn.cursor()
        cursor.execute("SHOW TABLES")
        tables = []
        for row in cursor.fetchall():
            table_name = row[1]
            cursor.execute(f"DESCRIBE TABLE {table_name}")
            columns = [{"name": r[0], "type": r[1]} for r in cursor.fetchall()]
            tables.append({"name": table_name, "columns": columns})
        conn.close()
        return {"tables": tables}
