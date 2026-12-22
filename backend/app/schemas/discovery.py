"""
Pydantic schemas for process discovery, variants, case exploration, comparison,
organizational mining, clustering, insights and reporting endpoints.
"""

from typing import Literal
from uuid import UUID

import pandas as pd
from pydantic import BaseModel, Field, field_validator

# ProcessSummary embeds a Bottleneck list, which lives in the performance domain.
from app.schemas.performance import Bottleneck


# --- Process Filters ---


class AttributeFilter(BaseModel):
    column: str = Field(..., description="Column name to filter on")
    values: list[str] = Field(..., description="Accepted values (OR logic)")
    exclude: bool = Field(default=False, description="If true, exclude matching rows")


class AttributeRangeFilter(BaseModel):
    column: str = Field(..., description="Numeric column to filter on")
    min: float | None = Field(default=None, description="Inclusive lower bound")
    max: float | None = Field(default=None, description="Inclusive upper bound")


TimeMode = Literal["trim", "intersecting", "started", "completed", "contained"]


class ProcessFilter(BaseModel):
    """Filters applied to event log data before analysis.

    Every condition keeps or drops whole cases, except ``time_mode="trim"``,
    which drops the events outside the time range.
    """
    time_start: str | None = Field(
        default=None,
        description="ISO date or datetime lower bound. A value without a UTC offset is read as UTC.",
    )
    time_end: str | None = Field(
        default=None,
        description="ISO date or datetime upper bound. A value without a UTC offset is read as UTC.",
    )
    time_mode: TimeMode | None = Field(
        default=None,
        description=(
            "How time_start and time_end apply. trim (the default when omitted): keep only the "
            "events inside the range, so a case that straddles a bound is cut short. "
            "intersecting: keep whole cases with any event in the range. started: keep whole "
            "cases whose first event is in the range. completed: keep whole cases whose last "
            "event is in the range. contained: keep whole cases that start and end in the range."
        ),
    )
    duration_min: float | None = Field(default=None, description="Min case duration in seconds")
    duration_max: float | None = Field(default=None, description="Max case duration in seconds")
    activities_include: list[str] | None = Field(default=None, description="Only cases containing ALL these activities")
    activities_exclude: list[str] | None = Field(default=None, description="Exclude cases containing ANY of these activities")
    start_activities: list[str] | None = Field(default=None, description="Only cases starting with one of these")
    end_activities: list[str] | None = Field(default=None, description="Only cases ending with one of these")
    variants: list[int] | None = Field(
        default=None,
        description=(
            "Variant indices (0-based) to include, ranked by case count with ties broken by "
            "the activity sequence, as GET /mining/variants and the variants widget list them"
        ),
    )
    variant_paths: list[list[str]] | None = Field(
        default=None,
        description="Only cases whose full activity sequence equals one of these sequences",
    )
    case_ids: list[str] | None = Field(default=None, description="Only these case ids")
    expressions: list[str] | None = Field(
        default=None,
        description=(
            "Only cases matching EVERY filter expression, in the POST "
            "/competitive/filter-expression grammar (for example case.duration > 3d)"
        ),
    )
    resources: list[str] | None = Field(
        default=None,
        description="Only cases with at least one event performed by one of these resources",
    )
    attributes: list[AttributeFilter] | None = Field(default=None, description="Attribute-based filters")
    attribute_ranges: list[AttributeRangeFilter] | None = Field(
        default=None,
        description="Only cases with at least one event whose numeric column value is inside [min, max]",
    )
    required_edges: list[tuple[str, str]] | None = Field(
        default=None,
        description="Only cases whose trace contains EVERY listed [source, target] directly-follows pair",
    )
    forbidden_edges: list[tuple[str, str]] | None = Field(
        default=None,
        description="Exclude cases whose trace contains ANY listed [source, target] directly-follows pair",
    )

    @field_validator("time_start", "time_end")
    @classmethod
    def _time_bound_parses(cls, value: str | None) -> str | None:
        # A bound that doesn't parse used to be dropped silently, so the view
        # showed the whole log under a date chip. Reject it instead.
        if value is None or value == "":
            return None
        try:
            stamp = pd.Timestamp(value)
        except (ValueError, TypeError) as e:
            raise ValueError(f"not an ISO date or datetime: {value!r}") from e
        if pd.isna(stamp):
            raise ValueError(f"not an ISO date or datetime: {value!r}")
        return value


