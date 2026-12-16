"""Schemas for ``POST /mining/compare-logs`` (U-015)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

ChangeStatus = Literal["added", "removed", "increased", "decreased", "unchanged"]

_STATUS_HELP = (
    "added: only log B has it. removed: only log A has it. increased or decreased: the "
    "share of cases that have it moved by at least share_change_threshold (5 percentage "
    "points). unchanged: otherwise. Shares, not raw counts, because the two logs usually "
    "hold different numbers of cases."
)


class LogComparisonRequest(BaseModel):
    event_log_id_a: UUID = Field(..., description="Log A, the baseline")
    event_log_id_b: UUID = Field(..., description="Log B, compared against A")


class ComparedLog(BaseModel):
    id: UUID
    name: str
    project_id: UUID
    project_name: str


class LogKpis(BaseModel):
    cases: int
    events: int
    activities: int
    variants: int
    avg_case_duration_seconds: float = Field(
        ..., description="Mean of last event minus first event per case; single-event cases count as 0"
    )
    median_case_duration_seconds: float
    avg_events_per_case: float
    start: str | None = Field(None, description="Earliest event (ISO 8601, UTC)")
    end: str | None = Field(None, description="Latest event (ISO 8601, UTC)")


class ComparedActivity(BaseModel):
    id: str
    label: str
    frequency_a: int = Field(..., description="Events of this activity in log A")
    frequency_b: int
    cases_a: int = Field(..., description="Cases in log A that contain the activity")
    cases_b: int
    case_share_a: float = Field(..., description="cases_a divided by log A's cases (0 to 1)")
    case_share_b: float
    status: ChangeStatus = Field(..., description=_STATUS_HELP)


class ComparedPath(BaseModel):
    source: str
    target: str
    frequency_a: int = Field(..., description="Times the target directly follows the source in log A")
    frequency_b: int
    cases_a: int = Field(..., description="Cases in log A that take this path at least once")
    cases_b: int
    case_share_a: float = Field(..., description="cases_a divided by log A's cases (0 to 1)")
    case_share_b: float
    share_diff: float = Field(..., description="case_share_b minus case_share_a")
    avg_seconds_a: float | None = Field(
        None,
        description="Mean seconds between the two events in log A, as the process map shows on the edge. "
        "Null when log A has no such path.",
    )
    avg_seconds_b: float | None = None
    status: ChangeStatus = Field(..., description=_STATUS_HELP)


class ComparedVariant(BaseModel):
    activities: list[str]
    cases_a: int
    cases_b: int
    share_a: float = Field(..., description="Share of log A's cases with this variant (0 to 1)")
    share_b: float


class LogComparisonResponse(BaseModel):
    log_a: ComparedLog
    log_b: ComparedLog
    kpis_a: LogKpis
    kpis_b: LogKpis
    nodes: list[ComparedActivity]
    edges: list[ComparedPath]
    variants: list[ComparedVariant] = Field(
        ..., description="Top 20 variants by the cases of both logs together"
    )
    variants_total: int = Field(..., description="Distinct variants across both logs")
    shared_variant_share_a: float = Field(
        ..., description="Share of log A's cases whose variant also occurs in log B"
    )
    shared_variant_share_b: float = Field(
        ..., description="Share of log B's cases whose variant also occurs in log A"
    )
    variants_only_in_a: int
    variants_only_in_b: int
    share_change_threshold: float = Field(
        ..., description="Case-share change (0 to 1) at which a path counts as increased or decreased"
    )
