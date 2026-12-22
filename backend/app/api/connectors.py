"""
Connector management router: CRUD, setup checks, discovery and preview,
and background syncs with progress.

See docs/api/connectors-v2.md for the request and response shapes.
"""

import asyncio
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import assert_project_access, get_current_active_user
from app.database import get_db
from app.models import (
    Connector,
    ConnectorStatus,
    ConnectorSyncRun,
    ConnectorType,
    EventLog,
    User,
)
from app.services.connectors import get_connector_class
from app.services.connectors import sync_runner
from app.services.connectors.base import BaseConnector
from app.services.connectors.errors import plain_connection_error
from app.services.connectors.mapping import MAPPING_KEYS, clean_mapping, split_legacy_mapping
from app.services.connectors.schedule import InvalidSchedule, next_run_at, normalize_schedule
from app.services.infra.secret_box import (
    connector_secret_keys,
    contains_ciphertext,
    encrypt_connector_config,
    is_masked,
    mask_connector_config,
    merge_connector_config,
)

logger = logging.getLogger(__name__)

router = APIRouter()

PREVIEW_MAX_ROWS = 20
# Types whose "query" is SQL, checked as read-only before anything runs.
_SQL_TYPES = frozenset({"postgresql", "mysql", "sqlserver", "oracle", "snowflake", "bigquery"})


def _get_connector_service(connector_type: ConnectorType) -> BaseConnector:
    """Return the connector service instance for the given type.

    Dispatch is data-driven: connectors self-register in the connector registry
    (``app.services.connectors``), so adding a connector no longer means editing
    this function. Enterprise connectors import their optional client library
    lazily inside their methods, so constructing the instance here never
    requires that library to be installed.
    """
    cls = get_connector_class(connector_type.value)
    if cls is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown connector type: {connector_type}",
        )
    return cls()


def _connector_type(value: str) -> ConnectorType:
    try:
        return ConnectorType(value)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid connector_type: {value}. "
            f"Must be one of: {[e.value for e in ConnectorType]}",
        )


async def _checked_config(
    service: BaseConnector, config: dict, project_id, *, at_create: bool
) -> dict:
    """Run the connector's ``validate_config`` (DNS and file checks) off the
    event loop. Returns the config to use; raises ValueError with a message
    safe to show the user."""
    return await asyncio.to_thread(
        service.validate_config, config or {}, project_id=project_id, at_create=at_create
    )


def _refuse_ciphertext(config: dict | None) -> None:
    if contains_ciphertext(config):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Config values may not be encrypted tokens; send the plain value.",
        )


async def _validate_for_save(service: BaseConnector, config: dict, project_id) -> None:
    """Refuse a config that points somewhere connectors may not reach."""
    _refuse_ciphertext(config)
    try:
        await _checked_config(service, config, project_id, at_create=True)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


async def _runtime_config(service: BaseConnector, connector: Connector) -> dict:
    """Decrypt the stored config and check it again before it is used.

    Rows saved before the checks existed, or a host whose DNS changed since,
    are refused here. Raises ValueError with a message safe to show.
    """
    return await sync_runner.checked_config(connector, service)


def _upgrade_stored_secrets(connectors) -> bool:
    """Encrypt secret values stored in plaintext before the secret rules
    covered their keys (``api_token``, ``credentials_json``, ``headers`` ...).
    Returns True when a row changed and the session needs a commit."""
    changed = False
    for connector in connectors:
        if not connector.config:
            continue
        upgraded = encrypt_connector_config(connector.config, connector.connector_type.value)
        if upgraded != connector.config:
            connector.config = upgraded
            changed = True
    return changed


def _schedule(value: str | None) -> str | None:
    try:
        return normalize_schedule(value)
    except InvalidSchedule as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


def _secret_values(config: dict, ctype: str) -> list[str]:
    keys = connector_secret_keys(config, ctype)
    return [str(config[k]) for k in keys if isinstance(config.get(k), str) and config.get(k)]


async def _load_connector(db: AsyncSession, connector_id: UUID, user: User) -> Connector:
    connector = (await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )).scalar_one_or_none()
    if connector is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found")
    await assert_project_access(connector.project_id, db, user)
    return connector


# ─── Request and response models ─────────────────────────────────────────────


