/**
 * The Rework page's "Is this repeat expected?" writes the step role, so the
 * mark counts everywhere. Old browser-only marks become roles once.
 */
import { describe, expect, it } from 'vitest';
import { roleForMark, rolesForBrowserMarks } from '@/components/Rework/expectedRepeats';
import type { StepRoleRow } from '@/types';

const row = (activity: string, role: StepRoleRow['role'], rule_role: StepRoleRow['role'], source: StepRoleRow['source']): StepRoleRow => ({
  activity, role, rule_role, source, rule_reason: null, events: 10, set_by: source === 'person' ? 'Ana' : null,
});

describe('roleForMark', () => {
  it('marks a normal step routine', () => {
    expect(roleForMark(true, row('Lab', 'work', 'work', 'default'))).toBe('routine');
  });
  it('puts a step the rule calls routine back on the rule', () => {
    expect(roleForMark(true, row('CRP', 'work', 'routine', 'person'))).toBeNull();
  });
  it('does nothing when the step already is not rework', () => {
    expect(roleForMark(true, row('CRP', 'routine', 'routine', 'rule'))).toBeUndefined();
    expect(roleForMark(true, row('Move', 'transfer', 'work', 'person'))).toBeUndefined();
  });
  it('treats a person-set routine step as rework again by removing the role', () => {
    expect(roleForMark(false, row('Lab', 'routine', 'work', 'person'))).toBeNull();
  });
  it('overrides the rule with work when the rule says routine', () => {
    expect(roleForMark(false, row('CRP', 'routine', 'routine', 'rule'))).toBe('work');
  });
});

describe('rolesForBrowserMarks', () => {
  it('saves only marks that change something and exist in the log', () => {
    const rows = [row('Lab', 'work', 'work', 'default'), row('CRP', 'routine', 'routine', 'rule')];
    expect(rolesForBrowserMarks(['Lab', 'CRP', 'Gone'], rows)).toEqual({ Lab: 'routine' });
  });
});
