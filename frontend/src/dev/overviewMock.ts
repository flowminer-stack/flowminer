// Dev-only API mock for the Overview page and the command palette.
//
// Enabled only when the dev server runs with VITE_OVERVIEW_MOCK=1:
//   VITE_OVERVIEW_MOCK=1 npx vite --port 5199
// import.meta.env.DEV is false in `vite build`, so the install call and the
// fixtures below are dropped from production bundles.
//
// It answers a fixed set of GET routes from fixtures and lets every other
// request go to the network. localStorage switches for manual testing:
//   flowminer-mock-metrics-delay  ms before /overview/metrics answers (default 1200)
//   flowminer-mock-metrics-fail   '1' makes /overview/metrics return 500
//   flowminer-mock-no-cost        '1' drops cost data everywhere
//   flowminer-mock-empty          '1' returns an overview with no event logs
// Sign in by setting localStorage 'flowminer-auth' to
//   {"state":{"token":"mock","demoMode":false},"version":0}

import { AxiosError, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios';
import api from '@/api/http';

type Json = Record<string, unknown>;

interface MockLog {
  id: string;
  name: string;
  projectId: string;
  projectName: string;
  cases: number;
  events: number;
  medianDays: number;
  avgDays: number;
  breachAt7: number;
  rework: number;
  thrCurrent: number;
  thrPrevious: number;
  periodDays: number;
  cost: number | null;
  createdHoursAgo: number;
  weekly: number[];
}

const PROJECTS = [
  { id: 'p-o2c', name: 'Order to Cash', description: 'Sales orders through invoicing' },
  { id: 'p-p2p', name: 'Procurement', description: 'Purchase requisitions to payment' },
  { id: 'p-itsm', name: 'IT Service', description: 'Incident and request handling' },
  { id: 'p-demo', name: 'My Project', description: null },
];

const LOGS: MockLog[] = [
  {
    id: '0b1e6a52-0000-4000-8000-000000000001', name: 'order-to-cash-2025.csv',
    projectId: 'p-o2c', projectName: 'Order to Cash', cases: 1240, events: 11820,
    medianDays: 6.2, avgDays: 8.9, breachAt7: 0.41, rework: 0.12,
    thrCurrent: 310, thrPrevious: 280, periodDays: 30, cost: 182400, createdHoursAgo: 5,
    weekly: [62, 70, 66, 71, 74, 69, 77, 80, 72, 78, 81, 79],
  },
  {
    id: '0b1e6a52-0000-4000-8000-000000000002', name: 'procure-to-pay.xes',
    projectId: 'p-p2p', projectName: 'Procurement', cases: 860, events: 9310,
    medianDays: 11.5, avgDays: 14.2, breachAt7: 0.68, rework: 0.28,
    thrCurrent: 190, thrPrevious: 225, periodDays: 30, cost: null, createdHoursAgo: 30,
    weekly: [58, 61, 55, 57, 52, 54, 49, 51, 47, 46, 49, 44],
  },
  {
    id: '0b1e6a52-0000-4000-8000-000000000003', name: 'itsm-incidents-q3.csv',
    projectId: 'p-itsm', projectName: 'IT Service', cases: 2310, events: 17040,
    medianDays: 1.8, avgDays: 3.1, breachAt7: 0.09, rework: 0.07,
    thrCurrent: 640, thrPrevious: 600, periodDays: 30, cost: 46200, createdHoursAgo: 52,
    weekly: [140, 151, 148, 0, 155, 160, 149, 158, 162, 157, 165, 161],
  },
  {
    id: '0b1e6a52-0000-4000-8000-000000000004', name: 'running-example.csv',
    projectId: 'p-demo', projectName: 'My Project', cases: 6, events: 42,
    medianDays: 13.6, avgDays: 11.2, breachAt7: 0.67, rework: 0.5,
    thrCurrent: 2, thrPrevious: 1, periodDays: 6, cost: null, createdHoursAgo: 200,
    weekly: [1, 0, 2, 1, 2],
  },
];

const SKIPPED_LOG = {
  id: '0b1e6a52-0000-4000-8000-000000000005',
  name: 'claims-2019-full.csv',
  projectId: 'p-o2c',
  projectName: 'Order to Cash',
};

const DASHBOARDS = [
  { id: 'd-1', project_id: 'p-o2c', name: 'Order to cash weekly review', description: 'Cycle time and rework for the sales team' },
  { id: 'd-2', project_id: null, name: 'Executive process health', description: 'Cross-project rollup' },
  { id: 'd-3', project_id: 'p-itsm', name: 'Incident SLA board', description: null },
];

const ACTIVITIES = ['Create order', 'Approve order', 'Check credit', 'Send invoice', 'Receive payment', 'Review request', 'Resolve incident'];

const flag = (key: string) => localStorage.getItem(key) === '1';
const noCost = () => flag('flowminer-mock-no-cost');
const DAY = 86400;

function breachFor(log: MockLog, slaDays: number): number {
  const factor = slaDays <= 7 ? 1 : slaDays <= 14 ? 0.45 : 0.12;
  return Math.round(log.breachAt7 * factor * 1000) / 1000;
}

function changePct(cur: number, prev: number): number | null {
  if (!prev) return null;
  return Math.round(((cur - prev) / prev) * 1000) / 10;
}

function health(breach: number, rework: number, change: number | null): number {
  const trend = change === null ? 0.5 : Math.min(1, Math.max(0, 0.5 + change / 200));
  return Math.round(100 * (0.5 * (1 - breach) + 0.3 * (1 - rework) + 0.2 * trend) * 10) / 10;
}

function weekly(values: number[]): Array<{ t: string; value: number }> {
  const start = Date.UTC(2026, 8, 7);
  return values.map((value, i) => ({ t: new Date(start + i * 7 * DAY * 1000).toISOString(), value }));
}

function metricsPayload(slaDays: number): Json {
  const logs = LOGS.map((l) => {
    const breach = breachFor(l, slaDays);
    const change = changePct(l.thrCurrent, l.thrPrevious);
    const cost = noCost() ? null : l.cost;
    return {
      event_log_id: l.id,
      name: l.name,
      project_id: l.projectId,
      project_name: l.projectName,
      cases: l.cases,
      median_cycle_time_s: l.medianDays * DAY,
      avg_cycle_time_s: l.avgDays * DAY,
      median_cycle_time_current_s: l.medianDays * DAY * 0.92,
      median_cycle_time_previous_s: l.medianDays * DAY,
      cycle_time_change_pct: -8,
      throughput_current: l.thrCurrent,
      throughput_previous: l.thrPrevious,
      throughput_change_pct: change,
      period_days: l.periodDays,
      sla_breach_rate: breach,
      rework_rate: l.rework,
      total_cost: cost,
      cost_per_case: cost === null ? null : Math.round((cost / l.cases) * 100) / 100,
      health_score: health(breach, l.rework, change),
      sparkline: weekly(l.weekly),
    };
  });
  const cases = logs.reduce((s, l) => s + l.cases, 0);
  const weighted = (pick: (l: (typeof logs)[number]) => number) =>
    logs.reduce((s, l) => s + pick(l) * l.cases, 0) / cases;
  const costLogs = logs.filter((l) => l.total_cost !== null);
  const totalCost = costLogs.length ? costLogs.reduce((s, l) => s + (l.total_cost ?? 0), 0) : null;
  const costCases = costLogs.reduce((s, l) => s + l.cases, 0);
  const thrCur = logs.reduce((s, l) => s + l.throughput_current, 0);
  const thrPrev = logs.reduce((s, l) => s + l.throughput_previous, 0);
  return {
    generated_at: new Date(Date.now() - 2 * 60 * 1000).toISOString(),
    sla_days: slaDays,
    health_formula:
      '100 x (0.5 x (1 - SLA breach rate) + 0.3 x (1 - rework rate) + 0.2 x throughput trend score)',
    rollup: {
      logs_measured: logs.length,
      cases,
      typical_cycle_time_s: weighted((l) => l.median_cycle_time_s ?? 0),
      typical_cycle_time_current_s: weighted((l) => l.median_cycle_time_current_s ?? 0),
      typical_cycle_time_previous_s: weighted((l) => l.median_cycle_time_previous_s ?? 0),
      cycle_time_change_pct: -8,
      sla_breach_rate: weighted((l) => l.sla_breach_rate ?? 0),
      rework_rate: weighted((l) => l.rework_rate ?? 0),
      total_cost: totalCost,
      cost_per_case: totalCost === null ? null : totalCost / costCases,
      throughput_current: thrCur,
      throughput_previous: thrPrev,
      throughput_change_pct: changePct(thrCur, thrPrev),
      health_score: Math.round(weighted((l) => l.health_score ?? 0) * 10) / 10,
    },
    logs,
    skipped: [{ event_log_id: SKIPPED_LOG.id, name: SKIPPED_LOG.name, reason: 'Could not read the stored file' }],
  };
}

function overviewPayload(): Json {
  if (flag('flowminer-mock-empty')) {
    return {
      totals: { projects: 1, event_logs: 0, total_cases: 0, total_events: 0, total_activities: 0, avg_events_per_case: 0 },
      alerts: { total: 0, active: 0, triggered_last_24h: 0 },
      initiatives: { total: 0, active: 0, achieved: 0, realized_savings: 0 },
      working_capital: null,
      recent_event_logs: [],
    };
  }
  const cases = LOGS.reduce((s, l) => s + l.cases, 0) + 512;
  const events = LOGS.reduce((s, l) => s + l.events, 0) + 4630;
  const costLogs = noCost() ? [] : LOGS.filter((l) => l.cost !== null);
  const now = Date.now();
  return {
    totals: {
      projects: PROJECTS.length,
      event_logs: LOGS.length + 1,
      total_cases: cases,
      total_events: events,
      total_activities: 37,
      avg_events_per_case: Math.round((events / cases) * 100) / 100,
    },
    alerts: { total: 6, active: 4, triggered_last_24h: 2 },
    initiatives: { total: 3, active: 2, achieved: 1, realized_savings: 48500 },
    working_capital: costLogs.length
      ? {
          logs_with_cost: costLogs.length,
          logs: costLogs.map((l) => ({
            id: l.id, name: l.name, project_id: l.projectId, project_name: l.projectName, total_cases: l.cases,
          })),
        }
      : null,
    recent_event_logs: [...LOGS]
      .sort((a, b) => a.createdHoursAgo - b.createdHoursAgo)
      .map((l) => ({
        id: l.id,
        name: l.name,
        project_id: l.projectId,
        project_name: l.projectName,
        total_cases: l.cases,
        total_events: l.events,
        created_at: new Date(now - l.createdHoursAgo * 3600 * 1000).toISOString(),
      })),
  };
}

function eventLogPayload(log: MockLog): Json {
  return {
    id: log.id,
    project_id: log.projectId,
    name: log.name,
    source_type: 'upload',
    log_type: 'standard',
    object_types: [],
    case_id_column: 'case',
    activity_column: 'activity',
    timestamp_column: 'timestamp',
    resource_column: 'resource',
    cost_column: log.cost !== null && !noCost() ? 'cost' : null,
    additional_columns: [],
    total_cases: log.cases,
    total_events: log.events,
    total_activities: ACTIVITIES.length,
    activities_list: ACTIVITIES,
    status: 'ready',
    error_message: null,
    created_at: new Date(Date.now() - log.createdHoursAgo * 3600 * 1000).toISOString(),
  };
}

function searchPayload(q: string): Json {
  const needle = q.toLowerCase();
  const hit = (s: string | null) => !!s && s.toLowerCase().includes(needle);
  const results: Json[] = [];
  for (const p of PROJECTS) {
    if (hit(p.name) || hit(p.description)) {
      results.push({ type: 'project', id: p.id, name: p.name, description: p.description, parent_id: null, parent_name: null });
    }
  }
  for (const l of LOGS) {
    if (hit(l.name)) {
      results.push({ type: 'event_log', id: l.id, name: l.name, description: null, parent_id: l.projectId, parent_name: l.projectName });
    }
  }
  for (const a of ACTIVITIES) {
    if (hit(a)) {
      results.push({ type: 'activity', id: `${LOGS[0].id}::${a}`, name: a, description: null, parent_id: LOGS[0].projectId, parent_name: LOGS[0].projectName });
    }
  }
  return { query: q, results, total: results.length };
}

type Route = (config: InternalAxiosRequestConfig, path: string) => { status: number; data: unknown; delay?: number } | null;

const routes: Route[] = [
  (_c, path) => (path === '/demo/status' ? { status: 200, data: { demo_mode: false, demo_user_email: null } } : null),
  (_c, path) =>
    path === '/auth/me'
      ? {
          status: 200,
          data: {
            id: 'u-mock', email: 'admin@example.com', full_name: 'IT admin', role: 'admin',
            team_id: null, is_active: true, created_at: '2026-01-01T00:00:00Z',
          },
        }
      : null,
  (_c, path) => (path === '/overview' ? { status: 200, data: overviewPayload(), delay: 250 } : null),
  (c, path) => {
    if (path !== '/overview/metrics') return null;
    const delay = Number(localStorage.getItem('flowminer-mock-metrics-delay') ?? 1200);
    if (flag('flowminer-mock-metrics-fail')) {
      return { status: 500, data: { detail: 'Metrics worker timed out' }, delay };
    }
    const sla = Number((c.params as { sla_days?: number } | undefined)?.sla_days ?? 7);
    return { status: 200, data: metricsPayload(sla), delay };
  },
  (c, path) => {
    if (path !== '/search') return null;
    const q = String((c.params as { q?: string } | undefined)?.q ?? '');
    return { status: 200, data: searchPayload(q), delay: 180 };
  },
  (_c, path) =>
    path === '/dashboards'
      ? {
          status: 200,
          data: DASHBOARDS.map((d) => ({
            ...d, layout: {}, widgets: [], is_shared: false, share_token: null,
            created_by: 'u-mock', created_at: '2026-11-01T00:00:00Z', updated_at: '2026-11-01T00:00:00Z',
          })),
        }
      : null,
  (_c, path) =>
    path === '/dashboard-data/sources'
      ? {
          status: 200,
          data: LOGS.map((l) => ({
            id: l.id, name: l.name, project_id: l.projectId, project_name: l.projectName,
            total_cases: l.cases, log_type: 'standard',
          })),
          delay: 200,
        }
      : null,
  (_c, path) =>
    path === '/projects'
      ? {
          status: 200,
          data: PROJECTS.map((p) => ({
            ...p, team_id: null, created_by: 'u-mock', created_at: '2026-01-01T00:00:00Z',
            updated_at: '2026-01-01T00:00:00Z', event_log_count: 1, cost_log_count: 0, ocel_log_count: 0,
          })),
        }
      : null,
  (_c, path) => {
    const m = /^\/event-logs\/([^/]+)$/.exec(path);
    if (!m) return null;
    const log = LOGS.find((l) => l.id === m[1]);
    return log ? { status: 200, data: eventLogPayload(log) } : { status: 404, data: { detail: 'Not found' } };
  },
];

function install() {
  api.interceptors.request.use((config) => {
    if ((config.method ?? 'get').toLowerCase() !== 'get') return config;
    const path = (config.url ?? '').split('?')[0];
    for (const route of routes) {
      const hit = route(config, path);
      if (!hit) continue;
      config.adapter = () =>
        new Promise<AxiosResponse>((resolve, reject) => {
          setTimeout(() => {
            const response: AxiosResponse = {
              data: hit.data, status: hit.status, statusText: String(hit.status), headers: {}, config,
            };
            if (hit.status >= 400) {
              reject(new AxiosError(`Request failed with status code ${hit.status}`, 'ERR_BAD_RESPONSE', config, null, response));
            } else {
              resolve(response);
            }
          }, hit.delay ?? 60);
        });
      return config;
    }
    return config;
  });
  // eslint-disable-next-line no-console
  console.info('[overviewMock] mock API routes installed');
}

if (import.meta.env.DEV && import.meta.env.VITE_OVERVIEW_MOCK === '1') {
  install();
}
