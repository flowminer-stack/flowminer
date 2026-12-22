// ─── Mining ──────────────────────────────────────────────────────────────────

export interface ProcessNode {
  id: string;
  label: string;
  frequency: number;
  avg_duration: number | null;
  median_duration: number | null;
  is_start: boolean;
  is_end: boolean;
  // Ids of activities the model runs in parallel with this one.
  concurrent_with?: string[] | null;
}

export interface ProcessEdge {
  source: string;
  target: string;
  frequency: number;
  avg_duration: number | null;
  median_duration: number | null;
  performance_color: string | null;
  // Model-based maps only. 'parallel': the model runs both activities
  // concurrently, so the log shows them in either order.
  relation?: 'sequence' | 'parallel' | 'choice' | null;
}

export interface AttributeFilter {
  column: string;
  values: string[];
  exclude?: boolean;
}

export interface EdgeStatsResponse {
  source: string;
  target: string;
  frequency: number;
  case_count_with: number;
  case_count_without: number;
  coverage_pct: number;
  avg_duration: number;
  median_duration: number;
  p95_duration: number;
  min_duration: number;
  max_duration: number;
  histogram: Array<{ bin_start: number; bin_end: number; count: number }>;
  // True when the backend couldn't find a direct A→B transition in
  // the log and fell back to eventually-follows stats (common for
  // edges in inductive / heuristic miner output that represent
  // abstracted control flow rather than literal log transitions).
  is_eventually_follows?: boolean;
}

export type TaskStatus = 'open' | 'in_progress' | 'snoozed' | 'closed' | 'resolved';
export type TaskPriority = 'low' | 'medium' | 'high' | 'urgent';

export interface Task {
  id: string;
  project_id: string;
  event_log_id: string | null;
  case_id: string | null;
  title: string;
  description: string | null;
  priority: TaskPriority;
  status: TaskStatus;
  assignee_id: string | null;
  source_rule_id: string | null;
  context: Record<string, unknown> | null;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  snoozed_until: string | null;
  resolved_at: string | null;
  /** Case facts with plain labels and formatted values, built by the API. */
  evidence?: { label: string; value: string }[];
}

export interface TaskSummary {
  open: number;
  in_progress: number;
  snoozed: number;
  closed: number;
  resolved: number;
  total: number;
}

export interface OverviewResponse {
  totals: {
    projects: number;
    /** Logs a user can open, object-centric ones included, hidden flattened views left out. Same count as Projects. */
    event_logs: number;
    ocel_logs?: number;
    /** Ready standard logs, the ones the health metrics measure. */
    measured_logs?: number;
    total_cases: number;
    total_events: number;
    total_activities: number;
    avg_events_per_case: number;
  };
  alerts: {
    total: number;
    active: number;
    triggered_last_24h: number;
  };
  initiatives: {
    total: number;
    active: number;
    achieved: number;
    realized_savings: number;
    /** Projects that have initiatives, and the one project when there is only one. */
    projects?: number;
    project_id?: string | null;
  };
  working_capital: {
    logs_with_cost: number;
    logs: Array<{
      id: string;
      name: string;
      project_id: string;
      project_name: string | null;
      total_cases: number;
    }>;
  } | null;
  recent_event_logs: Array<{
    id: string;
    name: string;
    project_id: string;
    project_name: string | null;
    total_cases: number;
    total_events: number;
    created_at: string | null;
  }>;
}

/** How a time range applies. trim keeps only the events inside it (the API
 * default); the others keep whole cases (A-008). */
export type TimeMode = 'trim' | 'intersecting' | 'started' | 'completed' | 'contained';

export interface AttributeRangeFilter {
  column: string;
  min?: number | null;
  max?: number | null;
}

export interface ProcessFilter {
  time_start?: string;
  time_end?: string;
  time_mode?: TimeMode;
  duration_min?: number;
  duration_max?: number;
  activities_include?: string[];
  activities_exclude?: string[];
  start_activities?: string[];
  end_activities?: string[];
  variants?: number[];
  /** Cases whose whole activity sequence equals one of these. */
  variant_paths?: string[][];
  case_ids?: string[];
  /** Filter expressions in the expression bar's grammar; all must match. */
  expressions?: string[];
  /** Cases with an event by one of these resources. */
  resources?: string[];
  attributes?: AttributeFilter[];
  attribute_ranges?: AttributeRangeFilter[];
  // Edge-based filtering: a tuple [source, target]. `required_edges` keeps
  // only cases that contain every listed transition; `forbidden_edges` drops
  // any case that contains any of them.
  required_edges?: Array<[string, string]>;
  forbidden_edges?: Array<[string, string]>;
}

