// Development-only fake backend for the dashboard pages.
//
// Enabled only when the dev server runs with VITE_DASHBOARD_MOCK=1. The
// install call in src/api/dashboardData.ts sits behind
// `import.meta.env.DEV && ...`, which Vite replaces with `false` in a
// production build, so this module is dropped from the bundle there.
//
// It answers the endpoints the dashboard list, dashboard view and shared
// view call, with generated data that reacts to the dashboard filters.
// Anything else returns 404 so pages fail the way they would offline.

import type { AxiosAdapter, AxiosInstance, AxiosResponse, InternalAxiosRequestConfig } from 'axios';
import type { Dashboard, EventLog, ProcessFilter, Project, User, WidgetConfig } from '@/types';
import type {
  DashboardTemplate,
  DataSourceLog,
  SeriesPoint,
  WidgetDataEnvelope,
  WidgetDataRequest,
} from '@/types/dashboardData';

// ── Seed data ────────────────────────────────────────────────────────────────

const NOW = '2026-12-15T09:00:00Z';
const USER: User = {
  id: 'u-1',
  email: 'mock.admin@example.com',
  full_name: 'Mock Admin',
  role: 'admin',
  team_id: null,
  is_active: true,
  created_at: NOW,
};

const PROJECTS: Project[] = [
  {
    id: 'p-orders',
    name: 'Order management',
    description: 'Order-to-cash for the EU webshop',
    team_id: null,
    created_by: USER.id,
    created_at: NOW,
    updated_at: NOW,
    event_log_count: 3,
    cost_log_count: 0,
    ocel_log_count: 1,
  },
  {
    id: 'p-itsm',
    name: 'IT service desk',
    description: 'Incident handling',
    team_id: null,
    created_by: USER.id,
    created_at: NOW,
    updated_at: NOW,
    event_log_count: 1,
    cost_log_count: 0,
    ocel_log_count: 0,
  },
];

interface MockLog {
  id: string;
  name: string;
  project: string;
  cases: number;
  activities: string[];
  resources: string[];
  start: string;
  end: string;
  ocel?: boolean;
}

const ORDER_ACTS = [
  'Create order',
  'Check credit',
  'Approve order',
  'Pick items',
  'Pack goods',
  'Ship goods',
  'Send invoice',
  'Receive payment',
  'Change delivery address',
  'Cancel order',
];

const LOGS: MockLog[] = [
  {
    id: 'log-orders',
    name: 'orders-2024-2025.csv',
    project: 'p-orders',
    cases: 1240,
    activities: ORDER_ACTS,
    resources: ['Sara Lindqvist', 'Mehmet Kaya', 'Ana Ribeiro', 'Tom Becker', 'Order bot', 'Julia Novak'],
    start: '2024-10-01T07:12:00',
    end: '2025-02-27T18:40:00',
  },
  {
    id: 'log-returns',
    name: 'returns.csv',
    project: 'p-orders',
    cases: 312,
    activities: ['Return requested', 'Label sent', 'Parcel received', 'Inspect item', 'Refund issued', 'Reject return'],
    resources: ['Returns desk', 'Ana Ribeiro', 'Warehouse B'],
    start: '2025-01-06T08:00:00',
    end: '2025-03-30T16:00:00',
  },
  {
    id: 'log-ocel',
    name: 'webshop-objects.jsonocel',
    project: 'p-orders',
    cases: 0,
    activities: [],
    resources: [],
    start: '2025-01-01T00:00:00',
    end: '2025-01-31T00:00:00',
    ocel: true,
  },
  {
    id: 'log-incidents',
    name: 'incidents-q3.xes',
    project: 'p-itsm',
    cases: 864,
    activities: ['Ticket opened', 'Triage', 'Assign group', 'Investigate', 'Escalate', 'Resolve', 'Reopen', 'Close'],
    resources: ['Service desk L1', 'Network team', 'Platform team', 'Kim Park'],
    start: '2026-07-01T06:00:00',
    end: '2026-09-30T22:00:00',
  },
];

function toEventLog(l: MockLog): EventLog {
  return {
    id: l.id,
    project_id: l.project,
    name: l.name,
    source_type: 'upload',
    log_type: l.ocel ? 'ocel' : 'standard',
    object_types: l.ocel ? ['order', 'item', 'package'] : [],
    case_id_column: l.ocel ? null : 'case:concept:name',
    activity_column: 'concept:name',
    timestamp_column: 'time:timestamp',
    resource_column: 'org:resource',
    cost_column: null,
    additional_columns: ['region', 'channel'],
    total_cases: l.cases,
    total_events: l.cases * 7,
    total_activities: l.activities.length,
    activities_list: l.activities,
    status: 'ready',
    error_message: null,
    created_at: NOW,
  };
}

