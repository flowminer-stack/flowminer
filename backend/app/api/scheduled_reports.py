"""Scheduled reports: CRUD + manual trigger.

A report either summarises one event log (``event_log_id``) or renders a
dashboard (``dashboard_id``). A dashboard report takes its project from the
dashboard, so a cross-project dashboard gives a report without a project,
visible to its creator and admins only.
"""

import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Dashboard, ScheduledReport, ReportFrequency, ReportFormat, User, UserRole
from app.api.deps import (
    assert_dashboard_access,
    assert_event_log_access,
    assert_project_access,
    get_current_active_user,
)

router = APIRouter()


class ScheduledReportCreate(BaseModel):
    project_id: UUID | None = None
    event_log_id: UUID | None = None
    dashboard_id: UUID | None = None
    name: str
    frequency: str = "weekly"
    report_format: str = "html"
    email_recipients: list[str] = []
    include_sections: list[str] = ["summary", "bottlenecks", "variants", "insights"]


class ScheduledReportUpdate(BaseModel):
    name: str | None = None
    frequency: str | None = None
    email_recipients: list[str] | None = None
    include_sections: list[str] | None = None
    is_active: bool | None = None


class ScheduledReportResponse(BaseModel):
    id: str
    project_id: str | None
    event_log_id: str | None
    dashboard_id: str | None
    name: str
    frequency: str
    report_format: str
    email_recipients: list[str]
    include_sections: list[str]
    is_active: bool
    last_sent_at: str | None
    send_count: int
    created_at: str

    class Config:
        from_attributes = True


def _to_response(r: ScheduledReport) -> dict:
    return {
        "id": str(r.id),
        "project_id": str(r.project_id) if r.project_id else None,
        "event_log_id": str(r.event_log_id) if r.event_log_id else None,
        "dashboard_id": str(r.dashboard_id) if r.dashboard_id else None,
        "name": r.name,
        "frequency": r.frequency.value if hasattr(r.frequency, 'value') else str(r.frequency),
        "report_format": r.report_format.value if hasattr(r.report_format, 'value') else str(r.report_format),
        "email_recipients": r.email_recipients or [],
        "include_sections": r.include_sections or [],
        "is_active": r.is_active,
        "last_sent_at": str(r.last_sent_at) if r.last_sent_at else None,
        "send_count": r.send_count or 0,
        "created_at": str(r.created_at) if r.created_at else "",
    }


async def _assert_report_access(report: ScheduledReport, db: AsyncSession, user: User) -> None:
    """Project reports follow project access. A report without a project
    (a cross-project dashboard report) is visible to its creator and admins."""
    if report.project_id is None:
        if user.role == UserRole.admin or report.created_by == user.id:
            return
        raise HTTPException(status_code=404, detail="Report not found")
    await assert_project_access(report.project_id, db, user)


async def _get_report_or_404(report_id: UUID, db: AsyncSession, user: User) -> ScheduledReport:
    result = await db.execute(select(ScheduledReport).where(ScheduledReport.id == report_id))
    report = result.scalar_one_or_none()
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    await _assert_report_access(report, db, user)
    return report


@router.get("")
async def list_reports(
    project_id: UUID | None = None,
    dashboard_id: UUID | None = Query(
        default=None, description="Only reports that render this dashboard"
    ),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if project_id is not None:
        await assert_project_access(project_id, db, current_user)
    q = select(ScheduledReport)
    if dashboard_id is not None:
        # Visibility rules below still apply; this only narrows the list.
        q = q.where(ScheduledReport.dashboard_id == dashboard_id)
    if project_id:
        q = q.where(ScheduledReport.project_id == project_id)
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
            q = q.where(
                or_(
                    ScheduledReport.project_id.in_(accessible),
                    and_(
                        ScheduledReport.project_id.is_(None),
                        ScheduledReport.created_by == current_user.id,
                    ),
                )
            )
    result = await db.execute(q.order_by(ScheduledReport.created_at.desc()).limit(limit).offset(offset))
    return [_to_response(r) for r in result.scalars().all()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_report(
    body: ScheduledReportCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    project_id = body.project_id
    if body.dashboard_id is not None:
        result = await db.execute(select(Dashboard).where(Dashboard.id == body.dashboard_id))
        dashboard = result.scalar_one_or_none()
        if dashboard is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        await assert_dashboard_access(dashboard, db, current_user)
        if project_id is not None and project_id != dashboard.project_id:
            raise HTTPException(
                status_code=400, detail="project_id does not match the dashboard's project"
            )
        project_id = dashboard.project_id
    elif body.event_log_id is None or body.project_id is None:
        raise HTTPException(
            status_code=400,
            detail="Give dashboard_id, or both project_id and event_log_id",
        )
    else:
        await assert_project_access(body.project_id, db, current_user)

    if body.event_log_id is not None:
        event_log = await assert_event_log_access(body.event_log_id, db, current_user)
        if project_id is not None and event_log.project_id != project_id:
            raise HTTPException(
                status_code=400, detail="The event log does not belong to this project"
            )

    try:
        frequency = ReportFrequency(body.frequency)
        report_format = ReportFormat(body.report_format)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    report = ScheduledReport(
        project_id=project_id,
        event_log_id=body.event_log_id,
        dashboard_id=body.dashboard_id,
        name=body.name,
        frequency=frequency,
        report_format=report_format,
        email_recipients=body.email_recipients,
        include_sections=body.include_sections,
        created_by=current_user.id,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return _to_response(report)


@router.get("/{report_id}")
async def get_report(
    report_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    report = await _get_report_or_404(report_id, db, current_user)
    return _to_response(report)


@router.put("/{report_id}")
async def update_report(
    report_id: UUID,
    body: ScheduledReportUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    report = await _get_report_or_404(report_id, db, current_user)

    if body.name is not None:
        report.name = body.name
    if body.frequency is not None:
        report.frequency = ReportFrequency(body.frequency)
    if body.email_recipients is not None:
        report.email_recipients = body.email_recipients
    if body.include_sections is not None:
        report.include_sections = body.include_sections
    if body.is_active is not None:
        report.is_active = body.is_active

    await db.commit()
    await db.refresh(report)
    return _to_response(report)


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_report(
    report_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    report = await _get_report_or_404(report_id, db, current_user)
    await db.delete(report)
    await db.commit()


@router.post("/{report_id}/send")
async def trigger_send(
    report_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Manually trigger a scheduled report to be sent now."""
    report = await _get_report_or_404(report_id, db, current_user)

    from app.workers.tasks import send_scheduled_report
    send_scheduled_report.delay(str(report.id))
    return {"status": "queued", "report_id": str(report.id)}
