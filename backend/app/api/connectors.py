"""
Connector management router: CRUD, connection testing, and manual sync.
"""

import asyncio
import logging
import os
import uuid as uuid_mod
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import (
    Connector,
    ConnectorStatus,
    ConnectorType,
    EventLog,
    EventLogStatus,
    SourceType,
    User,
)
from app.api.deps import get_current_active_user, assert_project_access
from app.services.connectors import get_connector_class
from app.services.connectors.base import BaseConnector
from app.services.infra.secret_box import (
    contains_ciphertext,
    decrypt_connector_config,
    encrypt_connector_config,
    mask_connector_config,
    merge_connector_config,
)

logger = logging.getLogger(__name__)

router = APIRouter()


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


async def _checked_config(
    service: BaseConnector, config: dict, project_id, *, at_create: bool
) -> dict:
    """Run the connector's ``validate_config`` (DNS and file checks) off the
    event loop. Returns the config to use; raises ValueError with a message
    safe to show the user."""
    return await asyncio.to_thread(
        service.validate_config, config or {}, project_id=project_id, at_create=at_create
    )


async def _validate_for_save(service: BaseConnector, config: dict, project_id) -> None:
    """Refuse a config that points somewhere connectors may not reach."""
    if contains_ciphertext(config):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Config values may not be encrypted tokens; send the plain value.",
        )
    try:
        await _checked_config(service, config, project_id, at_create=True)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e))


async def _runtime_config(service: BaseConnector, connector: Connector) -> dict:
    """Decrypt the stored config and check it again before it is used.

    Rows saved before the checks existed, or a host whose DNS changed since,
    are refused here. Raises ValueError with a message safe to show.
    """
    ctype = connector.connector_type.value
    plain = decrypt_connector_config(connector.config, ctype) or {}
    return await _checked_config(service, plain, connector.project_id, at_create=False)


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


# -- Pydantic models for connector create/update (inline since no schema file) --
from pydantic import BaseModel, Field, model_validator


class ConnectorCreate(BaseModel):
    project_id: UUID = Field(..., description="Associated project ID")
    name: str = Field(..., min_length=1, description="Connector name")
    connector_type: str = Field(..., description="Connector type: postgresql, mysql, sqlserver, csv_watch, api_endpoint")
    config: dict = Field(default={}, description="Connector-specific configuration")
    column_mapping: dict = Field(default={}, description="Column mapping for the data source")
    schedule: str | None = Field(default=None, description="Cron schedule for auto-sync")


class ConnectorUpdate(BaseModel):
    name: str | None = Field(default=None, description="Updated connector name")
    config: dict | None = Field(default=None, description="Updated configuration")
    column_mapping: dict | None = Field(default=None, description="Updated column mapping")
    schedule: str | None = Field(default=None, description="Updated cron schedule")
    status: str | None = Field(default=None, description="Updated status")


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
    created_at: datetime

    class Config:
        from_attributes = True

    @model_validator(mode="after")
    def _mask_secrets(self) -> "ConnectorResponse":
        # Secret values never leave the server, encrypted or not. The UI gets
        # "***" (plus the last four characters of long values) and sends that
        # back unchanged to keep the stored secret (see merge_connector_config).
        ctype = getattr(self.connector_type, "value", self.connector_type)
        self.config = mask_connector_config(self.config, str(ctype))
        return self