export interface FilterOptions {
  activities: string[];
  start_activities: string[];
  end_activities: string[];
  date_min: string | null;
  date_max: string | null;
  duration_min: number;
  duration_max: number;
  attributes: Record<string, string[]>;
}

export interface DiscoveryRequest {
  event_log_id: string;
  algorithm: 'dfg' | 'alpha' | 'heuristic' | 'inductive' | 'split_miner';
  parameters?: Record<string, unknown>;
  filters?: ProcessFilter;
}

export interface DiscoveryResponse {
  event_log_id: string;
  algorithm: string;
  nodes: ProcessNode[];
  edges: ProcessEdge[];
  statistics: Record<string, unknown>;
}

export interface Variant {
  id: number;
  activities: string[];
  frequency: number;
  percentage: number;
  avg_duration: number | null;
  min_duration: number | null;
  max_duration: number | null;
}

export interface VariantResponse {
  variants: Variant[];
  total_cases: number;
  total_variants: number;
}

/** Counts only, from /mining/variant-count. */
export interface VariantCountResponse {
  total_cases: number;
  total_variants: number;
}

export interface Bottleneck {
  activity: string;
  /** Seconds from the previous event in the same case to this activity (wait plus work). */
  avg_duration: number;
  median_duration: number;
  p95_duration?: number | null;
  max_duration?: number | null;
  /** Number of measured gaps: occurrences that follow another event in the case. */
  frequency: number;
  is_bottleneck: boolean;
  severity: 'low' | 'medium' | 'high' | 'critical';
  /** Fewer gaps than min_events_to_rate: listed, but not rated. */
  too_few_events?: boolean;
  /** Reached after the case had ended (time between visits). Never flagged. */
  return_visit?: boolean;
  /** "work", or why the wait before it is not a queue. */
  step_role?: 'work' | 'routine' | 'transfer' | 'return' | 'end';
}

/** A step reached after the case had ended, listed apart from the ranking. */
export interface ReturnVisitActivity extends Bottleneck {
  label: string;
  reason?: string | null;
}

export interface WaitingTime {
  source: string;
  target: string;
  avg_waiting: number;
  median_waiting: number;
  max_waiting: number;
  frequency: number;
  /** The gap starts after the case had ended: time between visits, not a queue. */
  return_visit?: boolean;
  step_role?: 'work' | 'routine' | 'transfer' | 'return' | 'end';
}

export interface DBSMScore {
  activity: string;
  dbsm_score: number;
  delay_component: number;
  pressure_component: number;
  impact_component: number;
  rank: number;
}

export interface BottleneckResponse {
  bottlenecks: Bottleneck[];
  waiting_times: WaitingTime[];
  dbsm_scores?: DBSMScore[];
  min_events_to_rate?: number | null;
  /** Steps reached after the case had ended: not in `bottlenecks` by default. */
  return_visit_activities?: ReturnVisitActivity[];
  include_return_visits?: boolean;
  return_visit_note?: string | null;
  /** Scheduled or routine steps: the wait before them is the schedule. */
  routine_activities?: ReturnVisitActivity[];
  routine_note?: string | null;
  include_routine?: boolean;
  /** Moves between units, set in the log's step roles. */
  transfer_activities?: ReturnVisitActivity[];
  transfer_note?: string | null;
  include_transfers?: boolean;
  /** Steps that end most cases after a long gap: time until the case ends. */
  ending_activities?: ReturnVisitActivity[];
  /** "Time until discharge" or "Time until the case ends". */
  ending_label?: string | null;
  ending_note?: string | null;
  include_endings?: boolean;
}

