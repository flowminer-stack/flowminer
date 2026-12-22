import type { LucideIcon } from 'lucide-react';
import {
  ANALYSIS_CATALOGUE,
  HUB_BY_ID,
  LOG_PAGES,
  OCPM_ANALYSES,
  catalogueHintKey,
  catalogueHref,
  type CatalogueEntry,
} from '@/components/AnalysisHub/catalogue';
import { PROJECT_TOOLS, type ProjectTool } from '@/components/Project/projectTools';

/* ── Palette registry ─────────────────────────────────────────────────────
 * What Ctrl K lists besides pages, settings and search results. It is
 * derived, not written by hand: the question groups and log pages come from
 * AnalysisHub/catalogue.ts, the project tools from Project/projectTools.ts.
 * So the catalogue and the palette always show the same groups and names.
 *
 *   - kind 'log'     opens on a standard event log (catalogue entries, log pages)
 *   - kind 'ocel'    opens on an object-centric log (/ocpm/:id)
 *   - kind 'project' opens a project tool (/:tool/:projectId)
 *
 * The global command palette (components/Layout/CommandPalette.tsx) renders
 * these groups. src/test/navCoverage.test.ts checks that every route in
 * App.tsx reachable from navigation has an entry here or in navConfig.ts.
 */

export type AnalysisPaletteItem = {
  /** Stable react key. */
  key: string;
  label: string;
  description: string;
  icon: LucideIcon;
  /** Technical name, searchable. */
  term?: string;
  /** Search aliases: the words users actually type (jargon, synonyms). */
  keywords?: string[];
  /** Flagged "Start here" when no log tells us better. */
  recommended?: boolean;
} & ({ kind: 'log' | 'ocel'; entry: CatalogueEntry } | { kind: 'project'; tool: ProjectTool });

export type AnalysisPaletteGroup = {
  label: string;
  items: AnalysisPaletteItem[];
};

function fromEntry(entry: CatalogueEntry): AnalysisPaletteItem {
  return {
    key: entry.key,
    label: entry.name,
    description: entry.description,
    icon: entry.icon,
    term: entry.term,
    keywords: entry.keywords,
    recommended: entry.target.kind === 'hub' ? !!HUB_BY_ID[entry.target.id]?.recommended : false,
    kind: entry.target.kind === 'ocel' ? 'ocel' : 'log',
    entry,
  };
}

function fromTool(tool: ProjectTool): AnalysisPaletteItem {
  return {
    key: `project-${tool.id}`,
    label: tool.label,
    description: tool.description,
    icon: tool.icon,
    keywords: tool.keywords,
    kind: 'project',
    tool,
  };
}

/** Group label of the log pages in the palette. */
export const LOG_PAGES_GROUP = 'This log';
export const OCPM_GROUP = 'Object-centric analyses';
export const PROJECT_TOOLS_GROUP = 'Project tools';

export const ANALYSIS_PALETTE_GROUPS: AnalysisPaletteGroup[] = [
  ...ANALYSIS_CATALOGUE.map((g) => ({ label: g.title, items: g.entries.map(fromEntry) })),
  { label: LOG_PAGES_GROUP, items: LOG_PAGES.map(fromEntry) },
  { label: OCPM_GROUP, items: OCPM_ANALYSES.map(fromEntry) },
  { label: PROJECT_TOOLS_GROUP, items: PROJECT_TOOLS.map(fromTool) },
];

/** The id that analysis hints and recommendations use for this item. */
export function analysisHintKey(item: AnalysisPaletteItem): string {
  return item.kind === 'project' ? item.key : catalogueHintKey(item.entry);
}

/**
 * Route that opens `item`. `targetId` is an event log id for analyses, and a
 * project id for project tools.
 */
export function analysisPath(item: AnalysisPaletteItem, targetId: string): string {
  return item.kind === 'project' ? item.tool.to(targetId) : catalogueHref(item.entry, targetId);
}