# --- Process Discovery ---


class DiscoveryRequest(BaseModel):
    event_log_id: UUID = Field(..., description="Event log to discover process from")
    algorithm: str = Field(
        default="dfg",
        description="Discovery algorithm: dfg, alpha, heuristic, inductive",
    )
    parameters: dict = Field(
        default={}, description="Algorithm-specific parameters"
    )
    filters: ProcessFilter | None = Field(
        default=None, description="Optional filters to apply before discovery"
    )


class ProcessNode(BaseModel):
    id: str = Field(..., description="Unique node identifier")
    label: str = Field(..., description="Activity label")
    frequency: int = Field(..., description="Number of occurrences")
    avg_duration: float | None = Field(
        default=None,
        description=(
            "Average seconds from the previous event in the same case to this activity "
            "(the wait for the step plus the work on it, as on the Bottlenecks page). "
            "Null for an activity that only starts cases."
        ),
    )
    median_duration: float | None = Field(
        default=None,
        description="Median seconds from the previous event in the same case to this activity",
    )
    is_start: bool = Field(default=False, description="Whether this is a start activity")
    is_end: bool = Field(default=False, description="Whether this is an end activity")
    concurrent_with: list[str] | None = Field(
        default=None,
        description="Ids of activities the model (or, for Split Miner with start times, the log) runs in parallel with this one",
    )


class ProcessEdge(BaseModel):
    source: str = Field(..., description="Source node ID")
    target: str = Field(..., description="Target node ID")
    frequency: int = Field(..., description="Number of traversals")
    avg_duration: float | None = Field(
        default=None, description="Average transition duration in seconds"
    )
    median_duration: float | None = Field(
        default=None, description="Median transition duration in seconds"
    )
    performance_color: str | None = Field(
        default=None, description="Color indicator for performance visualization"
    )
    relation: str | None = Field(
        default=None,
        description=(
            "Model-based maps only. sequence: the model lets the target follow the source. "
            "parallel: the model runs both concurrently, so the log shows them in either order. "
            "choice: Split Miner with start times found the two never overlap."
        ),
    )


class DiscoveryResponse(BaseModel):
    event_log_id: UUID
    algorithm: str
    nodes: list[ProcessNode]
    edges: list[ProcessEdge]
    statistics: dict = Field(default={}, description="Additional algorithm statistics")


# --- Variant Analysis ---


class Variant(BaseModel):
    id: int = Field(..., description="Variant identifier")
    activities: list[str] = Field(..., description="Ordered list of activities")
    frequency: int = Field(..., description="Number of cases following this variant")
    percentage: float = Field(
        ..., description="Percentage of total cases"
    )
    avg_duration: float | None = Field(
        default=None, description="Average case duration in seconds"
    )
    min_duration: float | None = Field(
        default=None, description="Minimum case duration in seconds"
    )
    max_duration: float | None = Field(
        default=None, description="Maximum case duration in seconds"
    )


class VariantResponse(BaseModel):
    variants: list[Variant]
    total_cases: int
    total_variants: int


class VariantCountResponse(BaseModel):
    total_cases: int
    total_variants: int


# --- Process Statistics ---


