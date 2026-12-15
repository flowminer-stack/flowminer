// Widget registry. One entry per widget `type`. The grid, the add and settings
// dialogs, and the shared page all read this table, so a widget type is
// defined in exactly one place.
//
// Stored widgets carry `config.kind` and `config.params` (see the dashboard
// contract). Widgets saved before that change only have `type`, `eventLogId`
// and, for KPIs, `config.metric`. `resolveWidget` maps both shapes to the
// request the data endpoint expects, using the same legacy table as the
// backend's `widget_to_request`.

import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  AreaChart,
  BarChart3,
  Bell,
  Gauge,
  GitBranch,
  Hash,
  Hourglass,
  LineChart,
  ListOrdered,
  PieChart,
  Repeat,
  StickyNote,
  Table2,
  Users,
  Workflow,
} from 'lucide-react';
import type { WidgetConfig } from '@/types';
import type { KpiMetric, TrendMetric, WidgetDataKind } from '@/types/dashboardData';

export type WidgetField =
  | 'kpiMetric'
  | 'trendMetric'
  | 'bucket'
  | 'slaDays'
  | 'limit'
  | 'activityBy'
  | 'caseSort'
  | 'bins'
  | 'maxNodes'
  | 'benchmark'
  | 'text';

export type WidgetParams = Record<string, unknown>;

export interface WidgetTypeDef {
  type: string;
  label: string;
  description: string;
  icon: LucideIcon;
  /** Data kind for POST /dashboard-data/widget. null = no data endpoint. */
  kind: WidgetDataKind | null;
  /** Whether the widget reads from an event log. */
  needsEventLog: boolean;
  defaultParams: WidgetParams;
  /** Grid size in columns (of 12) and 80px rows. */
  defaultSize: { w: number; h: number };
  minSize: { w: number; h: number };
  /** Config inputs the add and settings dialogs show for this type. */
  fields: WidgetField[];
  /** Hidden from the picker. Kept so saved widgets still render. */
  legacy?: boolean;
  defaultTitle: (params: WidgetParams) => string;
}

// ── Metric catalogues ────────────────────────────────────────────────────────

export const KPI_METRICS: Array<{ value: KpiMetric; label: string; hint?: string }> = [
  { value: 'total_cases', label: 'Total cases' },
  { value: 'throughput', label: 'Throughput', hint: 'Cases completed in the latest period' },
  { value: 'avg_case_duration', label: 'Avg case duration' },
  { value: 'median_case_duration', label: 'Median case duration' },
  { value: 'sla_breach_rate', label: 'SLA breach rate' },
  { value: 'rework_rate', label: 'Rework rate' },
  { value: 'total_events', label: 'Total events' },
  { value: 'total_activities', label: 'Distinct activities' },
  { value: 'avg_events_per_case', label: 'Avg events per case' },
  { value: 'total_cost', label: 'Total cost', hint: 'Needs a cost column' },
  { value: 'cost_per_case', label: 'Cost per case', hint: 'Needs a cost column' },
];

export const TREND_METRICS: Array<{ value: TrendMetric; label: string }> = [
  { value: 'cases_started', label: 'Cases started' },
  { value: 'cases_completed', label: 'Cases completed' },
  { value: 'events', label: 'Events' },
  { value: 'avg_cycle_time', label: 'Avg cycle time' },
  { value: 'median_cycle_time', label: 'Median cycle time' },
  { value: 'wip', label: 'Work in progress' },
  { value: 'sla_breach_rate', label: 'SLA breach rate' },
  { value: 'rework_rate', label: 'Rework rate' },
];

export const BUCKETS = [
  { value: 'auto', label: 'Automatic' },
  { value: 'day', label: 'Day' },
  { value: 'week', label: 'Week' },
  { value: 'month', label: 'Month' },
] as const;

export const CASE_SORTS = [
  { value: 'duration_desc', label: 'Longest first' },
  { value: 'recent', label: 'Most recent first' },
  { value: 'events_desc', label: 'Most events first' },
] as const;

