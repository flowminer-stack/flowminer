"""
Database connector for SQL data sources.
Supports PostgreSQL, MySQL, and SQL Server via SQLAlchemy.
"""

import asyncio
import logging
import os
import re
import uuid

import pandas as pd
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL

from app.services.connectors.base import BaseConnector, ConnectorMeta
from app.services.connectors.net_policy import acheck_host

# Safe SQL identifier: letters, digits, underscores, optional single dot
# between schema and table. Rejects ';', '--', spaces, quotes — i.e. the
# character classes that appear in every real SQL-injection PoC.
_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?$")


def _assert_safe_ident(value: str, kind: str) -> str:
    """Reject anything that isn't a plain `[schema.]name` identifier."""
    if not isinstance(value, str) or not _SQL_IDENT_RE.match(value):
        raise ValueError(
            f"Unsafe SQL {kind}: {value!r}. "
            f"Only letters, digits and underscores are allowed "
            f"(optional single schema prefix)."
        )
    return value

logger = logging.getLogger(__name__)

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")

# Supported database dialects and their SQLAlchemy URL prefixes
DIALECT_MAP = {
    "postgresql": "postgresql",
    "postgres": "postgresql",
    "mysql": "mysql+pymysql",
    "mariadb": "mysql+pymysql",
    "mssql": "mssql+pyodbc",
    "sqlserver": "mssql+pyodbc",
}


CONNECT_TIMEOUT_SECONDS = 10

# Shown for every failure to open a connection. The driver's own message tells
# an open port from a closed one ("invalid response to SSL negotiation" vs
# "Connection refused"), which turned the test button into a port scanner. The
# detail goes to the server log instead.
CONNECT_FAILED_MESSAGE = (
    "Could not connect to the database. Check the host, port, database name "
    "and credentials, and that the server accepts connections from FlowMiner."
)


class DatabaseConnectError(ConnectionError):
    """Opening the connection failed. The message is safe to show users."""


def _build_connection_url(config: dict, pinned_ip: str | None = None) -> URL:
    """
    Build a SQLAlchemy connection URL from the config dict.

    Config keys:
        - dialect: str — database type (postgresql, mysql, mssql)
        - host: str — database host
        - port: int — database port
        - database: str — database name
        - user: str — database username
        - password: str — database password
        - driver: str (optional) — ODBC driver for SQL Server

    ``URL.create`` escapes every part, so a value such as
    ``database="x?host=10.0.0.5"`` stays a database name instead of becoming
    a driver option that names a second host.

    ``pinned_ip`` is the address the network check approved. MySQL connects to
    it directly so a second DNS answer can't move the connection.
    """
    dialect = str(config.get("dialect", "postgresql")).lower()
    sa_prefix = DIALECT_MAP.get(dialect)
    if sa_prefix is None:
        raise ValueError(
            f"Unsupported database dialect: '{dialect}'. "
            f"Supported: {list(DIALECT_MAP.keys())}"
        )

    database = config.get("database") or None
    if database is not None and (
        not isinstance(database, str) or any(ch in database for ch in "=?/\\\n\r\x00")
    ):
        # libpq reads a dbname holding "=" or a URI as a whole connection
        # string, which could name another host.
        raise ValueError(f"Invalid database name: {database!r}")

    host = config.get("host", "localhost")
    if sa_prefix.startswith("mysql") and pinned_ip:
        host = pinned_ip
    port = config.get("port")
    try:
        port = int(port) if port not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError(f"Invalid port: {port!r}") from None
    query: dict[str, str] = {}
    # For SQL Server, add ODBC driver if specified
    if dialect in ("mssql", "sqlserver"):
        query["driver"] = config.get("driver") or "ODBC Driver 17 for SQL Server"

    return URL.create(
        sa_prefix,
        username=config.get("user") or None,
        password=config.get("password") or None,
        host=host,
        port=port,
        database=database,
        query=query,
    )


