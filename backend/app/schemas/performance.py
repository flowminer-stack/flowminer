"""
Pydantic schemas for performance, bottleneck and queue-mining endpoints.
"""

from pydantic import BaseModel, Field


# --- Bottleneck Analysis ---


class Bottleneck(BaseModel):
    activity: str = Field(..., description="Activity name")
    avg_duration: float = Field(
        ...,
        description=(
            "Average seconds from the previous event in the same case to this activity "
            "(waiting plus work when the log has one timestamp per event)"
        ),
    )
    median_duration: float = Field(..., description="Median of the same gaps, in seconds")
    p95_duration: float | None = Field(default=None, description="95th percentile of the same gaps, in seconds")
    max_duration: float | None = Field(default=None, description="Longest of the same gaps, in seconds")
    frequency: int = Field(
        ..., description="Number of measured gaps (occurrences that follow another event in the case)"
    )
    is_bottleneck: bool = Field(
        ..., description="Whether this activity is classified as a bottleneck"
    )
    severity: str = Field(
        ..., description="Bottleneck severity: low, medium, high, critical"
    )
    too_few_events: bool = Field(
        default=False,
        description="True when the activity has fewer gaps than min_events_to_rate, so it is not rated",
    )
    cases: int | None = Field(default=None, description="Distinct cases with a measured gap before this activity")
    return_visit: bool = Field(
        default=False,
        description=(
            "True when cases reach this activity after they had ended (time between visits, for example "
            "a patient coming back). Never flagged as a bottleneck."
        ),
    )
    step_role: str = Field(
        default="work",
        description='"work", or "return", "routine", "transfer", "end" when the wait before it is not a queue',
    )


class WaitingTime(BaseModel):
    source: str = Field(..., description="Source activity")
    target: str = Field(..., description="Target activity")
    avg_waiting: float = Field(..., description="Average seconds from the source event to the next event, the target")
    median_waiting: float = Field(..., description="Median of the same gaps, in seconds")
    max_waiting: float = Field(..., description="Longest of the same gaps, in seconds")
    frequency: int = Field(..., description="Number of transitions observed")
    cases: int | None = Field(default=None, description="Distinct cases with this transition")
    return_visit: bool = Field(
        default=False,
        description="True when the gap starts after the case had ended: time between visits, not a queue",
    )
    step_role: str = Field(default="work", description="The role of the gap: work, return, routine, transfer or end")


class ReturnVisit(WaitingTime):
    label: str = Field(..., description="Plain label for the gap")
    reason: str | None = Field(default=None, description="Why the gap counts as time between visits")


class ReturnVisitActivity(Bottleneck):
    label: str = Field(..., description="Plain label: time until cases come back, not a queue")
    reason: str | None = Field(default=None, description="Why the gaps before this activity are time between visits")


class NotAQueueActivity(Bottleneck):
    label: str = Field(..., description="Plain label for the group")
    reason: str | None = Field(default=None, description="Why the wait before this activity is not a queue")


class DBSMScore(BaseModel):
    activity: str = Field(..., description="Activity name")
    dbsm_score: float = Field(..., description="DBSM composite score 0-100")
    delay_component: float = Field(..., description="Delay component score 0-100")
    pressure_component: float = Field(..., description="Resource pressure component score 0-100")
    impact_component: float = Field(..., description="Cycle-time impact component score 0-100")
    rank: int = Field(..., description="Rank by DBSM score (1 = worst)")


class BottleneckResponse(BaseModel):
    bottlenecks: list[Bottleneck]
    waiting_times: list[WaitingTime]
    dbsm_scores: list[DBSMScore] = Field(default_factory=list)
    min_events_to_rate: int | None = Field(
        default=None, description="Activities with fewer gaps than this are listed but not rated"
    )
    total_cases: int | None = None
    return_visits: list[ReturnVisit] = Field(
        default_factory=list,
        description="Hand-offs that are time between visits. Left out of bottleneck flags and savings.",
    )
    return_visit_activities: list[ReturnVisitActivity] = Field(
        default_factory=list,
        description=(
            "Activities reached after the case had ended. Left out of 'bottlenecks' unless "
            "include_return_visits was set, and never flagged or priced."
        ),
    )
    include_return_visits: bool = False
    return_visit_note: str | None = None
    routine_activities: list[NotAQueueActivity] = Field(
        default_factory=list,
        description="Scheduled or routine steps. The wait before them is the schedule, so it is not ranked.",
    )
    routine_note: str | None = None
    include_routine: bool = False
    transfer_activities: list[NotAQueueActivity] = Field(
        default_factory=list, description="Moves between units, not delays. Not ranked.",
    )
    transfer_note: str | None = None
    include_transfers: bool = False
    ending_activities: list[NotAQueueActivity] = Field(
        default_factory=list,
        description=(
            "Steps that close the case after a long gap, like a hospital release. The time before them is "
            "time until the case ends, so it is not ranked unless include_endings was set."
        ),
    )
    ending_label: str | None = Field(default=None, description='"Time until discharge" or "Time until the case ends"')
    ending_note: str | None = None
    include_endings: bool = False
    severity_rule: str | None = Field(default=None, description="How many cases each severity needs")


