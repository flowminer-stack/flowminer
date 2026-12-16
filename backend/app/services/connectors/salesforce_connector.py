"""
Salesforce connector: extract event data from Salesforce CRM via REST API.

Config keys:
    - instance_url: str — e.g., "https://yourorg.my.salesforce.com"
    - access_token: str — OAuth bearer token, or one of the two flows below
    - client_id, client_secret, refresh_token — OAuth refresh-token flow
    - client_id, client_secret, username, password (+ optional
      security_token) — OAuth username-password flow
    - soql_query: str — SOQL query to extract event data
    - object_type: str — Salesforce object (Opportunity by default, or Case,
      Lead, ...). ``sobject`` is accepted as another name for it.
"""

import logging
import os
import re
import uuid

import pandas as pd

from app.services.connectors.progress import report_rows
from app.services.connectors.base import BaseConnector, ConnectorMeta
from app.services.connectors.http_base import (
    guarded_client,
    http_error_message,
    request_with_retries,
)

logger = logging.getLogger(__name__)
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")

_OBJECT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,79}$")


DEFAULT_OBJECT = "Opportunity"

# Fields read for an object when no SOQL query is given. They include the
# columns the default mapping below points at.
_DEFAULT_FIELDS = {
    "opportunity": "Id, Name, StageName, Amount, CreatedDate, LastModifiedDate, OwnerId",
    "case": "Id, CaseNumber, Subject, Status, CreatedDate, LastModifiedDate, OwnerId",
    "lead": "Id, Name, Status, CreatedDate, LastModifiedDate, OwnerId",
}
_FALLBACK_FIELDS = "Id, Subject, Status, CreatedDate, LastModifiedDate, OwnerId"


def _normalise(config: dict) -> dict:
    """Accept the names older forms used: ``sobject`` for ``object_type``."""
    config = dict(config or {})
    if not config.get("object_type") and config.get("sobject"):
        config["object_type"] = config["sobject"]
    return config


def _object_name(value) -> str:
    """Salesforce sObject names go into the URL path: plain identifiers only."""
    if not isinstance(value, str) or not _OBJECT_RE.match(value):
        raise ValueError(f"Invalid Salesforce object type: {value!r}")
    return value