@router.get("", response_model=list[ConnectorResponse])
async def list_connectors(
    project_id: UUID | None = Query(default=None, description="Filter by project ID"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List connectors, optionally filtered by project ID."""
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

    result = await db.execute(query)
    connectors = result.scalars().all()
    if _upgrade_stored_secrets(connectors):
        await db.commit()
    return connectors


@router.post("", response_model=ConnectorResponse, status_code=status.HTTP_201_CREATED)
async def create_connector(
    body: ConnectorCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Create a new data source connector."""
    await assert_project_access(body.project_id, db, current_user)
    try:
        ct = ConnectorType(body.connector_type)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid connector_type: {body.connector_type}. "
            f"Must be one of: {[e.value for e in ConnectorType]}",
        )

    await _validate_for_save(_get_connector_service(ct), body.config, body.project_id)

    connector = Connector(
        project_id=body.project_id,
        name=body.name,
        connector_type=ct,
        config=encrypt_connector_config(body.config, ct.value),
        column_mapping=body.column_mapping,
        schedule=body.schedule,
        status=ConnectorStatus.inactive,
        created_by=current_user.id,
    )
    db.add(connector)
    await db.commit()
    await db.refresh(connector)
    return connector


@router.get("/registry")
async def list_connector_registry(
    current_user: User = Depends(get_current_active_user),
):
    """Declarative metadata + JSON-Schema config for every connector type.

    The frontend builds the connector picker and (for simple connectors) the
    setup form from this, so the type list and config fields come from one
    backend source of truth instead of being hand-maintained in the UI.

    Defined BEFORE the ``/{connector_id}`` route so "registry" is not parsed
    as a connector UUID.
    """
    from app.services.connectors import connector_registry
    from app.services.connectors.config_schemas import get_config_model

    entries: list[dict] = []
    for meta in connector_registry():
        model = get_config_model(meta.id)
        schema = model.model_json_schema() if model is not None else {}
        # A multi-dialect connector (database) expands into one pickable entry
        # per variant id, all sharing the same config schema.
        variants = meta.variants or {meta.id: meta.label}
        for vid, vlabel in variants.items():
            entries.append(
                {
                    "id": vid,
                    "label": vlabel,
                    "category": meta.category,
                    "mapping_mode": meta.mapping_mode,
                    "supports_incremental": meta.supports_incremental,
                    "supports_write_back": meta.supports_write_back,
                    "write_back_label": meta.write_back_label,
                    "config_schema": schema,
                }
            )
    entries.sort(key=lambda e: (e["category"], e["label"]))
    return entries


@router.get("/{connector_id}", response_model=ConnectorResponse)
async def get_connector(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get a connector by ID."""
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )
    connector = result.scalar_one_or_none()
    if connector is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found"
        )
    await assert_project_access(connector.project_id, db, current_user)
    if _upgrade_stored_secrets([connector]):
        await db.commit()
    return connector


@router.put("/{connector_id}", response_model=ConnectorResponse)
async def update_connector(
    connector_id: UUID,
    body: ConnectorUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Update a connector's configuration."""
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )
    connector = result.scalar_one_or_none()
    if connector is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found"
        )
    await assert_project_access(connector.project_id, db, current_user)

    if body.name is not None:
        connector.name = body.name
    if body.config is not None:
        ctype = connector.connector_type.value
        if contains_ciphertext(body.config):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Config values may not be encrypted tokens; send the plain value.",
            )
        # Masked secrets sent back by the UI keep their stored values.
        merged = merge_connector_config(connector.config, body.config, ctype)
        await _validate_for_save(
            _get_connector_service(connector.connector_type), merged, connector.project_id
        )
        connector.config = encrypt_connector_config(merged, ctype)
    if body.column_mapping is not None:
        connector.column_mapping = body.column_mapping
    if body.schedule is not None:
        connector.schedule = body.schedule
    if body.status is not None:
        try:
            connector.status = ConnectorStatus(body.status)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status: {body.status}. "
                f"Must be one of: active, inactive, error",
            )

    await db.commit()
    await db.refresh(connector)
    return connector


@router.delete("/{connector_id}", status_code=status.HTTP_200_OK)
async def delete_connector(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Delete a connector."""
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )
    connector = result.scalar_one_or_none()
    if connector is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found"
        )
    await assert_project_access(connector.project_id, db, current_user)

    await db.delete(connector)
    await db.commit()

    return {"detail": "Connector deleted", "connector_id": str(connector_id)}


@router.post("/{connector_id}/test")
async def test_connector(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Test the connector's connection to its data source."""
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )
    connector = result.scalar_one_or_none()
    if connector is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found"
        )
    await assert_project_access(connector.project_id, db, current_user)

    service = _get_connector_service(connector.connector_type)
    try:
        config = await _runtime_config(service, connector)
        test_result = await service.test_connection(config)
    except HTTPException:
        raise
    except ValueError as e:
        # Config checks (blocked host, file outside the project) and missing
        # keys. The message names the problem, not what a remote sent back.
        test_result = {"success": False, "message": str(e)}
    except Exception as e:
        logger.error(f"Connector test failed: {e}", exc_info=True)
        test_result = {"success": False, "message": f"Test failed ({type(e).__name__})"}

    # Update connector status based on test result
    if test_result.get("success"):
        connector.status = ConnectorStatus.active
        connector.error_message = None
    else:
        connector.status = ConnectorStatus.error
        connector.error_message = test_result.get("message", "Connection test failed")

    await db.commit()
    await db.refresh(connector)

    return test_result