const TEMPLATES: DashboardTemplate[] = [
  {
    id: 'process-overview',
    name: 'Process overview',
    description: 'Volume, speed and the main paths for any process.',
    category: 'General',
    widgets: [
      { type: 'kpi', title: 'Cases', config: { kind: 'kpi', params: { metric: 'total_cases' } }, position: { x: 0, y: 0, w: 3, h: 2 } },
      { type: 'kpi', title: 'Median case duration', config: { kind: 'kpi', params: { metric: 'median_case_duration' } }, position: { x: 3, y: 0, w: 3, h: 2 } },
      { type: 'kpi', title: 'Throughput', config: { kind: 'kpi', params: { metric: 'throughput' } }, position: { x: 6, y: 0, w: 3, h: 2 } },
      { type: 'kpi', title: 'Rework rate', config: { kind: 'kpi', params: { metric: 'rework_rate' } }, position: { x: 9, y: 0, w: 3, h: 2 } },
      { type: 'trend', title: 'Cases completed over time', config: { kind: 'trend', params: { metric: 'cases_completed' } }, position: { x: 0, y: 2, w: 8, h: 4 } },
      { type: 'conformance_gauge', title: 'Conformance', config: { kind: 'conformance', params: {} }, position: { x: 8, y: 2, w: 4, h: 4 } },
      { type: 'process_map', title: 'Process map', config: { kind: 'process_map', params: {} }, position: { x: 0, y: 6, w: 6, h: 5 } },
      { type: 'bottleneck_table', title: 'Bottlenecks', config: { kind: 'bottlenecks', params: {} }, position: { x: 6, y: 6, w: 6, h: 5 } },
    ],
  },
  {
    id: 'order-to-cash',
    name: 'Order to cash',
    description: 'Order cycle time, SLA breaches, rework and late payments.',
    category: 'Finance',
    widgets: [
      { type: 'kpi', title: 'Orders', config: { kind: 'kpi', params: { metric: 'total_cases' } }, position: { x: 0, y: 0, w: 4, h: 2 } },
      { type: 'kpi', title: 'SLA breach rate', config: { kind: 'kpi', params: { metric: 'sla_breach_rate' } }, position: { x: 4, y: 0, w: 4, h: 2 } },
      { type: 'kpi', title: 'Avg cycle time', config: { kind: 'kpi', params: { metric: 'avg_case_duration' } }, position: { x: 8, y: 0, w: 4, h: 2 } },
      { type: 'trend', title: 'SLA breaches over time', config: { kind: 'trend', params: { metric: 'sla_breach_rate' } }, position: { x: 0, y: 2, w: 6, h: 4 } },
      { type: 'rework', title: 'Rework', config: { kind: 'rework', params: {} }, position: { x: 6, y: 2, w: 6, h: 4 } },
      { type: 'case_list', title: 'Longest orders', config: { kind: 'cases', params: {} }, position: { x: 0, y: 6, w: 12, h: 4 } },
    ],
  },
  {
    id: 'procure-to-pay',
    name: 'Procure to pay',
    description: 'Purchase order flow, approvals and supplier bottlenecks.',
    category: 'Procurement',
    widgets: [
      { type: 'kpi', title: 'Purchase orders', config: { kind: 'kpi', params: { metric: 'total_cases' } }, position: { x: 0, y: 0, w: 6, h: 2 } },
      { type: 'kpi', title: 'Median cycle time', config: { kind: 'kpi', params: { metric: 'median_case_duration' } }, position: { x: 6, y: 0, w: 6, h: 2 } },
      { type: 'variant_list', title: 'Top variants', config: { kind: 'variants', params: {} }, position: { x: 0, y: 2, w: 6, h: 4 } },
      { type: 'bottleneck_table', title: 'Bottlenecks', config: { kind: 'bottlenecks', params: {} }, position: { x: 6, y: 2, w: 6, h: 4 } },
    ],
  },
  {
    id: 'itsm-incidents',
    name: 'IT incidents',
    description: 'Ticket backlog, resolution time and reopen loops.',
    category: 'IT',
    widgets: [
      { type: 'kpi', title: 'Tickets', config: { kind: 'kpi', params: { metric: 'total_cases' } }, position: { x: 0, y: 0, w: 4, h: 2 } },
      { type: 'kpi', title: 'Median resolution time', config: { kind: 'kpi', params: { metric: 'median_case_duration' } }, position: { x: 4, y: 0, w: 4, h: 2 } },
      { type: 'kpi', title: 'Reopen rate', config: { kind: 'kpi', params: { metric: 'rework_rate' } }, position: { x: 8, y: 0, w: 4, h: 2 } },
      { type: 'area_chart', title: 'Open tickets', config: { kind: 'trend', params: { metric: 'wip' } }, position: { x: 0, y: 2, w: 8, h: 4 } },
      { type: 'resource_workload', title: 'Workload by team', config: { kind: 'resource_workload', params: {} }, position: { x: 8, y: 2, w: 4, h: 4 } },
    ],
  },
];