class ProcessStatistics(BaseModel):
    total_cases: int
    total_events: int
    total_activities: int
    avg_case_duration: float = Field(
        ..., description="Average case duration in seconds"
    )
    median_case_duration: float = Field(
        ..., description="Median case duration in seconds"
    )
    min_case_duration: float = Field(
        ..., description="Minimum case duration in seconds"
    )
    max_case_duration: float = Field(
        ..., description="Maximum case duration in seconds"
    )
    avg_events_per_case: float
    start_activities: list[dict] = Field(
        default=[], description="Start activities with frequencies"
    )
    end_activities: list[dict] = Field(
        default=[], description="End activities with frequencies"
    )
    activity_frequencies: list[dict] = Field(
        default=[], description="Activity frequency breakdown"
    )
    cases_over_time: list[dict] = Field(
        default=[], description="Cases over time series data"
    )
    sla_compliance: float | None = Field(
        default=None, description="SLA compliance percentage (0.0 to 100.0)"
    )


# --- Process Summary (Auto-analysis) ---


class ProcessSummary(BaseModel):
    statistics: ProcessStatistics
    top_variants: list[Variant]
    bottlenecks: list[Bottleneck]
    process_map: DiscoveryResponse


# --- Case Explorer ---


class CaseInfo(BaseModel):
    case_id: str
    event_count: int
    duration_seconds: float | None
    start_activity: str
    end_activity: str
    start_time: str
    end_time: str
    variant: str  # activities joined by " → "


class CaseListResponse(BaseModel):
    cases: list[CaseInfo]
    total_cases: int


# --- Case Detail ---


class CaseEvent(BaseModel):
    activity: str
    timestamp: str
    resource: str | None = None
    duration_to_next: float | None = None  # seconds until next event


class CaseDetailResponse(BaseModel):
    case_id: str
    events: list[CaseEvent]
    total_duration: float | None


# --- BPMN Export ---


class BPMNExportResponse(BaseModel):
    event_log_id: UUID
    bpmn_xml: str
    algorithm: str = "inductive"


# --- Process tree (for the BPMN model view) ---


class ProcessTreeNode(BaseModel):
    """One node of an inductive-miner process tree.

    An operator node has ``operator`` (sequence, xor, parallel, loop) and
    children. An activity leaf has a ``label``. A silent step (tau) has
    neither.
    """

    operator: str | None = None
    label: str | None = None
    children: list["ProcessTreeNode"] = []


class ProcessTreeResponse(BaseModel):
    event_log_id: UUID
    algorithm: str = "inductive"
    noise_threshold: float
    tree: ProcessTreeNode
    # Set when a large log was mined on a random sample of this many cases.
    sampled_cases: int | None = None
    total_cases: int


class PNMLExportResponse(BaseModel):
    event_log_id: UUID
    algorithm: str = "inductive"
    noise_threshold: float
    pnml: str
    sampled_cases: int | None = None


# --- Events Timeline ---


class TimelineEvent(BaseModel):
    timestamp: str
    case_id: str
    activity: str
    source: str | None = None  # previous activity (for edge animation)


class TimelineResponse(BaseModel):
    events: list[TimelineEvent]
    start_time: str
    end_time: str
    total_events: int = Field(..., description="Events in the log (after filters)")
    truncated: bool = Field(default=False, description="True when events holds only the first part of the log")
    total_cases: int = Field(default=0, description="Cases in the log (after filters)")
    sampled_cases: int = Field(default=0, description="Cases the events belong to")


# --- Dotted Chart ---


class DottedChartEvent(BaseModel):
    timestamp: str
    case_id: str
    activity: str
    resource: str | None = None
    case_index: int  # numeric index for Y-axis positioning


class DottedChartResponse(BaseModel):
    events: list[DottedChartEvent]
    activities: list[str]
    resources: list[str]
    case_count: int = Field(..., description="Cases in the log (after filters)")
    time_range: dict  # {start: str, end: str}
    total_events: int | None = Field(default=None, description="Events in the log (after filters)")
    shown_cases: int | None = Field(default=None, description="Cases whose events are in events")
    truncated: bool = Field(
        default=False,
        description="True when events is a sample: whole cases spread over the log, capped at 10,000 events",
    )


