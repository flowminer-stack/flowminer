import {
  BarChart3,
  GitBranch,
  AlertTriangle,
  CheckCircle2,
  Search,
  ScatterChart,
  Network,
  Repeat,
  GitCompareArrows,
  FlaskConical,
  Leaf,
  Film,
  TrendingUp,
  Bot,
  Workflow,
  Radio,
  Building2,
  HeartPulse,
  ShieldAlert,
  Share2,
  Gauge,
  Command,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import clsx from 'clsx';
import { ANALYSIS_ITEMS } from '@/components/AnalysisHub/AnalysisHub';
import { useUIStore } from '@/store';

/* ── Analysis registry ────────────────────────────────────────────────────
 * Every analysis from both catalogs, grouped by intent:
 *   - kind: 'page' opens the full-page route  /${path}/${eventLogId}
 *   - kind: 'hub'  opens the in-page tab       /process/${eventLogId}?tab=analysis&analysis=${id}
 *
 * The global command palette (components/Layout/CommandPalette.tsx) renders
 * this registry next to entity search results. It is mounted once by Layout
 * and opened through the UI store (openPalette/togglePalette): the header
 * search trigger, the process-view "Analyze" button below, the active-log
 * quick links, "/" and Cmd/Ctrl+K all open that same instance.
 */

export type AnalysisPaletteItem = {
  /** Stable react key (path for pages, id for hub items). */
  key: string;
  label: string;
  description: string;
  icon: LucideIcon;
  /** Search aliases: the words users actually type (jargon, synonyms). */
  keywords?: string[];
} & (
  | { kind: 'page'; path: string }
  | { kind: 'hub'; id: string }
);

export type AnalysisPaletteGroup = {
  label: string;
  items: AnalysisPaletteItem[];
};

type PaletteItem = AnalysisPaletteItem;
type PaletteGroup = AnalysisPaletteGroup;

// Quick lookup of the hub catalog so each grouped reference keeps its own
// icon/label/description from AnalysisHub (single source of truth).
export const HUB_BY_ID = Object.fromEntries(ANALYSIS_ITEMS.map((i) => [i.id, i]));

/** Build a 'hub' palette item from an ANALYSIS_ITEMS id (preserves icon/copy). */
function hub(id: string): PaletteItem {
  const src = HUB_BY_ID[id];
  return {
    kind: 'hub',
    key: id,
    id,
    label: src.label,
    description: src.description,
    icon: src.icon,
    keywords: src.keywords,
  };
}

/** Build a 'page' palette item (full-page navigated analysis). */
function page(
  path: string,
  label: string,
  description: string,
  icon: LucideIcon,
  keywords?: string[],
): PaletteItem {
  return { kind: 'page', key: path, path, label, description, icon, keywords };
}

// Intent-first groups. Every full-page analysis AND every hub item is reachable.
export const ANALYSIS_PALETTE_GROUPS: PaletteGroup[] = [
  {
    label: 'Monitor',
    items: [
      // Mission Control has no sidebar entry of its own, so this registration
      // is how users find it from anywhere in the product.
      page('mission-control', 'Mission Control', 'Live command center: priorities, risks & ROI', Gauge, ['dashboard', 'overview', 'kpi', 'home']),
    ],
  },
  {
    label: 'Performance',
    items: [
      page('bottlenecks', 'Bottlenecks', 'Slowest activities & queues', AlertTriangle, ['slow', 'queue', 'wait', 'delay', 'stuck']),
      page('rework', 'Rework', 'Repeated activities per case', Repeat, ['loops', 'repeat', 'ping-pong', 'redo']),
      page('root-cause', 'Root Cause', 'Attributes driving slow cases', Search, ['why', 'drivers', 'correlation', 'factors']),
      hub('performance-dfg'),
      hub('temporal-profile'),
      hub('spectrum'),
      hub('case-overlap'),
      hub('batch-detection'),
      hub('calendar-heatmap'),
    ],
  },
  {
    label: 'Conformance',
    items: [
      page('conformance', 'Conformance', 'Fitness & precision checks', CheckCircle2, ['fitness', 'deviations', 'compliance', 'model', 'violations']),
      hub('timed-compliance'),
      hub('declare'),
      hub('log-skeleton'),
      hub('four-eyes'),
    ],
  },
  {
    label: 'Behavior & Variants',
    items: [
      page('variants', 'Variants', 'Unique process paths', GitBranch, ['paths', 'flows', 'sequences', 'traces']),
      page('drift', 'Concept Drift', 'Detect process behavioural shifts', TrendingUp, ['change', 'shift', 'over time']),
      page('dotted-chart', 'Dotted Chart', 'Events plotted over time', ScatterChart, ['scatter', 'events', 'timeline']),
      page('comparison', 'Compare', 'Diff two time periods', GitCompareArrows, ['diff', 'before', 'after', 'periods']),
      page('compare-logs', 'Compare two logs', 'Two logs side by side: map, variants, numbers', GitCompareArrows, ['diff', 'versus', 'benchmark', 'two logs', 'other log']),
      page('animation', 'Animation Theater', 'Full-screen replay with timeline scrubber & speed control', Film, ['replay', 'token', 'movie', 'playback']),
      page('pulse', 'Live Pulse', 'Watch cases flow through the map', Radio, ['live', 'streaming', 'real-time']),
      hub('efg'),
      hub('clustering'),
    ],
  },
  {
    label: 'Organization',
    items: [
      page('social-network', 'Social Network', 'Resource handover graph', Network, ['handover', 'handoff', 'people', 'collaboration']),
      hub('org-roles'),
      hub('sna'),
      hub('agent-mining'),
    ],
  },
  {
    label: 'Value & Prediction',
    items: [
      page('health', 'Process Health', 'One composite health score', HeartPulse, ['score', 'grade']),
      page('cases-at-risk', 'Cases at Risk', 'Predicted SLA breaches, live', ShieldAlert, ['sla', 'breach', 'prediction', 'risk', 'late']),
      page('automation-roi', 'Automation ROI', 'Where automation pays off, in $', Bot, ['savings', 'cost', 'money', 'rpa']),
      page('causal-map', 'Causal Map', 'What actually causes slowdowns', Workflow, ['causality', 'cause', 'why']),
      page('simulate', 'Simulate', 'What-if modifications', FlaskConical, ['what-if', 'scenario', 'forecast']),
      page('sustainability', 'Sustainability', 'CO₂ & ESG footprint', Leaf, ['co2', 'carbon', 'esg', 'green']),
    ],
  },
  {
    label: 'Object-Centric',
    items: [
      page('process-city', 'Process City', 'Your process as a 3D city', Building2, ['3d', 'ocel', 'object-centric']),
    ],
  },
  {
    label: 'Advanced & Data',
    items: [
      page('lineage', 'Data Lineage', 'What depends on this log', Share2, ['dependencies', 'provenance']),
      hub('features'),
      hub('sql-sandbox'),
      hub('ask'),
    ],
  },
];

// Dev-time guard: every catalog item must appear exactly once so a future
// addition to either source can't silently drop out of the palette.
if (import.meta.env?.DEV) {
  const referenced = new Set(
    ANALYSIS_PALETTE_GROUPS.flatMap((g) => g.items).filter((i) => i.kind === 'hub').map((i) => i.key),
  );
  const missing = ANALYSIS_ITEMS.filter((i) => !referenced.has(i.id)).map((i) => i.id);
  if (missing.length) {
    // eslint-disable-next-line no-console
    console.warn('[AnalysisPalette] hub items not surfaced:', missing);
  }
}

/** The id that analysis hints and recommendations use for this item. */
export function analysisHintKey(item: AnalysisPaletteItem): string {
  return item.kind === 'hub' ? item.id : item.path;
}

/** Route that opens `item` on the given event log. */
export function analysisPath(item: AnalysisPaletteItem, eventLogId: string): string {
  return item.kind === 'page'
    ? `/${item.path}/${eventLogId}`
    : `/process/${eventLogId}?tab=analysis&analysis=${item.id}`;
}

/**
 * Visible trigger for the palette in the process-view toolbar. It opens the
 * one global command palette and does not render a modal itself.
 */
export function AnalysisPaletteButton({ className }: { className?: string }) {
  const openPalette = useUIStore((s) => s.openPalette);
  const isMac =
    typeof navigator !== 'undefined' && /Mac|iPhone|iPad|iPod/.test(navigator.platform);
  return (
    <button
      onClick={openPalette}
      className={clsx('btn-secondary text-[12px]', className)}
      title="Search analyses (/ or Ctrl+K, Cmd+K on Mac)"
      data-tour="analysis-palette"
    >
      <BarChart3 size={13} />
      Analyze
      <kbd className="ml-1 hidden items-center gap-0.5 rounded border border-line bg-surface-1 px-1 py-px text-[9px] font-medium text-fg-faint sm:inline-flex">
        {isMac ? <Command size={9} /> : 'Ctrl'}K
      </kbd>
    </button>
  );
}
