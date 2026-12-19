import { formatDistanceToNow, format, parseISO } from 'date-fns';

const DURATION_UNITS: [number, string][] = [
  [86400, 'd'],
  [3600, 'h'],
  [60, 'm'],
  [1, 's'],
];

export function formatDuration(seconds: number): string {
  if (seconds < 0) return '—';
  if (seconds === 0) return '0s';

  if (seconds < 1) {
    return `${(seconds * 1000).toFixed(0)}ms`;
  }

  if (seconds < 60) {
    return `${seconds.toFixed(1)}s`;
  }

  const parts: string[] = [];
  let remaining = Math.floor(seconds);

  for (const [unit, label] of DURATION_UNITS) {
    if (remaining >= unit) {
      const count = Math.floor(remaining / unit);
      parts.push(`${count}${label}`);
      remaining %= unit;
    }
    if (parts.length === 2) break;
  }

  return parts.join(' ');
}

export function formatNumber(n: number): string {
  if (n === undefined || n === null || isNaN(n)) return '—';
  return n.toLocaleString('en-US');
}

export function formatPercentage(n: number, decimals: number = 1): string {
  if (n === undefined || n === null || isNaN(n)) return '—';
  return `${(n * 100).toFixed(decimals)}%`;
}

export function formatRelativeTime(date: string): string {
  if (!date) return '—';
  try {
    const parsed = typeof date === 'string' ? parseISO(date) : date;
    return formatDistanceToNow(parsed, { addSuffix: true });
  } catch {
    return '—';
  }
}

export function formatDate(date: string): string {
  if (!date) return '—';
  try {
    const parsed = typeof date === 'string' ? parseISO(date) : date;
    return format(parsed, 'MMM d, yyyy');
  } catch {
    return '—';
  }
}

export function formatDateTime(date: string): string {
  if (!date) return '—';
  try {
    const parsed = typeof date === 'string' ? parseISO(date) : date;
    return format(parsed, 'MMM d, yyyy HH:mm');
  } catch {
    return '—';
  }
}

export function severityColor(severity: string): string {
  switch (severity?.toLowerCase()) {
    case 'critical':
    case 'high':
      return 'text-danger bg-danger border-danger';
    case 'medium':
    case 'moderate':
      return 'text-warning bg-warning border-warning';
    case 'low':
      return 'text-success bg-success border-success';
    case 'info':
      return 'text-accent bg-accent border-accent';
    default:
      return 'text-slate-600 bg-slate-50 border-slate-200';
  }
}

export function truncate(str: string, max: number): string {
  if (!str) return '';
  if (str.length <= max) return str;
  return str.slice(0, max - 1) + '\u2026';
}

export function performanceLabel(color: string): { label: string; className: string } {
  switch (color) {
    case 'green':
    case '#22c55e':
      return { label: 'Fast', className: 'text-success bg-success' };
    case 'yellow':
    case '#eab308':
      return { label: 'Normal', className: 'text-warning bg-warning' };
    case 'red':
    case '#ef4444':
      return { label: 'Slow', className: 'text-danger bg-danger' };
    default:
      return { label: 'Unknown', className: 'text-slate-600 bg-slate-50' };
  }
}

export function parseCronToHuman(cron: string): string {
  if (!cron) return '';
  const parts = cron.trim().split(/\s+/);
  if (parts.length !== 5) return cron;

  const [minute, hour, dayOfMonth, month, dayOfWeek] = parts;

  if (minute === '*' && hour === '*') return 'Every minute';
  if (minute === '0' && hour === '*') return 'Every hour';
  if (minute === '*/5') return 'Every 5 minutes';
  if (minute === '*/15') return 'Every 15 minutes';
  if (minute === '*/30') return 'Every 30 minutes';
  if (minute === '0' && hour === '0' && dayOfMonth === '*' && month === '*' && dayOfWeek === '*')
    return 'Daily at midnight';
  if (minute === '0' && hour !== '*' && dayOfMonth === '*' && month === '*' && dayOfWeek === '*')
    return `Daily at ${hour}:00`;
  if (dayOfWeek === '1' && dayOfMonth === '*') return `Weekly on Monday at ${hour}:${minute.padStart(2, '0')}`;
  if (dayOfMonth === '1' && month === '*' && dayOfWeek === '*')
    return `Monthly on the 1st at ${hour}:${minute.padStart(2, '0')}`;

  return cron;
}

/**
 * A count with its noun: "1 case", "3 cases". Pass the plural form for
 * irregular nouns: plural(n, 'activity', 'activities').
 */
export function plural(n: number, singular: string, pluralForm = `${singular}s`): string {
  return `${n.toLocaleString('en-US')} ${pluralWord(n, singular, pluralForm)}`;
}

/** Just the noun for a count: pluralWord(1, 'case') is "case". */
export function pluralWord(n: number, singular: string, pluralForm = `${singular}s`): string {
  return n === 1 ? singular : pluralForm;
}
