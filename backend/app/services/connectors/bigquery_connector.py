"""
BigQuery connector: query event data from Google BigQuery.

Config keys:
    - project_id: str — GCP project ID
    - credentials_json: str — Contents of the service-account JSON key. A file
      path is refused: the backend must not open files a user names.
    - query: str — SQL query to extract event data
    - dataset: str — (optional) Default dataset
    - table: str — or a table in that dataset to read whole (the pick step
      saves it here)
"""

import json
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


def _service_account_info(config: dict) -> dict:
    raw = config.get("credentials_json")
    if isinstance(raw, dict):
        info = raw
    else:
        if not isinstance(raw, str) or not raw.strip().startswith("{"):
            raise ValueError(
                "credentials_json must be the contents of the service-account JSON key, not a file path"
            )
        try:
            info = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("credentials_json is not valid JSON") from None
    if not isinstance(info, dict) or info.get("type") != "service_account":
        raise ValueError("credentials_json is not a service-account key")
    return info


# Project ids are letters, digits and dashes (older ones carry a
# "domain:" prefix); dataset and table names are letters, digits,
# underscores and dashes.
_PROJECT_RE = re.compile(r"^(?:[A-Za-z0-9.-]+:)?[A-Za-z0-9-]+$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*$")


def table_sql(config: dict, table: str) -> str:
    """``SELECT *`` from a picked table, as `project.dataset.table`."""
    if not isinstance(table, str):
        raise ValueError(f"Invalid BigQuery table name: {table!r}")
    parts = table.split(".")
    if len(parts) == 1:
        parts = [config.get("dataset"), *parts]
    if len(parts) == 2:
        parts = [config.get("project_id"), *parts]
    if len(parts) != 3:
        raise ValueError(f"Invalid BigQuery table name: {table!r}")
    project, dataset, name = parts
    if not isinstance(project, str) or not _PROJECT_RE.match(project):
        raise ValueError(f"Invalid BigQuery project id: {project!r}")
    for value, kind in ((dataset, "dataset"), (name, "table name")):
        if not isinstance(value, str) or not _NAME_RE.match(value):
            raise ValueError(f"Invalid BigQuery {kind}: {value!r}")
    return f"SELECT * FROM `{project}.{dataset}.{name}`"


def source_sql(config: dict) -> str:
    """The SQL a sync runs: the query, or the whole picked table."""
    query = (config.get("query") or "").strip()
    if query:
        return query
    if config.get("table"):
        return table_sql(config, config["table"])
    raise ValueError("Pick a table or write a query for this BigQuery source.")


def _table_id(config: dict, table: str) -> str:
    """``project.dataset.table`` for a picked table, checked like table_sql."""
    return table_sql(config, table).removeprefix("SELECT * FROM `").removesuffix("`")


def _client(config: dict):
    """A BigQuery client built from the key in the config.

    Credentials go straight to the client instead of through the process-wide
    GOOGLE_APPLICATION_CREDENTIALS variable, which leaked one connector's key
    into every other request in the process.
    """
    from google.cloud import bigquery
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_info(_service_account_info(config))
    return bigquery.Client(project=config["project_id"], credentials=creds)


# BigQuery bills by the data a query reads, and a search runs many.
_MAX_BYTES = 10 * 1024**3