class ConnectorCreate(BaseModel):
    project_id: UUID = Field(..., description="Associated project ID")
    name: str = Field(..., min_length=1, description="Connector name")
    connector_type: str = Field(..., description="Connector type id, see GET /connectors/registry")
    config: dict = Field(default={}, description="Connector-specific configuration")
    column_mapping: dict = Field(default={}, description="case_id_column, activity_column, ...")
    schedule: str | None = Field(default=None, description="off (default), hourly, daily, weekly, 30m or cron")


class ConnectorUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1)
    config: dict | None = Field(
        default=None,
        description="Merged into the stored config. A secret that is left out or sent "
        "back masked keeps its stored value; a key sent as null is removed.",
    )
    column_mapping: dict | None = None
    schedule: str | None = Field(default=None, description="Send null or \"off\" to clear it")
    status: str | None = None


class EventLogSummary(BaseModel):
    id: UUID
    name: str
    total_cases: int | None = 0
    total_events: int | None = 0
    total_activities: int | None = 0


class ConnectorResponse(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    connector_type: str
    config: dict = {}
    column_mapping: dict = {}
    schedule: str | None = None
    last_sync: datetime | None = None
    status: str
    error_message: str | None = None
    created_by: UUID
    created_at: datetime | None = None
    # Sources list
    sync_status: str = "never_synced"  # healthy | failing | syncing | never_synced
    last_sync_at: datetime | None = None
    next_sync_at: datetime | None = None
    last_error: str | None = None
    event_log_id: UUID | None = None
    event_log: EventLogSummary | None = None
    current_run: dict | None = None

    class Config:
        from_attributes = True


def _connector_out(connector: Connector, event_log: EventLog | None = None,
                   run: ConnectorSyncRun | None = None, last_attempt: datetime | None = None) -> ConnectorResponse:
    """The API view of a connector. Secrets are masked, never decrypted:
    the UI gets "***" (plus the last four characters of long values) and
    sends that back unchanged to keep the stored secret."""
    ctype = connector.connector_type.value
    if run is not None:
        sync_status = "syncing"
    elif connector.status == ConnectorStatus.error:
        sync_status = "failing"
    elif connector.last_sync is not None:
        sync_status = "healthy"
    else:
        sync_status = "never_synced"
    now = datetime.now(timezone.utc)
    if connector.status != ConnectorStatus.error:
        next_at = next_run_at(connector.schedule, connector.last_sync, now)
    elif last_attempt is not None:
        # The scheduler tries a failing connector again one interval after
        # its last attempt (see scan_connector_schedules).
        next_at = next_run_at(connector.schedule, last_attempt, now)
    else:
        next_at = None
    return ConnectorResponse(
        id=connector.id,
        project_id=connector.project_id,
        name=connector.name,
        connector_type=ctype,
        config=mask_connector_config(connector.config, ctype),
        column_mapping=connector.column_mapping or {},
        schedule=connector.schedule,
        last_sync=connector.last_sync,
        status=connector.status.value if connector.status else "inactive",
        error_message=connector.error_message,
        created_by=connector.created_by,
        created_at=connector.created_at,
        sync_status=sync_status,
        last_sync_at=connector.last_sync,
        next_sync_at=next_at,
        last_error=connector.error_message if connector.status == ConnectorStatus.error else None,
        event_log_id=event_log.id if event_log else None,
        event_log=EventLogSummary(
            id=event_log.id, name=event_log.name, total_cases=event_log.total_cases or 0,
            total_events=event_log.total_events or 0, total_activities=event_log.total_activities or 0,
        ) if event_log else None,
        current_run=sync_runner.run_payload(run) if run is not None else None,
    )


async def _connectors_out(db: AsyncSession, connectors: list[Connector]) -> list[ConnectorResponse]:
    ids = [c.id for c in connectors]
    log_ids = [c.event_log_id for c in connectors if c.event_log_id]
    logs = {}
    if log_ids:
        rows = (await db.execute(select(EventLog).where(EventLog.id.in_(log_ids)))).scalars().all()
        logs = {log.id: log for log in rows}
    runs: dict = {}
    if ids:
        rows = (await db.execute(
            select(ConnectorSyncRun)
            .where(ConnectorSyncRun.connector_id.in_(ids), ConnectorSyncRun.status.in_(sync_runner.ACTIVE))
            .order_by(ConnectorSyncRun.created_at.desc())
        )).scalars().all()
        now = datetime.now(timezone.utc)
        for run in rows:
            started = sync_runner._aware(run.started_at or run.created_at)
            if started and now - started > sync_runner.STALE_AFTER:
                continue
            runs.setdefault(run.connector_id, run)
    attempts: dict = {}
    failing = [c.id for c in connectors if c.status == ConnectorStatus.error and c.schedule]
    if failing:
        from sqlalchemy import func

        attempts = dict((await db.execute(
            select(ConnectorSyncRun.connector_id, func.max(ConnectorSyncRun.created_at))
            .where(ConnectorSyncRun.connector_id.in_(failing))
            .group_by(ConnectorSyncRun.connector_id)
        )).all())
    return [_connector_out(c, logs.get(c.event_log_id), runs.get(c.id), attempts.get(c.id)) for c in connectors]


class UnsavedConfig(BaseModel):
    """A config that may not be saved yet. With ``connector_id`` the stored
    connector's secrets fill in any secret left out or sent masked, so an edit
    form can test without asking for the password again."""

    project_id: UUID
    connector_type: str
    config: dict = Field(default_factory=dict)
    connector_id: UUID | None = None


class PreviewRequest(UnsavedConfig):
    table: str | None = None
    query: str | None = None
    limit: int = Field(default=PREVIEW_MAX_ROWS, ge=1, le=PREVIEW_MAX_ROWS)

    @field_validator("query")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) and v.strip() else None


