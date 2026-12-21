// "Is this repeat expected?" on the Rework page sets the step's role in the
// log's settings, so rework rates, findings and Blueprint all follow it.
// Marks used to live in this browser only; those are offered once for
// saving and then dropped.

import type { StepRole, StepRoleRow } from '@/types';

const KEY_PREFIX = 'flowminer-rework-expected::';

function storageKey(eventLogId: string): string {
  return `${KEY_PREFIX}${eventLogId}`;
}

/** Activities marked expected in this browser before the mark was shared. */
export function readBrowserMarks(eventLogId: string): string[] {
  try {
    const raw = JSON.parse(localStorage.getItem(storageKey(eventLogId)) ?? '{}') as Record<string, unknown>;
    return Object.entries(raw)
      .filter(([, v]) => v === true)
      .map(([k]) => k);
  } catch {
    return [];
  }
}

export function clearBrowserMarks(eventLogId: string): void {
  try {
    localStorage.removeItem(storageKey(eventLogId));
  } catch {
    /* localStorage unavailable */
  }
}

/** True when the step does not count as rework: routine or a move between units. */
export function isExpectedRole(role: StepRole | undefined | null): boolean {
  return role === 'routine' || role === 'transfer';
}

/**
 * The role to save when someone marks a step expected or not. `null`
 * removes the person's role, so the rule's role applies again. Returns
 * `undefined` when nothing needs saving.
 */
export function roleForMark(expected: boolean, row: Pick<StepRoleRow, 'role' | 'rule_role' | 'source'> | undefined): StepRole | null | undefined {
  const ruleRole = row?.rule_role ?? 'work';
  const current = row?.role ?? 'work';
  if (expected) {
    if (isExpectedRole(current)) return undefined;
    return ruleRole === 'routine' ? null : 'routine';
  }
  if (!isExpectedRole(current)) return undefined;
  return ruleRole === 'work' ? null : 'work';
}

/** The roles to save for a list of browser marks, skipping steps already expected or not in the log. */
export function rolesForBrowserMarks(marks: string[], rows: StepRoleRow[]): Record<string, StepRole | null> {
  const byActivity = new Map(rows.map((r) => [r.activity, r]));
  const out: Record<string, StepRole | null> = {};
  for (const activity of marks) {
    const row = byActivity.get(activity);
    if (!row) continue;
    const role = roleForMark(true, row);
    if (role !== undefined) out[activity] = role;
  }
  return out;
}