def _connect_args(url: URL, pinned_ip: str | None) -> dict:
    """Driver connect timeouts, and the pinned address for PostgreSQL."""
    name = url.drivername
    if name.startswith("postgresql"):
        args: dict = {"connect_timeout": CONNECT_TIMEOUT_SECONDS}
        if pinned_ip:
            # libpq connects to hostaddr and keeps host for TLS and auth.
            args["hostaddr"] = pinned_ip
        return args
    if name.startswith("mysql"):
        return {"connect_timeout": CONNECT_TIMEOUT_SECONDS}
    if name.startswith("mssql"):
        return {"timeout": CONNECT_TIMEOUT_SECONDS}
    return {}


async def checked_engine(config: dict):
    """Check the host against the connector network policy, then build an
    engine pinned to the approved address, with a connect timeout."""
    ips = await acheck_host(str(config.get("host") or "localhost"))
    pinned = ips[0] if ips else None
    url = _build_connection_url(config, pinned)
    return create_engine(url, connect_args=_connect_args(url, pinned), pool_pre_ping=True)


def open_connection(engine, log_label: str):
    """``engine.connect()`` that hides the driver's message from the caller."""
    try:
        return engine.connect()
    except Exception as e:
        logger.warning("%s: connection failed: %s", log_label, e)
        engine.dispose()
        raise DatabaseConnectError(CONNECT_FAILED_MESSAGE) from None


