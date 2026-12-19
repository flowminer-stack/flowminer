"""Setup checks for a connector config, run in order and reported one by one:
reach the server, sign in, read permission, sample rows.

A failed check stops the ones after it (they are reported as skipped). Every
message is safe to show: connector errors never carry a response body, and
any secret value from the config is cut out of a message before it leaves.
"""

from __future__ import annotations

import asyncio
import logging
import re

from app.services.connectors.database_connector import AUTH_FAILED_HINT, AUTH_FAILED_MESSAGE
from app.services.connectors.errors import AUTH_MESSAGE, plain_connection_error
from app.services.connectors.net_policy import ALLOWED_NETWORKS_ENV
from app.services.infra.url_guard import UnsafeUrlError

logger = logging.getLogger(__name__)

CHECKS = (
    ("reach", "Reach the server"),
    ("sign_in", "Sign in"),
    ("read", "Read permission"),
    ("sample", "Sample rows"),
)

PRIVATE_HINT = (
    "The server is on a private address FlowMiner isn't allowed to reach yet. "
    f"Ask your admin to add it to {ALLOWED_NETWORKS_ENV}."
)
_UNREACHABLE = re.compile(r"could not reach|couldn't reach|timed out|dns lookup|could not resolve", re.I)
_HTTP_STATUS = re.compile(r"HTTP (\d{3})")


def _check(cid: str, label: str) -> dict:
    return {"id": cid, "label": label, "status": "skipped", "message": "", "hint": None}


def _scrub(text: str, secrets: list[str]) -> str:
    for value in secrets:
        if value and len(value) >= 4:
            text = text.replace(value, "***")
    return text


def _is_private_refusal(err: Exception) -> bool:
    msg = str(err).lower()
    return isinstance(err, UnsafeUrlError) and ("non-public" in msg or "blocked" in msg)


def _sign_in_hint(message: str) -> str:
    if message == AUTH_FAILED_MESSAGE:
        return AUTH_FAILED_HINT
    m = _HTTP_STATUS.search(message or "")
    code = int(m.group(1)) if m else None
    if code in (401, 403):
        return "Check the username, token or password, and that this account may use the API."
    if code == 404:
        return "The address answered but the page was not found. Check the URL."
    if code and code >= 500:
        return "The server had an error. Try again in a few minutes."
    return "Check the credentials and the address, then test again."