export interface ConformanceResponse {
  fitness: number;
  precision: number | null;
  generalization: number | null;
  deviations: Deviation[];
  conformant_cases: number;
  total_cases: number;
  /** Method that produced the numbers: token_replay, alignment, footprints,
   *  jsd, or jsd_fallback_token_replay. */
  method?: string | null;
  /** Alignment only: cases not aligned within the time limit. */
  unaligned_cases?: number | null;
  /** Caveat about this result, in plain words. */
  note?: string | null;
  /** What the log was checked against. A model discovered from the same
   *  log fits by construction, so its fitness says nothing about compliance. */
  model_source?: 'reference_model' | 'discovered_from_log' | null;
  /** model_source in a sentence. */
  model?: string | null;
  /** File name of the stored reference model; null for a discovered model. */
  model_name?: string | null;
  /** bpmn, pnml, recipe or json; null for a discovered model. */
  model_format?: string | null;
  /** jsd only: Jensen-Shannon distance between log and model paths. */
  jsd?: number | null;
}

/** State of the background alignment job for one log
 *  (GET/POST /mining/conformance/{id}/alignment). */
export interface AlignmentJobStatus {
  status: 'not_started' | 'queued' | 'running' | 'done' | 'failed' | 'unavailable';
  method: string | null;
  queued_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  error: string | null;
  /** Why alignment is unavailable for this log. */
  message: string | null;
  result: ConformanceResponse | null;
}

export interface Deviation {
  /** Null for methods that report variants or activity pairs. */
  case_id: string | null;
  deviation_type: string;
  /** Plain label for deviation_type, for example "Step not in the model". */
  deviation_label?: string;
  expected: string | null;
  actual: string | null;
  activity: string | null;
}

export interface RootCauseFactor {
  attribute: string;
  value: string;
  impact: string;
  avg_duration_affected: number;
  avg_duration_normal: number;
  case_count: number;
  /** Two-sided Mann-Whitney U p-value for the duration difference. */
  p_value?: number | null;
}

export interface Correlation {
  attribute: string;
  correlation_value: number;
  p_value: number;
}

export interface RootCauseResponse {
  factors: RootCauseFactor[];
  correlations: Correlation[];
}

export interface ProcessStatistics {
  total_cases: number;
  total_events: number;
  total_activities: number;
  avg_case_duration: number;
  median_case_duration: number;
  min_case_duration: number;
  max_case_duration: number;
  avg_events_per_case: number;
  start_activities: Array<{ activity: string; frequency: number }>;
  end_activities: Array<{ activity: string; frequency: number }>;
  activity_frequencies: Array<{
    activity: string;
    frequency: number;
    relative_frequency: number;
  }>;
  cases_over_time: Array<{ date: string; count: number }>;
  sla_compliance?: number;
}

export interface ProcessSummary {
  statistics: ProcessStatistics;
  top_variants: Variant[];
  bottlenecks: Bottleneck[];
  process_map: DiscoveryResponse;
}

// Causal DAG of activity dwell-time dependencies (DirectLiNGAM). A positive
// edge weight means the source activity SLOWS the target; negative means it
// SPEEDS it up. `method` is 'direct_lingam' | 'correlation_fallback' |
// 'empty' | 'insufficient_variance'.
export interface CausalDagEdge {
  source: string;
  target: string;
  weight: number;
}
export interface CausalDagResponse {
  nodes: string[];
  edges: CausalDagEdge[];
  method: string;
  /** Cases the model was fitted on. */
  sample_size?: number;
  /** Cases in the log; above 5,000 a seeded sample is used. */
  total_cases?: number;
  sampled?: boolean;
}

/** Which model conformance checks against: the stored reference model when
 *  there is one (auto), the stored model only (reference), or a model
 *  discovered from the log (discovered). */
export type ConformanceModelChoice = 'auto' | 'reference' | 'discovered';

export interface ReferenceModelEdge {
  source: string;
  target: string;
  /** Times the log has target directly after source; 0 means never. */
  log_count: number;
}

/** GET /mining/reference-model/{id}: the model stored with a log. */
export interface ReferenceModelInfo {
  stored: boolean;
  max_upload_bytes: number;
  name?: string | null;
  format?: string | null;
  source?: string | null;
  uploaded_at?: string | null;
  uploaded_by?: string | null;
  activities?: string[];
  visible_transitions?: number;
  silent_transitions?: number;
  places?: number;
  matched_activities?: number | null;
  model_activities_not_in_log?: string[];
  log_activities_not_in_model?: string[];
  case_mismatches?: Array<{ model: string; log: string }>;
  graph?: {
    nodes: Array<{ activity: string; is_start: boolean; is_end: boolean; log_count: number }>;
    edges: ReferenceModelEdge[];
    log_only_edges: ReferenceModelEdge[];
    truncated: boolean;
  } | null;
}
