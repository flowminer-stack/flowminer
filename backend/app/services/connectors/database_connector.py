"""
Database connector for SQL data sources.
Supports PostgreSQL, MySQL, and SQL Server via SQLAlchemy.
"""

import asyncio
import logging
import os
import re
import socket
import time
import uuid
from datetime import datetime, timezone

import pandas as pd
from sqlalchemy import (
    Text, bindparam, cast, column as sa_column, create_engine, inspect, literal_column, or_, select,
    table as sa_table, text,
)
from sqlalchemy.engine import URL
from sqlalchemy.engine.reflection import ObjectKind

from app.services.connectors.base import BaseConnector, ConnectorMeta, EmptyResultError
from app.services.connectors.column_roles import unique_columns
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


# Shown when the server answered and turned the account down. That is only
# said after a real database of this kind replied, so it tells nothing about
# other ports.
AUTH_FAILED_MESSAGE = (
    "The database rejected the user name or password."
)
AUTH_FAILED_HINT = (
    "Check the user name and password, and that this user may sign in to "
    "this database from FlowMiner."
)

# Driver messages and codes for a refused sign-in. PostgreSQL (psycopg2 and
# asyncpg): "password authentication failed for user", 'role "x" does not
# exist'. MySQL and MariaDB: error 1045 "Access denied for user". SQL Server:
# error 18456 "Login failed for user".
_AUTH_FAILED_RE = re.compile(
    r"password authentication failed|authentication failed for user|"
    r"role \S+ does not exist|access denied for user|login failed for user|\b18456\b",
    re.I,
)
_AUTH_FAILED_CODES = {1045, 18456}


def is_auth_failure(err: BaseException) -> bool:
    """True when the error says the server refused the user or password."""
    seen: set[int] = set()
    cur: BaseException | None = err
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        args = getattr(cur, "args", ()) or ()
        if args and isinstance(args[0], int) and args[0] in _AUTH_FAILED_CODES:
            return True
        if _AUTH_FAILED_RE.search(str(cur)):
            return True
        cur = getattr(cur, "orig", None) or cur.__cause__ or cur.__context__
    return False


DEFAULT_PORTS = {"postgresql": 5432, "postgres": 5432, "mysql": 3306, "mariadb": 3306,
                 "mssql": 1433, "sqlserver": 1433, "oracle": 1521}

# A full sync of a query that filters on ``:since`` reads everything after
# this date.
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def check_read_only_query(query: str) -> str:
    """Return the query without a trailing ';'. Refuse anything but one
    read-only SELECT or WITH statement."""
    stripped = (query or "").strip().rstrip(";")
    if ";" in stripped:
        raise ValueError("connector query may not contain ';' — single statement only.")
    first = stripped.lstrip().split(None, 1)[0].upper() if stripped else ""
    if first not in {"SELECT", "WITH"}:
        raise ValueError("connector query must start with SELECT or WITH.")
    return stripped


def _query_params(query: str, since) -> dict | None:
    """Bind ``:since`` when the query uses it: the last sync time on an
    incremental sync, 1970-01-01 on a full one."""
    if re.search(r"(?<!:):since\b", query):
        return {"since": since if since is not None else _EPOCH}
    return None


def _tcp_probe(ip: str, port: int, timeout: float) -> float:
    """Open and close a TCP connection. Return the time it took in ms."""
    start = time.monotonic()
    with socket.create_connection((ip, port), timeout=timeout):
        pass
    return (time.monotonic() - start) * 1000


def _table_ref(name: str, default_schema: str | None = None):
    """The table as a SQLAlchemy construct, so each dialect quotes it its
    own way. A bare name gets the config's ``schema`` (the one discovery
    listed it from); ``schema.table`` keeps its own."""
    _assert_safe_ident(name, "table name")
    schema, _, tname = name.rpartition(".")
    if not schema and default_schema:
        schema = _assert_safe_ident(str(default_schema), "schema name")
    return sa_table(tname, schema=schema or None)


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
        if is_auth_failure(e):
            raise DatabaseConnectError(AUTH_FAILED_MESSAGE) from None
        raise DatabaseConnectError(CONNECT_FAILED_MESSAGE) from None