async def _resolve_unsaved(body: UnsavedConfig, db: AsyncSession, user: User):
    """Check access and return ``(service, ctype, plain config)``."""
    await assert_project_access(body.project_id, db, user)
    ct = _connector_type(body.connector_type)
    service = _get_connector_service(ct)
    _refuse_ciphertext(body.config)
    config, _ = split_legacy_mapping(body.config)
    if body.connector_id is not None:
        stored = await _load_connector(db, body.connector_id, user)
        if stored.project_id != body.project_id or stored.connector_type != ct:
            raise HTTPException(status_code=422, detail="connector_id belongs to another project or type")
        _guard_stored_secrets(stored, config)
        config = _merge_config(stored, config)
    else:
        # Nothing stored to fall back to: a masked value is not a secret.
        secret = connector_secret_keys(config, ct.value)
        config = {k: v for k, v in config.items() if not (k in secret and is_masked(v))}
    if ct.value in ("postgresql", "mysql", "sqlserver", "oracle") and not config.get("dialect"):
        config["dialect"] = ct.value
    return service, ct, config


# Config keys that say which server a connector talks to. A stored secret is
# only filled into a config whose values for these all match the stored ones,
# so a caller can't point a saved connector at their own server and have its
# password sent there.
_IDENTITY_KEYS = frozenset({
    "host", "port", "database", "url", "base_url", "instance_url", "instance",
    "account", "domain", "subdomain", "shop_domain", "store", "project_id",
    "tenant", "realm", "ashost", "sysnr", "client",
})
_NEW_SERVER_DETAIL = (
    "The connection now points at a different server, so enter the password "
    "again for the new server. Saved secrets are only sent to the server they "
    "were saved for."
)


def _same_value(a, b) -> bool:
    norm = lambda v: None if v in (None, "") else str(v).strip()  # noqa: E731
    return norm(a) == norm(b)


def _guard_stored_secrets(connector: Connector, incoming: dict) -> None:
    """Refuse (422) to fill a stored secret into a config that points at a
    different server than the stored one. A secret counts as filled in when
    the caller leaves it out or sends it back masked."""
    from app.services.infra.secret_box import decrypt_connector_config

    ctype = connector.connector_type.value
    stored = decrypt_connector_config(connector.config or {}, ctype) or {}
    moved = [k for k in _IDENTITY_KEYS if k in incoming and not _same_value(incoming[k], stored.get(k))]
    if not moved:
        return
    secret = connector_secret_keys({**stored, **incoming}, ctype)
    reused = [k for k in secret if stored.get(k) not in (None, "")
              and (k not in incoming or is_masked(incoming.get(k)))]
    if reused:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=_NEW_SERVER_DETAIL)


