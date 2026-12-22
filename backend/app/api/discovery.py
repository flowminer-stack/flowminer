"""Process discovery API: let the AI model find the process in a source,
review what it suggests, change it, and build the log."""

import asyncio
import logging
import os
import uuid as uuid_mod
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import assert_project_access, get_current_active_user
from app.config import settings
from app.database import async_session, get_db
from app.models import Connector, ConnectorStatus, DiscoveryRun, EventLog, EventLogStatus, LogType, Project, SourceType, User
from app.services.ai import llm
from app.services.process_finder import runner
from app.services.process_finder.plan import Plan
from app.services.process_finder.trial import try_plan

logger = logging.getLogger(__name__)
router = APIRouter()

_tasks: set[asyncio.Task] = set()


class SourceFile(BaseModel):
    path: str
    name: str = ""


class StartRequest(BaseModel):
    """What to look through: a saved connection, or files from
    ``/log-builder/upload-raw`` (``database`` or ``staging_path``)."""

    project_id: UUID
    connector_id: UUID | None = None
    files: list[SourceFile] = Field([], max_length=50)
    goal: str | None = Field(None, max_length=1000)
    # What the company does. Kept on the project; left out, it stays as it is.
    business: str | None = Field(None, max_length=2000)
    # Off: the model sees names, types and counts, but no values.
    share_values: bool = True


class RefineRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    plan: Plan | None = None


class PlanRequest(BaseModel):
    plan: Plan


def _out(run: DiscoveryRun) -> dict:
    return {
        "id": str(run.id), "project_id": str(run.project_id),
        "connector_id": str(run.connector_id) if run.connector_id else None,
        "status": run.status, "goal": run.goal, "share_values": run.share_values,
        "source_names": [f.get("name") or f["path"] for f in run.files or []],
        "steps": run.steps or [], "proposal": run.proposal, "report": run.report, "error": run.error,
        "event_log_id": str(run.event_log_id) if run.event_log_id else None,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


async def _load(run_id: UUID, db: AsyncSession, user: User) -> DiscoveryRun:
    run = await db.get(DiscoveryRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Discovery run not found")
    await assert_project_access(run.project_id, db, user)
    if runner.is_stale(run):
        run.status, run.error = "failed", "The search stopped without an answer. Start it again."
        await db.commit()
    return run


async def _in_process(run_id: UUID) -> None:
    async with async_session() as db:
        await runner.run_discovery(db, run_id)


async def _start(run: DiscoveryRun) -> None:
    """On a worker when there is one, otherwise next to this request."""
    from app.services.infra.celery_dispatch import broker_available

    if await asyncio.to_thread(broker_available):
        try:
            from app.workers.tasks import run_discovery_task

            await asyncio.to_thread(run_discovery_task.delay, str(run.id))
            return
        except Exception as e:
            logger.warning("Could not queue the discovery, running it here: %s", e)
    task = asyncio.create_task(_in_process(run.id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _require_model() -> None:
    if not llm.is_llm_configured():
        raise HTTPException(status_code=409, detail="No AI model is set up. Add one under Settings, or map the tables yourself.")


@router.get("/status")
async def discovery_status(project_id: UUID | None = None, db: AsyncSession = Depends(get_db),
                           user: User = Depends(get_current_active_user)):
    """Whether a model is set up, whether it runs on this server, and what the
    user said about their company, here or in their last project."""
    business = None
    if project_id:
        await assert_project_access(project_id, db, user)
        project = await db.get(Project, project_id)
        business = project.business_context if project else None
        if business is None:
            business = (await db.execute(
                select(Project.business_context)
                .where(Project.created_by == user.id, Project.business_context.is_not(None), Project.business_context != "")
                .order_by(Project.updated_at.desc()).limit(1))).scalar_one_or_none()
    return {"configured": llm.is_llm_configured(), "local": llm.current_provider() == "ollama", "business": business}


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(body: StartRequest, db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_active_user)):
    await assert_project_access(body.project_id, db, user)
    if bool(body.connector_id) == bool(body.files):
        raise HTTPException(status_code=422, detail="Give either a connection or uploaded files.")
    if body.connector_id:
        connector = await db.get(Connector, body.connector_id)
        if connector is None or connector.project_id != body.project_id:
            raise HTTPException(status_code=404, detail="Connection not found")
        from app.services.connectors.sync_runner import connector_service

        service = connector_service(connector)
        if not service.supports_discovery:
            raise HTTPException(status_code=422, detail="This kind of connection has a fixed mapping, so there is nothing to discover.")
        if not service.known_plan or (body.goal or "").strip():
            _require_model()
    else:
        _require_model()
        from app.api.log_builder import _validate_staging_path

        for f in body.files:
            f.path = os.path.basename(_validate_staging_path(f.path))
    run = DiscoveryRun(
        id=uuid_mod.uuid4(), project_id=body.project_id, connector_id=body.connector_id, created_by=user.id,
        status="queued", files=[f.model_dump() for f in body.files] or None,
        goal=(body.goal or "").strip() or None, share_values=body.share_values, steps=[])
    db.add(run)
    if body.business is not None:
        project = await db.get(Project, body.project_id)
        project.business_context = body.business.strip()
    await db.commit()
    await db.refresh(run)
    await _start(run)
    return _out(run)


@router.get("/runs")
async def list_runs(project_id: UUID, limit: int = Query(10, ge=1, le=50), db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_active_user)):
    await assert_project_access(project_id, db, user)
    rows = (await db.execute(
        select(DiscoveryRun).where(DiscoveryRun.project_id == project_id)
        .order_by(DiscoveryRun.created_at.desc()).limit(limit))).scalars().all()
    return [_out(r) for r in rows]


@router.get("/runs/{run_id}")
async def get_run(run_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_active_user)):
    return _out(await _load(run_id, db, user))


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_active_user)):
    run = await _load(run_id, db, user)
    if run.status in runner.ACTIVE:
        # With a suggestion from before, that one is still good.
        run.status = "ready" if run.proposal else "cancelled"
        await db.commit()
    return _out(run)


