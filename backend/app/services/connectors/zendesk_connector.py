"""
Zendesk connector.
Extracts ticket lifecycle events via the Zendesk REST API.
"""

import asyncio
import base64
import logging
import os
import uuid

import httpx
import pandas as pd
import re

from app.services.connectors.progress import report_rows
from app.services.connectors.base import BaseConnector, ConnectorMeta, EmptyResultError
from app.services.connectors.record_source import EventSource
from app.services.connectors.http_base import guarded_client, http_error_message

# Zendesk subdomains are strict: letters, digits, hyphens only.
_ZENDESK_SUBDOMAIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,62}$")

logger = logging.getLogger(__name__)

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")
CONNECTOR_DIR = os.path.join(UPLOAD_DIR, "connectors")

_TIMEOUT = 30

# Zendesk audit event types that are meaningful for process mining
_RELEVANT_EVENT_TYPES = {
    "Change",
    "Create",
    "Notification",
}


def _basic_auth_header(email: str, api_token: str) -> str:
    credentials = f"{email}/token:{api_token}"
    encoded = base64.b64encode(credentials.encode()).decode()
    return f"Basic {encoded}"


class ZendeskConnector(EventSource, BaseConnector):
    """Connector for Zendesk Support — extracts ticket audit events."""

    case_label = "ticket"
    meta = ConnectorMeta(
        id="zendesk",
        label="Zendesk",
        category="itsm",
        mapping_mode="auto",
        supports_write_back=True,
        write_back_label="Create Zendesk ticket",
    )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _host_base(config: dict) -> str:
        """``https://<subdomain>.zendesk.com`` for a validated subdomain.

        The subdomain regex keeps the host on zendesk.com (no ``/``, ``@``,
        ``#`` or dots). The guarded client still checks the resolved address
        on every request, in case DNS lands it on private space.
        """
        subdomain = config.get("subdomain")
        if not subdomain:
            raise ValueError("Config must include 'subdomain'.")
        if not isinstance(subdomain, str) or not _ZENDESK_SUBDOMAIN_RE.match(subdomain):
            raise ValueError(
                f"Invalid Zendesk subdomain: {subdomain!r}. "
                f"Only letters, digits, and hyphens are allowed."
            )
        return f"https://{subdomain}.zendesk.com"

    def _base_url(self, config: dict) -> str:
        return f"{self._host_base(config)}/api/v2"

    def validate_config(
        self, config: dict, *, project_id=None, at_create: bool = False
    ) -> dict:
        config = super().validate_config(config, project_id=project_id, at_create=at_create)
        if config.get("subdomain") not in (None, ""):
            from app.services.connectors.net_policy import check_url

            check_url(self._host_base(config) + "/", at_create=at_create)
        return config

    def _headers(self, config: dict) -> dict:
        email = config.get("email")
        api_token = config.get("api_token")
        if not email:
            raise ValueError("Config must include 'email'.")
        if not api_token:
            raise ValueError("Config must include 'api_token'.")
        return {
            "Authorization": _basic_auth_header(email, api_token),
            "Accept": "application/json",
        }

    async def _get(self, client: httpx.AsyncClient, url: str, headers: dict) -> dict:
        """GET with one retry on 429."""
        for attempt in range(2):
            resp = await client.get(url, headers=headers, timeout=_TIMEOUT, follow_redirects=False)
            if resp.status_code == 429 and attempt == 0:
                retry_after = int(resp.headers.get("Retry-After", 5))
                logger.warning(f"ZendeskConnector: rate limited, retrying in {retry_after}s")
                await asyncio.sleep(retry_after)
                continue
            break
        resp.raise_for_status()
        return resp.json()

    async def _fetch_tickets(self, client: httpx.AsyncClient, config: dict) -> list[dict]:
        """Paginate through all tickets up to max_tickets."""
        base_url = self._base_url(config)
        headers = self._headers(config)
        max_tickets = config.get("max_tickets", 1000)

        tickets: list[dict] = []
        next_url: str | None = f"{base_url}/tickets.json?per_page=100"

        while next_url and len(tickets) < max_tickets:
            data = await self._get(client, next_url, headers)
            page = data.get("tickets", [])
            tickets.extend(page)
            await report_rows(len(tickets))
            next_url = data.get("next_page")

        return tickets[:max_tickets]

    async def _fetch_audits(self, client: httpx.AsyncClient, base_url: str, headers: dict, ticket_id: int) -> list[dict]:
        """Fetch all audits for one ticket."""
        audits: list[dict] = []
        next_url: str | None = f"{base_url}/tickets/{ticket_id}/audits.json"

        while next_url:
            try:
                data = await self._get(client, next_url, headers)
            except httpx.HTTPStatusError as e:
                logger.warning(f"ZendeskConnector: could not fetch audits for ticket {ticket_id}: {e}")
                break
            audits.extend(data.get("audits", []))
            next_url = data.get("next_page")

        return audits

    @staticmethod
    def _extract_events_from_audits(ticket: dict, audits: list[dict]) -> list[dict]:
        """Flatten audits into process-mining event rows."""
        ticket_id = ticket["id"]
        priority = ticket.get("priority") or ""
        channel = (ticket.get("via") or {}).get("channel", "")

        events: list[dict] = []
        for audit in audits:
            author = audit.get("author_id", "")
            created_at = audit.get("created_at", "")

            for event in audit.get("events", []):
                event_type = event.get("type", "")

                if event_type == "Create":
                    activity = "Created"
                elif event_type == "Change":
                    field = event.get("field_name", "")
                    new_val = event.get("value", "")
                    if field == "status":
                        activity = str(new_val).capitalize()
                    elif field == "assignee_id":
                        activity = "Assigned"
                    elif field == "priority":
                        activity = f"Priority: {new_val}"
                    else:
                        activity = f"Changed {field}"
                elif event_type == "Notification":
                    body = event.get("subject", event.get("body", "Notification"))
                    activity = f"Notification: {str(body)[:80]}"
                else:
                    continue

                events.append({
                    "Ticket ID": str(ticket_id),
                    "Activity":  activity,
                    "Timestamp": created_at,
                    "Resource":  str(author),
                    "Priority":  priority,
                    "Channel":   channel,
                })

        return events

    # ------------------------------------------------------------------
    # BaseConnector interface
    # ------------------------------------------------------------------

    def get_default_column_mapping(self, config: dict) -> dict | None:
        return {
            "case_id_column": "Ticket ID",
            "activity_column": "Activity",
            "timestamp_column": "Timestamp",
            "resource_column": "Resource",
        }

    async def test_connection(self, config: dict) -> dict:
        """
        Test connectivity by calling /api/v2/users/me.json.

        Required config keys: subdomain, email, api_token
        """
        for key in ("subdomain", "email", "api_token"):
            if not config.get(key):
                raise ValueError(f"Config must include '{key}'.")

        try:
            base_url = self._base_url(config)
            headers = self._headers(config)
            async with guarded_client() as client:
                resp = await client.get(
                    f"{base_url}/users/me.json",
                    headers=headers,
                    timeout=_TIMEOUT,
                    follow_redirects=False,
                )
            if resp.status_code == 200:
                user = resp.json().get("user", {})
                name = user.get("name", "")
                return {"success": True, "message": f"Authenticated as '{name}'."}
            return {
                "success": False,
                "message": f"Zendesk API returned HTTP {resp.status_code}.",
            }
        except Exception as e:
            logger.error(f"ZendeskConnector.test_connection error: {e}", exc_info=True)
            return {"success": False, "message": f"Connection failed: {http_error_message(e)}"}

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        """
        Fetch all ticket audit events and save as CSV.

        Required config keys: subdomain, email, api_token
        Optional: max_tickets (default 1000)

        Returns:
            Path to the saved CSV file.
        """
        for key in ("subdomain", "email", "api_token"):
            if not config.get(key):
                raise ValueError(f"Config must include '{key}'.")

        try:
            base_url = self._base_url(config)
            headers = self._headers(config)

            async with guarded_client() as client:
                tickets = await self._fetch_tickets(client, config)

                all_events: list[dict] = []
                for ticket in tickets:
                    audits = await self._fetch_audits(client, base_url, headers, ticket["id"])
                    all_events.extend(self._extract_events_from_audits(ticket, audits))

        except Exception as e:
            logger.error(f"ZendeskConnector.fetch_data error: {e}", exc_info=True)
            raise

        if not all_events:
            raise EmptyResultError("No audit events found.")

        df = pd.DataFrame(all_events)

        os.makedirs(CONNECTOR_DIR, exist_ok=True)
        dest_name = f"{uuid.uuid4().hex}_zendesk_export.csv"
        dest_path = os.path.join(CONNECTOR_DIR, dest_name)
        df.to_csv(dest_path, index=False)

        logger.info(
            f"ZendeskConnector: saved {len(df)} events from {len(tickets)} tickets to {dest_path}"
        )
        return dest_path

    async def get_schema(self, config: dict) -> dict:
        """Return the fixed column schema for Zendesk event exports."""
        columns = [
            {"name": "Ticket ID",  "type": "string"},
            {"name": "Activity",   "type": "string"},
            {"name": "Timestamp",  "type": "datetime"},
            {"name": "Resource",   "type": "string"},
            {"name": "Priority",   "type": "string"},
            {"name": "Channel",    "type": "string"},
        ]
        return {
            "tables": [
                {
                    "name": f"{config.get('subdomain', '')}.zendesk.com",
                    "columns": columns,
                }
            ]
        }

    async def create_record(self, config: dict, payload: dict) -> dict:
        """
        Create a Zendesk ticket from a process-mining action payload.

        Required config keys: subdomain, email, api_token
        Payload keys used: title, description, priority (low|medium|high|urgent|None),
                           case_id, case, fields, rule_id
        Returns: {"external_id": str, "url": str, "raw": dict}
        """
        from app.services.connectors.http_base import request_with_retries

        for key in ("subdomain", "email", "api_token"):
            if not config.get(key):
                raise ValueError(f"Config must include '{key}'.")

        base = self._host_base(config)
        url = f"{base}/api/v2/tickets.json"

        headers = {
            "Authorization": _basic_auth_header(config["email"], config["api_token"]),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        # Map generic priority to Zendesk priority values.
        _priority_map = {
            "urgent": "urgent",
            "high": "high",
            "medium": "normal",
            "low": "low",
        }
        ticket_body: dict = {
            "subject": payload["title"],
            "comment": {"body": payload["description"]},
        }
        raw_priority = payload.get("priority")
        if raw_priority:
            mapped = _priority_map.get(str(raw_priority).lower())
            if mapped:
                ticket_body["priority"] = mapped

        # Apply any connector-specific field overrides from the payload.
        overrides = payload.get("fields") or {}
        ticket_body.update(overrides)

        body = {"ticket": ticket_body}

        async with guarded_client(timeout=30) as client:
            resp = await request_with_retries(client, "POST", url, headers=headers, json=body)

        if resp.status_code >= 300:
            # Status only: never echo the remote body back to the caller.
            raise RuntimeError(f"Zendesk create_record failed with HTTP {resp.status_code}")

        data = resp.json()
        t = data["ticket"]
        return {
            "external_id": str(t["id"]),
            "url": f"{base}/agent/tickets/{t['id']}",
            "raw": data,
        }
