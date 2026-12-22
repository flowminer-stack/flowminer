// Types for the dashboard widget-data API (POST /dashboard-data/widget) and the
// overview metrics API (GET /overview/metrics). Shapes match the backend
// payloads one to one; see backend/app/api/dashboard_data.py.

import type { ProcessFilter } from './mining';

export type WidgetDataKind =
  | 'kpi'
  | 'trend'
  | 'activity_frequency'
  | 'resource_workload'
  | 'case_duration_histogram'
  | 'rework'
  | 'bottlenecks'
  | 'variants'
  | 'cases'
  | 'conformance'
  | 'process_map';

export type KpiMetric =
  | 'total_cases'
  | 'total_events'
  | 'total_activities'
  | 'avg_case_duration'
  | 'median_case_duration'
  | 'avg_events_per_case'
  | 'throughput'
  | 'rework_rate'
  | 'sla_breach_rate'
  | 'total_cost'
  | 'cost_per_case';

export type TrendMetric =
  | 'cases_started'
  | 'cases_completed'
  | 'events'
  | 'throughput'
  | 'avg_cycle_time'
  | 'median_cycle_time'
  | 'wip'
  | 'sla_breach_rate'
  | 'rework_rate';

export type MetricUnit = 'count' | 'seconds' | 'ratio' | 'currency' | 'number';
export type BucketUnit = 'day' | 'week' | 'month';

export interface SeriesPoint {
  t: string;
  value: number | null;
}

export interface WidgetDataRequest {
  event_log_id: string;
  kind: WidgetDataKind;
  filters?: ProcessFilter | null;
  params?: Record<string, unknown>;
}

export interface WidgetDataEnvelope<T> {
  kind: WidgetDataKind;
  event_log_id: string;
  event_log_name: string;
  total_cases: number;
  filtered_cases: number;
  time_range: { start: string; end: string } | null;
  data: T;
}

export interface KpiData {
  metric: KpiMetric;
  label: string;
  value: number | null;
  unit: MetricUnit;
  previous_value: number | null;
  current_value: number | null;
  // Null when the two periods don't make a trend; change_note says why (A-016).
  change_pct: number | null;
  change_note?: string | null;
  lower_is_better: boolean;
  period: {
    days: number;
    current_start: string;
    current_end: string;
    previous_start: string;
    previous_end: string;
    current_cases?: number;
    previous_cases?: number;
  } | null;
  sparkline: SeriesPoint[];
  available: boolean;
  reason: string | null;
}

export interface TrendData {
  metric: TrendMetric;
  label: string;
  unit: MetricUnit;
  bucket: BucketUnit;
  series: SeriesPoint[];
}

export interface ActivityFrequencyData {
  items: Array<{ label: string; value: number }>;
  other: number;
  by: 'events' | 'cases';
}

export interface ResourceWorkloadData {
  available: boolean;
  reason: string | null;
  items: Array<{ label: string; events: number; cases: number; share: number }>;
}

export interface DurationHistogramData {
  bins: Array<{ start: number; end: number; count: number }>;
  median: number | null;
  p90: number | null;
  mean: number | null;
}

export interface ReworkData {
  rework_rate: number;
  rework_cases: number;
  total_cases: number;
  items: Array<{ activity: string; cases: number; repeats: number }>;
}

export interface BottlenecksData {
  items: Array<{
    activity: string;
    /** Seconds from the previous event in the same case to the activity. */
    avg_duration: number;
    median_duration: number | null;
    frequency: number;
    severity: 'low' | 'medium' | 'high' | 'critical' | string;
    is_bottleneck?: boolean;
    too_few_events?: boolean;
  }>;
  /** Activities flagged as bottlenecks (the Bottlenecks page count). */
  flagged?: number;
  total_activities?: number;
  min_events_to_rate?: number | null;
}

export interface VariantsData {
  total_cases: number;
  total_variants: number;
  items: Array<{ index: number; activities: string[]; count: number; share: number }>;
}

export interface CasesData {
  total: number;
  items: Array<{
    case_id: string;
    start: string;
    end: string;
    duration: number;
    events: number;
    last_activity: string;
  }>;
}

export interface ConformanceData {
  fitness: number | null;
  precision: number | null;
  precision_reason: string | null;
  method: string;
  /** The model in a sentence, as the conformance page and PDF say it. */
  model: string;
  model_source?: 'reference_model' | 'discovered_from_log';
  /** File name of the stored reference model; null for a discovered model. */
  model_name?: string | null;
}