# --- Performance DFG ---


class PerformanceDFGEdge(BaseModel):
    source: str
    target: str
    avg_duration: float  # seconds


class PerformanceDFGResponse(BaseModel):
    edges: list[PerformanceDFGEdge]
    activities: list[str]


# --- Eventually-Follows Graph ---


class EFGPair(BaseModel):
    source: str
    target: str
    frequency: int


class EFGResponse(BaseModel):
    pairs: list[EFGPair]
    activities: list[str]


# --- Temporal Profile ---


class TemporalProfileEntry(BaseModel):
    source: str
    target: str
    mean: float   # seconds
    stdev: float  # seconds


class TemporalDeviation(BaseModel):
    case_id: str
    activity_pair: list[str]  # [source, target]
    expected: float           # mean ± zeta*stdev
    actual: float
    is_deviation: bool


class TemporalProfileResponse(BaseModel):
    profiles: list[TemporalProfileEntry]
    deviations: list[TemporalDeviation]


# --- Batch Detection ---


class BatchInfo(BaseModel):
    activity: str
    resource: str
    batch_type: str
    num_cases: int
    start_time: str | None = None
    end_time: str | None = None


class BatchResponse(BaseModel):
    batches: list[BatchInfo]


# --- Case Overlap ---


class ConcurrencyPoint(BaseModel):
    timestamp: str
    open_cases: int


class CaseOverlapResponse(BaseModel):
    overlaps: list[int] = Field(
        ..., description="Per case: how many cases (itself included) were open at some point during its lifetime"
    )
    max_overlap: int = Field(..., description="Peak number of cases open at the same time")
    avg_overlap: float = Field(..., description="Time-weighted average number of cases open at once")
    max_case_overlap: int = Field(default=0, description="Largest value in overlaps")
    avg_case_overlap: float = Field(default=0.0, description="Mean of overlaps")
    concurrency: list[ConcurrencyPoint] = Field(
        default_factory=list, description="Open cases at evenly spaced times across the log (at most 300 points)"
    )


# --- Performance Spectrum ---


class PerformanceSpectrumEvent(BaseModel):
    activity: str
    timestamp: str


class PerformanceSpectrumCase(BaseModel):
    case_id: str
    events: list[PerformanceSpectrumEvent]


class PerformanceSpectrumResponse(BaseModel):
    cases: list[PerformanceSpectrumCase]
    total_cases: int | None = Field(default=None, description="Cases in the log (after filters)")
    truncated: bool = Field(
        default=False,
        description="True when cases is a sample of at most 100 cases spread over the log's start times",
    )


# --- Queue Mining (M/M/c) ---


class WaitDecomposition(BaseModel):
    resource_contention_s: float = Field(..., description="Estimated wait due to resource contention (M/M/c Erlang-C model)")
    inter_batch_wait_s: float = Field(..., description="Estimated wait due to inter-batch arrival clustering")
    external_dependency_s: float = Field(..., description="Residual wait (external dependencies / other)")
    processing_s: float = Field(
        ..., description="Mean processing time (complete - start). 0 when processing_measured is false"
    )
    processing_measured: bool = Field(
        default=True,
        description="False when the log has no start timestamps: the wait then includes the work and isn't split",
    )


class QueueActivity(BaseModel):
    activity: str = Field(..., description="Activity name")
    arrival_rate_per_hour: float = Field(..., description="Arrival rate lambda (arrivals/hour)")
    service_rate_per_hour: float | None = Field(
        default=None, description="Service rate mu (completions/hour per server); null without start timestamps"
    )
    estimated_servers: int = Field(..., description="Estimated server count c (distinct resources)")
    utilization: float | None = Field(
        default=None,
        description="Traffic intensity rho = lambda / (c * mu), clamped to 0.999; an upper bound when utilization_is_upper_bound",
    )
    utilization_is_upper_bound: bool = Field(
        default=False,
        description="True without start timestamps: rho is computed from the whole gap before the activity",
    )
    expected_wait_time_s: float | None = Field(default=None, description="E[Wq] from M/M/c Erlang-C formula (seconds); null if unknown or unstable")
    actual_avg_wait_time_s: float = Field(
        ...,
        description=(
            "Observed average wait before this activity (seconds): start minus the previous event's completion, "
            "or, without start timestamps, the whole gap from the previous event (wait plus work)"
        ),
    )
    wait_decomposition: WaitDecomposition
    queue_health: str = Field(
        ..., description="healthy (rho<0.7) | strained (0.7-0.9) | saturated (>0.9) | unknown (no evidence either way)"
    )
    stability: bool | None = Field(default=None, description="True if rho < 1 (system is stable); null if unknown")


class QueueSummary(BaseModel):
    max_utilization_activity: str | None = Field(default=None, description="Activity with the highest measured utilization")
    system_throughput_cases_per_hour: float = Field(..., description="Overall case throughput (cases/hour)")
    timing_basis: str = Field(
        default="complete_only", description="'start_and_complete' when the log has start timestamps, else 'complete_only'"
    )
    note: str | None = Field(default=None, description="What the numbers can and can't show for this log")


class QueueMiningResponse(BaseModel):
    per_activity: list[QueueActivity]
    summary: QueueSummary
