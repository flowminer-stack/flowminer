// Pickers list logs by name, and two uploads of the same file share one.
// A name that appears more than once gets its case count and upload date
// (with the time when two came the same day),
// and the project when the picker spans projects (P2-2).

import { plural } from '@/utils/format';

export interface LabelledLog {
  id: string;
  name: string;
  total_cases?: number | null;
  created_at?: string | null;
  project_name?: string | null;
}

function parseIso(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso.includes('T') ? iso : iso.replace(' ', 'T'));
  return Number.isNaN(d.getTime()) ? null : d;
}

const DAY: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric', year: 'numeric' };
const MINUTE: Intl.DateTimeFormatOptions = { ...DAY, hour: 'numeric', minute: '2-digit' };
const SECOND: Intl.DateTimeFormatOptions = { ...MINUTE, second: '2-digit' };

/**
 * When a log was uploaded, precise enough to tell it from its namesakes:
 * the day, plus the time when another log of the same name came the same
 * day (and the seconds when even the minute matches). Null without a date.
 */
export function uploadStamp(
  log: { id?: string; name: string; created_at?: string | null },
  all: { id?: string; name: string; created_at?: string | null }[],
): string | null {
  const d = parseIso(log.created_at);
  if (!d) return null;
  const others = all
    .filter((l) => l !== log && (l.id == null || l.id !== log.id) && l.name === log.name)
    .map((l) => parseIso(l.created_at))
    .filter((x): x is Date => !!x);
  const fmt = (o: Intl.DateTimeFormatOptions, x: Date) => x.toLocaleString('en-US', o);
  for (const opts of [DAY, MINUTE]) {
    const mine = fmt(opts, d);
    if (!others.some((o) => fmt(opts, o) === mine)) return mine;
  }
  return fmt(SECOND, d);
}

export function logOptionLabel(log: LabelledLog, all: LabelledLog[], opts: { withProject?: boolean } = {}): string {
  const parts = [log.name];
  if (opts.withProject && log.project_name) parts.push(log.project_name);
  const twins = all.filter((l) => l.name === log.name).length > 1;
  if (twins) {
    if (log.total_cases != null) parts.push(plural(log.total_cases, 'case'));
    const stamp = uploadStamp(log, all);
    if (stamp) parts.push(`uploaded ${stamp}`);
  }
  return parts.join(' · ');
}