@router.post("/runs/{run_id}/refine", status_code=status.HTTP_202_ACCEPTED)
async def refine_run(run_id: UUID, body: RefineRequest, db: AsyncSession = Depends(get_db),
                     user: User = Depends(get_current_active_user)):
    """Ask for a change in plain words. Also starts a failed run again."""
    run = await _load(run_id, db, user)
    _require_model()
    if run.status in runner.ACTIVE:
        raise HTTPException(status_code=409, detail="The agent is still working.")
    if body.plan is not None:
        run.proposal = {**(run.proposal or {}), "plan": body.plan.model_dump()}
    run.status, run.error, run.request = "queued", None, body.message.strip()
    run.steps = [*(run.steps or []), {"at": datetime.now(timezone.utc).isoformat(), "text": body.message.strip()[:300], "by": "user"}]
    run.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(run)
    await _start(run)
    return _out(run)


async def _try(run: DiscoveryRun, plan: Plan, db: AsyncSession) -> dict:
    try:
        return await try_plan(await runner.source_of(db, run), plan)
    except (ValueError, ConnectionError, runner.DiscoveryFailed) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/runs/{run_id}/again", status_code=status.HTTP_202_ACCEPTED)
async def another_run(run_id: UUID, body: RefineRequest, db: AsyncSession = Depends(get_db),
                      user: User = Depends(get_current_active_user)):
    """Look for another process in the same source. This run stays as it is."""
    run = await _load(run_id, db, user)
    _require_model()
    other = DiscoveryRun(
        id=uuid_mod.uuid4(), project_id=run.project_id, connector_id=run.connector_id, created_by=user.id,
        status="queued", files=run.files, goal=body.message.strip(), share_values=run.share_values, steps=[])
    db.add(other)
    await db.commit()
    await db.refresh(other)
    await _start(other)
    return _out(other)


@router.post("/runs/{run_id}/build", status_code=status.HTTP_201_CREATED)
async def build_run(run_id: UUID, body: PlanRequest, db: AsyncSession = Depends(get_db),
                    user: User = Depends(get_current_active_user)):
    """Build the log. Files give ``event_log_id``. A connection keeps the plan
    and gives ``connector_id``; syncing it builds the log, now and later."""
    run = await _load(run_id, db, user)
    if run.status in runner.ACTIVE:
        raise HTTPException(status_code=409, detail="The agent is still working.")
    plan = body.plan
    if run.connector_id:
        return await _save_on_connector(run, plan, db, user)

    from app.services.process_finder.extract import build_from

    folder = os.path.join(settings.UPLOAD_DIR, str(run.project_id))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{uuid_mod.uuid4().hex}_discovered.csv")
    try:
        result = await build_from(await runner.source_of(db, run), plan, path)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    log = EventLog(
        project_id=run.project_id, name=plan.name, file_path=path, source_type=SourceType.upload,
        log_type=LogType.standard, status=EventLogStatus.ready, case_id_column="case_id",
        activity_column="activity", timestamp_column="timestamp",
        resource_column="resource" if "resource" in result["columns"] else None,
        total_events=result["total_events"], total_cases=result["total_cases"],
        total_activities=len(result["activities"]))
    db.add(log)
    await db.flush()
    run.event_log_id = log.id
    run.proposal = {**(run.proposal or {}), "plan": plan.model_dump()}
    await db.commit()
    return {"event_log_id": str(log.id), "connector_id": None, "total_events": result["total_events"],
            "total_cases": result["total_cases"]}


async def _save_on_connector(run: DiscoveryRun, plan: Plan, db: AsyncSession, user: User) -> dict:
    connector = await db.get(Connector, run.connector_id)
    if connector is None:
        raise HTTPException(status_code=404, detail="Connection not found")
    # The names have to exist before a sync is started on them.
    await _try(run, plan, db)
    mapping = {"case_id_column": "case_id", "activity_column": "activity", "timestamp_column": "timestamp"}
    if any(t.resource_column for t in plan.tables):
        mapping["resource_column"] = "resource"
    config = {**(connector.config or {}), "log_plan": plan.model_dump()}
    if connector.event_log_id is not None:
        # One connection keeps one log. A further process gets its own copy,
        # so the log that is already there stays.
        connector = Connector(
            id=uuid_mod.uuid4(), project_id=connector.project_id, name=plan.name, connector_type=connector.connector_type,
            config=config, column_mapping=mapping, schedule=connector.schedule, status=ConnectorStatus.inactive,
            created_by=user.id)
        db.add(connector)
    else:
        connector.config, connector.column_mapping, connector.name = config, mapping, plan.name
        connector.sync_state = connector.last_sync = None
    await db.flush()
    run.proposal = {**(run.proposal or {}), "plan": plan.model_dump()}
    await db.commit()
    return {"event_log_id": None, "connector_id": str(connector.id), "connector_type": connector.connector_type.value}
