import {
  Tags,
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
  Map as MapIcon,
  Cpu,
  Route,
  Wand2,
  CalendarRange,
  Upload,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { buttonClasses } from '@/components/ui';
import { ANALYSIS_ITEMS } from '@/components/AnalysisHub/AnalysisHub';
import { useUIStore } from '@/store';

/* ── Analysis registry ────────────────────────────────────────────────────
 * Every analysis from both catalogs, grouped by intent:
 *   - kind: 'page' opens the full-page route  /${path}/${eventLogId}
 *   - kind: 'hub'  opens the in-page tab       /process/${eventLogId}?tab=analysis&analysis=${id}
 *   - kind: 'project' opens a project tool     /${path}/${projectId}
 *
 * scripts/check-nav-coverage.mjs fails the build when a route in App.tsx is
 * in neither this registry nor navConfig.ts, so a new page can't ship unreachable.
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
  | { kind: 'page'; path: string; /** Query string to append, for example `?tab=map`. */ search?: string }
  | { kind: 'hub'; id: string }
  | { kind: 'project'; path: string }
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
    keywords: src.term ? [...(src.keywords ?? []), src.term] : src.keywords,
  };
}

/** Build a 'page' palette item (full-page navigated analysis). */
function page(
  path: string,
  label: string,
  description: string,
  icon: LucideIcon,
  keywords?: string[],
  search?: string,
): PaletteItem {
  return { kind: 'page', key: path, path, label, description, icon, keywords, search };
}

/** Build a 'project' palette item: a tool that works on a project, not a log. */
function projectTool(
  path: string,
  label: string,
  description: string,
  icon: LucideIcon,
  keywords?: string[],
): PaletteItem {
  return { kind: 'project', key: path, path, label, description, icon, keywords };
}

