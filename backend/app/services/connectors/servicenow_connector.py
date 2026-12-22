"""
ServiceNow connector: extract incident/change/request event data via REST API.

Config keys:
    - instance_url: str — e.g., "https://yourinstance.service-now.com"
    - username: str — ServiceNow username
    - password: str — ServiceNow password
    - table: str — ServiceNow table (default: "incident")
    - query: str — (optional) ServiceNow encoded query filter
    - limit: int — Max records (default: 10000). ``max_records`` is accepted
      as another name for it.
"""

import asyncio
import base64
import logging
import os
import re
import uuid

import httpx
import pandas as pd

from app.services.connectors.base import BaseConnector, ConnectorMeta
from app.services.connectors.progress import report_rows
from app.services.connectors.record_source import RecordSource
from app.services.connectors.http_base import (
    guarded_client,
    http_error_message,
    request_with_retries,
)

logger = logging.getLogger(__name__)
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")

_TABLE_RE = re.compile(r"^[A-Za-z0-9_]{1,80}$")


def _table_name(value) -> str:
    """A ServiceNow table name goes into the URL path, so it must be a plain
    identifier (no ``/``, ``..`` or query characters)."""
    if not isinstance(value, str) or not _TABLE_RE.match(value):
        raise ValueError(f"Invalid ServiceNow table name: {value!r}")
    return value


# Tables that hold a process, for an account that may not list all tables.
_PROCESS_TABLES = {
    "incident": "Incident", "change_request": "Change", "change_task": "Change task", "problem": "Problem",
    "problem_task": "Problem task", "sc_request": "Request", "sc_req_item": "Requested item", "sc_task": "Catalog task",
    "sysapproval_approver": "Approval", "task_sla": "Task SLA", "sn_customerservice_case": "Customer service case",
    "sn_hr_core_case": "HR case", "sn_si_incident": "Security incident", "kb_knowledge": "Knowledge article",
}
_HISTORY = "_history"
_HISTORY_FIELDS = ["documentkey", "fieldname", "oldvalue", "newvalue", "sys_created_on", "user"]
_PAGE = 1000
_WHEN = re.compile(r"^\d{4}-\d\d-\d\d( \d\d:\d\d:\d\d)?$")


def _plain_record(record: dict) -> dict:
    """The stored value of dates and references, the readable one of choices.
    A readable date is in the time zone and format of the account."""
    out = {}
    for name, cell in record.items():
        if not isinstance(cell, dict):
            out[name] = cell or None
            continue
        value, shown = cell.get("value"), cell.get("display_value")
        if cell.get("link"):
            out[name] = value or None
            if shown:
                # Names of people are kept from the AI by the column's name.
                person = str(cell["link"]).rsplit("/", 2)[-2:-1] == ["sys_user"]
                out[f"{name}_full_name" if person else f"{name}_name"] = shown
        elif not value or _WHEN.match(str(value)):
            out[name] = value or None
        else:
            out[name] = shown or value
    return out


