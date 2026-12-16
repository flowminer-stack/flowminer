// POST /mining/compare-logs (U-015): two logs side by side.

export type ChangeStatus = 'added' | 'removed' | 'increased' | 'decreased' | 'unchanged';

export interface ComparedLog {
  id: string;
  name: string;
  project_id: string;
  project_name: string;
}

export interface LogKpis {
  cases: number;
  events: number;
  activities: number;
  variants: number;
  /** Last event minus first event per case, in seconds; single-event cases count as 0. */
  avg_case_duration_seconds: number;
  median_case_duration_seconds: number;
  avg_events_per_case: number;
  start: string | null;
  end: string | null;
}

export interface ComparedActivity {
  id: string;
  label: string;
  frequency_a: number;
  frequency_b: number;
  cases_a: number;
  cases_b: number;
  /** Share of the log's cases that contain the activity, 0 to 1. */
  case_share_a: number;
  case_share_b: number;
  status: ChangeStatus;
}

export interface ComparedPath {
  source: string;
  target: string;
  frequency_a: number;
  frequency_b: number;
  cases_a: number;
  cases_b: number;
  /** Share of the log's cases that take the path at least once, 0 to 1. */
  case_share_a: number;
  case_share_b: number;
  share_diff: number;
  /** Mean seconds between the two events; null when the log has no such path. */
  avg_seconds_a: number | null;
  avg_seconds_b: number | null;
  status: ChangeStatus;
}

export interface ComparedVariant {
  activities: string[];
  cases_a: number;
  cases_b: number;
  share_a: number;
  share_b: number;
}

export interface LogComparisonResponse {
  log_a: ComparedLog;
  log_b: ComparedLog;
  kpis_a: LogKpis;
  kpis_b: LogKpis;
  nodes: ComparedActivity[];
  edges: ComparedPath[];
  variants: ComparedVariant[];
  variants_total: number;
  shared_variant_share_a: number;
  shared_variant_share_b: number;
  variants_only_in_a: number;
  variants_only_in_b: number;
  /** Case-share change (0 to 1) at which a path counts as increased or decreased. */
  share_change_threshold: number;
}