// Intent-first groups. Every full-page analysis AND every hub item is reachable.
export const ANALYSIS_PALETTE_GROUPS: PaletteGroup[] = [
  {
    label: 'Explore',
    items: [
      // ?tab=map: a link that says "Process Map" must open the 2D map, never
      // the City tab that large logs otherwise auto-land on.
      page('process', 'Process map', 'The discovered flow of your process', MapIcon, ['flow', 'dfg', 'diagram', 'graph', 'model'], '?tab=map'),
      page('process-city', 'Process city', 'Your process as a 3D city', Building2, ['3d', 'skyline', 'city']),
    ],
  },
  {
    label: 'Monitor',
    items: [
      // Mission Control has no sidebar entry of its own, so this registration
      // is how users find it from anywhere in the product.
      page('mission-control', 'Mission control', 'Live command center: priorities, risks and ROI', Gauge, ['dashboard', 'overview', 'kpi', 'home']),
    ],
  },
  {
    label: 'Performance',
    items: [
      page('bottlenecks', 'Bottlenecks', 'Slowest activities and queues', AlertTriangle, ['slow', 'queue', 'wait', 'delay', 'stuck']),
      page('rework', 'Rework', 'Repeated activities per case', Repeat, ['loops', 'repeat', 'ping-pong', 'redo']),
      page('step-roles', 'Step roles', 'Mark scheduled steps, moves between units and returns', Tags, ['step roles', 'roles', 'routine', 'transfer', 'not rework', 'log settings']),
      page('root-cause', 'Root cause', 'Attributes driving slow cases', Search, ['why', 'drivers', 'correlation', 'factors']),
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
      page('conformance', 'Conformance', 'Fitness and precision checks', CheckCircle2, ['fitness', 'deviations', 'compliance', 'model', 'violations']),
      hub('timed-compliance'),
      hub('declare'),
      hub('log-skeleton'),
      hub('four-eyes'),
      hub('ltl-check'),
    ],
  },
  {
    label: 'Behavior and variants',
    items: [
      page('variants', 'Variants', 'Unique process paths', GitBranch, ['paths', 'flows', 'sequences', 'traces']),
      page('drift', 'Concept drift', 'Detect process behavioural shifts', TrendingUp, ['change', 'shift', 'over time']),
      page('dotted-chart', 'Case timelines', 'One row per case, one mark per event', ScatterChart, ['scatter', 'events', 'timeline']),
      page('comparison', 'Compare two groups', 'Split the log by an attribute and compare paths', GitCompareArrows, ['compare', 'diff', 'segments', 'split', 'before', 'after', 'periods']),
      page('compare-logs', 'Compare two logs', 'Two logs side by side: map, variants, numbers', GitCompareArrows, ['diff', 'versus', 'benchmark', 'two logs', 'other log']),
      page('animation', 'Replay', 'Watch cases move through the process', Film, ['replay', 'token', 'movie', 'playback']),
      page('pulse', 'Live process pulse', 'Watch cases flow through the map', Radio, ['live pulse', 'live', 'streaming', 'real-time']),
      hub('efg'),
      hub('clustering'),
      hub('density-clusters'),
    ],
  },
  {
    label: 'Organization',
    items: [
      page('social-network', 'Resource handover network', 'Who hands work to whom', Network, ['social network', 'handover', 'handoff', 'people', 'collaboration']),
      hub('org-roles'),
      hub('sna'),
      hub('agent-mining'),
      hub('staff-assignment'),
    ],
  },
  {
    label: 'Value and prediction',
    items: [
      hub('blueprint'),
      page('health', 'Process health', 'One composite health score', HeartPulse, ['score', 'grade']),
      page('cases-at-risk', 'Cases at risk', 'Predicted SLA breaches, live', ShieldAlert, ['sla', 'breach', 'prediction', 'risk', 'late']),
      page('automation-roi', 'Automation ROI', 'Where automation pays off, in $', Bot, ['savings', 'cost', 'money', 'rpa']),
      page('causal-map', 'Causal influence map', 'What actually causes slowdowns', Workflow, ['causal map', 'causality', 'cause', 'why']),
      page('simulate', 'Simulation', 'What-if modifications', FlaskConical, ['what-if', 'scenario', 'forecast']),
      hub('predictions'),
      hub('counterfactual'),
      hub('monte-carlo'),
      page('sustainability', 'Sustainability', 'CO₂ and ESG footprint', Leaf, ['co2', 'carbon', 'esg', 'green']),
    ],
  },
  {
    label: 'Advanced and data',
    items: [
      page('lineage', 'Lineage and impact', 'What depends on this log', Share2, ['data lineage', 'dependencies', 'provenance']),
      hub('features'),
      hub('sql-sandbox'),
      hub('ask'),
      hub('export-log'),
      hub('case-tags'),
    ],
  },
  {
    label: 'Project tools',
    items: [
      projectTool('task-mining', 'Task mining', 'Discover repeated desktop tasks from recordings', Cpu, ['desktop', 'recordings', 'rpa', 'user actions']),
      projectTool('journeys', 'Journey maps', 'Customer and employee journeys across logs', Route, ['customer journey', 'touchpoints', 'experience']),
      projectTool('builder', 'Event log builder', 'Join tables and build an event log', Wand2, ['etl', 'transform', 'join', 'build', 'tables', 'ocel']),
      projectTool('scheduled-reports', 'Scheduled reports', 'Recurring report emails', CalendarRange, ['email', 'schedule', 'recurring']),
      projectTool('upload', 'Upload a file', 'Add an event log to a project', Upload, ['upload data', 'import', 'csv', 'xes', 'file', 'add log']),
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

/**
 * Route that opens `item`. `targetId` is an event log id for analyses, and a
 * project id for project tools.
 */
export function analysisPath(item: AnalysisPaletteItem, targetId: string): string {
  if (item.kind === 'hub') return `/process/${targetId}?tab=analysis&analysis=${item.id}`;
  return `/${item.path}/${targetId}${item.kind === 'page' ? item.search ?? '' : ''}`;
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
      className={buttonClasses({ size: 'sm', className })}
      title="Search analyses (/ or Ctrl+K, Cmd+K on Mac)"
      data-tour="analysis-palette"
    >
      <BarChart3 size={14} aria-hidden />
      Analyze
      <kbd className="ml-1 hidden items-center gap-0.5 rounded border border-line bg-surface-1 px-1 py-px text-[11px] font-medium text-fg-muted sm:inline-flex">
        {isMac ? <Command size={10} /> : 'Ctrl'}K
      </kbd>
    </button>
  );
}
