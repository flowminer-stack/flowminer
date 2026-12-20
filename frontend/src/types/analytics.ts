// ─── Search ──────────────────────────────────────────────────────────────────

export interface SearchResult {
  type: 'project' | 'event_log' | 'activity';
  id: string;
  name: string;
  description: string | null;
  parent_id: string | null;
  parent_name: string | null;
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
  total: number;
}

// ─── Data Quality ─────────────────────────────────────────────────────────────

export interface DataQualityIssue {
  severity: 'error' | 'warning' | 'info';
  category: string;
  message: string;
  affected_count: number;
  affected_percentage: number;
  /** Event-log imperfection pattern it matches (Suriadi et al. 2017), when one does. */
  pattern?: string | null;
  /** What the user can do about it. */
  fix?: string | null;
  /** A few affected activity labels. */
  examples?: string[] | null;
}

export interface DataQualityResponse {
  overall_score: number;
  /** Events the analyses use, after the loader drops unusable rows. */
  total_events: number;
  /** Rows in the source file before the loader dropped any. */
  rows_read?: number | null;
  issues: DataQualityIssue[];
}

// ─── Analysis Hub ─────────────────────────────────────────────────────────────

// Performance DFG
export interface PerformanceDFGEdge { source: string; target: string; avg_duration: number; }
export interface PerformanceDFGResponse { edges: PerformanceDFGEdge[]; activities: string[]; }

// Eventually-Follows
export interface EFGPair { source: string; target: string; frequency: number; }
export interface EFGResponse { pairs: EFGPair[]; activities: string[]; }

// Temporal Profile
export interface TemporalProfileEntry { source: string; target: string; mean: number; stdev: number; }
export interface TemporalDeviation { case_id: string; activity_pair: string; expected: number; actual: number; is_deviation: boolean; }
export interface TemporalProfileResponse { profiles: TemporalProfileEntry[]; deviations: TemporalDeviation[]; }

// Batch Detection
export interface BatchInfo { activity: string; resource: string; batch_type: string; num_cases: number; }
export interface BatchResponse { batches: BatchInfo[]; }

// Case Overlap
export interface CaseOverlapResponse {
  /** Per case: how many cases (itself included) were open at some point during its lifetime. */
  overlaps: number[];
  /** Peak number of cases open at the same time. */
  max_overlap: number;
  /** Time-weighted average number of cases open at once. */
  avg_overlap: number;
  max_case_overlap?: number;
  avg_case_overlap?: number;
  /** Open cases at evenly spaced times across the log. */
  concurrency?: { timestamp: string; open_cases: number }[];
}

// Org Roles
export interface OrgRole { activities: string[]; resources: string[]; }
export interface OrgRolesResponse { roles: OrgRole[]; }

// SNA
export interface SNAResponse { resources: string[]; matrix: number[][]; network_type: string; }

// Clustering
export interface CaseCluster { cluster_id: number; case_count: number; avg_duration: number; top_variant: string[]; }
/** Slow analyses run on the first N cases of a big log and say so. */
export interface SamplingInfo {
  sampled?: boolean;
  cases_used?: number | null;
  cases_in_log?: number | null;
  sample_note?: string | null;
}

export interface ClusterResponse extends SamplingInfo { clusters: CaseCluster[]; }

// Log Skeleton
// Relations are [a, b] pairs (pm4py semantics): always_after [a, b] means b
// occurs later whenever a occurs; always_before [a, b] means b occurred
// earlier. activ_freq maps an activity to its per-case occurrence counts.
export interface LogSkeletonResponse {
  constraints: {
    equivalence?: Array<[string, string]>;
    always_after?: Array<[string, string]>;
    always_before?: Array<[string, string]>;
    never_together?: Array<[string, string]>;
    directly_follows?: Array<[string, string]>;
    activ_freq?: Record<string, number[]>;
  };
}

// DECLARE
export interface DeclareRule { template: string; activity_a: string; activity_b: string | null; support: number; confidence?: number | null; narrative?: string | null; }
// support: cases where the rule applies and holds, over all cases (0-1).
// confidence: the same cases over the cases where the rule applies (0-1).
export interface DeclareResponse { rules: DeclareRule[]; total_cases?: number; support_threshold?: number; }