def _row_estimates(conn, db_schema: str | None) -> dict:
    """Row counts per table where the database keeps an estimate. Never a
    full COUNT(*) on a real server: that can take minutes on a large table."""
    name = conn.dialect.name
    try:
        if name == "postgresql":
            rows = conn.execute(text(
                "SELECT c.relname, c.reltuples FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind IN ('r', 'p') AND n.nspname = COALESCE(:s, current_schema())"
            ), {"s": db_schema}).all()
        elif name == "mysql":
            rows = conn.execute(text(
                "SELECT table_name, table_rows FROM information_schema.tables "
                "WHERE table_schema = COALESCE(:s, DATABASE())"
            ), {"s": db_schema}).all()
        elif name == "mssql":
            rows = conn.execute(text(
                "SELECT t.name, SUM(p.rows) FROM sys.tables t "
                "JOIN sys.partitions p ON p.object_id = t.object_id AND p.index_id IN (0, 1) "
                "GROUP BY t.name"
            )).all()
        elif name == "sqlite":
            rows = []
            for (tname,) in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).all():
                count = conn.execute(select(literal_column("count(*)")).select_from(sa_table(tname))).scalar()
                rows.append((tname, count))
        else:
            return {}
    except Exception as e:  # no permission on the catalog: no estimates
        logger.info("Row estimates unavailable: %s", e)
        return {}
    out = {}
    for tname, count in rows:
        if count is not None and float(count) >= 0:
            out[str(tname)] = int(float(count))
    return out


# A lookup on a column without an index reads the whole table. On a busy
# server that has to stop by itself.
LOOKUP_SECONDS = 20


def _limit_reads(conn) -> None:
    """A time limit for the statements of this connection, and read-only
    where the database has a switch for it."""
    ms = LOOKUP_SECONDS * 1000
    wanted = {
        "postgresql": ["SET default_transaction_read_only = on", f"SET statement_timeout = {ms}"],
        "mysql": [f"SET SESSION max_execution_time = {ms}"],
    }.get(conn.dialect.name, [])
    for sql in wanted:
        try:
            conn.execute(text(sql))
            conn.commit()
        except Exception as e:  # MariaDB names it differently
            logger.info("Read limit not set: %s", e)
            conn.rollback()


