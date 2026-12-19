"""
Dashboard router: CRUD operations, templates and public sharing via share tokens.

A dashboard either belongs to a project (``project_id`` set, project access
rules apply) or is cross-project (``project_id`` null, visible and editable
only by its creator and admins). See ``assert_dashboard_access``.
"""

import uuid as uuid_mod
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Dashboard, User
from app.schemas.dashboard import (
    DashboardCreate,
    DashboardFromTemplate,
    DashboardResponse,
    DashboardUpdate,
)
from app.api.deps import (
    assert_dashboard_access,
    assert_event_log_access,
    assert_project_access,
    get_current_active_user,
)
from app.services.dashboard_templates import (
    get_template,
    instantiate_widgets,
    list_templates,
)

router = APIRouter()

# A public link works for 30 days unless the owner picks 7 days or never (P2-8).
DEFAULT_SHARE_EXPIRY = "30d"
_EXPIRY_DAYS = {"7d": 7, "30d": 30, "never": None}


def share_expiry_from(choice: str) -> datetime | None:
    days = _EXPIRY_DAYS.get(choice, 30)
    return None if days is None else datetime.now(timezone.utc) + timedelta(days=days)


def share_link_expired(dashboard: Dashboard) -> bool:
    expires = dashboard.share_expires_at
    if expires is None:
        return False
    if expires.tzinfo is None:  # SQLite hands back naive UTC
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= datetime.now(timezone.utc)

DEFAULT_LAYOUT = {"filters": None, "refresh_interval_s": 0}


async def _get_dashboard_or_404(dashboard_id: UUID, db: AsyncSession) -> Dashboard:
    result = await db.execute(select(Dashboard).where(Dashboard.id == dashboard_id))
    dashboard = result.scalar_one_or_none()
    if dashboard is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard not found"
        )
    return dashboard