// Four-Eyes
export interface FourEyesResponse { violations: Array<{ case_id: string; resource: string }>; total_cases: number; violating_cases: number; }

// Performance Spectrum
export interface PerformanceSpectrumCase { case_id: string; events: Array<{ activity: string; timestamp: string }>; }
export interface PerformanceSpectrumResponse {
  cases: PerformanceSpectrumCase[];
  /** Cases in the (filtered) log; cases holds at most 100, spread over time. */
  total_cases?: number;
  truncated?: boolean;
}

// Feature Export
export interface FeatureExportResponse extends SamplingInfo { columns: string[]; rows: Record<string, unknown>[]; total_cases: number; }

// ─── Insights ────────────────────────────────────────────────────────────────

export interface Insight {
  category: string;
  severity: 'critical' | 'warning' | 'info';
  title: string;
  description: string;
  metric_value: number | null;
  recommendation: string | null;
  related_activities?: string[] | null;
  impact_estimate?: string | null;
  /** Cases the finding rests on. Severity is capped when there are too few. */
  cases?: number | null;
  /** "Based on 1 case of 1,050." when the case rule capped the finding to info. */
  sample_label?: string | null;
}

/** One set of counts for every page that shows them. */
export interface InsightCounts {
  /** Every finding, info notes included. */
  findings: number;
  /** Critical plus warning. */
  needs_attention: number;
  critical: number;
  warning: number;
  info: number;
  /** Flagged bottleneck activities, the same number as the Performance tab's badge. */
  performance: number;
}

export interface InsightsResponse {
  insights: Insight[];
  summary: string;
  counts?: InsightCounts | null;
}

// ─── Concept Drift ────────────────────────────────────────────────────────────

export interface DriftWindowVariant {
  variant: string;
  count: number;
}

export interface DriftWindow {
  start: string;
  end: string;
  case_count: number;
  variant_count: number;
  top_variants: DriftWindowVariant[];
}

export interface DriftMagnitudeChange {
  edge: [string, string];
  before: number;
  after: number;
  delta: number;
}

export interface DriftPoint {
  window_index: number;
  timestamp: string;
  jsd: number;
  added_edges: [string, string][];
  removed_edges: [string, string][];
  magnitude_changes: DriftMagnitudeChange[];
}

export interface DriftSummary {
  total_windows: number;
  total_drifts: number;
  avg_jsd: number;
  max_jsd: number;
}

export interface DriftResponse {
  windows: DriftWindow[];
  drifts: DriftPoint[];
  summary: DriftSummary;
  /** JSD between window i-1 and window i, for i = 1..n-1 (every comparison). */
  jsd_series?: number[];
  /** The window the detector used: 'day', 'week', 'month' or '<N>cases' ('auto' resolved). */
  window_used?: string | null;
  /** Why there is nothing to compare when fewer than two windows were built. */
  note?: string | null;
}

// ─── Queue Mining (M/M/c) ────────────────────────────────────────────────────

export interface WaitDecomposition {
  resource_contention_s: number;
  inter_batch_wait_s: number;
  external_dependency_s: number;
  /** Mean complete - start. 0 when processing_measured is false. */
  processing_s: number;
  /** False without start timestamps: the wait then includes the work and isn't split. */
  processing_measured?: boolean;
}

export interface QueueActivity {
  activity: string;
  arrival_rate_per_hour: number;
  service_rate_per_hour: number | null;
  estimated_servers: number;
  /** rho; an upper bound when utilization_is_upper_bound. Null when unknown. */
  utilization: number | null;
  utilization_is_upper_bound?: boolean;
  expected_wait_time_s: number | null;
  /** Wait before the activity; without start timestamps, the whole gap from the previous event. */
  actual_avg_wait_time_s: number;
  wait_decomposition: WaitDecomposition;
  queue_health: 'healthy' | 'strained' | 'saturated' | 'unknown';
  stability: boolean | null;
}

export interface QueueSummary {
  max_utilization_activity: string | null;
  system_throughput_cases_per_hour: number;
  timing_basis?: 'start_and_complete' | 'complete_only';
  note?: string | null;
}