def _as_type(values: list, sql_type: str) -> list:
    """Ids from one table as the type another table keeps them in: Postgres
    refuses to compare text with a number."""
    if re.search(r"CHAR|TEXT|CLOB|STRING|ENUM", sql_type):
        return [str(v) for v in values]
    if re.search(r"INT|NUMERIC|DECIMAL|NUMBER|SERIAL", sql_type):
        out = []
        for v in values:
            try:
                out.append(int(v))
            except (TypeError, ValueError):
                continue
        return out
    return list(values)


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
    object_field = "table"
    supports_discovery = True

    def validate_config(self, config: dict, *, project_id=None, at_create: bool = False) -> dict:
        config = super().validate_config(config, project_id=project_id, at_create=at_create)
        if config.get("query"):
            check_read_only_query(str(config["query"]))
        return config

    async def probe_reach(self, config: dict) -> str | None:
        import ipaddress

        ips = await acheck_host(str(config.get("host") or "localhost"))
        if not ips or not ipaddress.ip_address(ips[0]).is_global:
            # An allowlisted private address: a separate reach check would
            # tell open ports from closed ones on the internal network, which
            # the connect errors are careful not to do. Sign-in covers it.
            return None
        dialect = str(config.get("dialect", "postgresql")).lower()
        try:
            port = int(config.get("port") or DEFAULT_PORTS.get(dialect, 5432))
        except (TypeError, ValueError):
            raise ValueError(f"Invalid port: {config.get('port')!r}") from None
        host = config.get("host") or "localhost"
        try:
            ms = await asyncio.to_thread(_tcp_probe, ips[0], port, 5.0)
        except OSError as e:
            logger.info("Database reach check failed: %s", e)
            raise ConnectionError(f"Couldn't reach {host} on port {port}.") from None
        return f"Reached {host} in {ms:.0f} ms."

    async def discover(self, config: dict) -> list[dict]:
        from app.services.connectors.column_roles import looks_like_event_log

        engine = await checked_engine(config)
        db_schema = config.get("schema") or None

        def _run() -> list[dict]:
            with open_connection(engine, "Database discovery") as conn:
                inspector = inspect(conn)
                estimates = _row_estimates(conn, db_schema)
                out = []
                # One query for all tables: a schema can hold thousands.
                tables = inspector.get_multi_columns(schema=db_schema, kind=ObjectKind.ANY)
                try:
                    keys = inspector.get_multi_foreign_keys(schema=db_schema)
                except Exception as e:  # no permission on the catalog
                    logger.info("Foreign keys unavailable: %s", e)
                    keys = {}
                for (_, name), found in sorted(tables.items(), key=lambda t: t[0][1]):
                    cols = [{"name": c["name"], "type": str(c["type"])} for c in found]
                    out.append({
                        "name": name,
                        "columns": cols,
                        "row_count": estimates.get(name),
                        "looks_like_event_log": looks_like_event_log(cols),
                        "foreign_keys": [
                            {"column": k["constrained_columns"][0], "ref_table": k["referred_table"],
                             "ref_column": k["referred_columns"][0]}
                            for k in keys.get((_, name)) or []
                            if len(k["constrained_columns"]) == 1 == len(k["referred_columns"])
                        ],
                    })
            engine.dispose()
            return out

        return await asyncio.to_thread(_run)

    async def describe_object(self, config: dict, table: str) -> list[dict]:
        found = next((t for t in await self.discover(config) if t["name"] == table), None)
        if found is None:
            raise ValueError(f"The database has no table '{table}'.")
        return found["columns"]

    async def lookup(self, config: dict, table: str, columns: list[dict], *, column: str | None = None,
                     values: list | None = None, contains: bool = False, limit: int = 1000):
        engine = await checked_engine(config)
        types = {c["name"]: c["type"].upper() for c in columns}
        stmt = select(*[sa_column(n) for n in types]).select_from(_table_ref(table, config.get("schema")))
        if column is not None:
            col = sa_column(column)
            if contains:
                stmt = stmt.where(or_(*[cast(col, Text).contains(str(v), autoescape=True) for v in values or []]))
            else:
                stmt = stmt.where(col.in_(_as_type(values or [], types.get(column, ""))))
        stmt = stmt.limit(limit)

        def _run():
            try:
                with open_connection(engine, "Database lookup") as conn:
                    _limit_reads(conn)
                    return unique_columns(pd.read_sql(stmt, conn))
            finally:
                engine.dispose()

        return await asyncio.to_thread(_run)

    async def read_table(self, config: dict, table: str, columns: list[str]) -> str:
        cfg = {k: v for k, v in config.items() if k not in ("query", "incremental_column", "where_clause")}
        return await self.fetch_data({**cfg, "table": table}, {str(i): c for i, c in enumerate(columns)})

    async def preview(self, config: dict, *, table: str | None = None, query: str | None = None,
                      limit: int = 20):
        table = table or (None if query else config.get("table"))
        query = query or (None if table else config.get("query"))
        if not table and not query:
            raise ValueError("Pick a table or write a query to preview.")
        engine = await checked_engine(config)

        def _run():
            try:
                if query:
                    q = check_read_only_query(query)
                    stmt = select(literal_column("*")).select_from(
                        text(q).columns().subquery("fm_preview")
                    ).limit(limit)
                    params = _query_params(q, None) or {}
                    with open_connection(engine, "Database preview") as conn:
                        return unique_columns(pd.read_sql(stmt, conn, params=params or None))
                ref = _table_ref(table, config.get("schema"))
                stmt = select(literal_column("*")).select_from(ref).limit(limit)
                with open_connection(engine, "Database preview") as conn:
                    return unique_columns(pd.read_sql(stmt, conn))
            finally:
                engine.dispose()

        return await asyncio.to_thread(_run)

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
                # User-supplied raw SQL. Restricted to a single read-only
                # SELECT/WITH statement so a connector operator cannot
                # escalate into arbitrary DDL/DML on the upstream DB.
                stripped = check_read_only_query(query)
                df = pd.read_sql(text(stripped), engine, params=_query_params(stripped, since))
            elif table:
                # Validate the table name as a plain identifier — the
                # old code f-stringed an arbitrary value inside double
                # quotes, which broke on a name containing `"`.
                _assert_safe_ident(table, "table name")

                ref = _table_ref(table, config.get("schema"))
                cols = []
                if column_mapping:
                    names = dict.fromkeys(
                        _assert_safe_ident(v, "column name")
                        for v in column_mapping.values()
                        if v is not None
                    )
                    cols = [sa_column(n) for n in names]
                stmt = select(*cols).select_from(ref) if cols else select(literal_column("*")).select_from(ref)

                # Incremental filter, only rows newer than the last sync.
                if incremental_col and since is not None:
                    _assert_safe_ident(incremental_col, "column name")
                    stmt = stmt.where(sa_column(incremental_col) > bindparam("since", value=since))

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

                with engine.connect() as conn:
                    df = pd.read_sql(stmt, conn)
            else:
                engine.dispose()
                raise ValueError(
                    "Config must include either 'query' or 'table' to fetch data."
                )

            engine.dispose()

            if df.empty:
                raise EmptyResultError("Query returned no results.")

            # SELECT * over a JOIN repeats column names; Parquet refuses
            # them and the mapping couldn't tell them apart.
            df = unique_columns(df)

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
