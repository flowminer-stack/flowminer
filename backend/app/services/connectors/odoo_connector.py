"""
Odoo connector.
Reads state-change history directly from an Odoo PostgreSQL database using
the mail_tracking_value + mail_message tables.
"""

import asyncio
import logging
import os
import re
import uuid

import pandas as pd
from sqlalchemy import text

from app.services.connectors.base import BaseConnector, ConnectorMeta, EmptyResultError
from app.services.connectors.database_connector import (
    CONNECT_FAILED_MESSAGE,
    DatabaseConnector,
    DatabaseConnectError,
    checked_engine,
    open_connection,
)

logger = logging.getLogger(__name__)

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")
CONNECTOR_DIR = os.path.join(UPLOAD_DIR, "connectors")

# SQL that fetches all tracked state changes for a given Odoo model
_TRACKING_QUERY = """
SELECT
    mm.res_id                                                          AS case_id,
    mm.subtype_id,
    mtv.field_desc                                                     AS field_changed,
    COALESCE(
        mtv.new_value_char,
        mtv.new_value_text,
        CAST(mtv.new_value_integer AS TEXT)
    )                                                                  AS new_value,
    mm.date                                                            AS timestamp,
    rp.name                                                            AS resource
FROM mail_message mm
LEFT JOIN mail_tracking_value mtv ON mtv.mail_message_id = mm.id
LEFT JOIN res_partner             rp  ON rp.id = mm.author_id
WHERE mm.model = :model
  AND mm.message_type = 'notification'
ORDER BY mm.date
"""

# Well-known Odoo models that are interesting for process mining
_KNOWN_MODELS = [
    "sale.order",
    "purchase.order",
    "account.move",
    "helpdesk.ticket",
    "mrp.production",
    "project.task",
    "stock.picking",
    "hr.leave",
]


def _pg_config(config: dict) -> dict:
    """The Odoo config in the database connector's shape (PostgreSQL)."""
    return {
        "dialect": "postgresql",
        "host": config.get("host", "localhost"),
        "port": config.get("port", 5432),
        "database": config.get("database", ""),
        "user": config.get("user", ""),
        "password": config.get("password", ""),
    }


# Tables of Odoo itself: settings, access rights, screens, mail queues.
_TECHNICAL = re.compile(r"^(ir|bus|base|mail|res_(config|groups|users_log|company)|web|digest|fetchmail|sms|iap|auth|privacy|spreadsheet)_|_rel$")
_HISTORY = "_history"
_HISTORY_COLUMNS = [("record_id", "INTEGER"), ("field", "TEXT"), ("old_value", "TEXT"), ("new_value", "TEXT"),
                    ("changed_at", "TIMESTAMP"), ("author_full_name", "TEXT")]


def _history_sql(columns: set[str]) -> str:
    """Every tracked change of one kind of document. Odoo renamed the columns
    of this table between versions, so it is written for the ones there."""
    link = next((c for c in ("field_id", "field") if c in columns), None)
    if "field_desc" in columns:
        name, join = "v.field_desc", ""
    elif link:
        name, join = "f.name", f"LEFT JOIN ir_model_fields f ON f.id = v.{link} "
    else:
        name, join = "NULL", ""

    def value(side: str) -> str:
        kinds = [k for k in ("char", "text", "datetime", "float", "monetary", "integer") if f"{side}_value_{k}" in columns]
        return "COALESCE(" + ", ".join(f"CAST(v.{side}_value_{k} AS TEXT)" for k in kinds) + ")" if kinds else "NULL"

    return (f"SELECT m.res_id AS record_id, CAST({name} AS TEXT) AS field, {value('old')} AS old_value, "
            f"{value('new')} AS new_value, m.date AS changed_at, p.name AS author_full_name "
            f"FROM mail_tracking_value v JOIN mail_message m ON m.id = v.mail_message_id {join}"
            "LEFT JOIN res_partner p ON p.id = m.author_id WHERE m.model = :model")