class DatabaseConnector(BaseConnector):
    """Connector for SQL database data sources (PostgreSQL, MySQL, SQL Server)."""

    meta = ConnectorMeta(
        id="postgresql",
        label="PostgreSQL",
        category="db",
        mapping_mode="manual",
        supports_incremental=True,
        variants={
            "postgresql": "PostgreSQL",
            "mysql": "MySQL",
            "sqlserver": "SQL Server",
            "oracle": "Oracle DB",
        },
    )

    host_fields = ("host",)

    async def test_connection(self, config: dict) -> dict:
        """
        Test the database connection.

        Config keys: dialect, host, port, database, user, password
        """
        try:
            engine = await checked_engine(config)
        except ValueError as e:
            return {"success": False, "message": str(e)}

        def _run() -> None:
            with open_connection(engine, "Database connection test") as conn:
                conn.execute(text("SELECT 1"))
            engine.dispose()

        try:
            await asyncio.to_thread(_run)
        except DatabaseConnectError as e:
            return {"success": False, "message": str(e)}
        except Exception as e:
            logger.warning(f"Database connection test failed: {e}")
            return {"success": False, "message": CONNECT_FAILED_MESSAGE}
        return {
            "success": True,
            "message": f"Successfully connected to {config.get('dialect', 'database')} "
            f"at {config.get('host', 'localhost')}.",
        }

    async def get_schema(self, config: dict) -> dict:
        """
        Query the database to get available tables and their columns.

        Config keys: dialect, host, port, database, user, password
            Optional: schema (database schema name, default varies by dialect)

        Returns:
            {"tables": [{"name": str, "columns": [{"name": str, "type": str}, ...]}, ...]}
        """
        engine = await checked_engine(config)
        db_schema = config.get("schema", None)

        def _run() -> dict:
            with open_connection(engine, "Database schema") as conn:
                inspector = inspect(conn)
                tables = []
                for table_name in inspector.get_table_names(schema=db_schema):
                    columns = [
                        {"name": col_info["name"], "type": str(col_info["type"])}
                        for col_info in inspector.get_columns(table_name, schema=db_schema)
                    ]
                    tables.append({"name": table_name, "columns": columns})
            engine.dispose()
            return {"tables": tables}

        try:
            return await asyncio.to_thread(_run)
        except DatabaseConnectError:
            raise
        except Exception as e:
            logger.error(f"Error getting database schema: {e}", exc_info=True)
            raise

    async def fetch_data(self, config: dict, column_mapping: dict, since=None) -> str:
        """
        Execute a SQL query or read a table, and save the result as a Parquet file.

        Config keys: dialect, host, port, database, user, password
            Plus one of:
            - query: str — SQL query to execute
            - table: str — table name to read (with optional where_clause)
            - where_clause: str (optional) — WHERE clause for table reads
            - incremental_column: str (optional) — timestamp column used for
              incremental syncs. If set AND ``since`` is provided, only rows
              where this column is > since are fetched.

        Args:
            config: connector config dict
            column_mapping: dict mapping logical columns to source columns
                (used to select only needed columns if no query is provided)
            since: last successful sync time (``datetime``). Hint for
                incremental fetching — ignored unless ``incremental_column``
                is set in the config.

        Returns:
            Path to the saved Parquet file in the upload directory.
        """
        engine = await checked_engine(config)
        return await asyncio.to_thread(
            self._fetch_sync, engine, config, column_mapping, since
        )

    def _fetch_sync(self, engine, config: dict, column_mapping: dict, since) -> str:
        try:
            open_connection(engine, "Database fetch").close()

            query = config.get("query")
            table = config.get("table")
            incremental_col = config.get("incremental_column")

            if query:
                # User-supplied raw SQL. Restrict to a single read-only
                # SELECT/WITH statement so a connector operator cannot
                # escalate into arbitrary DDL/DML on the upstream DB.
                # Multi-statement queries are refused outright.
                stripped = query.strip().rstrip(";")
                if ";" in stripped:
                    raise ValueError(
                        "connector query may not contain ';' — single "
                        "statement only."
                    )
                first = stripped.lstrip().split(None, 1)[0].upper() if stripped else ""
                if first not in {"SELECT", "WITH"}:
                    raise ValueError(
                        "connector query must start with SELECT or WITH."
                    )
                params: dict = {}
                if incremental_col and since is not None:
                    params["since"] = since
                df = pd.read_sql(text(stripped), engine, params=params or None)
            elif table:
                # Validate the table name as a plain identifier — the
                # old code f-stringed an arbitrary value inside double
                # quotes, which broke on a name containing `"`.
                _assert_safe_ident(table, "table name")

                select_cols = "*"
                if column_mapping:
                    cols = [
                        _assert_safe_ident(v, "column name")
                        for v in column_mapping.values()
                        if v is not None
                    ]
                    if cols:
                        select_cols = ", ".join(f'"{c}"' for c in cols)

                sql = f'SELECT {select_cols} FROM "{table}"'

                conditions: list[str] = []
                params: dict = {}

                # Incremental filter — only fetch rows newer than last sync.
                if incremental_col and since is not None:
                    _assert_safe_ident(incremental_col, "column name")
                    conditions.append(f'"{incremental_col}" > :since')
                    params["since"] = since

                # where_clause is no longer concatenated into SQL. The
                # old behaviour of f-stringing a user-supplied WHERE
                # fragment was a direct SQL-injection vector: a
                # configured where_clause of
                #     "1=1 UNION SELECT username,password,NULL FROM users--"
                # ended up inside the generated SELECT verbatim.
                # Callers that need custom filtering should use the
                # ``query`` field instead (which is now SELECT-only
                # and single-statement).
                where_clause = config.get("where_clause")
                if where_clause:
                    logger.warning(
                        "Ignoring where_clause on connector: raw WHERE "
                        "fragments are no longer supported. Move the "
                        "filter into the query field instead."
                    )

                if conditions:
                    sql += " WHERE " + " AND ".join(conditions)

                df = pd.read_sql(text(sql), engine, params=params or None)
            else:
                engine.dispose()
                raise ValueError(
                    "Config must include either 'query' or 'table' to fetch data."
                )

            engine.dispose()

            if df.empty:
                raise ValueError("Query returned no results.")

            # Ensure upload directory exists
            os.makedirs(UPLOAD_DIR, exist_ok=True)

            # Save as Parquet
            dest_name = f"{uuid.uuid4().hex}_db_export.parquet"
            dest_path = os.path.join(UPLOAD_DIR, dest_name)
            df.to_parquet(dest_path, index=False)

            logger.info(
                f"Database data saved to {dest_path} ({len(df)} rows, "
                f"{len(df.columns)} columns)"
            )
            return dest_path

        except Exception as e:
            logger.error(f"Error fetching database data: {e}", exc_info=True)
            raise