/** Base unit of a KPI metric. Targets are stored in this unit. */
export function kpiMetricUnit(metric: unknown): 'seconds' | 'ratio' | 'currency' | 'number' | 'count' {
  switch (metric) {
    case 'avg_case_duration':
    case 'median_case_duration':
      return 'seconds';
    case 'rework_rate':
    case 'sla_breach_rate':
      return 'ratio';
    case 'total_cost':
    case 'cost_per_case':
      return 'currency';
    case 'avg_events_per_case':
      return 'number';
    default:
      return 'count';
  }
}

export function kpiLowerIsBetter(metric: unknown): boolean {
  const unit = kpiMetricUnit(metric);
  return unit === 'seconds' || unit === 'ratio' || unit === 'currency';
}

export function kpiMetricLabel(metric: unknown): string {
  return KPI_METRICS.find((m) => m.value === metric)?.label ?? 'KPI';
}

export function trendMetricLabel(metric: unknown): string {
  if (metric === 'throughput') return 'Throughput';
  return TREND_METRICS.find((m) => m.value === metric)?.label ?? 'Trend';
}

// ── Registry ─────────────────────────────────────────────────────────────────

const DEFS: WidgetTypeDef[] = [
  {
    type: 'kpi',
    label: 'KPI',
    description: 'One number with its change against the previous period',
    icon: Hash,
    kind: 'kpi',
    needsEventLog: true,
    defaultParams: { metric: 'total_cases' },
    defaultSize: { w: 3, h: 2 },
    minSize: { w: 2, h: 2 },
    fields: ['kpiMetric', 'slaDays', 'benchmark'],
    defaultTitle: (p) => kpiMetricLabel(p.metric),
  },
  {
    type: 'trend',
    label: 'Trend',
    description: 'A metric over time: cases, cycle time, SLA breaches',
    icon: LineChart,
    kind: 'trend',
    needsEventLog: true,
    defaultParams: { metric: 'cases_completed', bucket: 'auto' },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['trendMetric', 'bucket', 'slaDays'],
    defaultTitle: (p) => `${trendMetricLabel(p.metric)} over time`,
  },
  {
    type: 'area_chart',
    label: 'Work in progress',
    description: 'Open cases at the end of each day, week or month',
    icon: AreaChart,
    kind: 'trend',
    needsEventLog: true,
    defaultParams: { metric: 'wip', bucket: 'auto' },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['bucket'],
    defaultTitle: () => 'Work in progress over time',
  },
  {
    type: 'bar_chart',
    label: 'Top activities',
    description: 'Most frequent activities, by events or by cases',
    icon: BarChart3,
    kind: 'activity_frequency',
    needsEventLog: true,
    defaultParams: { limit: 10, by: 'events' },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['limit', 'activityBy'],
    defaultTitle: (p) => (p.by === 'cases' ? 'Top activities by cases' : 'Top activities'),
  },
  {
    type: 'pie_chart',
    label: 'Activity share',
    description: 'Share of the five largest activities, rest grouped',
    icon: PieChart,
    kind: 'activity_frequency',
    needsEventLog: true,
    defaultParams: { limit: 5, by: 'events' },
    defaultSize: { w: 4, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['activityBy'],
    defaultTitle: () => 'Activity share',
  },
  {
    type: 'resource_workload',
    label: 'Resource workload',
    description: 'Events and cases handled per resource',
    icon: Users,
    kind: 'resource_workload',
    needsEventLog: true,
    defaultParams: { limit: 10 },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['limit'],
    defaultTitle: () => 'Resource workload',
  },
  {
    type: 'duration_histogram',
    label: 'Case durations',
    description: 'How long cases take, with median and 90th percentile',
    icon: Hourglass,
    kind: 'case_duration_histogram',
    needsEventLog: true,
    defaultParams: { bins: 12 },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['bins'],
    defaultTitle: () => 'Case duration distribution',
  },
  {
    type: 'rework',
    label: 'Rework',
    description: 'Activities that repeat inside a case',
    icon: Repeat,
    kind: 'rework',
    needsEventLog: true,
    defaultParams: { limit: 10 },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['limit'],
    defaultTitle: () => 'Rework',
  },
  {
    type: 'bottleneck_table',
    label: 'Bottlenecks',
    description: 'Activities with the longest waiting time',
    icon: Table2,
    kind: 'bottlenecks',
    needsEventLog: true,
    defaultParams: { limit: 10 },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['limit'],
    defaultTitle: () => 'Bottlenecks',
  },
  {
    type: 'variant_list',
    label: 'Top variants',
    description: 'The most common paths through the process',
    icon: GitBranch,
    kind: 'variants',
    needsEventLog: true,
    defaultParams: { limit: 5 },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['limit'],
    defaultTitle: () => 'Top variants',
  },
  {
    type: 'case_list',
    label: 'Cases',
    description: 'Longest, most recent or busiest cases',
    icon: ListOrdered,
    kind: 'cases',
    needsEventLog: true,
    defaultParams: { limit: 10, sort: 'duration_desc' },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 4, h: 3 },
    fields: ['caseSort', 'limit'],
    defaultTitle: (p) =>
      p.sort === 'recent' ? 'Recent cases' : p.sort === 'events_desc' ? 'Busiest cases' : 'Longest cases',
  },
  {
    type: 'conformance_gauge',
    label: 'Conformance',
    description: 'Fitness and precision against a discovered model',
    icon: Gauge,
    kind: 'conformance',
    needsEventLog: true,
    defaultParams: {},
    defaultSize: { w: 4, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: [],
    defaultTitle: () => 'Conformance',
  },
  {
    type: 'process_map',
    label: 'Process map',
    description: 'Directly-follows graph of the most frequent paths',
    icon: Workflow,
    kind: 'process_map',
    needsEventLog: true,
    defaultParams: { max_nodes: 12, max_edges: 20 },
    defaultSize: { w: 6, h: 5 },
    minSize: { w: 4, h: 4 },
    fields: ['maxNodes'],
    defaultTitle: () => 'Process map',
  },
  {
    type: 'alerts_feed',
    label: 'Alerts',
    description: 'Alert rules for this project and when they last fired',
    icon: Bell,
    kind: null,
    needsEventLog: false,
    defaultParams: {},
    defaultSize: { w: 4, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: [],
    defaultTitle: () => 'Alerts',
  },
  {
    type: 'text_note',
    label: 'Text note',
    description: 'Headings, notes and links for context',
    icon: StickyNote,
    kind: null,
    needsEventLog: false,
    defaultParams: {},
    defaultSize: { w: 4, h: 2 },
    minSize: { w: 2, h: 1 },
    fields: ['text'],
    defaultTitle: () => 'Note',
  },
  // Legacy: events over time as a line. New widgets use `trend`.
  {
    type: 'line_chart',
    label: 'Events over time',
    description: 'Events per day, week or month',
    icon: LineChart,
    kind: 'trend',
    needsEventLog: true,
    defaultParams: { metric: 'events', bucket: 'auto' },
    defaultSize: { w: 6, h: 4 },
    minSize: { w: 3, h: 3 },
    fields: ['trendMetric', 'bucket', 'slaDays'],
    legacy: true,
    defaultTitle: (p) => `${trendMetricLabel(p.metric)} over time`,
  },
];

const UNKNOWN_DEF: WidgetTypeDef = {
  type: 'unknown',
  label: 'Unknown widget',
  description: '',
  icon: Activity,
  kind: null,
  needsEventLog: false,
  defaultParams: {},
  defaultSize: { w: 4, h: 3 },
  minSize: { w: 2, h: 2 },
  fields: [],
  legacy: true,
  defaultTitle: () => 'Widget',
};

export const WIDGET_DEFS: Record<string, WidgetTypeDef> = Object.fromEntries(
  DEFS.map((d) => [d.type, d]),
);

/** Types offered in the add-widget picker, in display order. */
export const PICKER_TYPES: WidgetTypeDef[] = DEFS.filter((d) => !d.legacy);

export function getWidgetDef(type: string): WidgetTypeDef {
  return WIDGET_DEFS[type] ?? { ...UNKNOWN_DEF, type };
}

const KNOWN_KINDS = new Set<WidgetDataKind>([
  'kpi',
  'trend',
  'activity_frequency',
  'resource_workload',
  'case_duration_histogram',
  'rework',
  'bottlenecks',
  'variants',
  'cases',
  'conformance',
  'process_map',
]);

export interface ResolvedWidget {
  def: WidgetTypeDef;
  kind: WidgetDataKind | null;
  params: WidgetParams;
  eventLogId: string | undefined;
}

/** Map a stored widget to the data request it makes. */
export function resolveWidget(widget: WidgetConfig): ResolvedWidget {
  const def = getWidgetDef(widget.type);
  const config = widget.config ?? {};
  const eventLogId =
    typeof config.eventLogId === 'string' && config.eventLogId ? config.eventLogId : undefined;
  const storedKind = config.kind;
  const storedParams =
    config.params && typeof config.params === 'object' ? (config.params as WidgetParams) : null;

  if (typeof storedKind === 'string' && KNOWN_KINDS.has(storedKind as WidgetDataKind)) {
    return {
      def,
      kind: storedKind as WidgetDataKind,
      params: { ...def.defaultParams, ...(storedParams ?? {}) },
      eventLogId,
    };
  }

  // Legacy widget: derive the request from the type alone.
  let params: WidgetParams = { ...def.defaultParams };
  if (widget.type === 'kpi') {
    params = { metric: typeof config.metric === 'string' ? config.metric : 'total_cases' };
  } else if (widget.type === 'line_chart') {
    params = { metric: 'events' };
  } else if (widget.type === 'area_chart') {
    params = { metric: 'wip' };
  }
  return { def, kind: def.kind, params, eventLogId };
}

/** Params with the defaults dropped that the backend fills in anyway. */
function cleanParams(params: WidgetParams): WidgetParams {
  const out: WidgetParams = {};
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue;
    if (k === 'bucket' && v === 'auto') continue;
    out[k] = v;
  }
  return out;
}

export interface WidgetExtras {
  target?: number;
  bestInClass?: number;
  text?: string;
}

/** Build the stored `config` for a new or edited widget. */
export function buildWidgetConfig(
  type: string,
  params: WidgetParams,
  eventLogId: string | undefined,
  extras: WidgetExtras = {},
): Record<string, unknown> {
  const def = getWidgetDef(type);
  const config: Record<string, unknown> = {};
  if (def.needsEventLog && eventLogId) config.eventLogId = eventLogId;
  if (def.kind) {
    config.kind = def.kind;
    config.params = cleanParams(params);
  }
  if (type === 'kpi') {
    if (extras.target != null && Number.isFinite(extras.target)) config.target = extras.target;
    if (extras.bestInClass != null && Number.isFinite(extras.bestInClass)) {
      config.bestInClass = extras.bestInClass;
    }
  }
  if (type === 'text_note') config.text = extras.text ?? '';
  return config;
}

/** Read the display extras back from a stored config. */
export function readExtras(config: Record<string, unknown>): WidgetExtras {
  return {
    target: typeof config.target === 'number' ? config.target : undefined,
    bestInClass: typeof config.bestInClass === 'number' ? config.bestInClass : undefined,
    text: typeof config.text === 'string' ? config.text : undefined,
  };
}

/** Rows a KPI needs: one more when it shows a benchmark bar. */
export function sizeFor(type: string, extras: WidgetExtras = {}): { w: number; h: number } {
  const def = getWidgetDef(type);
  if (type === 'kpi' && (extras.target != null || extras.bestInClass != null)) {
    return { w: def.defaultSize.w, h: def.defaultSize.h + 1 };
  }
  return def.defaultSize;
}
