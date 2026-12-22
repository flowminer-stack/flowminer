// Column role guessing for a file upload, where the backend gives no guess.
// The connection flow gets its guesses from POST /connectors/preview instead.
// Both produce the same RoleGuess shape so the mapper shows them the same way.

import type { RoleGuess, RoleKey } from '@/types';

// The standard XES names come first: an XES file always means those.
const HINTS: Record<RoleKey, string[]> = {
  case: ['case:concept:name', 'case', 'case_id', 'caseid', 'id', 'order', 'ticket', 'incident', 'request', 'trace'],
  activity: ['concept:name', 'activity', 'activity_name', 'event', 'action', 'status', 'step', 'task', 'stage'],
  timestamp: ['time:timestamp', 'timestamp', 'time', 'date', 'datetime', 'created', 'start', 'end'],
  resource: ['org:resource', 'resource', 'user', 'agent', 'employee', 'assigned', 'assignee', 'worker', 'operator', 'performer', 'changed_by'],
  cost: ['cost:total', 'cost', 'price', 'amount', 'value', 'fee', 'total'],
};

const ISO_TIMESTAMP_RE =
  /^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?)?$/;
const EPOCH_RE = /^1\d{9}(\d{3})?$/;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const END_TIME_RE = /(^|[\s_\-.])(complete|completed|completion|end|ended|finish|finished)/;

type Scored = { col: string; score: number; why: string };

function nameGuess(columns: string[], hints: string[], used: Set<string>): Scored | null {
  const avail = columns.filter((c) => !used.has(c));
  const lower = avail.map((c) => c.trim().toLowerCase().replace(/[\s_-]+/g, '_'));
  for (const h of hints) {
    const i = lower.indexOf(h);
    if (i !== -1) return { col: avail[i], score: 0.9, why: 'The column name says so.' };
  }
  for (const h of hints) {
    const i = lower.findIndex((c) => c.includes(h));
    if (i !== -1) return { col: avail[i], score: 0.55, why: 'The column name is close.' };
  }
  return null;
}

function contentGuess(
  role: 'case' | 'activity' | 'timestamp',
  columns: string[],
  rows: Record<string, unknown>[],
  used: Set<string>,
): Scored | null {
  const sample = rows.slice(0, 20);
  if (!sample.length) return null;
  let best: Scored | null = null;
  for (const col of columns) {
    if (used.has(col)) continue;
    const values = sample.map((r) => String(r[col] ?? '').trim());
    let score = 0;
    let why = '';
    if (role === 'timestamp') {
      score = values.filter((v) => ISO_TIMESTAMP_RE.test(v) || EPOCH_RE.test(v)).length / values.length;
      why = 'The values are dates and times.';
      if (score < 0.6) score = 0;
    } else if (role === 'case') {
      const uuid = values.filter((v) => UUID_RE.test(v)).length / values.length;
      const unique = new Set(values).size;
      // A case id repeats across rows but has many values.
      const repeats = unique > 1 && unique < values.length && unique >= values.length * 0.15;
      score = Math.max(uuid, repeats ? 0.6 : 0);
      why = 'Looks like an id that repeats across rows.';
    } else {
      const unique = new Set(values).size;
      if (unique > 1 && unique <= Math.max(3, values.length * 0.4)) {
        score = Math.min(0.7, 0.4 + (1 - unique / values.length) * 0.5);
        why = 'A short list of values that repeat.';
      }
    }
    if (score > 0 && (!best || score > best.score)) best = { col, score, why };
  }
  return best;
}

function level(score: number): RoleGuess['level'] {
  if (score >= 0.8) return 'high';
  if (score >= 0.5) return 'review';
  if (score > 0) return 'low';
  return 'none';
}

/** Guess the case, activity, timestamp, resource and cost columns from the
 *  column names and up to 20 sample rows. */
export function guessRoles(columns: string[], rows: Record<string, unknown>[]): Partial<Record<RoleKey, RoleGuess>> {
  const used = new Set<string>();
  const out: Partial<Record<RoleKey, RoleGuess>> = {};
  for (const role of ['timestamp', 'case', 'activity'] as const) {
    const byName = nameGuess(columns, HINTS[role], used);
    const byContent = contentGuess(role, columns, rows, used);
    let pick: Scored | null = null;
    if (byName && byContent && byName.col === byContent.col) {
      pick = { col: byName.col, score: Math.min(0.99, Math.max(byName.score, byContent.score) + 0.15), why: byContent.why };
    } else {
      pick = byName ?? byContent;
    }
    // A log with a start and an end time per step maps the end time.
    if (role === 'timestamp' && pick && pick.col.toLowerCase().includes('start')) {
      const end = columns.find((c) => {
        const low = c.toLowerCase();
        return !used.has(c) && c !== pick!.col && END_TIME_RE.test(low) && /time|date/.test(low);
      });
      if (end) pick = { ...pick, col: end };
    }
    if (pick) {
      used.add(pick.col);
      out[role] = { column: pick.col, confidence: pick.score, level: level(pick.score), reason: pick.why };
    } else {
      out[role] = { column: null, confidence: 0, level: 'none', reason: '' };
    }
  }
  for (const role of ['resource', 'cost'] as const) {
    const g = nameGuess(columns, HINTS[role], used);
    if (g) {
      used.add(g.col);
      out[role] = { column: g.col, confidence: Math.min(g.score, 0.75), level: level(Math.min(g.score, 0.75)), reason: g.why };
    } else {
      out[role] = {
        column: null,
        confidence: 0,
        level: 'none',
        reason: role === 'cost' ? 'No money column found.' : 'No column for people or systems found.',
      };
    }
  }
  return out;
}
