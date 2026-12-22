"""
Jira connector.
Extracts issue lifecycle events from Jira Cloud using the REST API v3.
"""

import asyncio
import base64
import logging
import os
import uuid

import httpx
import pandas as pd

from app.services.connectors.progress import report_rows
from app.services.connectors.base import BaseConnector, ConnectorMeta, EmptyResultError
from app.services.connectors.record_source import EventSource
from app.services.connectors.http_base import (
    guarded_client,
    http_error_message,
    request_with_retries,
)

logger = logging.getLogger(__name__)

UPLOAD_DIR = os.environ.get("UPLOAD_DIR", "/tmp/flowminer/uploads")
CONNECTOR_DIR = os.path.join(UPLOAD_DIR, "connectors")

_TIMEOUT = 30
_FIELDS = "created,creator,status,resolutiondate,assignee,issuetype,priority"
_DEFAULT_BATCH = 50  # Jira max is 100; 50 is safer with changelog expansion


def _basic_auth_header(email: str, api_token: str) -> str:
    credentials = f"{email}:{api_token}"
    encoded = base64.b64encode(credentials.encode()).decode()
    return f"Basic {encoded}"


class JiraConnector(EventSource, BaseConnector):
    """Connector for Jira Cloud — extracts issue status-change events."""

    case_label = "issue"
    meta = ConnectorMeta(
        id="jira",
        label="Jira",
        category="itsm",
        mapping_mode="auto",
        supports_write_back=True,
        write_back_label="Create Jira issue",
    )
    url_fields = ("url",)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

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

    async def _fetch_issues(self, client: httpx.AsyncClient, config: dict) -> list[dict]:
        """Paginate through Jira search results with changelog expansion."""
        # The guarded client checks every request URL against the connector
        # network policy, so IMDS and internal services are refused there.
        base_url = config["url"].rstrip("/")
        project_key = config["project_key"]
        max_results = config.get("max_results", 1000)
        headers = self._headers(config)

        # The newest first, so a limit cuts off old issues and not current ones.
        jql = f"project={project_key} ORDER BY created DESC"
        # Jira Cloud took /search away in 2025. A Jira on your own server has
        # only that one.
        cloud, old = f"{base_url}/rest/api/3/search/jql", f"{base_url}/rest/api/2/search"
        search_url = cloud

        issues: list[dict] = []
        token = None
        while len(issues) < max_results:
            params = {"jql": jql, "maxResults": min(_DEFAULT_BATCH, max_results - len(issues)),
                      "expand": "changelog", "fields": _FIELDS}
            if search_url == old:
                params["startAt"] = len(issues)
            elif token:
                params["nextPageToken"] = token
            resp = await request_with_retries(
                client, "GET", search_url, headers=headers, params=params, timeout=_TIMEOUT, follow_redirects=False)
            if resp.status_code in (404, 405) and search_url == cloud and not issues:
                search_url = old
                continue
            resp.raise_for_status()
            data = resp.json()
            page = data.get("issues", [])
            for issue in page:
                await self._whole_changelog(client, base_url, headers, issue)
            issues.extend(page)
            await report_rows(len(issues))
            token = data.get("nextPageToken")
            if not page or (search_url == cloud and not token) or (
                    search_url == old and len(issues) >= data.get("total", 0)):
                break
        return issues

    async def _whole_changelog(self, client: httpx.AsyncClient, base_url: str, headers: dict, issue: dict) -> None:
        """A search gives only the first changes of an issue with many."""
        log = issue.get("changelog") or {}
        if log.get("total", 0) <= len(log.get("histories", [])):
            return
        histories: list[dict] = []
        while True:
            resp = await request_with_retries(
                client, "GET", f"{base_url}/rest/api/3/issue/{issue['id']}/changelog", headers=headers,
                params={"startAt": len(histories), "maxResults": 100}, timeout=_TIMEOUT, follow_redirects=False)
            if resp.status_code == 404:  # an older server: keep what the search gave
                return
            resp.raise_for_status()
            values = resp.json().get("values", [])
            histories += values
            if not values or len(histories) >= resp.json().get("total", 0):
                break
        log["histories"] = histories

    @staticmethod
    def _extract_events(issue: dict) -> list[dict]:
        """Flatten a single Jira issue into a list of process-mining event rows."""
        key = issue["key"]
        fields = issue.get("fields", {})
        issue_type = fields.get("issuetype", {}).get("name", "")
        priority = (fields.get("priority") or {}).get("name", "")

        events: list[dict] = []

        # Creation event
        creator_name = (fields.get("creator") or {}).get("displayName", "")
        created_at = fields.get("created", "")
        events.append({
            "Issue Key": key,
            "Activity": "Created",
            "Timestamp": created_at,
            "Resource": creator_name,
            "Issue Type": issue_type,
            "Priority": priority,
        })

        # Changelog events (status transitions)
        changelog = issue.get("changelog", {})
        for history in changelog.get("histories", []):
            author = history.get("author", {}).get("displayName", "")
            timestamp = history.get("created", "")
            for item in history.get("items", []):
                if item.get("field") == "status":
                    to_status = item.get("toString", "")
                    events.append({
                        "Issue Key": key,
                        "Activity": to_status,
                        "Timestamp": timestamp,
                        "Resource": author,
                        "Issue Type": issue_type,
                        "Priority": priority,
                    })

        # Resolution event (if resolved)
        resolved_at = fields.get("resolutiondate")
        if resolved_at:
            assignee = (fields.get("assignee") or {}).get("displayName", "")
            events.append({
                "Issue Key": key,
                "Activity": "Resolved",
                "Timestamp": resolved_at,
                "Resource": assignee,
                "Issue Type": issue_type,
                "Priority": priority,
            })

        return events

    # ------------------------------------------------------------------
    # BaseConnector interface
    # ------------------------------------------------------------------

    def get_default_column_mapping(self, config: dict) -> dict | None:
        return {
            "case_id_column": "Issue Key",
            "activity_column": "Activity",
            "timestamp_column": "Timestamp",
            "resource_column": "Resource",
        }

    async def test_connection(self, config: dict) -> dict:
        """
        Test connectivity by calling /rest/api/3/myself.

        Required config keys: url, email, api_token
        """
        for key in ("url", "email", "api_token"):
            if not config.get(key):
                raise ValueError(f"Config must include '{key}'.")

        try:
            headers = self._headers(config)
            base_url = config["url"].rstrip("/")
            async with guarded_client() as client:
                resp = await client.get(
                    f"{base_url}/rest/api/3/myself",
                    headers=headers,
                    timeout=_TIMEOUT,
                    follow_redirects=False,
                )
            if resp.status_code == 200:
                display_name = resp.json().get("displayName", "")
                return {
                    "success": True,
                    "message": f"Authenticated as {display_name}.",
                }
            return {
                "success": False,
                "message": f"Authentication failed (HTTP {resp.status_code}).",
            }
        except Exception as e:
            logger.error(f"JiraConnector.test_connection error: {e}", exc_info=True)
            return {"success": False, "message": f"Connection failed: {http_error_message(e)}"}

    async def fetch_data(self, config: dict, column_mapping: dict) -> str:
        """
        Extract all issue lifecycle events and save as CSV.

        Required config keys: url, email, api_token, project_key
        Optional: max_results

        Returns:
            Path to the saved CSV file.
        """
        for key in ("url", "email", "api_token", "project_key"):
            if not config.get(key):
                raise ValueError(f"Config must include '{key}'.")

        try:
            async with guarded_client() as client:
                issues = await self._fetch_issues(client, config)
        except Exception as e:
            logger.error(f"JiraConnector.fetch_data error: {e}", exc_info=True)
            raise

        if not issues:
            raise EmptyResultError(f"No issues found for project '{config['project_key']}'.")

        all_events: list[dict] = []
        for issue in issues:
            all_events.extend(self._extract_events(issue))

        df = pd.DataFrame(all_events)

        os.makedirs(CONNECTOR_DIR, exist_ok=True)
        dest_name = f"{uuid.uuid4().hex}_jira_export.csv"
        dest_path = os.path.join(CONNECTOR_DIR, dest_name)
        df.to_csv(dest_path, index=False)

        logger.info(
            f"JiraConnector: saved {len(df)} events from {len(issues)} issues to {dest_path}"
        )
        return dest_path

    async def get_schema(self, config: dict) -> dict:
        """Return the fixed column schema for Jira event exports."""
        columns = [
            {"name": "Issue Key",   "type": "string"},
            {"name": "Activity",    "type": "string"},
            {"name": "Timestamp",   "type": "datetime"},
            {"name": "Resource",    "type": "string"},
            {"name": "Issue Type",  "type": "string"},
            {"name": "Priority",    "type": "string"},
        ]
        return {
            "tables": [
                {
                    "name": f"Jira Project {config.get('project_key', '')}",
                    "columns": columns,
                }
            ]
        }

    async def create_record(self, config: dict, payload: dict) -> dict:
        """
        Write-back: create a Jira issue from an action payload.

        Required config keys: url, email, api_token, project_key
        Payload keys used: title, description, fields (dict of connector-specific overrides),
                           case_id, case, priority, rule_id.
        Returns {"external_id": <issue key>, "url": <browse url>, "raw": <response json>}.
        """
        url_base = config["url"].rstrip("/")
        endpoint = f"{url_base}/rest/api/3/issue"
        headers = {
            "Authorization": _basic_auth_header(config["email"], config["api_token"]),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        description_text = payload.get("description") or " "
        adf = {
            "type": "doc",
            "version": 1,
            "content": [
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": description_text}],
                }
            ],
        }

        fields_override = payload.get("fields") or {}
        issue_fields: dict = {
            "project": {"key": config["project_key"]},
            "summary": (payload.get("title") or "")[:255],
            "issuetype": {"name": fields_override.get("issue_type") or "Task"},
            "description": adf,
        }
        if fields_override.get("priority_name"):
            issue_fields["priority"] = {"name": fields_override["priority_name"]}

        body = {"fields": issue_fields}

        async with guarded_client(timeout=30) as client:
            resp = await request_with_retries(client, "POST", endpoint, headers=headers, json=body)

        if resp.status_code >= 300:
            # Status only: the body comes from whatever server the URL names.
            raise RuntimeError(f"Jira create_record failed with HTTP {resp.status_code}")

        data = resp.json()
        issue_key = data["key"]
        return {
            "external_id": issue_key,
            "url": f"{url_base}/browse/{issue_key}",
            "raw": data,
        }