function seedDashboards(): Dashboard[] {
  const w = (
    id: string,
    type: string,
    title: string,
    config: Record<string, unknown>,
    position: WidgetConfig['position'],
  ): WidgetConfig => ({ id, type, title, config, position });
  return [
    {
      id: 'd-ops',
      project_id: 'p-orders',
      name: 'Order operations',
      description: 'Weekly review with the fulfilment team',
      layout: { filters: null, refresh_interval_s: 0 },
      is_shared: true,
      share_token: 'mock-share-token',
      created_by: USER.id,
      created_at: NOW,
      updated_at: NOW,
      widgets: [
        w('k1', 'kpi', 'Cases', { eventLogId: 'log-orders', kind: 'kpi', params: { metric: 'total_cases' } }, { x: 0, y: 0, w: 3, h: 2 }),
        w('k2', 'kpi', 'Avg case duration', { eventLogId: 'log-orders', kind: 'kpi', params: { metric: 'avg_case_duration' }, target: 7 * 86400, bestInClass: 4 * 86400 }, { x: 3, y: 0, w: 3, h: 3 }),
        w('k3', 'kpi', 'SLA breach rate', { eventLogId: 'log-orders', kind: 'kpi', params: { metric: 'sla_breach_rate' } }, { x: 6, y: 0, w: 3, h: 2 }),
        // A legacy KPI: no kind, metric at the top level.
        w('k4', 'kpi', 'Avg events per case', { eventLogId: 'log-orders', metric: 'avg_events_per_case' }, { x: 9, y: 0, w: 3, h: 2 }),
        w('t1', 'trend', 'Cases completed over time', { eventLogId: 'log-orders', kind: 'trend', params: { metric: 'cases_completed' } }, { x: 0, y: 3, w: 6, h: 4 }),
        w('b1', 'bar_chart', 'Top activities', { eventLogId: 'log-orders', kind: 'activity_frequency', params: { limit: 10, by: 'events' } }, { x: 6, y: 2, w: 6, h: 4 }),
        w('pm', 'process_map', 'Process map', { eventLogId: 'log-orders', kind: 'process_map', params: { max_nodes: 12, max_edges: 20 } }, { x: 0, y: 7, w: 6, h: 5 }),
        w('cg', 'conformance_gauge', 'Conformance', { eventLogId: 'log-orders' }, { x: 6, y: 6, w: 3, h: 3 }),
        w('al', 'alerts_feed', 'Alerts', {}, { x: 9, y: 6, w: 3, h: 3 }),
        w('bt', 'bottleneck_table', 'Bottlenecks', { eventLogId: 'log-orders' }, { x: 6, y: 9, w: 6, h: 4 }),
        w('vl', 'variant_list', 'Top variants', { eventLogId: 'log-orders', kind: 'variants', params: { limit: 5 } }, { x: 0, y: 12, w: 6, h: 4 }),
        w('hi', 'duration_histogram', 'Case duration distribution', { eventLogId: 'log-orders', kind: 'case_duration_histogram', params: { bins: 12 } }, { x: 6, y: 13, w: 6, h: 4 }),
        w('cl', 'case_list', 'Longest cases', { eventLogId: 'log-orders', kind: 'cases', params: { limit: 10, sort: 'duration_desc' } }, { x: 0, y: 16, w: 6, h: 4 }),
        w('rw', 'resource_workload', 'Resource workload', { eventLogId: 'log-orders', kind: 'resource_workload', params: { limit: 10 } }, { x: 6, y: 17, w: 6, h: 4 }),
        w('re', 'rework', 'Rework', { eventLogId: 'log-orders', kind: 'rework', params: {} }, { x: 0, y: 20, w: 4, h: 4 }),
        w('wip', 'area_chart', 'Work in progress', { eventLogId: 'log-orders' }, { x: 4, y: 21, w: 5, h: 4 }),
        w('pie', 'pie_chart', 'Activity share', { eventLogId: 'log-orders', kind: 'activity_frequency', params: { limit: 5, by: 'events' } }, { x: 9, y: 21, w: 3, h: 4 }),
        w('tn', 'text_note', 'How to read this', { text: '## Weekly review\nCheck **SLA breaches** first, then the *bottlenecks*.\n- Click a bar to drill in\n- Owner: fulfilment lead\n\n[Runbook](https://example.com/runbook) <script>alert(1)</script>' }, { x: 0, y: 24, w: 4, h: 3 }),
      ],
    },
    {
      id: 'd-cross',
      project_id: null,
      name: 'Portfolio health',
      description: 'Orders and incidents side by side',
      layout: { filters: null, refresh_interval_s: 300 },
      is_shared: false,
      share_token: 'mock-share-cross',
      created_by: USER.id,
      created_at: NOW,
      updated_at: NOW,
      widgets: [
        w('x1', 'kpi', 'Orders', { eventLogId: 'log-orders', kind: 'kpi', params: { metric: 'total_cases' } }, { x: 0, y: 0, w: 3, h: 2 }),
        w('x2', 'kpi', 'Tickets', { eventLogId: 'log-incidents', kind: 'kpi', params: { metric: 'total_cases' } }, { x: 3, y: 0, w: 3, h: 2 }),
        w('x3', 'kpi', 'Order cost per case', { eventLogId: 'log-orders', kind: 'kpi', params: { metric: 'cost_per_case' } }, { x: 6, y: 0, w: 3, h: 2 }),
        w('x4', 'kpi', 'Ticket reopen rate', { eventLogId: 'log-incidents', kind: 'kpi', params: { metric: 'rework_rate' } }, { x: 9, y: 0, w: 3, h: 2 }),
        w('x5', 'trend', 'Median resolution time', { eventLogId: 'log-incidents', kind: 'trend', params: { metric: 'median_cycle_time' } }, { x: 0, y: 2, w: 6, h: 4 }),
        w('x6', 'resource_workload', 'Ticket workload', { eventLogId: 'log-incidents', kind: 'resource_workload', params: {} }, { x: 6, y: 2, w: 6, h: 4 }),
      ],
    },
  ];
}

