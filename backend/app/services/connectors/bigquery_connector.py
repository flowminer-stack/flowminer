"""
BigQuery connector: query event data from Google BigQuery.

Config keys:
    - project_id: str — GCP project ID
    - credentials_json: str — Contents of the service-account JSON key. A file
      path is refused: the backend must not open files a user names.
    - query: str — SQL query to extract event data
    - dataset: str — (optional) Default dataset
"""

import json
import logging
import os
import uuid

import pandas as pd

from app.services.connectors.base import BaseConnector, ConnectorMeta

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


class BigQueryConnector(BaseConnector):

    meta = ConnectorMeta(id="bigquery", label="BigQuery", category="warehouse", mapping_mode="manual")

    def validate_config(
        self, config: dict, *, project_id=None, at_create: bool = False
    ) -> dict:
        config = super().validate_config(config, project_id=project_id, at_create=at_create)
        if config.get("credentials_json") not in (None, ""):
            _service_account_info(config)
        return config

    async def test_connection(self, config: dict) -> dict:
        try:
            client = _client(config)
            client.query("SELECT 1").result()
            return {"success": True, "message": "Connected to BigQuery"}
        except ImportError:
            return {"success": False, "message": "google-cloud-bigquery not installed. Install with: pip install google-cloud-bigquery"}
        except Exception as e:
            return {"success": False, "message": str(e)}

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        client = _client(config)
        query = config.get("query", "")
        if not query:
            raise ValueError("No query specified in BigQuery connector config")

        df = client.query(query).to_dataframe()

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