class SalesforceConnector(BaseConnector):

    meta = ConnectorMeta(id="salesforce", label="Salesforce", category="crm", mapping_mode="auto", supports_write_back=True, write_back_label="Create Salesforce record")
    url_fields = ("instance_url",)
    object_field = "object_type"

    async def _get_token(self, config: dict) -> tuple[str, str]:
        """Get access token, refreshing if needed.

        The token response names the instance URL to use next. The guarded
        client checks that URL on every later request, like the configured one.
        """
        if config.get("access_token"):
            return config["instance_url"].rstrip("/"), config["access_token"]

        if config.get("refresh_token"):
            form = {
                "grant_type": "refresh_token",
                "client_id": config.get("client_id", ""),
                "client_secret": config.get("client_secret", ""),
                "refresh_token": config["refresh_token"],
            }
        elif config.get("username") and config.get("password"):
            # Username-password flow: the connected app's client id and
            # secret, and the password with the security token appended.
            if not (config.get("client_id") and config.get("client_secret")):
                raise ValueError(
                    "Signing in with a username and password also needs the "
                    "connected app's client_id and client_secret."
                )
            form = {
                "grant_type": "password",
                "client_id": config["client_id"],
                "client_secret": config["client_secret"],
                "username": config["username"],
                "password": f"{config['password']}{config.get('security_token') or ''}",
            }
        else:
            raise ValueError(
                "Give an access_token, a refresh_token with client_id and "
                "client_secret, or a username and password with client_id and "
                "client_secret."
            )
        async with guarded_client(timeout=30) as client:
            resp = await client.post(
                f"{config['instance_url'].rstrip('/')}/services/oauth2/token", data=form
            )
        resp.raise_for_status()
        data = resp.json()
        return str(data["instance_url"]).rstrip("/"), data["access_token"]

    async def test_connection(self, config: dict) -> dict:
        config = _normalise(config)
        try:
            instance_url, token = await self._get_token(config)
            async with guarded_client() as client:
                resp = await client.get(
                    f"{instance_url}/services/data/v59.0/query",
                    params={"q": "SELECT Id FROM Account LIMIT 1"},
                    headers={"Authorization": f"Bearer {token}"},
                )
                resp.raise_for_status()
            return {"success": True, "message": "Connected to Salesforce"}
        except ValueError as e:
            return {"success": False, "message": str(e)}
        except Exception as e:
            return {"success": False, "message": http_error_message(e)}

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        config = _normalise(config)
        instance_url, token = await self._get_token(config)
        query = config.get("soql_query", "")
        if not query:
            obj = _object_name(config.get("object_type") or DEFAULT_OBJECT)
            fields = _DEFAULT_FIELDS.get(obj.lower(), _FALLBACK_FIELDS)
            try:
                limit = max(1, min(int(config.get("limit") or 10000), 50000))
            except (TypeError, ValueError):
                limit = 10000
            query = f"SELECT {fields} FROM {obj} ORDER BY CreatedDate DESC LIMIT {limit}"

        headers = {"Authorization": f"Bearer {token}"}
        records = []

        async with guarded_client() as client:
            url = f"{instance_url}/services/data/v59.0/query"
            resp = await client.get(url, params={"q": query}, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            records.extend(data.get("records", []))
            await report_rows(len(records))

            # Handle pagination
            while data.get("nextRecordsUrl"):
                resp = await client.get(f"{instance_url}{data['nextRecordsUrl']}", headers=headers)
                resp.raise_for_status()
                data = resp.json()
                records.extend(data.get("records", []))
                await report_rows(len(records))

        # Remove Salesforce metadata from records
        for r in records:
            r.pop("attributes", None)

        df = pd.DataFrame(records)

        os.makedirs(UPLOAD_DIR, exist_ok=True)
        file_path = os.path.join(UPLOAD_DIR, f"salesforce_{uuid.uuid4().hex[:8]}.parquet")
        df.to_parquet(file_path, index=False)
        logger.info(f"Salesforce: fetched {len(df)} rows → {file_path}")
        return file_path

    async def get_schema(self, config: dict) -> dict:
        config = _normalise(config)
        instance_url, token = await self._get_token(config)
        obj = _object_name(config.get("object_type") or DEFAULT_OBJECT)
        async with guarded_client() as client:
            resp = await client.get(
                f"{instance_url}/services/data/v59.0/sobjects/{obj}/describe",
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            data = resp.json()
        fields = [{"name": f["name"], "type": f["type"]} for f in data.get("fields", [])]
        return {"tables": [{"name": obj, "columns": fields}]}

    def get_default_column_mapping(self, config: dict) -> dict | None:
        # Default to the most common process-mining object so an unconfigured
        # connector still declares a usable (tenant-tunable) mapping.
        obj = str(_normalise(config).get("object_type") or DEFAULT_OBJECT).lower()
        if obj == "case":
            return {
                "case_id_column": "CaseNumber",
                "activity_column": "Status",
                "timestamp_column": "LastModifiedDate",
                "resource_column": "OwnerId",
            }
        if obj in ("opportunity", "lead"):
            return {
                "case_id_column": "Id",
                "activity_column": "StageName" if obj == "opportunity" else "Status",
                "timestamp_column": "LastModifiedDate",
                "resource_column": "OwnerId",
            }
        return None

    async def create_record(self, config: dict, payload: dict) -> dict:
        """Write-back: create a Salesforce record (default: Case) from a process-mining action."""
        config = _normalise(config)
        instance_url, token = await self._get_token(config)

        object_type = _object_name(
            payload.get("fields", {}).get("object_type") or config.get("object_type") or "Case"
        )

        body: dict = {
            "Subject": payload["title"],
            "Description": payload["description"],
        }

        priority = payload.get("priority")
        if priority and object_type == "Case":
            priority_map = {
                "urgent": "High",
                "high": "High",
                "medium": "Medium",
                "low": "Low",
            }
            mapped = priority_map.get(priority)
            if mapped:
                body["Priority"] = mapped

        record_fields = payload.get("fields", {}).get("record_fields") or {}
        body.update(record_fields)

        url = f"{instance_url}/services/data/v59.0/sobjects/{object_type}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        async with guarded_client(timeout=30) as client:
            resp = await request_with_retries(client, "POST", url, headers=headers, json=body)

        if resp.status_code >= 300:
            # Status only: never echo the remote body back to the caller.
            raise RuntimeError(
                f"Salesforce create_record failed for object '{object_type}' "
                f"with HTTP {resp.status_code}"
            )

        data = resp.json()
        return {
            "external_id": data["id"],
            "url": f"{instance_url}/lightning/r/{object_type}/{data['id']}/view",
            "raw": data,
        }