// ── Generated widget data ────────────────────────────────────────────────────

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rng(seed: string) {
  let x = hash(seed) || 1;
  return () => {
    x ^= x << 13;
    x ^= x >>> 17;
    x ^= x << 5;
    return ((x >>> 0) % 100000) / 100000;
  };
}

/** Share of cases left after the filters. 0 for a contradictory pair. */
function filterShare(log: MockLog, f: ProcessFilter | null | undefined): number {
  if (!f) return 1;
  const inc = f.activities_include ?? [];
  if (inc.includes('Cancel order') && inc.includes('Ship goods')) return 0;
  let share = 1;
  share *= Math.pow(0.7, inc.length);
  share *= Math.pow(0.85, (f.activities_exclude ?? []).length);
  for (const a of f.attributes ?? []) share *= a.exclude ? 0.8 : Math.min(0.9, 0.25 * a.values.length);
  if (f.variants?.length) share *= 0.2;
  if (f.time_start || f.time_end) {
    const s = Date.parse(f.time_start ?? log.start);
    const e = Date.parse(f.time_end ?? log.end);
    const full = Date.parse(log.end) - Date.parse(log.start);
    const lo = Math.max(s, Date.parse(log.start));
    const hi = Math.min(e, Date.parse(log.end));
    share *= Math.max(0, hi - lo) / full;
  }
  return Math.max(0, Math.min(1, share));
}

