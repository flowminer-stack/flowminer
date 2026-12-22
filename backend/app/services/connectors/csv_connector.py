"""
CSV file connector.
Handles reading and previewing CSV files as a data source.

The file must sit in the connector project's upload folder,
``<UPLOAD_DIR>/<project_id>/``. ``validate_config`` resolves ``file_path``
there (relative paths too) and the API calls it at create, update, test,
schema and sync, so the methods below only ever see a checked real path.
"""

import logging
import os
import shutil
import uuid
from pathlib import Path

import pandas as pd

from app.services.connectors.base import BaseConnector, ConnectorMeta
from app.services.connectors.record_source import RecordSource
from app.services.connectors.net_policy import resolve_project_file

logger = logging.getLogger(__name__)

# Default storage directory for imported files
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")

CSV_SUFFIXES = (".csv", ".tsv", ".txt")

# Key under which ``validate_config`` stores the checked real path. It is an
# object, not a string, so no stored or user-supplied JSON config can carry it.
RESOLVED_PATH_KEY = object()


def _checked_path(config: dict) -> str:
    """The checked file path ``validate_config`` stored in the config.

    Refuses a config that did not go through ``validate_config``: a raw
    ``file_path`` is never opened.
    """
    path = config.get(RESOLVED_PATH_KEY)
    if not path:
        raise ValueError("The connector config was not validated")
    return path


class CsvConnector(RecordSource, BaseConnector):
    """Connector for CSV file data sources."""

    meta = ConnectorMeta(id="csv_watch", label="CSV Watch", category="file", mapping_mode="manual")

    def validate_config(
        self, config: dict, *, project_id=None, at_create: bool = False
    ) -> dict:
        config = super().validate_config(config, project_id=project_id, at_create=at_create)
        config[RESOLVED_PATH_KEY] = resolve_project_file(
            config.get("file_path", ""), project_id, suffixes=CSV_SUFFIXES
        )
        return config

    search_rows = None  # it is a local file, so look through all of it

    async def resources(self, config: dict) -> list[dict]:
        return [{"name": Path(_checked_path(config)).stem}]

    async def read_records(self, config: dict, resource: str, *, limit=None, where=None) -> pd.DataFrame:
        import asyncio

        def _run() -> pd.DataFrame:
            how = {"sep": config.get("delimiter") or ",", "nrows": limit, "low_memory": False}
            try:
                df = pd.read_csv(_checked_path(config), encoding=config.get("encoding") or "utf-8", **how)
            except UnicodeDecodeError:
                df = pd.read_csv(_checked_path(config), encoding="latin-1", **how)
            return df

        return await asyncio.to_thread(_run)

    async def test_connection(self, config: dict) -> dict:
        """
        Test if the CSV file exists and is readable.

        Config keys:
            - file_path: str — the CSV file, inside the project's upload folder
            - encoding: str (optional) — file encoding, default "utf-8"
        """
        try:
            file_path = _checked_path(config)
        except ValueError as e:
            return {"success": False, "message": str(e)}

        # Try to read the first few rows to verify the file is parseable
        encoding = config.get("encoding", "utf-8")
        delimiter = config.get("delimiter")
        try:
            read_kwargs = {"encoding": encoding, "nrows": 5}
            if delimiter:
                read_kwargs["sep"] = delimiter
            pd.read_csv(file_path, **read_kwargs)
            return {"success": True, "message": "CSV file is readable."}
        except UnicodeDecodeError:
            # Try fallback encoding
            try:
                read_kwargs["encoding"] = "latin-1"
                pd.read_csv(file_path, **read_kwargs)
                return {
                    "success": True,
                    "message": "CSV file is readable (using latin-1 encoding).",
                }
            except Exception as e:
                return {"success": False, "message": f"Cannot read CSV file: {e}"}
        except Exception as e:
            return {"success": False, "message": f"Cannot read CSV file: {e}"}

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        """
        Copy the project's CSV file to a new file in the upload directory.

        Config keys:
            - file_path: str — the CSV file, inside the project's upload folder
            - encoding: str (optional) — file encoding
            - delimiter: str (optional) — column delimiter

        Returns:
            Path to the CSV file in the upload directory.
        """
        source = Path(_checked_path(config))

        # Ensure upload directory exists
        os.makedirs(UPLOAD_DIR, exist_ok=True)

        # Copy the file so later edits to the watched file don't change the
        # synced log under the analyses that use it.
        dest_name = f"{uuid.uuid4().hex}_{source.name}"
        dest_path = os.path.join(UPLOAD_DIR, dest_name)
        shutil.copy2(str(source), dest_path)

        logger.info(f"CSV file copied to {dest_path}")
        return dest_path

    async def get_schema(self, config: dict) -> dict:
        """
        Get the column schema of the CSV file.

        Returns:
            {"tables": [{"name": filename, "columns": [{"name": col, "type": dtype}, ...]}]}
        """
        file_path = _checked_path(config)

        encoding = config.get("encoding", "utf-8")
        delimiter = config.get("delimiter")

        try:
            read_kwargs = {"encoding": encoding, "nrows": 100}
            if delimiter:
                read_kwargs["sep"] = delimiter

            try:
                df = pd.read_csv(file_path, **read_kwargs)
            except UnicodeDecodeError:
                read_kwargs["encoding"] = "latin-1"
                df = pd.read_csv(file_path, **read_kwargs)

            columns = []
            for col_name, dtype in df.dtypes.items():
                columns.append(
                    {
                        "name": str(col_name),
                        "type": str(dtype),
                    }
                )

            file_name = Path(file_path).name

            return {
                "tables": [
                    {
                        "name": file_name,
                        "columns": columns,
                    }
                ]
            }

        except Exception as e:
            logger.error(f"Error reading CSV schema: {e}", exc_info=True)
            raise
