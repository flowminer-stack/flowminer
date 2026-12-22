"""Run the discovery agent for a stored run, writing down what it does."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Connector, DiscoveryRun, User
from app.services.ai import llm
from app.services.process_finder.agent import Cancelled, DiscoveryFailed, Toolbox, discover
from app.services.process_finder.source import ConnectorSource, Source, StagedSource

logger = logging.getLogger(__name__)

ACTIVE = ("queued", "running")
# A run that says nothing for this long lost its worker.
STALE_AFTER = timedelta(minutes=10)
_MAX_STEPS = 200


def is_stale(run: DiscoveryRun) -> bool:
    at = run.updated_at or run.created_at
    if at is None:
        return False
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    return run.status in ACTIVE and datetime.now(timezone.utc) - at > STALE_AFTER


async def source_of(db: AsyncSession, run: DiscoveryRun) -> Source:
    if run.connector_id is None:
        return StagedSource(run.files or [])
    from app.services.connectors import sync_runner

    connector = await db.get(Connector, run.connector_id)
    if connector is None:
        raise DiscoveryFailed("The connection was deleted.")
    service = sync_runner.connector_service(connector)
    if not service.supports_discovery:
        raise DiscoveryFailed("This kind of connection has a fixed mapping, so there is nothing to discover.")
    return ConnectorSource(service, await sync_runner.checked_config(connector, service))


async def run_discovery(db: AsyncSession, run_id) -> None:
    """Never raises: the run records what went wrong."""
    run = await db.get(DiscoveryRun, run_id if isinstance(run_id, uuid.UUID) else uuid.UUID(str(run_id)))
    if run is None or run.status != "queued":
        return
    run.status = "running"
    await db.commit()

    async def on_step(text: str) -> None:
        await db.refresh(run, ["status"])
        if run.status != "running":
            raise Cancelled
        run.steps = [*(run.steps or []), {"at": datetime.now(timezone.utc).isoformat(), "text": text[:300]}][-_MAX_STEPS:]
        run.updated_at = datetime.now(timezone.utc)
        await db.commit()

    try:
        box = Toolbox(await source_of(db, run), share_values=run.share_values, on_step=on_step)
        user = await db.get(User, run.created_by)
        with llm.usage_context(user=user, resource_id=str(run.id), resource_type="discovery"):
            proposal, report = await discover(
                box, goal=run.goal, request=run.request, current=(run.proposal or {}).get("plan"))
        await db.refresh(run, ["status"])
        if run.status != "running":
            return
        run.proposal, run.report = proposal.model_dump(), report
        run.status, run.error, run.request = "ready", None, None
    except Cancelled:
        return
    except Exception as e:
        await db.rollback()
        await db.refresh(run)
        run.status, run.error = "failed", _message(e)
        logger.warning("Discovery %s failed: %s", run.id, e, exc_info=not isinstance(e, DiscoveryFailed))
    await db.commit()


def _message(e: Exception) -> str:
    from app.services.connectors.errors import plain_connection_error

    if isinstance(e, DiscoveryFailed):
        return str(e)
    if isinstance(e, (ValueError, ConnectionError)):
        return plain_connection_error(e)
    if type(e).__module__.split(".")[0] in ("openai", "anthropic", "httpx"):
        return f"The AI model didn't answer ({llm.as_unavailable(e).detail})."
    return f"The search stopped with an error ({type(e).__name__})."
