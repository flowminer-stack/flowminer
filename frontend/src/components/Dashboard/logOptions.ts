// Which event logs a dashboard's widgets may read. A project dashboard offers
// the project's logs; a cross-project dashboard offers every log the user
// can read, from /dashboard-data/sources.

import type { EventLog } from '@/types';
import type { DataSourceLog } from '@/types/dashboardData';

export interface LogChoices {
  /** Project logs. Used when `sources` is null. */
  logs: EventLog[];
  /** Cross-project sources, or null for a project dashboard. */
  sources: DataSourceLog[] | null;
}

/** Log ids a widget can bind to without an extra step such as flattening. */
export function selectableLogIds(choices: LogChoices): string[] {
  if (choices.sources) return choices.sources.filter((s) => s.log_type !== 'ocel').map((s) => s.id);
  return choices.logs.filter((l) => l.case_id_column).map((l) => l.id);
}

export function logLabel(choices: LogChoices, id: string | undefined): string | undefined {
  if (!id) return undefined;
  if (choices.sources) return choices.sources.find((s) => s.id === id)?.name;
  return choices.logs.find((l) => l.id === id)?.name;
}

const LAST_LOG_KEY = 'flowminer:dashboard:last-event-log';

export function rememberLog(id: string) {
  try {
    localStorage.setItem(LAST_LOG_KEY, id);
  } catch {
    // Storage can be full or blocked; remembering is a convenience.
  }
}

/**
 * Starting log for a new widget: the only log when there is one, else the
 * last one used if it is still on offer, else none.
 */
export function initialLog(choices: LogChoices): string {
  const ids = selectableLogIds(choices);
  if (ids.length === 1) return ids[0];
  let last: string | null = null;
  try {
    last = localStorage.getItem(LAST_LOG_KEY);
  } catch {
    last = null;
  }
  if (last && (ids.includes(last) || choices.logs.some((l) => l.id === last))) return last;
  return '';
}
