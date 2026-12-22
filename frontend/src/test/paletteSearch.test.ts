/**
 * Ctrl K search: multi-word queries match on all words in any order, the
 * synonyms from the IA review find their pages, and a query with no match
 * still gets suggestions.
 */
import { describe, expect, it } from 'vitest';
import { ANALYSIS_PALETTE_GROUPS, type AnalysisPaletteItem } from '@/components/Layout/paletteRegistry';
import { NAV_SECTIONS } from '@/components/Layout/navConfig';
import { buildCommands } from '@/components/Layout/paletteCommands';
import { closestMatches, rankMatches, scoreMatch, type SearchFields } from '@/components/Layout/paletteSearch';

type Hit = { label: string; fields: SearchFields };

const items: Hit[] = ANALYSIS_PALETTE_GROUPS.flatMap((g) =>
  g.items.map((i: AnalysisPaletteItem) => ({
    label: i.label,
    fields: { label: i.label, term: i.term, keywords: i.keywords, description: i.description },
  })),
);
const pages: Hit[] = NAV_SECTIONS.flatMap((s) =>
  s.items.map((i) => ({ label: i.label, fields: { label: i.label, keywords: i.keywords, description: i.hint } })),
);
const commands: Hit[] = buildCommands({
  go: () => {},
  goTo: () => {},
  theme: 'light',
  toggleTheme: () => {},
  signOut: () => {},
  projectId: null,
  slaLogs: [],
  pickSlaLog: () => {},
}).map((c) => ({ label: c.label, fields: { label: c.label, keywords: c.keywords, description: c.detail } }));
const everything = [...items, ...pages, ...commands];

const search = (q: string) => rankMatches(q, everything, (h) => h.fields).map((h) => h.label);

describe('palette search', () => {
  it('matches every word, in any order', () => {
    expect(search('slow steps')).toContain('Bottlenecks');
    expect(search('steps slow')).toContain('Bottlenecks');
    expect(search('why are cases late')).toEqual(expect.arrayContaining(['Cases at risk', 'Root cause']));
    expect(search('two groups compare')[0]).toBe('Compare two groups');
  });

  it('does not match when one word matches nowhere', () => {
    expect(scoreMatch('bottlenecks zebra', { label: 'Bottlenecks' })).toBeNull();
  });

  it.each([
    ['bpmn', 'BPMN model'],
    ['bpmn', 'Conformance'],
    ['happy path', 'Happy path'],
    ['main path', 'Happy path'],
    ['opera', 'Waits between objects'],
    ['sla target', 'Change SLA target'],
    ['new project', 'New project'],
    ['create project', 'New project'],
    ['upload', 'Add a log'],
    ['connect jira', 'Connect a system'],
    ['step roles', 'Step roles'],
    ['mission control', 'Priorities'],
    ['lineage', 'What uses this log'],
    ['benchmark', 'Compare logs'],
    ['ocel', 'Object-centric logs'],
    ['concept drift', 'Process changes over time'],
    ['timing', 'Waiting times'],
    ['automation candidates', 'Steps to automate'],
    ['invite colleague', 'Invite a user'],
  ])('"%s" finds %s', (q, label) => {
    expect(search(q)).toContain(label);
  });

  it('ranks a label match above keyword and description matches', () => {
    expect(search('compare logs')[0]).toBe('Compare logs');
    expect(search('priorities')[0]).toBe('Priorities');
  });

  it('suggests the closest items when nothing matches', () => {
    expect(search('bottlenek')).toEqual([]);
    const near = closestMatches('bottlenek', everything, (h) => h.fields).map((h) => h.label);
    expect(near).toContain('Bottlenecks');
    const partial = closestMatches('slow zebra', everything, (h) => h.fields).map((h) => h.label);
    expect(partial).toContain('Bottlenecks');
  });
});