@router.get("", response_model=list[DashboardResponse])
async def list_dashboards(
    project_id: UUID | None = Query(default=None, description="Filter by project ID"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List dashboards.

    With ``project_id``: that project's dashboards. Without it: every project
    dashboard the user can access plus the user's own cross-project
    dashboards (admins see all).
    """
    if project_id is not None:
        await assert_project_access(project_id, db, current_user)
    query = select(Dashboard)
    if project_id is not None:
        query = query.where(Dashboard.project_id == project_id)
    else:
        from app.models import Project
        from app.models import UserRole
        if current_user.role != UserRole.admin:
            accessible = select(Project.id).where(
                (Project.created_by == current_user.id)
                | (
                    (Project.team_id.is_not(None))
                    & (Project.team_id == current_user.team_id)
                )
            )
            query = query.where(
                or_(
                    Dashboard.project_id.in_(accessible),
                    and_(
                        Dashboard.project_id.is_(None),
                        Dashboard.created_by == current_user.id,
                    ),
                )
            )
    query = query.order_by(Dashboard.created_at.desc()).limit(limit).offset(offset)

    result = await db.execute(query)
    dashboards = result.scalars().all()
    return dashboards


@router.post("", response_model=DashboardResponse, status_code=status.HTTP_201_CREATED)
async def create_dashboard(
    body: DashboardCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Create a new dashboard with a unique share token.

    ``project_id`` null creates a cross-project dashboard owned by the caller.
    """
    if body.project_id is not None:
        await assert_project_access(body.project_id, db, current_user)
    dashboard = Dashboard(
        project_id=body.project_id,
        name=body.name,
        description=body.description,
        layout=dict(DEFAULT_LAYOUT),
        widgets=[],
        created_by=current_user.id,
        share_token=uuid_mod.uuid4().hex,
    )
    db.add(dashboard)
    await db.commit()
    await db.refresh(dashboard)
    return dashboard


# /templates and /from-template must stay above /{dashboard_id}, which would
# otherwise capture them and fail UUID validation.


@router.get("/templates")
async def get_dashboard_templates(
    current_user: User = Depends(get_current_active_user),
):
    """Built-in dashboard templates. Widgets carry no event log yet."""
    return list_templates()


@router.post(
    "/from-template",
    response_model=DashboardResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dashboard_from_template(
    body: DashboardFromTemplate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Create a dashboard from a template with every data widget bound to one log.

    The caller must be able to read the log. For a project dashboard the log
    must belong to that project.
    """
    template = get_template(body.template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    if body.project_id is not None:
        await assert_project_access(body.project_id, db, current_user)
    event_log = await assert_event_log_access(body.event_log_id, db, current_user)
    if body.project_id is not None and event_log.project_id != body.project_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The event log does not belong to this project",
        )
    if (event_log.log_type or "standard") != "standard":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dashboard templates need a standard event log, not an OCEL log",
        )

    dashboard = Dashboard(
        project_id=body.project_id,
        # Name the log next to the template, so a dashboard named after one
        # process can't quietly show another (M-018).
        name=(body.name or "").strip() or f"{template['name']}: {event_log.name}",
        description=template["description"],
        layout=dict(DEFAULT_LAYOUT),
        widgets=instantiate_widgets(template, str(event_log.id)),
        created_by=current_user.id,
        share_token=uuid_mod.uuid4().hex,
    )
    db.add(dashboard)
    await db.commit()
    await db.refresh(dashboard)
    return dashboard


@router.get("/shared/{share_token}", response_model=DashboardResponse)
async def get_shared_dashboard(
    share_token: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Get a dashboard by its share token. No authentication required.
    This is the public sharing endpoint.
    """
    result = await db.execute(
        select(Dashboard).where(Dashboard.share_token == share_token)
    )
    dashboard = result.scalar_one_or_none()
    # An unshared dashboard answers like an unknown token, so a link that
    # was turned off doesn't confirm the dashboard still exists (X-046).
    if dashboard is None or not dashboard.is_shared:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shared dashboard not found",
        )
    if share_link_expired(dashboard):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This share link has expired. Ask the person who sent it for a new one.",
        )

    return dashboard


@router.get("/{dashboard_id}", response_model=DashboardResponse)
async def get_dashboard(
    dashboard_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Get a dashboard by ID."""
    dashboard = await _get_dashboard_or_404(dashboard_id, db)
    await assert_dashboard_access(dashboard, db, current_user)
    return dashboard


@router.put("/{dashboard_id}", response_model=DashboardResponse)
async def update_dashboard(
    dashboard_id: UUID,
    body: DashboardUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Update a dashboard's name, description, layout, widgets, or sharing status."""
    dashboard = await _get_dashboard_or_404(dashboard_id, db)
    await assert_dashboard_access(dashboard, db, current_user)

    if body.name is not None:
        dashboard.name = body.name
    if body.description is not None:
        dashboard.description = body.description
    if body.layout is not None:
        dashboard.layout = body.layout
    if body.widgets is not None:
        dashboard.widgets = body.widgets
    if body.is_shared is not None:
        # Turning sharing off issues a new token, so the link that was handed
        # out dies for good and turning sharing on again gives a link nobody
        # has seen. Before, re-sharing revived the old link (X-046). An
        # expired link counts as off: sharing again gives a new one.
        was_live = bool(dashboard.is_shared) and not share_link_expired(dashboard)
        if (dashboard.is_shared and not was_live) or (dashboard.is_shared and not body.is_shared) or not dashboard.share_token:
            dashboard.share_token = uuid_mod.uuid4().hex
        dashboard.is_shared = body.is_shared
        if not body.is_shared:
            dashboard.share_expires_at = None
        elif not was_live:
            dashboard.share_expires_at = share_expiry_from(body.share_expiry or DEFAULT_SHARE_EXPIRY)
        elif body.share_expiry is not None:
            dashboard.share_expires_at = share_expiry_from(body.share_expiry)
    elif body.share_expiry is not None and dashboard.is_shared:
        dashboard.share_expires_at = share_expiry_from(body.share_expiry)

    await db.commit()
    await db.refresh(dashboard)
    return dashboard


@router.delete("/{dashboard_id}", status_code=status.HTTP_200_OK)
async def delete_dashboard(
    dashboard_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Delete a dashboard."""
    dashboard = await _get_dashboard_or_404(dashboard_id, db)
    await assert_dashboard_access(dashboard, db, current_user)

    await db.delete(dashboard)
    await db.commit()

    return {"detail": "Dashboard deleted", "dashboard_id": str(dashboard_id)}
