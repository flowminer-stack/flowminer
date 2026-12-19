import { formatDuration, pluralWord } from '@/utils/format';

// What an initiative can measure. The keys match the backend
// (app/services/initiative_metrics.py). Metrics about one step or one group
// of cases carry their subject in the initiative's scope.

export type MetricKind = 'duration' | 'percent' | 'ratio' | 'count' | 'money';
export type MetricSubject = 'activity' | 'segment';

export interface MetricDef {
  value: string;
  label: string;
  kind: MetricKind;
  subject?: MetricSubject;
}

export const METRICS: MetricDef[] = [
  { value: 'avg_case_duration', label: 'Average case duration', kind: 'duration' },
  { value: 'activity_wait', label: 'Average wait before a step', kind: 'duration', subject: 'activity' },
  { value: 'segment_case_duration', label: 'Average case duration for a group of cases', kind: 'duration', subject: 'segment' },
  { value: 'rework_rate', label: 'Rework rate, all steps', kind: 'percent' },
  { value: 'activity_rework_rate', label: 'Rework rate of one step', kind: 'percent', subject: 'activity' },
  { value: 'throughput', label: 'Cases in the log', kind: 'count' },
  { value: 'fitness', label: 'Conformance fitness', kind: 'ratio' },
  { value: 'cost_per_case', label: 'Cost per case', kind: 'money' },
];

const ALIASES: Record<string, string> = { avg_duration: 'avg_case_duration' };

export function metricDef(metric: string): MetricDef | undefined {
  const key = ALIASES[metric] ?? metric;
  return METRICS.find((m) => m.value === key);
}

export type InitiativeScope = Record<string, unknown> | null | undefined;

function scopeText(scope: InitiativeScope, key: string): string {
  const v = scope?.[key];
  return typeof v === 'string' ? v : v == null ? '' : String(v);
}

/** "Average wait before "Leucocytes"", "Rework rate", ... */
export function metricName(metric: string, scope?: InitiativeScope): string {
  const def = metricDef(metric);
  if (!def) return metric.replace(/_/g, ' ');
  const activity = scopeText(scope, 'activity');
  if (def.value === 'activity_wait' && activity) return `Average wait before "${activity}"`;
  if (def.value === 'activity_rework_rate' && activity) return `Rework rate of "${activity}"`;
  if (def.value === 'segment_case_duration') {
    const attr = scopeText(scope, 'attribute');
    const val = scopeText(scope, 'value');
    if (attr && val) return `Average case duration where ${attr} is "${val}"`;
  }
  return def.label;
}

/** A stored value with its unit: "3d 4h", "12.5%", "82%", "$41". */
export function formatMetricValue(metric: string, unit: string | null | undefined, v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return 'not measured';
  const kind = metricDef(metric)?.kind;
  const u = (unit ?? '').trim();
  if (kind === 'duration' || ['s', 'sec', 'seconds'].includes(u)) return formatDuration(v);
  if (kind === 'ratio' && Math.abs(v) <= 1) return `${(v * 100).toFixed(1).replace(/\.0$/, '')}%`;
  const n = v.toLocaleString('en-US', { maximumFractionDigits: Math.abs(v) < 10 ? 2 : 1 });
  if (kind === 'percent' || u === '%') return `${n}%`;
  if (kind === 'money' || u === '$') return `$${n}`;
  if (kind === 'count') return `${n} ${pluralWord(v, 'case')}`;
  return u ? `${n} ${u}` : n;
}

// The create form edits durations in hours and fitness in percent, so nobody
// types or reads raw seconds or a 0-1 ratio.
export interface InputUnit {
  label: string;
  toInput: (stored: number) => number;
  fromInput: (typed: number) => number;
}

const round = (n: number, digits = 2) => Math.round(n * 10 ** digits) / 10 ** digits;

export function inputUnit(metric: string): InputUnit {
  switch (metricDef(metric)?.kind) {
    case 'duration':
      return { label: 'hours', toInput: (s) => round(s / 3600), fromInput: (h) => h * 3600 };
    case 'ratio':
      return { label: '%', toInput: (r) => round(r * 100, 1), fromInput: (p) => p / 100 };
    case 'percent':
      return { label: '%', toInput: (p) => round(p, 1), fromInput: (p) => p };
    case 'money':
      return { label: '$', toInput: (v) => round(v), fromInput: (v) => v };
    default:
      return { label: 'cases', toInput: (v) => round(v), fromInput: (v) => v };
  }
}

/** The unit stored with the initiative, so older readers still format it. */
export function storedUnit(metric: string): string {
  switch (metricDef(metric)?.kind) {
    case 'duration':
      return 'seconds';
    case 'percent':
      return '%';
    case 'money':
      return '$';
    case 'count':
      return 'cases';
    default:
      return '';
  }
}
