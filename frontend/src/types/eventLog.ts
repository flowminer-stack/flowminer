// ─── Event Log ───────────────────────────────────────────────────────────────

export interface EventLog {
  id: string;
  project_id: string;
  name: string;
  source_type: 'upload' | 'connector' | 'api';
  log_type: 'standard' | 'ocel';
  object_types: string[];
  case_id_column: string | null;
  activity_column: string | null;
  timestamp_column: string | null;
  resource_column: string | null;
  cost_column: string | null;
  additional_columns: string[];
  total_cases: number;
  total_events: number;
  total_activities: number;
  activities_list: string[];
  status: 'processing' | 'ready' | 'error';
  error_message: string | null;
  created_at: string;
  /** False for an upload whose columns were never mapped (left at "Build the event log"). */
  is_built?: boolean;
  /** Settings someone on the team saved for this log. */
  settings?: Record<string, unknown> | null;
}

/** What a step is, for rework and bottlenecks. */
export type StepRole = 'work' | 'routine' | 'transfer' | 'return' | 'end';

export interface StepRoleRow {
  activity: string;
  role: StepRole;
  /** "person": set in the step roles; "rule": a FlowMiner rule; "default": plain work. */
  source: 'person' | 'rule' | 'default';
  rule_role: StepRole;
  rule_reason: string | null;
  /** Why the step has the role in effect: the person's role or the rule's. */
  reason?: string | null;
  events: number;
  set_by: string | null;
}

export interface LogSettings {
  event_log_id: string;
  sla_target_days: number | null;
  sla_target_set_by: string | null;
  activity_roles: Record<string, StepRole>;
  step_roles: StepRoleRow[];
}

export interface LogSettingsUpdate {
  sla_target_days?: number | null;
  /** null puts the step back on the rule's role. */
  activity_roles?: Record<string, StepRole | null>;
}

export interface ColumnMapping {
  case_id_column: string;
  activity_column: string;
  timestamp_column: string;
  resource_column?: string;
  cost_column?: string;
  additional_columns?: string[];
}

export interface EventLogPreview {
  columns: string[];
  sample_rows: Record<string, unknown>[];
  total_rows: number;
}

export interface TimestampRepairResult {
  ties_fixed: number;
  inversions_fixed: number;
  outliers_found: number;
  rows_total: number;
}