async def run_checks(service, config: dict, *, project_id=None, secrets: list[str] | None = None,
                     table: str | None = None, query: str | None = None,
                     sample_limit: int = 20) -> dict:
    """Run the four checks. ``config`` is the plain (decrypted) config.

    Returns ``{"success", "message", "checks": [...], "tables"}``. ``tables``
    is the discovery result when the read check got that far, so the caller
    can hand it to the pick step without a second round trip.
    """
    secrets = [s for s in (secrets or []) if isinstance(s, str)]
    checks = {cid: _check(cid, label) for cid, label in CHECKS}
    tables: list[dict] = []

    def done() -> dict:
        ordered = [checks[cid] for cid, _ in CHECKS]
        for c in ordered:
            c["message"] = _scrub(c["message"] or "", secrets)
        failed = next((c for c in ordered if c["status"] == "failed"), None)
        return {
            "success": failed is None,
            "message": failed["message"] if failed else "All checks passed.",
            "checks": ordered,
            "tables": tables,
        }

    def fail(cid: str, message: str, hint: str | None = None) -> dict:
        checks[cid].update(status="failed", message=message, hint=hint)
        later = False
        for other, _ in CHECKS:
            if other == cid:
                later = True
                continue
            if later:
                checks[other]["message"] = checks[other]["message"] or "Skipped until the step above passes."
        return done()

    # 1. Reach: the address is allowed, then (where the connector can) the
    # server answers.
    try:
        config = await asyncio.to_thread(
            lambda: service.validate_config(config, project_id=project_id, at_create=False)
        )
    except UnsafeUrlError as e:
        hint = PRIVATE_HINT if _is_private_refusal(e) else "Check the server address."
        return fail("reach", plain_connection_error(e), hint)
    except ValueError as e:
        return fail("reach", str(e), "Fix the settings above and test again.")
    try:
        reach_msg = await service.probe_reach(config)
    except UnsafeUrlError as e:
        hint = PRIVATE_HINT if _is_private_refusal(e) else "Check the server address."
        return fail("reach", plain_connection_error(e), hint)
    except (ConnectionError, ValueError) as e:
        return fail("reach", plain_connection_error(e),
                    "Check the address and port, and that the server accepts connections from FlowMiner.")
    except Exception as e:
        logger.info("reach check failed: %s", e)
        # The raw text can quote the server, so it is shown only when it
        # maps to one of the plain messages.
        plain = plain_connection_error(e)
        shown = plain if plain != str(e) else f"Couldn't reach the server ({type(e).__name__})."
        return fail("reach", shown, "Check the address and port.")
    checks["reach"].update(status="passed", message=reach_msg or "The address is allowed.")

    # 2. Sign in.
    try:
        result = await service.test_connection(config)
    except ValueError as e:
        result = {"success": False, "message": str(e)}
    except Exception as e:
        logger.info("sign-in check failed: %s", e)
        result = {"success": False, "message": f"Sign-in failed ({type(e).__name__})."}
    raw_message = str(result.get("message") or "")
    # Socket and TLS errors become plain sentences. The hint still reads
    # the raw text, which carries the HTTP status.
    message = plain_connection_error(raw_message)
    if not result.get("success"):
        if "non-public" in message.lower() or "blocked" in message.lower():
            return fail("reach", message, PRIVATE_HINT)
        mapped_network_error = message != raw_message and message != AUTH_MESSAGE
        if reach_msg is None and (_UNREACHABLE.search(raw_message) or mapped_network_error):
            return fail("reach", message, "Check the address, and that the server accepts connections from FlowMiner.")
        return fail("sign_in", message or "Sign-in failed.", _sign_in_hint(raw_message))
    checks["sign_in"].update(status="passed", message=raw_message or "Signed in.")

    # 3. Read permission: list what the credentials can see.
    try:
        tables = await service.discover(config)
    except Exception as e:
        logger.info("read check failed: %s", e)
        shown = plain_connection_error(e) if isinstance(e, (ValueError, ConnectionError)) else type(e).__name__
        return fail("read", f"Signed in, but couldn't list the data ({shown}).",
                    "Give this account read access to the tables or objects you want to analyse.")
    n = len(tables)
    noun = "table" if n == 1 else "tables"
    checks["read"].update(status="passed", message=f"Can read {n} {noun}." if n else "Signed in. No tables listed.")

    # 4. Sample rows from the configured table or query, else the first one
    # found (the event-log-looking one when there is one).
    pick_table, pick_query = table, query
    if not pick_table and not pick_query:
        pick_query = config.get("query") or None
        pick_table = None if pick_query else (config.get("table") or None)
    if not pick_table and not pick_query and service.object_field and config.get(service.object_field):
        pick_table = config.get(service.object_field)
    if not pick_table and not pick_query and tables and getattr(service, "object_field", None) == "table":
        best = next((t for t in tables if t.get("looks_like_event_log")), tables[0])
        pick_table = best["name"]
    try:
        df = await service.preview(config, table=pick_table, query=pick_query, limit=sample_limit)
    except Exception as e:
        logger.info("sample check failed: %s", e)
        shown = str(e) if isinstance(e, ValueError) else type(e).__name__
        return fail("sample", f"Couldn't read sample rows ({shown}).",
                    "Check that the table or query exists and this account may read it.")
    rows = int(len(df))
    checks["sample"].update(status="passed", message=f"Read {rows} sample row{'s' if rows != 1 else ''}.")
    return done()
