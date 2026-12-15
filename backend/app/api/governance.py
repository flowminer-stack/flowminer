"""Governance + EA capability + log-version API.

CRUD routers for the three small models in ``app.models.governance``.
All endpoints require an authenticated user; governance promotion
records an audit trail row for every state change.

Every row belongs to a project and follows that project's access rule
(``_user_can_access_project``). Entries and capabilities store a
``project_id``; one without (legacy data) is admin-only. Log versions are
scoped through their event log.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    _user_can_access_project,
    accessible_project_ids,
    assert_event_log_access,
    assert_project_access,
    get_current_active_user,
)
from app.database import get_db
from app.models import (
    Capability,
    GovernanceEntry,
    GovernanceStatus,
    GovernanceTransition,
    LogVersion,
    Project,
    User,
    UserRole,
)

router = APIRouter()


# ─── Scoping helpers ─────────────────────────────────────────────────────


async def _assert_row_access(project_id: UUID | None, db: AsyncSession, user: User, what: str) -> None:
    """404 unless ``user`` may open the project the row belongs to. A row
    with no project is admin-only."""
    if project_id is None:
        if user.role == UserRole.admin:
            return
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")
    project = await db.get(Project, project_id)
    if project is None or not _user_can_access_project(user, project):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


async def _resolve_project(
    db: AsyncSession,
    user: User,
    project_id: UUID | None,
    event_log_ids: list[UUID],
) -> UUID | None:
    """Pick the project for a new row and check every id in the body.

    The project comes from ``project_id`` or, failing that, from the linked
    event logs. Every log must be one the caller can open, in that project.
    Only an admin may create a row with no project at all.
    """
    if project_id is not None:
        await assert_project_access(project_id, db, user)
    for log_id in event_log_ids:
        log = await assert_event_log_access(log_id, db, user)
        if project_id is None:
            project_id = log.project_id
        elif log.project_id != project_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Every linked event log must belong to the same project",
            )
    if project_id is None and user.role != UserRole.admin:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="project_id is required",
        )
    return project_id


def _scoped(query, column, user: User, project_id: UUID | None):
    """Filter a list query to one project, or to every project the caller
    can open. Admins also see rows with no project."""
    if project_id is not None:
        return query.where(column == project_id)
    accessible = accessible_project_ids(user)
    if accessible is not None:
        query = query.where(column.in_(accessible))
    return query


async def get_governance_entry(entry_id: UUID, db: AsyncSession, user: User) -> GovernanceEntry:
    """Load an entry the caller may see, or 404. Shared with change requests."""
    entry = await db.get(GovernanceEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entry not found")
    await _assert_row_access(entry.project_id, db, user, "Entry")
    return entry


async def _get_capability(cap_id: UUID, db: AsyncSession, user: User) -> Capability:
    cap = await db.get(Capability, cap_id)
    if cap is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Capability not found")
    await _assert_row_access(cap.project_id, db, user, "Capability")
    return cap


async def _get_log_version(version_id: UUID, db: AsyncSession, user: User) -> LogVersion:
    row = await db.get(LogVersion, version_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    try:
        await assert_event_log_access(row.event_log_id, db, user)
    except HTTPException:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")
    return row


# ─── Governance entries ──────────────────────────────────────────────────


class GovernanceEntryCreate(BaseModel):
    name: str
    # Optional when event_log_id is given: the entry takes the log's project.
    project_id: UUID | None = None
    event_log_id: UUID | None = None
    version: str = "1.0"
    notes: str | None = None


class GovernanceEntryUpdate(BaseModel):
    name: str | None = None
    version: str | None = None
    notes: str | None = None
    owner_id: UUID | None = None


class GovernancePromote(BaseModel):
    to_status: GovernanceStatus
    comment: str | None = None


class GovernanceEntryResponse(BaseModel):
    id: UUID
    project_id: UUID | None
    name: str
    owner_id: UUID | None
    event_log_id: UUID | None
    version: str
    status: GovernanceStatus
    notes: str | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


@router.get("/entries", response_model=list[GovernanceEntryResponse])
async def list_entries(
    project_id: UUID | None = Query(default=None, description="Only this project's entries"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    if project_id is not None:
        await assert_project_access(project_id, db, user)
    query = _scoped(select(GovernanceEntry), GovernanceEntry.project_id, user, project_id)
    rows = (
        await db.execute(query.order_by(GovernanceEntry.updated_at.desc()))
    ).scalars().all()
    return rows


@router.post("/entries", response_model=GovernanceEntryResponse)
async def create_entry(
    body: GovernanceEntryCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    project_id = await _resolve_project(
        db, user, body.project_id, [body.event_log_id] if body.event_log_id else []
    )
    entry = GovernanceEntry(
        project_id=project_id,
        name=body.name,
        event_log_id=body.event_log_id,
        version=body.version,
        notes=body.notes,
        owner_id=user.id,
        created_by=user.id,
    )
    db.add(entry)
    await db.commit()
    await db.refresh(entry)
    return entry


@router.put("/entries/{entry_id}", response_model=GovernanceEntryResponse)
async def update_entry(
    entry_id: UUID,
    body: GovernanceEntryUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    entry = await get_governance_entry(entry_id, db, user)
    for field in ("name", "version", "notes", "owner_id"):
        value = getattr(body, field)
        if value is not None:
            setattr(entry, field, value)
    await db.commit()
    await db.refresh(entry)
    return entry


@router.post("/entries/{entry_id}/promote", response_model=GovernanceEntryResponse)
async def promote_entry(
    entry_id: UUID,
    body: GovernancePromote,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    """Move an entry to a new status and record the transition.

    The caller can promote to any state (not just the next one) —
    useful for skipping review on a trivial fix or rolling back from
    published to draft. Every promotion is recorded in the immutable
    transition table for audit.
    """
    entry = await get_governance_entry(entry_id, db, user)
    prev = entry.status
    entry.status = body.to_status
    db.add(
        GovernanceTransition(
            entry_id=entry.id,
            from_status=prev,
            to_status=body.to_status,
            actor_id=user.id,
            comment=body.comment,
        )
    )
    await db.commit()
    await db.refresh(entry)
    return entry


@router.get("/entries/{entry_id}/history")
async def entry_history(
    entry_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    await get_governance_entry(entry_id, db, user)
    rows = (
        await db.execute(
            select(GovernanceTransition)
            .where(GovernanceTransition.entry_id == entry_id)
            .order_by(GovernanceTransition.created_at.desc())
        )
    ).scalars().all()
    return [
        {
            "id": str(r.id),
            "from_status": r.from_status.value if r.from_status else None,
            "to_status": r.to_status.value,
            "actor_id": str(r.actor_id),
            "comment": r.comment,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.delete("/entries/{entry_id}")
async def delete_entry(
    entry_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    entry = await get_governance_entry(entry_id, db, user)
    await db.delete(entry)
    await db.commit()
    return {"detail": "Deleted"}


# ─── EA capability tree ──────────────────────────────────────────────────


class CapabilityCreate(BaseModel):
    name: str
    # Optional when a parent or a linked log names the project.
    project_id: UUID | None = None
    description: str | None = None
    parent_id: UUID | None = None
    linked_event_log_ids: list[UUID] = []


class CapabilityUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    parent_id: UUID | None = None
    linked_event_log_ids: list[UUID] | None = None


class CapabilityResponse(BaseModel):
    id: UUID
    project_id: UUID | None
    name: str
    description: str | None
    parent_id: UUID | None
    linked_event_log_ids: list[UUID] = []
    owner_id: UUID | None
    created_at: datetime

    class Config:
        from_attributes = True


def _cap_row_to_response(row: Capability) -> CapabilityResponse:
    """Normalize the JSON column to typed UUIDs for the API."""
    raw = row.linked_event_log_ids or []
    parsed: list[UUID] = []
    for item in raw:
        try:
            parsed.append(UUID(str(item)))
        except ValueError:
            continue
    return CapabilityResponse(
        id=row.id,
        project_id=row.project_id,
        name=row.name,
        description=row.description,
        parent_id=row.parent_id,
        linked_event_log_ids=parsed,
        owner_id=row.owner_id,
        created_at=row.created_at,
    )


async def _check_parent(
    parent_id: UUID, project_id: UUID | None, db: AsyncSession, user: User
) -> Capability:
    """The parent must be visible to the caller and in the same project."""
    parent = await _get_capability(parent_id, db, user)
    if parent.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The parent capability belongs to a different project",
        )
    return parent


async def _check_links(
    log_ids: list[UUID], project_id: UUID | None, db: AsyncSession, user: User
) -> None:
    for log_id in log_ids:
        log = await assert_event_log_access(log_id, db, user)
        if project_id is not None and log.project_id != project_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Every linked event log must belong to the capability's project",
            )


@router.get("/capabilities", response_model=list[CapabilityResponse])
async def list_capabilities(
    project_id: UUID | None = Query(default=None, description="Only this project's capabilities"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    if project_id is not None:
        await assert_project_access(project_id, db, user)
    query = _scoped(select(Capability), Capability.project_id, user, project_id)
    rows = (await db.execute(query.order_by(Capability.created_at.asc()))).scalars().all()
    return [_cap_row_to_response(r) for r in rows]


@router.post("/capabilities", response_model=CapabilityResponse)
async def create_capability(
    body: CapabilityCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    project_id = body.project_id
    if body.parent_id is not None and project_id is None:
        # A child lives in its parent's project.
        project_id = (await _get_capability(body.parent_id, db, user)).project_id
    project_id = await _resolve_project(db, user, project_id, list(body.linked_event_log_ids))
    if body.parent_id is not None:
        await _check_parent(body.parent_id, project_id, db, user)
    cap = Capability(
        project_id=project_id,
        name=body.name,
        description=body.description,
        parent_id=body.parent_id,
        linked_event_log_ids=[str(x) for x in body.linked_event_log_ids],
        owner_id=user.id,
    )
    db.add(cap)
    await db.commit()
    await db.refresh(cap)
    return _cap_row_to_response(cap)


@router.put("/capabilities/{cap_id}", response_model=CapabilityResponse)
async def update_capability(
    cap_id: UUID,
    body: CapabilityUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    cap = await _get_capability(cap_id, db, user)
    if body.name is not None:
        cap.name = body.name
    if body.description is not None:
        cap.description = body.description
    if body.parent_id is not None:
        if body.parent_id == cap.id:
            raise HTTPException(status_code=400, detail="A capability can't be its own parent")
        await _check_parent(body.parent_id, cap.project_id, db, user)
        cap.parent_id = body.parent_id
    if body.linked_event_log_ids is not None:
        await _check_links(body.linked_event_log_ids, cap.project_id, db, user)
        cap.linked_event_log_ids = [str(x) for x in body.linked_event_log_ids]
    await db.commit()
    await db.refresh(cap)
    return _cap_row_to_response(cap)


@router.delete("/capabilities/{cap_id}")
async def delete_capability(
    cap_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    cap = await _get_capability(cap_id, db, user)
    await db.delete(cap)
    await db.commit()
    return {"detail": "Deleted"}


# ─── Log versions ────────────────────────────────────────────────────────
# Scoped through the event log: every route checks the log's project.


class LogVersionCreate(BaseModel):
    event_log_id: UUID
    name: str
    description: str | None = None
    parent_id: UUID | None = None
    filter_payload: dict[str, Any] | None = None


class LogVersionResponse(BaseModel):
    id: UUID
    event_log_id: UUID
    parent_id: UUID | None
    name: str
    description: str | None
    filter_payload: dict[str, Any] | None
    created_by: UUID
    created_at: datetime

    class Config:
        from_attributes = True


@router.get("/log-versions", response_model=list[LogVersionResponse])
async def list_log_versions(
    event_log_id: UUID = Query(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    await assert_event_log_access(event_log_id, db, user)
    rows = (
        await db.execute(
            select(LogVersion)
            .where(LogVersion.event_log_id == event_log_id)
            .order_by(LogVersion.created_at.asc())
        )
    ).scalars().all()
    return rows


@router.post("/log-versions", response_model=LogVersionResponse)
async def create_log_version(
    body: LogVersionCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    await assert_event_log_access(body.event_log_id, db, user)
    if body.parent_id is not None:
        parent = await _get_log_version(body.parent_id, db, user)
        if parent.event_log_id != body.event_log_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The parent version belongs to a different event log",
            )
    version = LogVersion(
        event_log_id=body.event_log_id,
        parent_id=body.parent_id,
        name=body.name,
        description=body.description,
        filter_payload=body.filter_payload,
        created_by=user.id,
    )
    db.add(version)
    await db.commit()
    await db.refresh(version)
    return version


@router.delete("/log-versions/{version_id}")
async def delete_log_version(
    version_id: UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_active_user),
):
    row = await _get_log_version(version_id, db, user)
    await db.delete(row)
    await db.commit()
    return {"detail": "Deleted"}