# --- Social Network ---


class SocialNetworkNode(BaseModel):
    id: str
    label: str
    frequency: int  # total events handled


class SocialNetworkEdge(BaseModel):
    source: str
    target: str
    frequency: int  # handover count


class SocialNetworkResponse(BaseModel):
    nodes: list[SocialNetworkNode]
    edges: list[SocialNetworkEdge]
    total_resources: int
    total_handovers: int


# --- Process Comparison ---


class ComparisonRequest(BaseModel):
    event_log_id: UUID
    split_attribute: str  # column name to split by
    split_value_a: str    # value for group A
    split_value_b: str    # value for group B


class ComparisonEdge(BaseModel):
    source: str
    target: str
    frequency_a: int
    frequency_b: int
    diff: int  # frequency_b - frequency_a
    status: str  # "added", "removed", "increased", "decreased", "unchanged"


class ComparisonNode(BaseModel):
    id: str
    label: str
    frequency_a: int
    frequency_b: int


class ComparisonResponse(BaseModel):
    nodes: list[ComparisonNode]
    edges: list[ComparisonEdge]
    stats_a: dict  # {total_cases, total_events, avg_duration}
    stats_b: dict


# --- Rework Detection ---


class ActivityRework(BaseModel):
    activity: str
    total_occurrences: int
    cases_with_rework: int
    total_cases: int
    rework_rate: float = Field(
        ...,
        description="PERCENT (0 to 100) of the cases containing this activity that repeat it",
    )
    avg_repetitions: float
    routine_repeat: bool = Field(
        default=False,
        description="True when the step repeats by design (a regular measurement or check), not as rework",
    )
    step_role: str = Field(default="work", description='The step role: "work", "routine" or "transfer"')


class RoutineRepeat(ActivityRework):
    label: str
    reason: str | None = None


class ReworkResponse(BaseModel):
    """Rework per activity and overall.

    Rates on this endpoint are percentages from 0 to 100. Dashboard widgets
    and GET /overview/metrics report rework_rate as a ratio from 0 to 1
    (A-020); multiply those by 100 to compare.
    """
    activities: list[ActivityRework]
    overall_rework_rate: float = Field(
        ..., description="PERCENT (0 to 100) of cases with any repeated activity"
    )
    cases_with_rework: int
    total_cases: int
    self_loops: list[dict]  # [{activity, count}] — immediate self-loops (A→A)
    routine_repeats: list[RoutineRepeat] = Field(
        default_factory=list,
        description="Steps repeated by design. Left out of the rate and activities unless include_routine_repeats.",
    )
    routine_repeat_label: str | None = None
    routine_repeat_note: str | None = None
    transfers: list[RoutineRepeat] = Field(
        default_factory=list,
        description="Moves between units (step role 'transfer'). Left out like routine repeats.",
    )
    transfer_label: str | None = None
    transfer_note: str | None = None
    include_routine_repeats: bool = False
    overall_rework_rate_with_routine: float | None = Field(
        default=None, description="PERCENT of cases with any repeated activity, routine repeats included",
    )


# --- Activity Detail ---


class ActivityDetailResponse(BaseModel):
    activity: str
    frequency: int
    case_count: int  # how many unique cases contain this activity
    # Durations: seconds from the previous event in the same case to this
    # activity (the same measure as GET /mining/bottlenecks). None when the
    # activity only ever starts a case.
    avg_duration: float | None
    median_duration: float | None
    min_duration: float | None
    max_duration: float | None
    duration_histogram: list[dict]  # [{bin_start, bin_end, count}]
    resources: list[dict]  # [{name, count}] — resources that perform this activity
    predecessors: list[dict]  # [{activity, frequency}]
    successors: list[dict]  # [{activity, frequency}]
    is_start: bool
    is_end: bool