class ServiceNowConnector(RecordSource, BaseConnector):

    meta = ConnectorMeta(
        id="servicenow",
        label="ServiceNow",
        category="itsm",
        mapping_mode="auto",
        supports_write_back=True,
        write_back_label="Create ServiceNow record",
    )
    url_fields = ("instance_url",)
    object_field = "table"

    ids_per_request = 50
    picks_columns = True

    def __init__(self):
        super().__init__()
        self._tables: list[dict] | None = None
        self._labels: dict[str, dict] = {}

    async def _now(self, client, config: dict, path: str, params: dict):
        resp = await request_with_retries(
            client, "GET", f"{config['instance_url'].rstrip('/')}/api/now/{path}", params=params,
            auth=(config["username"], config["password"]), headers={"Accept": "application/json"}, timeout=60)
        resp.raise_for_status()
        return resp.json().get("result") or []

    async def _count(self, client, config: dict, table: str, query: str = "") -> int | None:
        """None when the account may not read the table."""
        try:
            found = await self._now(client, config, f"stats/{table}", {"sysparm_count": "true", "sysparm_query": query})
            return int(found["stats"]["count"])
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return None

    async def declared(self, config: dict) -> list[dict]:
        if self._tables is not None:
            return self._tables
        labels = dict(_PROCESS_TABLES)
        gate = asyncio.Semaphore(6)
        async with guarded_client() as client:
            try:
                # The company's own tables, and everything that is a task.
                for row in await self._now(client, config, "table/sys_db_object", {
                    "sysparm_query": "super_class.name=task^ORnameSTARTSWITHu_^ORnameSTARTSWITHx_",
                    "sysparm_fields": "name,label", "sysparm_limit": 200}):
                    if _TABLE_RE.match(row.get("name") or ""):
                        labels.setdefault(row["name"], row.get("label"))
            except httpx.HTTPStatusError as e:
                logger.info("ServiceNow table list unavailable: HTTP %s", e.response.status_code)
            labels.setdefault(_table_name(config.get("table") or "incident"), None)

            async def look(name: str, label) -> list[dict]:
                async with gate:
                    rows = await self._count(client, config, name)
                    if not rows:
                        return []
                    out = [{"name": name, "label": label, "row_count": rows, "columns": None, "foreign_keys": []}]
                    changes = await self._count(client, config, "sys_audit", f"tablename={name}")
                    if changes:
                        out.append({"name": name + _HISTORY, "label": f"Every change of a field of {label or name}",
                                    "row_count": changes, "columns": None, "foreign_keys": [
                                        {"column": "documentkey", "ref_table": name, "ref_column": "sys_id"}]})
                    return out

            found = await asyncio.gather(*(look(n, label) for n, label in labels.items()))
        self._tables = [t for part in found for t in part]
        if not self._tables:
            raise ConnectionError("This ServiceNow account can't read any table with records. Give it the role itil or snc_read_only.")
        return self._tables

    async def _choices(self, client, config: dict, table: str) -> dict[tuple[str, str], str]:
        """The readable name of each code. Tasks share those of ``task``."""
        if table not in self._labels:
            try:
                rows = await self._now(client, config, "table/sys_choice", {
                    "sysparm_query": f"nameIN{table},task^inactive=false^language=en", "sysparm_limit": 5000,
                    "sysparm_fields": "name,element,value,label"})
            except httpx.HTTPStatusError:
                rows = []
            rows.sort(key=lambda r: r["name"] == table)  # its own names win
            self._labels[table] = {(r["element"], str(r["value"])): r["label"] for r in rows if r.get("label")}
        return self._labels[table]

    async def read_records(self, config: dict, resource: str, *, limit=None, where=None, columns=None) -> list[dict]:
        history = resource.endswith(_HISTORY)
        table = resource.removesuffix(_HISTORY) if history else resource
        parts = [f"tablename={_table_name(table)}"] if history else []
        if where:
            # ^ and , have a meaning in a query, and no id has them.
            ids = [str(v) for v in where[1] if not set(str(v)) & set("^,\n")]
            parts.append(f"{_table_name(where[0])}IN{','.join(ids)}")
        # The latest for a look, a fixed order to page through everything.
        parts.append("ORDERBYDESCsys_created_on" if limit and not where else "ORDERBYsys_created_on^ORDERBYsys_id")
        params = {"sysparm_query": "^".join(parts), "sysparm_display_value": "false" if history else "all"}
        fields = _HISTORY_FIELDS if history else [re.sub(r"_(full_)?name$", "", c) for c in columns or []] + list(columns or [])
        if fields:
            params["sysparm_fields"] = ",".join(dict.fromkeys(fields))
        out: list[dict] = []
        async with guarded_client() as client:
            names = await self._choices(client, config, table) if history else {}
            while limit is None or len(out) < limit:
                size = min(_PAGE, limit - len(out)) if limit else _PAGE
                page = await self._now(client, config, f"table/{'sys_audit' if history else _table_name(table)}",
                                       {**params, "sysparm_limit": size, "sysparm_offset": len(out)})
                if history:
                    for r in page:
                        for k in ("oldvalue", "newvalue"):
                            r[k] = names.get((r.get("fieldname"), str(r.get(k))), r.get(k)) or None
                    out += page
                else:
                    out += [_plain_record(r) for r in page]
                await report_rows(len(out))
                if len(page) < size:
                    break
        return out

    async def test_connection(self, config: dict) -> dict:
        try:
            async with guarded_client() as client:
                resp = await client.get(
                    f"{config['instance_url']}/api/now/table/sys_user",
                    params={"sysparm_limit": 1},
                    auth=(config["username"], config["password"]),
                    headers={"Accept": "application/json"},
                )
                resp.raise_for_status()
            return {"success": True, "message": "Connected to ServiceNow"}
        except Exception as e:
            return {"success": False, "message": http_error_message(e)}

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        table = _table_name(config.get("table", "incident"))
        limit = config.get("limit") or config.get("max_records") or 10000
        query = config.get("query", "")

        params = {
            "sysparm_limit": limit,
            "sysparm_display_value": "true",
        }
        if query:
            params["sysparm_query"] = query

        records = []
        async with guarded_client() as client:
            resp = await client.get(
                f"{config['instance_url']}/api/now/table/{table}",
                params=params,
                auth=(config["username"], config["password"]),
                headers={"Accept": "application/json"},
                timeout=60,
            )
            resp.raise_for_status()
            records = resp.json().get("result", [])

        df = pd.DataFrame(records)

        os.makedirs(UPLOAD_DIR, exist_ok=True)
        file_path = os.path.join(UPLOAD_DIR, f"servicenow_{uuid.uuid4().hex[:8]}.parquet")
        df.to_parquet(file_path, index=False)
        logger.info(f"ServiceNow: fetched {len(df)} rows from {table} → {file_path}")
        return file_path

    async def get_schema(self, config: dict) -> dict:
        table = _table_name(config.get("table", "incident"))
        async with guarded_client() as client:
            resp = await client.get(
                f"{config['instance_url']}/api/now/table/{table}",
                params={"sysparm_limit": 1},
                auth=(config["username"], config["password"]),
                headers={"Accept": "application/json"},
            )
            resp.raise_for_status()
            results = resp.json().get("result", [])

        if results:
            columns = [{"name": k, "type": "string"} for k in results[0].keys()]
        else:
            columns = []
        return {"tables": [{"name": table, "columns": columns}]}

    async def create_record(self, config: dict, payload: dict) -> dict:
        table = _table_name(
            payload.get("fields", {}).get("table") or config.get("table") or "incident"
        )
        base = config["instance_url"].rstrip("/")
        url = f"{base}/api/now/table/{table}"

        credentials = f"{config['username']}:{config['password']}"
        auth_header = "Basic " + base64.b64encode(credentials.encode()).decode()
        headers = {
            "Authorization": auth_header,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

        body: dict = {
            "short_description": payload["title"],
            "description": payload["description"],
        }

        priority_map = {"urgent": "1", "high": "2", "medium": "3", "low": "3"}
        priority = payload.get("priority")
        if priority:
            urgency = priority_map.get(priority)
            if urgency:
                body["urgency"] = urgency

        record_fields = payload.get("fields", {}).get("record_fields") or {}
        body.update(record_fields)

        async with guarded_client(timeout=30) as client:
            resp = await request_with_retries(client, "POST", url, headers=headers, json=body)

        if resp.status_code >= 300:
            # Status only: the body comes from whatever server the URL names.
            raise RuntimeError(f"ServiceNow create_record failed with HTTP {resp.status_code}")

        data = resp.json()
        r = data["result"]
        return {
            "external_id": r.get("number") or r.get("sys_id"),
            "url": f"{base}/nav_to.do?uri={table}.do?sys_id={r['sys_id']}",
            "raw": data,
        }

    def get_default_column_mapping(self, config: dict) -> dict | None:
        # Default table mirrors fetch_data's default so an unconfigured
        # connector still declares a usable (tenant-tunable) mapping.
        table = config.get("table", "incident").lower()
        if table == "incident":
            return {
                "case_id_column": "number",
                "activity_column": "state",
                "timestamp_column": "sys_updated_on",
                "resource_column": "assigned_to",
            }
        if table == "change_request":
            return {
                "case_id_column": "number",
                "activity_column": "state",
                "timestamp_column": "sys_updated_on",
                "resource_column": "assigned_to",
            }
        return None