def _merge_config(connector: Connector, incoming: dict) -> dict:
    """PATCH semantics for config: start from the stored plain config, apply
    the incoming keys, drop keys sent as null. A secret left out or sent
    masked keeps its stored value."""
    ctype = connector.connector_type.value
    from app.services.infra.secret_box import decrypt_connector_config

    stored_plain = decrypt_connector_config(connector.config or {}, ctype) or {}
    stored_plain, _ = split_legacy_mapping(stored_plain)
    merged_secrets = merge_connector_config(connector.config, incoming, ctype)
    out = {**stored_plain, **merged_secrets}
    return {k: v for k, v in out.items() if v is not None}


# ─── List, create, registry ──────────────────────────────────────────────────


@router.get("", response_model=list[ConnectorResponse])
async def list_connectors(
    project_id: UUID | None = Query(default=None, description="Filter by project ID"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List connectors with what the sources list shows: sync status, last
    and next sync, last error, and the event log each one keeps."""
    if project_id is not None:
        await assert_project_access(project_id, db, current_user)
    query = select(Connector)
    if project_id is not None:
        query = query.where(Connector.project_id == project_id)
    else:
        from app.models import Project, UserRole
        if current_user.role != UserRole.admin:
            accessible = select(Project.id).where(
                (Project.created_by == current_user.id)
                | (
                    (Project.team_id.is_not(None))
                    & (Project.team_id == current_user.team_id)
                )
            )
            query = query.where(Connector.project_id.in_(accessible))
    query = query.order_by(Connector.created_at.desc()).limit(limit).offset(offset)

    connectors = list((await db.execute(query)).scalars().all())
    if _upgrade_stored_secrets(connectors):
        await db.commit()
    return await _connectors_out(db, connectors)


@router.post("", response_model=ConnectorResponse, status_code=status.HTTP_201_CREATED)
async def create_connector(
    body: ConnectorCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Create a connector. No schedule unless one is asked for."""
    await assert_project_access(body.project_id, db, current_user)
    ct = _connector_type(body.connector_type)
    # Mapping keys sent inside config (older UI) move to column_mapping.
    config, legacy = split_legacy_mapping(body.config)
    mapping = {**legacy, **clean_mapping(body.column_mapping)}
    await _validate_for_save(_get_connector_service(ct), config, body.project_id)

    connector = Connector(
        project_id=body.project_id,
        name=body.name,
        connector_type=ct,
        config=encrypt_connector_config(config, ct.value),
        column_mapping=mapping,
        schedule=_schedule(body.schedule),
        status=ConnectorStatus.inactive,
        created_by=current_user.id,
    )
    db.add(connector)
    await db.commit()
    await db.refresh(connector)
    return _connector_out(connector)


@router.get("/registry")
async def list_connector_registry(
    current_user: User = Depends(get_current_active_user),
):
    """Metadata and JSON-Schema config for every connector type, with the
    chooser's grouping, auth fields, process template and pick step.

    Defined BEFORE the ``/{connector_id}`` route so "registry" is not parsed
    as a connector UUID.
    """
    from app.services.connectors import connector_registry
    from app.services.connectors.catalog import (
        GROUP_ORDER,
        GROUPS,
        NEEDS_PICK,
        TYPES,
        auth_fields,
        template_for,
    )
    from app.services.connectors.config_schemas import get_config_model

    entries: list[dict] = []
    for meta in connector_registry():
        model = get_config_model(meta.id)
        schema = model.model_json_schema() if model is not None else {}
        # A multi-dialect connector (database) expands into one pickable entry
        # per variant id, all sharing the same config schema.
        variants = meta.variants or {meta.id: meta.label}
        for vid, vlabel in variants.items():
            group, label, description = TYPES.get(vid, ("generic", vlabel, ""))
            service = get_connector_class(vid)()
            entries.append(
                {
                    "id": vid,
                    "label": label,
                    "description": description,
                    "category": meta.category,
                    "group": group,
                    "group_label": GROUPS[group]["label"],
                    "history": "full" if group == "process_history" else (
                        "current" if group == "business_system" else None),
                    "needs_pick": vid in NEEDS_PICK,
                    # The config key the pick step saves a picked table or
                    # object under; null when the type has no table to pick.
                    "object_field": getattr(service, "object_field", None),
                    "template": template_for(vid, service),
                    "auth_fields": auth_fields(get_config_model(vid)),
                    "mapping_mode": meta.mapping_mode,
                    "default_mapping": service.get_default_column_mapping({}) or None,
                    "supports_incremental": meta.supports_incremental,
                    # The discovery agent can look through all its tables.
                    "supports_discovery": service.supports_discovery,
                    "known_plan": service.known_plan,
                    "supports_write_back": meta.supports_write_back,
                    "write_back_label": meta.write_back_label,
                    "config_schema": schema,
                }
            )
    entries.sort(key=lambda e: (GROUP_ORDER.index(e["group"]), e["label"]))
    return entries


# ─── Setup flow on an unsaved config ─────────────────────────────────────────


@router.post("/test-config")
async def test_connector_config(
    body: UnsavedConfig,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Run the setup checks on a config without saving it: reach the server,
    sign in, read permission, sample rows. Secret values are never echoed."""
    from app.services.connectors.checks import run_checks

    service, ct, config = await _resolve_unsaved(body, db, current_user)
    result = await run_checks(
        service, config, project_id=body.project_id, secrets=_secret_values(config, ct.value)
    )
    result.pop("tables", None)
    return result


@router.post("/discover")
async def discover_tables(
    body: UnsavedConfig,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List the tables or objects a config can read, with row estimates
    where they are cheap to get. When the source can't be read the list is
    empty and ``error`` says why, as on GET /{id}/schema."""
    service, ct, config = await _resolve_unsaved(body, db, current_user)
    tables: list[dict] = []
    error = None
    try:
        config = await _checked_config(service, config, body.project_id, at_create=False)
        tables = await service.discover(config)
    except (ValueError, ConnectionError) as e:
        error = plain_connection_error(e)
    except Exception as e:
        # The exception text can quote the source, so only its type is shown.
        logger.warning("Connector discovery failed: %s", e)
        error = f"Couldn't list the data ({type(e).__name__})"
    return {"connector_type": ct.value, "tables": tables, "error": error}


def _json_value(value):
    if value is None:
        return None
    try:
        import pandas as pd

        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(value, "isoformat"):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            pass
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _preview_payload(df) -> dict:
    from app.services.connectors import column_roles

    df = column_roles.unique_columns(df)
    # The guesses are a help, not the preview: if they fail on odd data the
    # rows still come back, just without guessed roles or types.
    try:
        kinds = {p["name"]: p["kind"] for p in column_roles.profile_columns(df)}
    except Exception as e:
        logger.warning("Preview column profiling failed: %s", e)
        kinds = {}
    try:
        roles = column_roles.infer_column_roles(df) if len(df.columns) else {}
    except Exception as e:
        logger.warning("Preview role inference failed: %s", e)
        roles = {}
    type_names = {"datetime": "timestamp", "datetime_like": "timestamp", "numeric": "number",
                  "boolean": "boolean", "text": "text"}
    columns = [{"name": str(c), "type": type_names.get(kinds.get(str(c)), "text")} for c in df.columns]
    rows = [[_json_value(v) for v in row] for row in df.itertuples(index=False, name=None)]
    return {
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "roles": roles,
        "suggested_mapping": column_roles.roles_to_mapping(roles),
    }


@router.post("/preview")
async def preview_data(
    body: PreviewRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Up to 20 rows of a table or read-only query, with a guess for which
    column is the case, activity, timestamp, resource and cost. A query that
    isn't one SELECT or WITH statement is a 422. When the source can't be
    read the rows are empty and ``error`` says why."""
    service, ct, config = await _resolve_unsaved(body, db, current_user)
    if body.query and ct.value in _SQL_TYPES:
        from app.services.connectors.database_connector import check_read_only_query

        try:
            check_read_only_query(body.query)
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))
    base = {"connector_type": ct.value, "table": body.table, "query": body.query}
    try:
        config = await _checked_config(service, config, body.project_id, at_create=False)
        df = await service.preview(config, table=body.table, query=body.query, limit=body.limit)
    except Exception as e:
        if isinstance(e, (ValueError, ConnectionError)):
            error = plain_connection_error(e)
        else:
            logger.warning("Connector preview failed: %s", e)
            error = f"Couldn't read the preview ({type(e).__name__})"
        return {**base, "columns": [], "rows": [], "row_count": 0, "roles": {},
                "suggested_mapping": {}, "error": error}
    return {**base, **_preview_payload(df.head(body.limit)), "error": None}


# ─── One connector ───────────────────────────────────────────────────────────


@router.get("/{connector_id}", response_model=ConnectorResponse)
async def get_connector(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get a connector by ID. Secrets come back masked."""
    connector = await _load_connector(db, connector_id, current_user)
    if _upgrade_stored_secrets([connector]):
        await db.commit()
    return (await _connectors_out(db, [connector]))[0]


@router.patch("/{connector_id}", response_model=ConnectorResponse)
@router.put("/{connector_id}", response_model=ConnectorResponse)
async def update_connector(
    connector_id: UUID,
    body: ConnectorUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Update name, config, column mapping, schedule or status. Only the
    fields sent change."""
    connector = await _load_connector(db, connector_id, current_user)
    sent = body.model_fields_set
    ctype = connector.connector_type.value

    if body.name is not None:
        connector.name = body.name
    mapping_changed = False
    source_changed = False
    before_mapping = clean_mapping(connector.column_mapping)
    if body.config is not None:
        from app.services.connectors.incremental import data_config_changed

        _refuse_ciphertext(body.config)
        incoming, legacy = split_legacy_mapping(body.config)
        service = _get_connector_service(connector.connector_type)
        _guard_stored_secrets(connector, incoming)
        before = _merge_config(connector, {})
        merged = _merge_config(connector, incoming)
        await _validate_for_save(service, merged, connector.project_id)
        connector.config = encrypt_connector_config(merged, ctype)
        source_changed = data_config_changed(before, merged, getattr(service, "object_field", None))
        if legacy and "column_mapping" not in sent:
            connector.column_mapping = {**before_mapping, **legacy}
            mapping_changed = True
    if "column_mapping" in sent:
        connector.column_mapping = clean_mapping(body.column_mapping)
        mapping_changed = True
    if mapping_changed and clean_mapping(connector.column_mapping) == before_mapping:
        mapping_changed = False
    if source_changed or mapping_changed:
        # Rows in the log were read with the old table, query or mapping.
        # Appending to them would mix two sources in one log, so the next
        # sync starts over and replaces the log.
        connector.sync_state = None
        connector.last_sync = None
    if "schedule" in sent:
        connector.schedule = _schedule(body.schedule)
    if body.status is not None:
        try:
            connector.status = ConnectorStatus(body.status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status: {body.status}. "
                f"Must be one of: active, inactive, error",
            )

    if mapping_changed and connector.event_log_id:
        await _apply_mapping_to_log(db, connector)
    await db.commit()
    await db.refresh(connector)
    return (await _connectors_out(db, [connector]))[0]


async def _apply_mapping_to_log(db: AsyncSession, connector: Connector) -> None:
    """A new mapping applies to the connector's log at once, not only on the
    next sync."""
    import os

    from app.services.connectors.mapping import effective_mapping, is_complete

    log = await db.get(EventLog, connector.event_log_id)
    if log is None:
        return
    service = _get_connector_service(connector.connector_type)
    mapping = effective_mapping(connector.column_mapping, sync_runner.plain_config(connector), service)
    for key in MAPPING_KEYS:
        setattr(log, key, mapping.get(key))
    sync_runner._clear_log_caches(log.id)
    if is_complete(mapping) and log.file_path and os.path.exists(log.file_path):
        try:
            await sync_runner.compute_stats(log)
            log.error_message = None
        except (ValueError, KeyError) as e:
            log.error_message = f"The column mapping doesn't fit the data: {e}"


@router.delete("/{connector_id}", status_code=status.HTTP_200_OK)
async def delete_connector(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Delete a connector and its sync history. Its event log stays."""
    from sqlalchemy import delete

    connector = await _load_connector(db, connector_id, current_user)
    await db.execute(delete(ConnectorSyncRun).where(ConnectorSyncRun.connector_id == connector.id))
    await db.delete(connector)
    await db.commit()

    return {"detail": "Connector deleted", "connector_id": str(connector_id)}


@router.post("/{connector_id}/test")
async def test_connector(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Run the setup checks on a saved connector. ``success`` and
    ``message`` are kept for older clients; ``checks`` has the steps."""
    from app.services.connectors.checks import run_checks

    connector = await _load_connector(db, connector_id, current_user)
    service = _get_connector_service(connector.connector_type)
    config = sync_runner.plain_config(connector)
    try:
        result = await run_checks(
            service, config, project_id=connector.project_id,
            secrets=_secret_values(config, connector.connector_type.value),
        )
    except Exception as e:
        logger.error("Connector test failed: %s", e, exc_info=True)
        result = {"success": False, "message": f"Test failed ({type(e).__name__})", "checks": []}
    result.pop("tables", None)

    if result.get("success"):
        connector.status = ConnectorStatus.active
        connector.error_message = None
    else:
        connector.status = ConnectorStatus.error
        connector.error_message = result.get("message") or "Connection test failed"
    await db.commit()
    return result


@router.get("/{connector_id}/schema")
async def get_connector_schema(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    The tables or objects the connector can read (``tables``, with row
    estimates where cheap) and a flat ``columns`` list of unique column names
    for mapping dropdowns. If the source is unreachable or the connector
    can't introspect, the lists are empty and ``error`` says why.
    """
    connector = await _load_connector(db, connector_id, current_user)

    tables: list[dict] = []
    error_message: str | None = None
    service = _get_connector_service(connector.connector_type)
    try:
        config = await _runtime_config(service, connector)
        tables = await service.discover(config)
    except ValueError as e:
        logger.warning(f"Connector schema introspection refused: {e}")
        error_message = plain_connection_error(e)
    except Exception as e:
        # The exception text can quote what the source sent, so it stays in
        # the log.
        logger.warning(f"Connector schema introspection failed: {e}")
        error_message = f"Schema introspection failed ({type(e).__name__})"

    columns: list[str] = []
    seen: set[str] = set()
    for table in tables:
        names = [c.get("name") for c in table.get("columns", [])] or [table.get("name")]
        for name in names:
            if isinstance(name, str) and name and name not in seen:
                seen.add(name)
                columns.append(name)

    return {
        "connector_id": str(connector_id),
        "connector_type": connector.connector_type.value,
        "columns": columns,
        "tables": tables,
        "schema": {"tables": tables},
        "error": error_message,
    }


# ─── Syncs ───────────────────────────────────────────────────────────────────


async def _enqueue(run_id) -> bool:
    """Hand a run to the interactive worker. False when no worker can take it."""
    from app.services.infra.celery_dispatch import broker_available

    if not await asyncio.to_thread(broker_available):
        return False
    try:
        from app.workers.tasks import run_connector_sync

        await asyncio.to_thread(run_connector_sync.delay, str(run_id))
        return True
    except Exception as e:
        logger.warning("Could not queue connector sync, running it in the request: %s", e)
        return False


@router.post("/{connector_id}/sync")
async def sync_connector(
    connector_id: UUID,
    response: Response,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Start a sync. Returns the run at once (202, status "queued") when a
    worker takes it; without a worker the sync runs in the request and the
    finished run comes back (200, status "succeeded" or "failed"). A sync
    already in progress is returned instead of starting a second one."""
    connector = await _load_connector(db, connector_id, current_user)
    service = _get_connector_service(connector.connector_type)
    try:
        await _runtime_config(service, connector)
    except ValueError as e:
        connector.status = ConnectorStatus.error
        connector.error_message = f"Sync refused: {e}"
        await db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    running = await sync_runner.active_run(db, connector.id)
    if running is not None:
        response.status_code = status.HTTP_202_ACCEPTED
        return sync_runner.run_payload(running)

    run = await sync_runner.create_run(db, connector, trigger="manual")
    if await _enqueue(run.id):
        response.status_code = status.HTTP_202_ACCEPTED
        return sync_runner.run_payload(run)
    run = await sync_runner.run_sync(db, run.id)
    return sync_runner.run_payload(run)


@router.get("/{connector_id}/sync-runs")
async def list_sync_runs(
    connector_id: UUID,
    limit: int = Query(10, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Recent sync runs, newest first."""
    connector = await _load_connector(db, connector_id, current_user)
    rows = (await db.execute(
        select(ConnectorSyncRun)
        .where(ConnectorSyncRun.connector_id == connector.id)
        .order_by(ConnectorSyncRun.created_at.desc())
        .limit(limit)
    )).scalars().all()
    return [sync_runner.run_payload(r) for r in rows]


@router.get("/{connector_id}/sync-runs/{run_id}")
async def get_sync_run(
    connector_id: UUID,
    run_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """One sync run, for polling its stage and row count."""
    connector = await _load_connector(db, connector_id, current_user)
    run = await db.get(ConnectorSyncRun, run_id)
    if run is None or run.connector_id != connector.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sync run not found")
    return sync_runner.run_payload(run)
