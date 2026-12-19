// Formatting helpers shared by the dashboard widgets.

import { format as fmtDate } from 'date-fns';
import { formatDuration } from '@/utils/format';
import type { BucketUnit, MetricUnit } from '@/types/dashboardData';

/** Full-precision value for a KPI headline or a tooltip. */
export function formatMetric(value: number | null | undefined, unit: MetricUnit): string {
  if (value == null || Number.isNaN(value)) return '–';
  switch (unit) {
    case 'seconds':
      return formatDuration(value);
    case 'ratio':
      return `${(value * 100).toFixed(1)}%`;
    case 'count':
      return Math.round(value).toLocaleString('en-US');
    case 'currency':
      return value.toLocaleString('en-US', { maximumFractionDigits: 2, minimumFractionDigits: 2 });
    case 'number':
    default:
      return value.toLocaleString('en-US', { maximumFractionDigits: 2 });
  }
}

/** Short value for axis ticks. */
export function formatAxis(value: number, unit: MetricUnit): string {
  if (unit === 'seconds') return formatDurationShort(value);
  if (unit === 'ratio') return `${Math.round(value * 100)}%`;
  return compactNumber(value);
}

export function compactNumber(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 1e9) return `${trimZeros((value / 1e9).toFixed(1))}B`;
  if (abs >= 1e6) return `${trimZeros((value / 1e6).toFixed(1))}M`;
  if (abs >= 1e4) return `${trimZeros((value / 1e3).toFixed(0))}k`;
  if (abs >= 1e3) return `${trimZeros((value / 1e3).toFixed(1))}k`;
  if (Number.isInteger(value)) return String(value);
  return trimZeros(value.toFixed(abs < 1 ? 2 : 1));
}

function trimZeros(s: string): string {
  return s.includes('.') ? s.replace(/\.?0+$/, '') : s;
}

/** One unit, rounded: "3d", "5h", "12m", "40s". */
export function formatDurationShort(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0';
  if (seconds >= 86400) return `${trimZeros((seconds / 86400).toFixed(seconds >= 864000 ? 0 : 1))}d`;
  if (seconds >= 3600) return `${trimZeros((seconds / 3600).toFixed(seconds >= 36000 ? 0 : 1))}h`;
  if (seconds >= 60) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds)}s`;
}

/**
 * Parse the calendar date of an ISO bucket start. The backend sends bucket
 * starts at midnight, so reading the date part avoids a timezone shift that
 * would label a bucket with the previous day west of UTC.
 */
export function bucketDate(iso: string): Date {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  if (!m) return new Date(iso);
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

/**
 * Build tick and tooltip formatters for a time series. Labels include the
 * year when the series spans more than one calendar year or when its data
 * is not from the current year.
 */
export function timeFormatters(points: string[], bucket: BucketUnit) {
  const years = new Set(points.map((p) => bucketDate(p).getFullYear()));
  const thisYear = new Date().getFullYear();
  const withYear = years.size > 1 || (years.size === 1 && !years.has(thisYear));

  const tick = (iso: string) => {
    const d = bucketDate(iso);
    if (bucket === 'month') return fmtDate(d, withYear ? 'MMM yyyy' : 'MMM');
    return fmtDate(d, withYear ? 'd MMM yyyy' : 'd MMM');
  };
  const full = (iso: string) => {
    const d = bucketDate(iso);
    if (bucket === 'month') return fmtDate(d, 'MMMM yyyy');
    if (bucket === 'week') return `Week of ${fmtDate(d, 'd MMM yyyy')}`;
    return fmtDate(d, 'EEE d MMM yyyy');
  };
  return { tick, full, withYear };
}

/** "13.8%" with an explicit sign. */
export function formatChange(pct: number): string {
  const sign = pct > 0 ? '+' : pct < 0 ? '−' : '';
  const abs = Math.abs(pct);
  return `${sign}${abs >= 100 ? abs.toFixed(0) : abs.toFixed(1)}%`;
}

/** Tone of a change given which direction is good. */
export function changeTone(pct: number | null, lowerIsBetter: boolean): 'good' | 'bad' | 'flat' {
  if (pct == null || Math.abs(pct) < 0.05) return 'flat';
  const improved = lowerIsBetter ? pct < 0 : pct > 0;
  return improved ? 'good' : 'bad';
}

/** "4 Jan 2024" from an ISO timestamp, or a dash. */
export function shortDate(iso: string | null | undefined): string {
  if (!iso) return '–';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '–';
  return fmtDate(d, 'd MMM yyyy');
}

/** "1 case", "3 cases". The shared helper from utils/format under its older name here. */
export { plural as pluralize } from '@/utils/format';
