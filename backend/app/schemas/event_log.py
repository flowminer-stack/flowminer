from typing import Literal
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class EventLogResponse(BaseModel):
    id: UUID
    project_id: UUID
    name: str
    source_type: str
    log_type: str = "standard"
    object_types: list[str] = []
    case_id_column: str | None = None
    activity_column: str | None = None
    timestamp_column: str | None = None
    resource_column: str | None = None
    cost_column: str | None = None
    additional_columns: list[str] = []
    total_cases: int = 0
    total_events: int = 0
    total_activities: int = 0
    activities_list: list[str] = []
    status: str
    error_message: str | None = None
    created_at: datetime
    # False until the columns are mapped ("Build the event log").
    is_built: bool = True
    # Per-log settings a person set (SLA target, step roles). None when none.
    settings: dict | None = None

    model_config = ConfigDict(from_attributes=True)


StepRole = Literal["work", "routine", "transfer", "return", "end"]


class LogSettingsUpdate(BaseModel):
    """PATCH body for /event-logs/{id}/settings. Send only the keys you
    change. ``sla_target_days`` null goes back to the derived target; an
    activity mapped to null goes back to the role the rules give it."""

    model_config = ConfigDict(extra="forbid")

    sla_target_days: float | None = Field(
        default=None, gt=0, le=3650, description="SLA target in days for this log, or null for the derived one",
    )
    activity_roles: dict[str, StepRole | None] | None = Field(
        default=None,
        description='Activity name to "work", "routine", "transfer", "return" or "end". Null removes the override.',
    )


class StepRoleRow(BaseModel):
    activity: str
    role: StepRole
    source: Literal["person", "rule", "default"]
    rule_role: StepRole
    rule_reason: str | None = None
    reason: str | None = Field(default=None, description="Why the step has the role in effect, a person's or the rule's")
    events: int
    set_by: str | None = None


class LogSettingsResponse(BaseModel):
    event_log_id: UUID
    sla_target_days: float | None = None
    sla_target_set_by: str | None = None
    activity_roles: dict[str, StepRole] = {}
    step_roles: list[StepRoleRow] = []


class ColumnMappingRequest(BaseModel):
    case_id_column: str = Field(..., description="Column name for case identifier")
    activity_column: str = Field(..., description="Column name for activity")
    timestamp_column: str = Field(..., description="Column name for timestamp")
    resource_column: str | None = Field(
        default=None, description="Column name for resource"
    )
    cost_column: str | None = Field(
        default=None, description="Column name for cost"
    )
    additional_columns: list[str] = Field(
        default=[], description="Additional columns to include"
    )


class EventLogPreview(BaseModel):
    columns: list[str] = Field(..., description="List of column names")
    sample_rows: list[dict] = Field(..., description="Sample data rows")
    total_rows: int = Field(..., description="Total number of rows in the file")