export interface QueueMiningResponse {
  per_activity: QueueActivity[];
  summary: QueueSummary;
}

// ─── Competitive-parity endpoints ───────────────────────────────────────

export interface WhatIfBottleneckResponse {
  original_case_avg_seconds: number;
  new_case_avg_seconds: number;
  saving_per_case_seconds: number;
  total_saving_seconds: number;
  pct_improvement: number;
  activity_avg_dwell_seconds: number;
  activity_new_dwell_seconds: number;
  activity_occurrences: number;
  cases_affected: number;
  cases_total: number;
}

/** Where the hands-on time per run comes from. */
export type WorkTimeBasis = 'measured' | 'assumed';

export interface AutomationCandidate {
  activity: string;
  /** Runs: every occurrence (completed instances when the log has start/complete events). */
  frequency: number;
  /** Cases that contain the activity. */
  cases: number;
  /** null when the log doesn't record work time and no minutes per run were given. */
  work_time_basis: WorkTimeBasis | null;
  measured_runs: number;
  work_seconds_per_run: number | null;
  total_work_seconds: number | null;
  /** Time until the next event in the case. Mostly waiting; never priced. */
  avg_gap_to_next_seconds: number | null;
  score: number;
  estimated_hours_saved: number | null;
  estimated_cost_saved: number | null;
  /** 0–100 readiness score: volume percentile + gap vs median + rework + case coverage */
  readiness_score: number;
}

export interface AutomationCandidatesResponse {
  candidates: AutomationCandidate[];
  hourly_cost_used: number;
  automation_rate_used: number;
  minutes_per_run_used: number | null;
  /** 'none' means one timestamp per event: the log has no work time. */
  work_time_source: 'start_timestamps' | 'lifecycle' | 'none';
  total_cases: number;
  log_start: string | null;
  log_end: string | null;
  log_span_days: number;
  assumptions: string[];
}

// ─── Value Calculators (Initiatives) ─────────────────────────────────────────

export interface ValueCalculatorInput {
  key: string;
  label: string;
  unit: string;
  default: number;
}

export interface ValueCalculator {
  id: string;
  name: string;
  category: string;
  description: string;
  inputs: ValueCalculatorInput[];
  formula: string;
}

export interface ValueCalculatorsResponse {
  calculators: ValueCalculator[];
  categories: string[];
}

export interface VariantEvolutionResponse {
  buckets: Array<{
    period: string;
    total_cases: number;
    top_variants: Array<{ rank: number; signature: string; case_count: number }>;
  }>;
  granularity: string;
}

export interface AttributeHistogramResponse {
  attribute: string;
  buckets: Array<{ label: string; count: number; min: number | null; max: number | null }>;
  min: number | null;
  max: number | null;
  is_numeric: boolean;
}

export interface ActivityTreemapResponse {
  activity: string;
  split_by: string;
  cells: Array<{ label: string; value: number; avg_duration_seconds: number | null }>;
}

export interface CaseGanttResponse {
  cases: Array<{
    case_id: string;
    start: string;
    end: string;
    events: Array<{ activity: string; start: string; end: string }>;
  }>;
  total: number;
}

export interface CohortSignificanceResponse {
  results: Array<{
    metric: string;
    cohort_a_value: number;
    cohort_b_value: number;
    p_value: number | null;
    significant: boolean;
  }>;
}

// Each case belongs to the segment named by its first non-empty value of
// the segment column. The 12 largest segments are returned.
export interface ComplianceMatrixResponse {
  segments: string[];
  rules: string[];
  cells: Array<{ rule: string; segment: string; pass_rate: number; cases: number }>;
  total_segments?: number;
  cases_without_segment?: number;
}

export interface InterAppGraphResponse {
  apps: string[];
  edges: Array<{
    source_app: string;
    target_app: string;
    count: number;
    avg_dwell_seconds: number;
  }>;
}

export interface AppTeamHeatmapResponse {
  teams: string[];
  apps: string[];
  cells: Array<{ team: string; app: string; seconds: number }>;
}
