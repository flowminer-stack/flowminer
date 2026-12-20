"""
Pydantic schemas for conformance checking, root-cause and stochastic-conformance endpoints.
"""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, computed_field


# --- Conformance Checking ---


class ConformanceRequest(BaseModel):
    event_log_id: UUID = Field(..., description="Event log to check conformance for")
    reference_model: dict | None = Field(
        default=None, description="Reference process model as a dict"
    )
    template_id: UUID | None = Field(
        default=None, description="Process template ID to check against"
    )


class Deviation(BaseModel):
    case_id: str | None = Field(
        ...,
        description="Case identifier with deviation. None for methods that report variants or activity pairs (footprints, jsd)",
    )
    deviation_type: str = Field(
        ..., description="Type of deviation (e.g., missing_activity, extra_activity, wrong_order)"
    )
    expected: str | None = Field(
        default=None, description="Expected activity or behavior"
    )
    actual: str | None = Field(
        default=None, description="Actual activity or behavior"
    )
    activity: str | None = Field(
        default=None, description="Activity involved in the deviation"
    )
    cost: float | None = Field(default=None, description="Alignment cost of the case, where reported")
    count: int | None = Field(default=None, description="Cases on this path (jsd deviations)")

    @computed_field(description='Plain label for deviation_type, for example "Step not in the model"')
    @property
    def deviation_label(self) -> str:
        from app.services.humanize import deviation_label

        return deviation_label(self.deviation_type)


class ConformanceResponse(BaseModel):
    fitness: float = Field(..., description="Fitness score (0.0 to 1.0)")
    precision: float | None = Field(
        default=None, description="Precision score (0.0 to 1.0)"
    )
    generalization: float | None = Field(
        default=None, description="Generalization score (0.0 to 1.0)"
    )
    deviations: list[Deviation]
    conformant_cases: int = Field(
        ..., description="Number of fully conformant cases"
    )
    total_cases: int = Field(..., description="Total number of cases analyzed")
    method: str | None = Field(
        default=None,
        description=(
            "Method that produced these numbers: token_replay, alignment, footprints, jsd, "
            "or jsd_fallback_token_replay"
        ),
    )
    unaligned_cases: int | None = Field(
        default=None,
        description="Alignment only: cases that could not be aligned within the time limit",
    )
    note: str | None = Field(default=None, description="Caveat about this result, in plain words")
    model_source: Literal["reference_model", "discovered_from_log"] | None = Field(
        default=None,
        description=(
            "What the log was checked against: the reference model stored with it, or a model "
            "discovered from the same log (which fits by construction)"
        ),
    )
    model: str | None = Field(default=None, description="The model_source in a sentence")
    model_name: str | None = Field(
        default=None,
        description="Name of the reference model (the uploaded file name); null for a discovered model",
    )
    model_format: str | None = Field(
        default=None,
        description="bpmn or pnml for an uploaded model, recipe or json otherwise; null for a discovered model",
    )
    jsd: float | None = Field(
        default=None, description="jsd only: Jensen-Shannon distance between log and model paths"
    )


class AlignmentJobResponse(BaseModel):
    """State of the background alignment job for one log."""

    status: Literal["not_started", "queued", "running", "done", "failed", "unavailable"]
    method: str | None = Field(default=None, description="alignment")
    queued_at: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = Field(default=None, description="Why the job failed")
    message: str | None = Field(default=None, description="Why alignment is unavailable")
    result: ConformanceResponse | None = Field(
        default=None, description="The alignment result once status is done"
    )


# --- Reference models (uploaded BPMN or PNML, or a recipe's model) ---


class ReferenceModelNode(BaseModel):
    activity: str
    is_start: bool = Field(..., description="The model can start with this activity")
    is_end: bool = Field(..., description="The model can end with this activity")
    log_count: int = Field(0, description="Events of this activity in the log")


class ReferenceModelEdge(BaseModel):
    source: str
    target: str
    log_count: int = Field(
        0, description="Times the log has target directly after source in a case; 0 means the log never does"
    )


class ReferenceModelGraph(BaseModel):
    nodes: list[ReferenceModelNode]
    edges: list[ReferenceModelEdge] = Field(
        ..., description="Activity pairs the model allows directly after each other (silent steps skipped)"
    )
    log_only_edges: list[ReferenceModelEdge] = Field(
        default_factory=list,
        description="Directly-follows pairs in the log that the model has no edge for, most frequent first (50 at most)",
    )
    truncated: bool = Field(
        False, description="The model has more reachable states than were explored, so edges may be missing"
    )


class ActivityCaseMismatch(BaseModel):
    model: str = Field(..., description="Activity name in the model")
    log: str = Field(..., description="Log activity with the same name in another letter case")