# --- Data Quality Report ---


class DataQualityIssue(BaseModel):
    severity: str = Field(
        ..., description="Issue severity: 'error', 'warning', 'info'"
    )
    category: str = Field(
        ...,
        description=(
            "Issue category: 'missing_values', 'duplicates', 'timestamps', "
            "'outliers', 'labels'"
        ),
    )
    message: str = Field(..., description="Human-readable description of the issue")
    affected_count: int = Field(..., description="Number of affected events or cases")
    affected_percentage: float = Field(
        ..., description="Percentage of total events / cases affected"
    )
    pattern: str | None = Field(
        default=None,
        description=(
            "The event-log imperfection pattern this matches (Suriadi et al. 2017), "
            "e.g. 'form-based event capture', 'polluted label'"
        ),
    )
    fix: str | None = Field(default=None, description="What the user can do about it, in plain words")
    examples: list[str] | None = Field(
        default=None, description="A few of the affected activity labels, at most 5"
    )


class DataQualityResponse(BaseModel):
    overall_score: float = Field(
        ..., description="Overall data quality score (0-100)"
    )
    total_events: int = Field(..., description="Events the analyses use (after the loader drops unusable rows)")
    rows_read: int | None = Field(
        default=None, description="Rows in the source file before the loader dropped any"
    )
    issues: list[DataQualityIssue] = Field(
        default=[], description="List of identified data quality issues"
    )


# --- PDF / HTML Report ---


class ReportResponse(BaseModel):
    html: str = Field(..., description="HTML string of the generated report")
    event_log_name: str = Field(..., description="Name of the event log")


# --- Organizational Roles ---


class OrgRole(BaseModel):
    activities: list[str]
    resources: list[str]


class OrgRolesResponse(BaseModel):
    roles: list[OrgRole]


# --- SNA Networks ---


class SNAResponse(BaseModel):
    resources: list[str]
    matrix: list[list[float]]
    network_type: str


# --- Case Clustering ---


class ClusterInfo(BaseModel):
    cluster_id: int
    case_count: int
    avg_duration: float | None
    top_variant: list[str]


class ClusterRequest(BaseModel):
    n_clusters: int = Field(default=3, ge=2, le=20)


class SamplingInfo(BaseModel):
    """Whether a slow analysis ran on the whole log or on a sample of cases."""

    sampled: bool = Field(default=False, description="True when only the first cases_used cases were analysed")
    cases_used: int | None = Field(default=None, description="Cases the analysis ran on")
    cases_in_log: int | None = Field(default=None, description="Cases in the (filtered) log")
    sample_note: str | None = Field(default=None, description="Plain-language note shown when sampled")


class ClusterResponse(SamplingInfo):
    clusters: list[ClusterInfo]


# --- Feature Export ---


class FeatureExportResponse(SamplingInfo):
    columns: list[str]
    rows: list[dict]
    total_cases: int


# --- Automated Insights ---


class Insight(BaseModel):
    category: str      # bottleneck, rework, conformance, variant, resource, performance, duration, waiting_time, automation, batch, workload, root_cause, timing_anomaly, cost
    severity: str      # critical, warning, info
    title: str
    description: str
    metric_value: float | None = None
    recommendation: str | None = None
    related_activities: list[str] | None = None
    impact_estimate: str | None = None
    cases: int | None = None          # cases the finding rests on
    sample_label: str | None = None   # "Based on 1 case of 1,050." when capped by the case rule


class InsightCounts(BaseModel):
    findings: int = 0          # every finding, info notes included
    needs_attention: int = 0   # critical plus warning
    critical: int = 0
    warning: int = 0
    info: int = 0
    performance: int = 0       # flagged bottleneck activities, as on the Performance tab


class InsightsResponse(BaseModel):
    insights: list[Insight]
    summary: str
    counts: InsightCounts | None = None