function isoDay(d: Date): string {
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(d.getUTCDate()).padStart(2, '0')}T00:00:00`;
}

function buckets(log: MockLog, bucketParam: unknown): { bucket: 'day' | 'week' | 'month'; starts: string[] } {
  const start = new Date(log.start);
  const end = new Date(log.end);
  const spanDays = (end.getTime() - start.getTime()) / 86400000;
  const bucket =
    bucketParam === 'day' || bucketParam === 'week' || bucketParam === 'month'
      ? bucketParam
      : spanDays <= 45
        ? 'day'
        : spanDays <= 548
          ? 'week'
          : 'month';
  const starts: string[] = [];
  const d = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate()));
  if (bucket === 'week') d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  if (bucket === 'month') d.setUTCDate(1);
  while (d <= end && starts.length < 400) {
    starts.push(isoDay(d));
    if (bucket === 'day') d.setUTCDate(d.getUTCDate() + 1);
    else if (bucket === 'week') d.setUTCDate(d.getUTCDate() + 7);
    else d.setUTCMonth(d.getUTCMonth() + 1);
  }
  return { bucket, starts };
}

const KPI_META: Record<string, { label: string; unit: string; lower: boolean; base: number }> = {
  total_cases: { label: 'Total cases', unit: 'count', lower: false, base: 1 },
  total_events: { label: 'Total events', unit: 'count', lower: false, base: 7.2 },
  total_activities: { label: 'Distinct activities', unit: 'count', lower: false, base: 0 },
  avg_case_duration: { label: 'Avg case duration', unit: 'seconds', lower: true, base: 6.4 * 86400 },
  median_case_duration: { label: 'Median case duration', unit: 'seconds', lower: true, base: 4.1 * 86400 },
  avg_events_per_case: { label: 'Avg events per case', unit: 'number', lower: false, base: 7.2 },
  throughput: { label: 'Throughput', unit: 'count', lower: false, base: 0.18 },
  rework_rate: { label: 'Rework rate', unit: 'ratio', lower: true, base: 0.17 },
  sla_breach_rate: { label: 'SLA breach rate', unit: 'ratio', lower: true, base: 0.31 },
  total_cost: { label: 'Total cost', unit: 'currency', lower: true, base: 0 },
  cost_per_case: { label: 'Cost per case', unit: 'currency', lower: true, base: 0 },
};

const TREND_META: Record<string, { label: string; unit: string }> = {
  cases_started: { label: 'Cases started', unit: 'count' },
  cases_completed: { label: 'Cases completed', unit: 'count' },
  throughput: { label: 'Cases completed', unit: 'count' },
  events: { label: 'Events', unit: 'count' },
  avg_cycle_time: { label: 'Avg cycle time', unit: 'seconds' },
  median_cycle_time: { label: 'Median cycle time', unit: 'seconds' },
  wip: { label: 'Work in progress', unit: 'count' },
  sla_breach_rate: { label: 'SLA breach rate', unit: 'ratio' },
  rework_rate: { label: 'Rework rate', unit: 'ratio' },
};

function series(log: MockLog, metric: string, bucketParam: unknown, cases: number, seed: string) {
  const r = rng(seed);
  const { bucket, starts } = buckets(log, bucketParam);
  const unit = TREND_META[metric]?.unit ?? 'count';
  const perBucket = cases / Math.max(starts.length, 1);
  const pts: SeriesPoint[] = starts.map((t, i) => {
    const wave = 1 + 0.25 * Math.sin(i / 2.3) + (r() - 0.5) * 0.35;
    if (unit === 'count') {
      const base = metric === 'events' ? perBucket * 7 : metric === 'wip' ? perBucket * 1.6 : perBucket;
      return { t, value: Math.max(0, Math.round(base * wave)) };
    }
    if (cases === 0) return { t, value: null };
    if (unit === 'seconds') return { t, value: Math.round((metric.startsWith('median') ? 3.8 : 5.9) * 86400 * wave) };
    return { t, value: i === 3 ? null : Math.max(0, Math.min(1, (metric === 'rework_rate' ? 0.16 : 0.3) * wave)) };
  });
  return { bucket, unit, series: pts };
}

function widgetData(log: MockLog, req: WidgetDataRequest): WidgetDataEnvelope<unknown> {
  const share = filterShare(log, req.filters);
  const cases = Math.round(log.cases * share);
  const params = req.params ?? {};
  const seed = `${log.id}:${req.kind}:${JSON.stringify(params)}:${JSON.stringify(req.filters ?? null)}`;
  const r = rng(seed);
  const env = (data: unknown): WidgetDataEnvelope<unknown> => ({
    kind: req.kind,
    event_log_id: log.id,
    event_log_name: log.name,
    total_cases: log.cases,
    filtered_cases: cases,
    time_range: { start: log.start, end: log.end },
    data,
  });
  const acts = log.activities;

  switch (req.kind) {
    case 'kpi': {
      const metric = String(params.metric ?? 'total_cases');
      const meta = KPI_META[metric] ?? KPI_META.total_cases;
      if (metric === 'total_cost' || metric === 'cost_per_case') {
        return env({ metric, label: meta.label, value: null, unit: 'currency', previous_value: null, current_value: null, change_pct: null, lower_is_better: true, period: null, sparkline: [], available: false, reason: 'This log has no cost column (cost:total).' });
      }
      let value: number;
      if (metric === 'total_cases') value = cases;
      else if (metric === 'total_events') value = Math.round(cases * meta.base);
      else if (metric === 'total_activities') value = acts.length;
      else if (metric === 'throughput') value = Math.round(cases * meta.base);
      else value = meta.base * (0.9 + r() * 0.2);
      const prev = value * (0.85 + r() * 0.3);
      const change = prev ? ((value - prev) / prev) * 100 : null;
      const s = series(log, metric === 'total_cases' || metric === 'throughput' ? 'cases_completed' : metric.includes('duration') ? 'avg_cycle_time' : metric, 'auto', cases, seed);
      return env({
        metric,
        label: meta.label,
        value: cases === 0 ? null : value,
        unit: meta.unit,
        previous_value: prev,
        current_value: value,
        change_pct: cases === 0 ? null : change,
        lower_is_better: meta.lower,
        period: { days: 37, current_start: '2025-01-21T18:40:00', current_end: log.end, previous_start: '2024-12-15T18:40:00', previous_end: '2025-01-21T18:40:00' },
        sparkline: s.series.slice(-20),
        available: true,
        reason: null,
      });
    }
    case 'trend': {
      const metric = String(params.metric ?? 'events');
      const s = series(log, metric, params.bucket, cases, seed);
      return env({ metric, label: TREND_META[metric]?.label ?? metric, unit: s.unit, bucket: s.bucket, series: cases === 0 ? [] : s.series });
    }
    case 'activity_frequency': {
      const limit = Number(params.limit ?? 10);
      const by = params.by === 'cases' ? 'cases' : 'events';
      const all = acts.map((a, i) => ({ label: a, value: Math.round((cases * (by === 'cases' ? 0.9 : 1.3)) / (1 + i * 0.45) * (0.85 + r() * 0.3)) }));
      all.sort((a, b) => b.value - a.value);
      const items = cases === 0 ? [] : all.slice(0, limit);
      const other = cases === 0 ? 0 : all.slice(limit).reduce((s, x) => s + x.value, 0);
      return env({ items, other, by });
    }
    case 'resource_workload': {
      const items = log.resources.map((name, i) => ({ label: name, events: Math.round((cases * 7) / (2 + i * 0.9)), cases: Math.round(cases / (1.5 + i * 0.6)), share: 0 }));
      const total = items.reduce((s, x) => s + x.events, 0) || 1;
      items.forEach((it) => (it.share = it.events / total));
      return env({ available: true, reason: null, items: cases === 0 ? [] : items.slice(0, Number(params.limit ?? 10)) });
    }
    case 'case_duration_histogram': {
      const n = Number(params.bins ?? 12);
      const width = 1.5 * 86400;
      const bins = Array.from({ length: n }, (_, i) => ({ start: i * width, end: (i + 1) * width, count: Math.round((cases / 4) * Math.exp(-Math.pow(i - 3, 2) / 6) * (0.8 + r() * 0.4)) }));
      return env({ bins: cases === 0 ? [] : bins, median: 4.6 * 86400, p90: 11.2 * 86400, mean: 5.9 * 86400 });
    }
    case 'rework': {
      const items = acts.slice(1, 6).map((a, i) => ({ activity: a, cases: Math.round(cases * 0.09 / (1 + i * 0.6)), repeats: Math.round(cases * 0.12 / (1 + i * 0.5)) }));
      const reworkCases = Math.round(cases * 0.17);
      return env({ rework_rate: cases ? reworkCases / cases : 0, rework_cases: reworkCases, total_cases: cases, items: cases === 0 ? [] : items });
    }
    case 'bottlenecks': {
      const sev = ['critical', 'high', 'medium', 'medium', 'low', 'low', 'low', 'low', 'low', 'low'];
      const items = acts.slice(1).map((a, i) => ({ activity: a, avg_duration: Math.round((3.2 * 86400) / (1 + i * 0.7)), median_duration: Math.round((2.1 * 86400) / (1 + i * 0.7)), frequency: Math.round(cases * (1 - i * 0.08)), severity: sev[i] ?? 'low' }));
      return env({ items: cases === 0 ? [] : items.slice(0, Number(params.limit ?? 10)) });
    }
    case 'variants': {
      const limit = Number(params.limit ?? 5);
      const paths = [
        [0, 1, 2, 3, 4, 5, 6, 7],
        [0, 1, 2, 3, 4, 5, 7, 6],
        [0, 1, 2, 8, 3, 4, 5, 6, 7],
        [0, 1, 9],
        [0, 1, 2, 3, 4, 5, 6, 6, 7],
        [0, 2, 3, 4, 5, 6, 7],
      ];
      let left = cases;
      const items = paths.slice(0, limit).map((p, i) => {
        const count = Math.round(left * (i === 0 ? 0.42 : 0.3));
        left -= count;
        return { index: i, activities: p.map((k) => acts[k] ?? acts[0]), count, share: cases ? count / cases : 0 };
      });
      return env({ total_cases: cases, total_variants: Math.max(0, Math.round(cases / 9)), items: cases === 0 ? [] : items });
    }
    case 'cases': {
      const limit = Number(params.limit ?? 10);
      const items = Array.from({ length: Math.min(limit, cases) }, (_, i) => {
        const dur = Math.round((24 - i * 1.4) * 86400 * (0.9 + r() * 0.2));
        const end = new Date(Date.parse(log.end) - i * 3.3 * 86400000);
        return { case_id: `ORD-${(48213 + i * 37).toString()}`, start: new Date(end.getTime() - dur * 1000).toISOString(), end: end.toISOString(), duration: dur, events: 9 + ((i * 7) % 6), last_activity: acts[(i * 3) % acts.length] };
      });
      return env({ total: cases, items });
    }
    case 'conformance':
      return env({
        fitness: cases ? 0.94 : null,
        precision: null,
        precision_reason: 'Precision needs a sound workflow net; the discovered model has unreachable transitions, so alignment-based precision is not defined.',
        method: 'alignment',
        model: 'Inductive Miner model discovered from this log (noise threshold 0.2)',
      });
    case 'process_map': {
      const nodes = acts.slice(0, Math.min(Number(params.max_nodes ?? 12), acts.length)).map((a, i) => ({ id: a, label: a, count: Math.round(cases / (1 + i * 0.25)), is_start: i === 0, is_end: i === 7 || i === 9 }));
      const ids = new Set(nodes.map((n) => n.id));
      const pairs: Array<[number, number, number]> = [
        [0, 1, 1], [1, 2, 0.92], [2, 3, 0.88], [3, 4, 0.86], [4, 5, 0.84], [5, 6, 0.6], [6, 7, 0.58], [5, 7, 0.22], [7, 6, 0.2],
        [2, 8, 0.12], [8, 3, 0.12], [1, 9, 0.06], [6, 6, 0.04],
      ];
      const edges = pairs
        .filter(([a, b]) => ids.has(acts[a]) && ids.has(acts[b]))
        .map(([a, b, f]) => ({ source: acts[a], target: acts[b], count: Math.round(cases * f), avg_duration: Math.round(86400 * (0.2 + r() * 1.8)) }));
      return env({ nodes: cases === 0 ? [] : nodes, edges: cases === 0 ? [] : edges, truncated: acts.length > nodes.length });
    }
    default:
      throw Object.assign(new Error('unknown kind'), { status: 400 });
  }
}

// ── Router ───────────────────────────────────────────────────────────────────

const STORE_KEY = 'flowminer:dev-mock:dashboards';

function loadDashboards(): Dashboard[] {
  try {
    const raw = sessionStorage.getItem(STORE_KEY);
    if (raw) return JSON.parse(raw) as Dashboard[];
  } catch {
    // fall through to the seed
  }
  return seedDashboards();
}

function saveDashboards(list: Dashboard[]) {
  try {
    sessionStorage.setItem(STORE_KEY, JSON.stringify(list));
  } catch {
    // ignore
  }
}

function sources(): DataSourceLog[] {
  return LOGS.map((l) => ({
    id: l.id,
    name: l.name,
    project_id: l.project,
    project_name: PROJECTS.find((p) => p.id === l.project)?.name ?? '',
    total_cases: l.cases,
    log_type: l.ocel ? 'ocel' : 'standard',
  })).sort((a, b) => a.project_name.localeCompare(b.project_name) || a.name.localeCompare(b.name));
}

type Handler = (m: RegExpMatchArray, body: any, query: URLSearchParams) => unknown;

export function installDashboardMock(api: AxiosInstance) {
  let dashboards = loadDashboards();
  const persist = () => saveDashboards(dashboards);
  const findDash = (id: string) => dashboards.find((d) => d.id === id);

  const routes: Array<[string, RegExp, Handler]> = [
    ['get', /^\/demo\/status$/, () => ({ demo_mode: false })],
    ['get', /^\/auth\/me$/, () => USER],
    ['post', /^\/auth\/login$/, () => ({ access_token: 'mock-token', token_type: 'bearer' })],
    ['post', /^\/auth\/logout$/, () => ({})],
    ['get', /^\/projects$/, () => PROJECTS],
    ['get', /^\/projects\/([^/]+)$/, (m) => PROJECTS.find((p) => p.id === m[1]) ?? null],
    ['get', /^\/event-logs$/, (_m, _b, q) => LOGS.filter((l) => l.project === q.get('project_id')).map(toEventLog)],
    ['get', /^\/event-logs\/([^/]+)$/, (m) => {
      const l = LOGS.find((x) => x.id === m[1]);
      return l ? toEventLog(l) : null;
    }],
    ['get', /^\/alerts$/, () => [
      { id: 'a1', project_id: 'p-orders', event_log_id: 'log-orders', name: 'SLA breaches above 30%', metric: 'sla_breach_rate', condition: 'gt', threshold: 0.3, is_active: true, notification_channel: 'email', webhook_url: null, email_recipients: [], last_triggered: '2026-12-15T07:40:00Z', last_value: 0.33, created_by: USER.id, created_at: NOW },
      { id: 'a2', project_id: 'p-orders', event_log_id: 'log-orders', name: 'Avg cycle time over 7 days', metric: 'avg_case_duration', condition: 'gt', threshold: 604800, is_active: true, notification_channel: 'slack', webhook_url: null, email_recipients: [], last_triggered: '2026-12-11T12:00:00Z', last_value: 612000, created_by: USER.id, created_at: NOW },
      { id: 'a3', project_id: 'p-orders', event_log_id: 'log-returns', name: 'Return volume spike', metric: 'total_cases', condition: 'gte', threshold: 400, is_active: false, notification_channel: 'email', webhook_url: null, email_recipients: [], last_triggered: null, last_value: 312, created_by: USER.id, created_at: NOW },
    ]],
    ['get', /^\/versions\/.+$/, () => []],
    ['get', /^\/dashboards$/, () => dashboards],
    ['get', /^\/dashboards\/templates$/, () => TEMPLATES],
    ['post', /^\/dashboards\/from-template$/, (_m, body) => {
      const t = TEMPLATES.find((x) => x.id === body.template_id);
      if (!t) return null;
      const d: Dashboard = {
        id: `d-${Date.now().toString(36)}`,
        project_id: body.project_id ?? null,
        name: body.name || t.name,
        description: t.description,
        layout: { filters: null, refresh_interval_s: 0 },
        widgets: t.widgets.map((w, i) => ({ id: `w-${i}-${Date.now().toString(36)}`, type: w.type, title: w.title, config: { ...w.config, eventLogId: body.event_log_id }, position: w.position })),
        is_shared: false,
        share_token: `tok-${Date.now().toString(36)}`,
        created_by: USER.id,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      dashboards = [d, ...dashboards];
      persist();
      return d;
    }],
    ['get', /^\/dashboards\/shared\/([^/]+)$/, (m) => dashboards.find((d) => d.share_token === m[1] && d.is_shared) ?? null],
    ['get', /^\/dashboards\/([^/]+)$/, (m) => findDash(m[1]) ?? null],
    ['post', /^\/dashboards$/, (_m, body) => {
      const d: Dashboard = {
        id: `d-${Date.now().toString(36)}`,
        project_id: body.project_id ?? null,
        name: body.name,
        description: body.description ?? null,
        layout: {},
        widgets: [],
        is_shared: false,
        share_token: `tok-${Date.now().toString(36)}`,
        created_by: USER.id,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      dashboards = [d, ...dashboards];
      persist();
      return d;
    }],
    ['put', /^\/dashboards\/([^/]+)$/, (m, body) => {
      const d = findDash(m[1]);
      if (!d) return null;
      Object.assign(d, body, { updated_at: new Date().toISOString() });
      persist();
      return { ...d };
    }],
    ['delete', /^\/dashboards\/([^/]+)$/, (m) => {
      dashboards = dashboards.filter((d) => d.id !== m[1]);
      persist();
      return {};
    }],
    ['get', /^\/dashboard-data\/sources$/, () => sources()],
    ['get', /^\/dashboard-data\/filter-options$/, (_m, _b, q) => {
      const ids = (q.get('event_log_ids') ?? '').split(',');
      const logs = LOGS.filter((l) => ids.includes(l.id));
      return {
        activities: Array.from(new Set(logs.flatMap((l) => l.activities))).sort(),
        resources: Array.from(new Set(logs.flatMap((l) => l.resources))).sort(),
        time_range: logs.length ? { start: logs.map((l) => l.start).sort()[0], end: logs.map((l) => l.end).sort().slice(-1)[0] } : null,
        attributes: [
          { column: 'region', values: ['DACH', 'Benelux', 'Nordics', 'Iberia'] },
          { column: 'channel', values: ['Web', 'Mobile app', 'Marketplace', 'Phone'] },
          { column: 'org:resource', values: Array.from(new Set(logs.flatMap((l) => l.resources))) },
        ],
      };
    }],
    ['post', /^\/dashboard-data\/widget$/, (_m, body: WidgetDataRequest) => {
      const log = LOGS.find((l) => l.id === body.event_log_id && !l.ocel);
      return log ? widgetData(log, body) : null;
    }],
    ['post', /^\/dashboard-data\/shared\/([^/]+)\/widgets\/([^/]+)$/, (m) => {
      const d = dashboards.find((x) => x.share_token === decodeURIComponent(m[1]));
      if (!d) return null;
      if (!d.is_shared) throw Object.assign(new Error('not shared'), { status: 403 });
      const w = d.widgets.find((x) => x.id === decodeURIComponent(m[2]));
      if (!w) return null;
      const cfg = w.config as Record<string, any>;
      const legacyKind: Record<string, string> = { kpi: 'kpi', line_chart: 'trend', area_chart: 'trend', bar_chart: 'activity_frequency', pie_chart: 'activity_frequency', bottleneck_table: 'bottlenecks', variant_list: 'variants', conformance_gauge: 'conformance', process_map: 'process_map' };
      const kind = cfg.kind ?? legacyKind[w.type];
      const params = cfg.params ?? (w.type === 'kpi' ? { metric: cfg.metric ?? 'total_cases' } : w.type === 'area_chart' ? { metric: 'wip' } : w.type === 'line_chart' ? { metric: 'events' } : {});
      const log = LOGS.find((l) => l.id === cfg.eventLogId);
      if (!log || !kind) return null;
      return widgetData(log, { event_log_id: log.id, kind, params, filters: (d.layout as any)?.filters ?? null });
    }],
    ['post', /^\/scheduled-reports$/, (_m, body) => ({
      id: `r-${Date.now().toString(36)}`,
      project_id: body.project_id,
      event_log_id: body.event_log_id ?? null,
      dashboard_id: body.dashboard_id ?? null,
      name: body.name,
      frequency: body.frequency,
      report_format: body.report_format,
      email_recipients: body.email_recipients,
      include_sections: body.include_sections,
      is_active: true,
      last_sent_at: null,
      send_count: 0,
      created_at: new Date().toISOString(),
    })],
  ];

  const adapter: AxiosAdapter = async (config: InternalAxiosRequestConfig) => {
    const url = new URL(config.url ?? '', 'http://mock');
    const path = url.pathname.replace(/^\/api\/v1/, '');
    const query = new URLSearchParams(url.search);
    if (config.params) {
      for (const [k, v] of Object.entries(config.params as Record<string, unknown>)) query.set(k, String(v));
    }
    const method = (config.method ?? 'get').toLowerCase();
    if (method === 'put' || method === 'delete') {
      // eslint-disable-next-line no-console
      console.info('[dev mock]', method.toUpperCase(), path);
    }
    let body: any = config.data;
    if (typeof body === 'string') {
      try {
        body = JSON.parse(body);
      } catch {
        // form bodies stay strings
      }
    }
    const respond = (status: number, data: unknown): AxiosResponse => ({
      data,
      status,
      statusText: String(status),
      headers: {},
      config,
      request: {},
    });
    // A little latency so loading states are visible.
    await new Promise((r) => setTimeout(r, path.startsWith('/dashboard-data/widget') ? 250 + Math.random() * 400 : 60));

    for (const [m, re, handler] of routes) {
      if (m !== method) continue;
      const match = path.match(re);
      if (!match) continue;
      let result: unknown;
      try {
        result = handler(match, body, query);
      } catch (e) {
        const status = (e as { status?: number }).status ?? 500;
        return Promise.reject(Object.assign(new Error(String(e)), { response: respond(status, { detail: String((e as Error).message) }), config }));
      }
      if (result === null) {
        return Promise.reject(Object.assign(new Error('Not found'), { response: respond(404, { detail: 'Not found' }), config }));
      }
      return respond(200, result);
    }
    return Promise.reject(
      Object.assign(new Error(`Mock: no route for ${method.toUpperCase()} ${path}`), {
        response: respond(404, { detail: `Dev mock has no route for ${method.toUpperCase()} ${path}` }),
        config,
      }),
    );
  };

  api.defaults.adapter = adapter;
  // Sign in as the mock user. This runs before the auth store reads its
  // persisted state, because the store imports the API client.
  if (!localStorage.getItem('flowminer-auth')) {
    localStorage.setItem('flowminer-auth', JSON.stringify({ state: { token: 'mock-token', demoMode: false }, version: 0 }));
  }
  if (!localStorage.getItem('flowminer_token')) localStorage.setItem('flowminer_token', 'mock-token');
  // eslint-disable-next-line no-console
  console.info('[dev mock] dashboard API mock is active (VITE_DASHBOARD_MOCK=1)');
}
