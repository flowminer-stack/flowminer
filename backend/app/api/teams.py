"""Teams: create, rename, delete, and manage members.

A user belongs to at most one team (``users.team_id``). Team members can
open every project of their team (``_user_can_access_project``). Admins
manage teams and membership; other users can read their own team.

Roles are per user, not per team: a member's role (admin, analyst, viewer)
is changed with ``PUT /users/{id}/role``, and the member list shows it.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import find_user_by_email, get_current_active_user, require_admin
from app.database import get_db
from app.models import Project, Team, UsageEvent, User, UserRole

router = APIRouter()


class TeamCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class TeamUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class TeamMemberAdd(BaseModel):
    email: EmailStr


def _team_response(team: Team, member_count: int = 0, project_count: int = 0) -> dict:
    return {
        "id": str(team.id),
        "name": team.name,
        "created_at": str(team.created_at) if team.created_at else None,
        "member_count": member_count,
        "project_count": project_count,
    }


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="Team name can't be empty")
    return name


async def _counts(db: AsyncSession, team_ids: list) -> tuple[dict, dict]:
    if not team_ids:
        return {}, {}
    members = await db.execute(
        select(User.team_id, func.count(User.id)).where(User.team_id.in_(team_ids)).group_by(User.team_id)
    )
    projects = await db.execute(
        select(Project.team_id, func.count(Project.id))
        .where(Project.team_id.in_(team_ids))
        .group_by(Project.team_id)
    )
    return dict(members.all()), dict(projects.all())


@router.get("")
async def list_teams(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """List teams.

    - Admins see all teams
    - Other users see only the team they belong to (if any)
    """
    if current_user.role == UserRole.admin:
        result = await db.execute(
            select(Team).order_by(Team.name).limit(limit).offset(offset)
        )
        teams = result.scalars().all()
    elif current_user.team_id is not None:
        result = await db.execute(select(Team).where(Team.id == current_user.team_id))
        teams = result.scalars().all()
    else:
        teams = []

    members, projects = await _counts(db, [t.id for t in teams])
    return [_team_response(t, members.get(t.id, 0), projects.get(t.id, 0)) for t in teams]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_team(
    body: TeamCreate,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    team = Team(name=_clean_name(body.name))
    db.add(team)
    await db.commit()
    await db.refresh(team)
    return _team_response(team, member_count=0)


@router.put("/{team_id}")
async def update_team(
    team_id: UUID,
    body: TeamUpdate,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    team = await db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")
    team.name = _clean_name(body.name)
    await db.commit()
    await db.refresh(team)
    members, projects = await _counts(db, [team.id])
    return _team_response(team, members.get(team.id, 0), projects.get(team.id, 0))


@router.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_team(
    team_id: UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Delete a team. Its members stay, without a team. Its projects stay
    with their creators and are no longer shared; usage records lose the
    team link."""
    team = await db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")

    # Every row that points at the team lets go first, or the foreign keys
    # refuse the delete.
    await db.execute(update(User).where(User.team_id == team_id).values(team_id=None))
    await db.execute(update(Project).where(Project.team_id == team_id).values(team_id=None))
    await db.execute(update(UsageEvent).where(UsageEvent.team_id == team_id).values(team_id=None))
    await db.delete(team)
    await db.commit()


@router.get("/{team_id}/members")
async def list_members(
    team_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    if current_user.role != UserRole.admin and current_user.team_id != team_id:
        raise HTTPException(status_code=404, detail="Team not found")
    if await db.get(Team, team_id) is None:
        raise HTTPException(status_code=404, detail="Team not found")
    result = await db.execute(select(User).where(User.team_id == team_id).order_by(User.full_name))
    return [
        {
            "id": str(u.id),
            "email": u.email,
            "full_name": u.full_name,
            "role": u.role.value if hasattr(u.role, "value") else str(u.role),
            "is_active": bool(u.is_active),
            "invite_pending": u.invite_pending,
        }
        for u in result.scalars().all()
    ]


@router.post("/{team_id}/members")
async def add_member(
    team_id: UUID,
    body: TeamMemberAdd,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    """Add a user to the team by email. A user is in one team at most, so
    this moves them out of any team they were in; the response names it."""
    team = await db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="Team not found")
    user = await find_user_by_email(db, body.email)
    if user is None:
        raise HTTPException(
            status_code=404,
            detail="No account has this email. Invite the person from the Users page first.",
        )
    previous = user.team_id
    user.team_id = team_id
    await db.commit()
    return {
        "status": "added",
        "user_id": str(user.id),
        "team_id": str(team_id),
        "previous_team_id": str(previous) if previous and previous != team_id else None,
    }


@router.delete("/{team_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    team_id: UUID,
    user_id: UUID,
    db: AsyncSession = Depends(get_db),
    _admin: User = Depends(require_admin),
):
    user = await db.get(User, user_id)
    if user is None or user.team_id != team_id:
        raise HTTPException(status_code=404, detail="User is not a member of this team")
    user.team_id = None
    await db.commit()