class OdooConnector(BaseConnector):
    """Connector for Odoo — reads state changes from mail tracking tables."""

    meta = ConnectorMeta(id="odoo", label="Odoo", category="erp", mapping_mode="auto")
    host_fields = ("host",)
    object_field = "model"

    supports_discovery = True

    def __init__(self):
        super().__init__()
        self._db = DatabaseConnector()
        self._models: dict[str, str] = {}  # history table -> Odoo model
        self._tracking: set[str] = set()

    async def list_objects(self, config: dict) -> list[dict]:
        """The business tables, and for each kind of document with tracked
        fields its history as a table of its own."""
        cfg = _pg_config(config)
        tables = await self._db.discover(cfg)
        found = {t["name"]: t for t in tables}
        out = [t for t in tables if not _TECHNICAL.search(t["name"])]
        if not {"mail_message", "mail_tracking_value"} <= set(found):
            return out
        self._tracking = {c["name"] for c in found["mail_tracking_value"]["columns"]}
        counts = await self._run(cfg, "SELECT m.model, COUNT(*) AS n FROM mail_tracking_value v "
                                      "JOIN mail_message m ON m.id = v.mail_message_id "
                                      "WHERE m.model IS NOT NULL GROUP BY m.model", {})
        for model, n in counts.itertuples(index=False):
            table = model.replace(".", "_")
            self._models[table + _HISTORY] = model
            out.append({
                "name": table + _HISTORY, "label": f"Every tracked change of a field of {model}", "row_count": int(n),
                "columns": [{"name": c, "type": t} for c, t in _HISTORY_COLUMNS], "looks_like_event_log": True,
                "foreign_keys": [{"column": "record_id", "ref_table": table, "ref_column": "id"}] if table in found else [],
            })
        return out

    async def _run(self, cfg: dict, sql: str, params: dict) -> pd.DataFrame:
        engine = await checked_engine(cfg)

        def _read() -> pd.DataFrame:
            try:
                with open_connection(engine, "Odoo read") as conn:
                    return pd.read_sql(text(sql), conn, params=params)
            finally:
                engine.dispose()

        return await asyncio.to_thread(_read)

    async def _history_of(self, config: dict, table: str) -> str | None:
        if table.endswith(_HISTORY) and not self._models:
            await self.list_objects(config)
        return self._models.get(table)

    async def lookup(self, config: dict, table: str, columns: list[dict], *, column: str | None = None,
                     values: list | None = None, contains: bool = False, limit: int = 1000):
        cfg, model = _pg_config(config), await self._history_of(config, table)
        if model is None:
            return await self._db.lookup(cfg, table, columns, column=column, values=values, contains=contains, limit=limit)
        params: dict = {"model": model}
        sql = f"SELECT * FROM ({_history_sql(self._tracking)}) h"
        if column is not None:
            if column not in dict(_HISTORY_COLUMNS):
                raise ValueError(f"There is no column {column!r} in {table}.")
            params |= {f"v{i}": str(v) for i, v in enumerate(values or [])}
            sql += f" WHERE CAST(h.{column} AS TEXT) IN ({', '.join(f':v{i}' for i in range(len(values or [])))})"
        return await self._run(cfg, f"{sql} LIMIT {int(limit)}", params)

    async def read_table(self, config: dict, table: str, columns: list[str]) -> str:
        cfg, model = _pg_config(config), await self._history_of(config, table)
        if model is None:
            return await self._db.read_table(cfg, table, columns)
        df = await self._run(cfg, _history_sql(self._tracking), {"model": model})
        os.makedirs(CONNECTOR_DIR, exist_ok=True)
        path = os.path.join(CONNECTOR_DIR, f"{uuid.uuid4().hex}_odoo_history.parquet")
        await asyncio.to_thread(lambda: df[columns].to_parquet(path, index=False))
        return path

    # ------------------------------------------------------------------
    # BaseConnector interface
    # ------------------------------------------------------------------

    def get_default_column_mapping(self, config: dict) -> dict | None:
        return {
            "case_id_column": "Case ID",
            "activity_column": "Activity",
            "timestamp_column": "Timestamp",
            "resource_column": "Resource",
        }

    async def test_connection(self, config: dict) -> dict:
        """
        Verify PostgreSQL connectivity by executing SELECT 1.

        Required config keys: host, database, user, password
        Optional: port (default 5432)
        """
        for key in ("host", "database", "user", "password"):
            if not config.get(key):
                raise ValueError(f"Config must include '{key}'.")

        try:
            engine = await checked_engine(_pg_config(config))

            def _run() -> None:
                with open_connection(engine, "Odoo connection test") as conn:
                    conn.execute(text("SELECT 1"))
                engine.dispose()

            await asyncio.to_thread(_run)
            return {
                "success": True,
                "message": (
                    f"Connected to Odoo database '{config['database']}' "
                    f"at {config['host']}:{config.get('port', 5432)}."
                ),
            }
        except (ValueError, DatabaseConnectError) as e:
            return {"success": False, "message": str(e)}
        except Exception as e:
            logger.error(f"OdooConnector.test_connection error: {e}", exc_info=True)
            return {"success": False, "message": CONNECT_FAILED_MESSAGE}

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        """
        Query mail tracking tables for state changes on the configured Odoo model.

        Required config keys: host, database, user, password, model
        Optional: port (default 5432)

        Returns:
            Path to the saved CSV file.
        """
        for key in ("host", "database", "user", "password", "model"):
            if not config.get(key):
                raise ValueError(f"Config must include '{key}'.")

        model = config["model"]

        engine = await checked_engine(_pg_config(config))

        def _run() -> pd.DataFrame:
            with open_connection(engine, "Odoo fetch") as conn:
                frame = pd.read_sql(text(_TRACKING_QUERY), conn, params={"model": model})
            engine.dispose()
            return frame

        try:
            df = await asyncio.to_thread(_run)
        except Exception as e:
            logger.error(f"OdooConnector.fetch_data error: {e}", exc_info=True)
            raise

        if df.empty:
            raise EmptyResultError(f"No tracking events found for Odoo model '{model}'.")

        # Rename to process-mining-friendly column names
        df = df.rename(columns={
            "case_id":      "Case ID",
            "field_changed": "Field Changed",
            "new_value":    "Activity",
            "timestamp":    "Timestamp",
            "resource":     "Resource",
        })

        os.makedirs(CONNECTOR_DIR, exist_ok=True)
        dest_name = f"{uuid.uuid4().hex}_odoo_export.csv"
        dest_path = os.path.join(CONNECTOR_DIR, dest_name)
        df.to_csv(dest_path, index=False)

        logger.info(
            f"OdooConnector: saved {len(df)} events for model '{model}' to {dest_path}"
        )
        return dest_path

    async def get_schema(self, config: dict) -> dict:
        """
        List available Odoo models from the ir_model table.

        Falls back to a hardcoded list of common models if the query fails
        (e.g. insufficient permissions).
        """
        try:
            engine = await checked_engine(_pg_config(config))
            query = text(
                "SELECT model, name FROM ir_model ORDER BY model"
            )

            def _run() -> pd.DataFrame:
                with open_connection(engine, "Odoo schema") as conn:
                    frame = pd.read_sql(query, conn)
                engine.dispose()
                return frame

            df = await asyncio.to_thread(_run)

            tables = [
                {
                    "name": row["model"],
                    "columns": [
                        {"name": "Case ID",       "type": "integer"},
                        {"name": "Field Changed",  "type": "string"},
                        {"name": "Activity",       "type": "string"},
                        {"name": "Timestamp",      "type": "datetime"},
                        {"name": "Resource",       "type": "string"},
                    ],
                }
                for _, row in df.iterrows()
            ]
            return {"tables": tables}

        except Exception as e:
            logger.warning(f"OdooConnector.get_schema: could not query ir_model, using defaults: {e}")

        # Fallback: return well-known models
        default_columns = [
            {"name": "Case ID",      "type": "integer"},
            {"name": "Field Changed", "type": "string"},
            {"name": "Activity",     "type": "string"},
            {"name": "Timestamp",    "type": "datetime"},
            {"name": "Resource",     "type": "string"},
        ]
        return {
            "tables": [
                {"name": model, "columns": default_columns}
                for model in _KNOWN_MODELS
            ]
        }