@router.get("/{connector_id}/schema")
async def get_connector_schema(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Introspect the connector's data source and return the available
    columns/fields so the frontend can offer column-mapping dropdowns
    instead of free-text inputs.

    The raw shape returned by each connector's ``get_schema()`` varies
    (some return ``{"tables": [...]}`` with per-table columns, others
    return flat lists of endpoints/resources/views). This endpoint
    normalizes a best-effort ``columns`` list of unique column names on
    top of the raw payload. If the connector lacks introspection or the
    source is unreachable, it returns an empty result rather than 500.
    """
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )
    connector = result.scalar_one_or_none()
    if connector is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found"
        )
    await assert_project_access(connector.project_id, db, current_user)

    raw: dict = {}
    error_message: str | None = None
    service = _get_connector_service(connector.connector_type)
    try:
        config = await _runtime_config(service, connector)
        schema = await service.get_schema(config)
        if isinstance(schema, dict):
            raw = schema
    except HTTPException:
        raise
    except ValueError as e:
        logger.warning(f"Connector schema introspection refused: {e}")
        error_message = str(e)
    except Exception as e:
        # Introspection is best-effort: a missing client library or an
        # unreachable source should degrade to an empty result, not 500.
        # The exception text can quote what the source sent, so it stays in
        # the log.
        logger.warning(f"Connector schema introspection failed: {e}")
        error_message = f"Schema introspection failed ({type(e).__name__})"

    # Normalize the varied get_schema() shapes into a flat list of unique
    # column/field names, preserving order of first appearance.
    columns: list[str] = []
    seen: set[str] = set()

    def _add(name: object) -> None:
        if isinstance(name, str) and name and name not in seen:
            seen.add(name)
            columns.append(name)

    for table in raw.get("tables", []) or []:
        if isinstance(table, dict):
            for col in table.get("columns", []) or []:
                if isinstance(col, dict):
                    _add(col.get("name"))
                else:
                    _add(col)
    # Connectors that expose endpoint/resource/view catalogs rather than
    # column lists (Workday, Coupa, Ariba, Oracle Fusion) — surface those
    # names too so the UI has something to offer.
    for key in ("columns", "fields", "endpoints", "resources", "views"):
        for item in raw.get(key, []) or []:
            if isinstance(item, dict):
                _add(item.get("name"))
            else:
                _add(item)

    return {
        "connector_id": str(connector_id),
        "connector_type": connector.connector_type.value,
        "columns": columns,
        "schema": raw,
        "error": error_message,
    }


@router.post("/{connector_id}/sync")
async def sync_connector(
    connector_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Manually trigger a data sync. Fetches data from the connector's source,
    creates or updates the associated EventLog.
    """
    result = await db.execute(
        select(Connector).where(Connector.id == connector_id)
    )
    connector = result.scalar_one_or_none()
    if connector is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Connector not found"
        )
    await assert_project_access(connector.project_id, db, current_user)

    try:
        service = _get_connector_service(connector.connector_type)
    except HTTPException:
        raise

    # Fetch data from the source. Decrypt the stored config first so
    # the connector service sees the real credentials — the DB stores
    # them encrypted when an encryption key is present — and check it again,
    # so a row saved before the checks existed can't reach a blocked target.
    from app.services.connectors.incremental import compute_since, next_sync_state

    try:
        decrypted_config = await _runtime_config(service, connector)
    except ValueError as e:
        connector.status = ConnectorStatus.error
        connector.error_message = f"Sync refused: {e}"
        await db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    # Incremental connectors get a `since` from persisted sync_state (+ overlap);
    # non-incremental ones are called without it. Both manual (this) and
    # scheduled (Celery) sync now share this logic, so they don't diverge.
    supports_incremental = bool(
        getattr(service, "meta", None) and service.meta.supports_incremental
    )
    since = compute_since(
        supports_incremental=supports_incremental,
        sync_state=connector.sync_state,
        last_sync=connector.last_sync,
        config=decrypted_config,
    )
    fetch_kwargs = {"since": since} if supports_incremental else {}
    try:
        file_path = await service.fetch_data(
            config=decrypted_config,
            column_mapping=connector.column_mapping,
            **fetch_kwargs,
        )
    except Exception as e:
        # ValueError messages are the connector's own (bad config, no rows,
        # blocked host). Anything else may quote a remote server, so only its
        # type is shown; the log keeps the detail.
        shown = str(e) if isinstance(e, ValueError) else type(e).__name__
        connector.status = ConnectorStatus.error
        connector.error_message = f"Sync failed: {shown}"
        await db.commit()
        logger.error(f"Connector sync failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Data sync failed: {shown}",
        )

    # Create a new EventLog record for the synced data
    event_log = EventLog(
        project_id=connector.project_id,
        name=f"Sync: {connector.name} ({datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')})",
        file_path=file_path,
        source_type=SourceType.connector,
        status=EventLogStatus.ready,
    )

    # Apply column mapping — use connector's default if user didn't specify one
    col_map = connector.column_mapping
    if not col_map:
        col_map = service.get_default_column_mapping(decrypted_config) or {}
    if col_map:
        event_log.case_id_column = col_map.get("case_id_column")
        event_log.activity_column = col_map.get("activity_column")
        event_log.timestamp_column = col_map.get("timestamp_column")
        event_log.resource_column = col_map.get("resource_column")
        event_log.cost_column = col_map.get("cost_column")

    db.add(event_log)

    # Update connector status + incremental high-watermark
    now = datetime.now(timezone.utc)
    connector.status = ConnectorStatus.active
    connector.last_sync = now
    connector.sync_state = next_sync_state(now)
    connector.error_message = None

    await db.commit()
    await db.refresh(event_log)
    await db.refresh(connector)

    # Trigger stats computation if column mapping is set
    if event_log.case_id_column:
        try:
            from app.workers.tasks import compute_event_log_stats
            compute_event_log_stats.delay(str(event_log.id))
        except Exception:
            pass  # Stats computation is non-critical

    return {
        "detail": "Sync completed successfully",
        "connector_id": str(connector_id),
        "event_log_id": str(event_log.id),
    }