export interface ProcessMapData {
  nodes: Array<{ id: string; label: string; count: number; is_start: boolean; is_end: boolean }>;
  edges: Array<{ source: string; target: string; count: number; avg_duration: number | null }>;
  truncated: boolean;
}

export interface DataSourceLog {
  id: string;
  name: string;
  project_id: string;
  project_name: string;
  total_cases: number;
  log_type: string;
  created_at?: string | null;
}

export interface DashboardFilterOptions {
  activities: string[];
  resources: string[];
  time_range: { start: string; end: string } | null;
  attributes: Array<{ column: string; values: string[] }>;
}

export interface DashboardTemplate {
  id: string;
  name: string;
  description: string;
  category: string;
  widgets: Array<{
    type: string;
    title: string;
    config: Record<string, unknown>;
    position: { x: number; y: number; w: number; h: number };
  }>;
}

export interface DashboardLayoutSettings {
  filters?: ProcessFilter | null;
  refresh_interval_s?: 0 | 60 | 300 | 900;
}

// ── Overview metrics (GET /overview/metrics) ────────────────────────────────

export interface OverviewLogMetrics {
  event_log_id: string;
  name: string;
  project_id: string;
  project_name: string | null;
  cases: number;
  median_cycle_time_s: number | null;
  avg_cycle_time_s: number | null;
  // Median cycle time of cases that ended in the current / previous period.
  median_cycle_time_current_s: number | null;
  median_cycle_time_previous_s: number | null;
  cycle_time_change_pct: number | null;
  throughput_current: number;
  throughput_previous: number;
  throughput_change_pct: number | null;
  // Why the period changes are null although both periods have cases: too
  // few cases per period, or the log ended more than one period ago (A-016).
  trend_note?: string | null;
  period_days: number | null;
  // Ratios from 0 to 1 (rate_unit), unlike /mining/rework's percent.
  sla_breach_rate: number | null;
  rework_rate: number | null;
  total_cost: number | null;
  cost_per_case: number | null;
  health_score: number | null;
  // Good, Fair or Poor. Poor only with enough cases and a clear miss; the
  // note says why a low score stayed Fair.
  health_band?: 'Good' | 'Fair' | 'Poor' | null;
  health_note?: string | null;
  /** The parts of the health score, the same everywhere. */
  health_parts?: HealthPart[];
  // The SLA target this log was measured against, and where it came from.
  sla_days?: number | null;
  sla_source?: 'derived' | 'custom' | 'override' | null;
  /** "Target: 9 days (set from this log's typical duration)". */
  sla_label?: string | null;
  /** Who saved the log's target, when sla_source is "custom". */
  sla_set_by?: string | null;
  sparkline: SeriesPoint[];
}

/** One part of a log's health score. `value` is 0 to 1, higher is healthier. */
export interface HealthPart {
  key: 'sla' | 'rework' | 'trend';
  label: string;
  weight: number;
  value: number;
  /** False when the part could not be measured; it then counts as neutral. */
  scored: boolean;
  note: string | null;
}

/** GET /overview/metrics/logs/{id}: one log's health with its parts. */
export interface LogHealthResponse extends OverviewLogMetrics {
  health_formula: string;
  filtered: boolean;
}

export interface OverviewMetricsResponse {
  generated_at: string;
  /** One target for every log (the Overview switch), or null when each log uses its own. */
  sla_days: number | null;
  sla_mode?: 'per_log' | 'override';
  sla_rule?: string;
  health_formula: string;
  rollup: {
    logs_measured: number;
    cases: number;
    typical_cycle_time_s: number | null;
    // Same weighting, over cases that ended in each log's latest / previous
    // period. typical_cycle_time_s covers all cases.
    typical_cycle_time_current_s: number | null;
    typical_cycle_time_previous_s: number | null;
    cycle_time_change_pct: number | null;
    sla_breach_rate: number | null;
    rework_rate: number | null;
    total_cost: number | null;
    cost_per_case: number | null;
    throughput_current: number;
    throughput_previous: number;
    throughput_change_pct: number | null;
    // Which logs the rollup changes leave out, and why (A-016).
    trend_note?: string | null;
    health_score: number | null;
  };
  rate_unit?: 'ratio';
  logs: OverviewLogMetrics[];
  skipped: Array<{ event_log_id: string; name: string; reason: string }>;
}