class BigQueryConnector(WarehouseTables, BaseConnector):

    meta = ConnectorMeta(id="bigquery", label="BigQuery", category="warehouse", mapping_mode="manual")
    object_field = "table"

    def validate_config(
        self, config: dict, *, project_id=None, at_create: bool = False
    ) -> dict:
        config = super().validate_config(config, project_id=project_id, at_create=at_create)
        if config.get("credentials_json") not in (None, ""):
            _service_account_info(config)
        return config

    def _dataset(self, config: dict, client=None) -> str:
        if config.get("dataset"):
            return config["dataset"]
        found = [d.dataset_id for d in (client or _client(config)).list_datasets(max_results=20)]
        if len(found) == 1:
            return found[0]
        raise ValueError("Say which dataset to look in. This project has " + (", ".join(found) or "none") + ".")

    def _catalog(self, config: dict) -> tuple[list[tuple], list[tuple]]:
        client = _client(config)
        config = {**config, "dataset": self._dataset(config, client)}
        inside = lambda name: _table_id(config, "x").removesuffix("x") + name  # noqa: E731
        columns = client.query(
            f"SELECT table_name, column_name, data_type FROM `{inside('INFORMATION_SCHEMA.COLUMNS')}` "
            "ORDER BY table_name, ordinal_position").result()
        # A record inside a row can't be compared or put in a log.
        columns = [tuple(r) for r in columns if not str(r[2]).startswith(("STRUCT", "ARRAY"))]
        try:
            from google.cloud.bigquery import DEFAULT_RETRY

            # The driver would otherwise repeat a failing query for minutes.
            soon = {"retry": DEFAULT_RETRY.with_timeout(20), "job_retry": None}
            rows = dict(tuple(r) for r in client.query(
                f"SELECT table_id, row_count FROM `{inside('__TABLES__')}`", **soon).result(timeout=20, **soon))
        except Exception as e:  # the counts only help to choose
            logger.info("BigQuery row counts unavailable: %s", type(e).__name__)
            rows = {}
        return [(t, rows.get(t)) for t in dict.fromkeys(c[0] for c in columns)], columns

    def _quoted(self, name: str) -> str:
        # Column names hold letters, digits and _, and names from the source's own list get here.
        if "`" in name or "\\" in name:
            raise ValueError(f"Invalid BigQuery column name: {name!r}")
        return f"`{name}`"

    def _from(self, config: dict, table: str) -> str:
        return f"`{_table_id({**config, 'dataset': self._dataset(config)}, table)}`"

    def _where_in(self, column: str, values: list[str]):
        return f"CAST({column} AS STRING) IN UNNEST(@wanted)", values

    def _where_contains(self, column: str, values: list[str]):
        return f"EXISTS(SELECT 1 FROM UNNEST(@wanted) w WHERE STRPOS(CAST({column} AS STRING), w) > 0)", values

    def _query(self, config: dict, sql: str, params=None) -> pd.DataFrame:
        from google.cloud import bigquery

        job = bigquery.QueryJobConfig(maximum_bytes_billed=_MAX_BYTES)
        if params is not None:
            job.query_parameters = [bigquery.ArrayQueryParameter("wanted", "STRING", params)]
        return _client(config).query(sql, job_config=job).to_dataframe()

    def _batches(self, config: dict, sql: str):
        yield from _client(config).query(sql).result().to_arrow_iterable()

    async def lookup(self, config: dict, table: str, columns: list[dict], *, column: str | None = None, **how) -> pd.DataFrame:
        import asyncio

        if column is not None:
            return await super().lookup(config, table, columns, column=column, **how)
        # Listing rows is free. A query with a LIMIT is billed for the table.
        await self._select(config, table, [c["name"] for c in columns])

        def _run() -> pd.DataFrame:
            client = _client(config)
            ref = client.get_table(_table_id({**config, "dataset": self._dataset(config, client)}, table))
            if ref.table_type != "TABLE":  # a view has no rows of its own
                return self._query(config, f"SELECT * FROM `{ref.full_table_id.replace(':', '.')}` LIMIT {int(how.get('limit', 1000))}")
            return client.list_rows(ref, max_results=int(how.get("limit", 1000))).to_dataframe()

        return unique_columns(await asyncio.to_thread(_run)).reindex(columns=[c["name"] for c in columns])

    async def test_connection(self, config: dict) -> dict:
        try:
            client = _client(config)
            client.query("SELECT 1").result()
            return {"success": True, "message": "Connected to BigQuery"}
        except ImportError:
            return {"success": False, "message": "google-cloud-bigquery not installed. Install with: pip install google-cloud-bigquery"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    async def preview(self, config: dict, *, table: str | None = None, query: str | None = None,
                      limit: int = 20):
        """Up to ``limit`` rows without a full scan: a picked table is read
        with the free row listing, a query is wrapped in a LIMIT."""
        import asyncio

        from app.services.connectors.database_connector import check_read_only_query

        table = table or (None if query else config.get("table"))
        query = query or (None if table else config.get("query"))
        if not table and not query:
            raise ValueError("Pick a table or write a query to preview.")
        sql = None
        ref = None
        if query:
            sql = f"SELECT * FROM ({check_read_only_query(query)}) AS fm_preview LIMIT {int(limit)}"
        else:
            ref = _table_id(config, table)

        def _run():
            client = _client(config)
            if sql is not None:
                df = client.query(sql).to_dataframe()
            else:
                df = client.list_rows(ref, max_results=int(limit)).to_dataframe()
            return unique_columns(df)

        return await asyncio.to_thread(_run)

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        query = source_sql(config)
        client = _client(config)
        df = client.query(query).to_dataframe()

        df = unique_columns(df)
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        file_path = os.path.join(UPLOAD_DIR, f"bigquery_{uuid.uuid4().hex[:8]}.parquet")
        df.to_parquet(file_path, index=False)
        logger.info(f"BigQuery: fetched {len(df)} rows → {file_path}")
        return file_path

    async def get_schema(self, config: dict) -> dict:
        client = _client(config)
        dataset = config.get("dataset")
        if not dataset:
            return {"tables": []}

        tables = []
        for table_ref in client.list_tables(dataset):
            table = client.get_table(table_ref)
            columns = [{"name": f.name, "type": f.field_type} for f in table.schema]
            tables.append({"name": table.table_id, "columns": columns})
        return {"tables": tables}