class ReferenceModelInfo(BaseModel):
    """The reference model stored with an event log, if any."""

    stored: bool = Field(..., description="True when the log has a stored reference model")
    max_upload_bytes: int = Field(..., description="Largest BPMN or PNML file the upload accepts")
    name: str | None = Field(default=None, description="Uploaded file name, or 'Process recipe model'")
    format: str | None = Field(default=None, description="bpmn, pnml or recipe")
    source: str | None = Field(default=None, description="upload or recipe")
    uploaded_at: str | None = None
    uploaded_by: str | None = None
    activities: list[str] = Field(default_factory=list, description="Activities (visible transitions) in the model")
    visible_transitions: int = 0
    silent_transitions: int = Field(0, description="Transitions with no activity (gateways, skips)")
    places: int = 0
    matched_activities: int | None = Field(default=None, description="Model activities that occur in the log")
    model_activities_not_in_log: list[str] = Field(
        default_factory=list, description="Model activities the log never records; names must match exactly"
    )
    log_activities_not_in_model: list[str] = Field(
        default_factory=list, description="Log activities the model doesn't have; each occurrence is a deviation"
    )
    case_mismatches: list[ActivityCaseMismatch] = Field(
        default_factory=list, description="Names that differ only in letter case between model and log"
    )
    graph: ReferenceModelGraph | None = None


# --- Root Cause Analysis ---


class RootCauseFactor(BaseModel):
    attribute: str = Field(..., description="Attribute name")
    value: str = Field(..., description="Attribute value")
    impact: str = Field(
        ...,
        description="negative: these cases take longer than the rest; positive: shorter; neutral",
    )
    avg_duration_affected: float = Field(
        ..., description="Average duration for affected cases in seconds"
    )
    avg_duration_normal: float = Field(
        ..., description="Average duration for normal cases in seconds"
    )
    case_count: int = Field(
        ..., description="Number of cases with this attribute value"
    )
    p_value: float | None = Field(
        default=None,
        description="Two-sided Mann-Whitney U p-value for the duration difference",
    )


class Correlation(BaseModel):
    attribute: str = Field(..., description="Attribute name")
    correlation_value: float = Field(
        ..., description="Correlation coefficient (-1.0 to 1.0)"
    )
    p_value: float = Field(..., description="Statistical p-value")


class RootCauseResponse(BaseModel):
    factors: list[RootCauseFactor]
    correlations: list[Correlation]


# --- Four-Eyes Principle ---


class FourEyesRequest(BaseModel):
    activity1: str
    activity2: str


class FourEyesViolation(BaseModel):
    case_id: str
    resource: str


class FourEyesResponse(BaseModel):
    violations: list[FourEyesViolation]
    total_cases: int
    violating_cases: int


# --- Stochastic Conformance (EMD-based) ---
# Ref: Polyvyanyy et al., "Earth Movers' Stochastic Conformance"
#      Information Systems 2021.


class DeviatingVariant(BaseModel):
    """Per-variant deviation entry from stochastic conformance analysis."""

    variant: list[str] = Field(
        ...,
        description="Ordered list of activity labels constituting the trace variant",
    )
    log_frequency: float = Field(
        ...,
        description="Relative frequency of this variant in the event log (sums to 1.0 across all variants)",
    )
    model_probability: float = Field(
        ...,
        description="Estimated probability of this variant under the stochastic process model",
    )
    contribution: float = Field(
        ...,
        description="Absolute difference |log_frequency - model_probability| — higher means more deviation",
    )


class SeverityBreakdown(BaseModel):
    """Counts of variants bucketed by deviation severity."""

    minor: int = Field(..., description="Variants with |Δ| < 0.05 (negligible frequency mismatch)")
    moderate: int = Field(..., description="Variants with 0.05 ≤ |Δ| < 0.15")
    severe: int = Field(..., description="Variants with |Δ| ≥ 0.15 (material frequency deviation)")


class StochasticConformanceResponse(BaseModel):
    """Response model for GET /conformance/{event_log_id}/stochastic.

    Captures the Earth Mover's Distance (EMD) between the log's empirical
    variant distribution and the model's sampled stochastic language.
    Lower EMD = log behaviour more closely matches the model.
    """

    emd_distance: float = Field(
        ...,
        description="Earth Mover's Distance in [0, 1]; 0 = perfect distributional fit",
    )
    stochastic_fitness: float = Field(
        ...,
        description="1 - emd_distance; in [0, 1], higher = better distributional fit",
    )
    top_deviating_variants: list[DeviatingVariant] = Field(
        ...,
        description="Up to 20 variants sorted by |log_frequency - model_probability| descending",
    )
    severity_breakdown: SeverityBreakdown = Field(
        ...,
        description="Counts of all variants bucketed by deviation severity",
    )
    log_variants_count: int = Field(
        ..., description="Total number of distinct trace variants observed in the event log"
    )
    model_traces_sampled: int = Field(
        ...,
        description="Number of traces sampled from the model during stochastic playout",
    )
    model_source: Literal["reference_model", "discovered_from_log"] | None = Field(
        default=None, description="What the log was compared with, as on GET /mining/conformance"
    )
    model: str | None = Field(default=None, description="The model_source in a sentence")
    model_name: str | None = Field(default=None, description="Name of the reference model, if one was used")
    model_format: str | None = Field(default=None, description="bpmn, pnml, recipe or json")
