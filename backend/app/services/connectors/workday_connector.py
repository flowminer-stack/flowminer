"""Workday connector — extract HCM / Financials event data via REST API.

Workday exposes many report-as-a-service and RaaS endpoints; we use
the generic REST path /ccx/api/v1/{tenant}/{endpoint}. Auth is
OAuth2 client credentials.

Config keys:
    tenant: str — Workday tenant short name
    base_url: str — e.g. "https://wd1-impl-services1.workday.com"
    client_id: str
    client_secret: str
    endpoint: str — REST endpoint path (default: "common/v1/workers")
    limit: int — max rows (default: 10000)
"""

from __future__ import annotations

import logging
import os
import uuid

import pandas as pd

from app.services.connectors.base import BaseConnector, ConnectorMeta, EmptyResultError
from app.services.connectors.record_source import ALL, RecordSource
from app.services.connectors.http_base import (
    guarded_client,
    http_error_message,
    OAuthClientCredentials,
    OffsetPaginator,
    paginate,
)
from app.services.connectors.transform import apply_mapping, spec_from_config

logger = logging.getLogger(__name__)
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")


class WorkdayConnector(RecordSource, BaseConnector):
    meta = ConnectorMeta(
        id="workday", label="Workday", category="hcm",
        mapping_mode="auto", supports_incremental=True,
    )
    url_fields = ("base_url",)
    object_field = "endpoint"

    def _auth(self, config: dict) -> OAuthClientCredentials:
        base = config["base_url"].rstrip("/")
        return OAuthClientCredentials(
            token_url=f"{base}/ccx/oauth2/{config['tenant']}/token",
            client_id=config["client_id"],
            client_secret=config["client_secret"],
        )

    async def resources(self, config: dict) -> list[dict]:
        paths = (await self.get_schema(config))["endpoints"]
        # The path is what the API needs; the last part of it is the name.
        self._paths = {p.rsplit("/", 1)[-1]: p for p in [*paths, config.get("endpoint") or paths[0]]}
        return [{"name": n} for n in self._paths]

    async def read_records(self, config: dict, resource: str, *, limit=None, where=None) -> list[dict]:
        async with guarded_client(timeout=60) as client:
            headers = {**await self._auth(config).headers(client), "Accept": "application/json"}
            return await paginate(
                client, f"{config['base_url'].rstrip('/')}/ccx/api/{self._paths[resource]}",
                paginator=OffsetPaginator("limit", "offset"), extract=lambda body: body.get("data", []),
                headers=headers, page_size=100, max_records=limit or ALL)

    async def test_connection(self, config: dict) -> dict:
        try:
            async with guarded_client(timeout=30) as client:
                await self._auth(config).headers(client)
            return {"success": True, "message": "Workday OAuth exchange OK"}
        except Exception as e:
            return {"success": False, "message": http_error_message(e)}

    async def get_schema(self, config: dict) -> dict:
        return {
            "endpoints": [
                "common/v1/workers",
                "financialManagement/v1/journals",
                "recruiting/v1/jobRequisitions",
                "talent/v1/talentReviews",
            ]
        }

    async def fetch_data(self, config: dict, column_mapping: dict, since=None) -> str:
        base = config["base_url"].rstrip("/")
        endpoint = config.get("endpoint", "common/v1/workers")
        limit = int(config.get("limit", 10000))

        async with guarded_client(timeout=60) as client:
            headers = {
                **await self._auth(config).headers(client),
                "Accept": "application/json",
            }
            rows = await paginate(
                client,
                f"{base}/ccx/api/{endpoint}",
                paginator=OffsetPaginator("limit", "offset"),
                extract=lambda body: body.get("data", []),
                headers=headers,
                page_size=100,
                max_records=limit,
            )

        if not rows:
            raise EmptyResultError("Workday returned no rows")

        df = pd.DataFrame(rows)
        spec = spec_from_config(config)
        if spec is not None:
            df = apply_mapping(df, spec)
        os.makedirs(UPLOAD_DIR, exist_ok=True)
        dest = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_workday.parquet")
        df.to_parquet(dest, index=False)
        logger.info("Workday %s → %s (%d rows)", endpoint, dest, len(df))
        return dest

    def get_default_column_mapping(self, config: dict) -> dict | None:
        spec = spec_from_config(config)
        if spec is not None:
            return spec.default_column_mapping()
        # Best-effort default. Workday's shape is endpoint-specific; most
        # processes are better modelled by declaring `event_timestamps`
        # (transaction/effective dates) for the chosen endpoint.
        return {
            "case_id_column": "id",
            "activity_column": "descriptor",
            "timestamp_column": "effectiveDate",
        }
