/**
 * The analysis taxonomy. One module, read by the "All analyses" catalogue,
 * the command palette (Ctrl K) and the log header, so a group name or a label
 * can't differ between them.
 *
 * Groups are the questions a user would ask, not the methods. To file a new
 * analysis, pick the question whose answer it gives first and add the other
 * question's words as keywords. Something that changes or describes the log
 * (tags, export, lineage, health) is not an analysis; it goes in LOG_PAGES.
 *
 * This file holds data only (no React components), so the palette can load
 * it without pulling in every analysis module.
 */
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bone,
  Bot,
  Building2,
  Calendar,
  CalendarDays,
  CheckCircle2,
  ClipboardList,
  Clock,
  Database,
  Dices,
  Download,
  Eye,
  FileCheck,
  FileDown,
  Film,
  FlaskConical,
  Gauge,
  GitBranch,
  GitCompareArrows,
  GitFork,
  HeartPulse,
  Hourglass,
  Layers,
  ListChecks,
  Map as MapIcon,
  MessageSquare,
  Network,
  PieChart,
  Radio,
  Repeat,
  Route,
  ScatterChart,
  Search,
  Share2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Tags,
  Timer,
  TrendingUp,
  UserCheck,
  Users,
  Wand2,
  Workflow,
  Leaf,
  type LucideIcon,
} from 'lucide-react';

/** A hub analysis: it opens inside the log's "All analyses" tab. */
export interface HubAnalysis {
  id: string;
  label: string;
  icon: LucideIcon;
  /** Outcome-first copy: "see / find / spot ...", not the algorithm name. Shown on the catalogue card. */
  description: string;
  /** The longer line under the title when the analysis is open. Defaults to `description`. */
  subtitle?: string;
  /** The module still prints its own subtitle, so the header leaves it out. */
  subtitleInModule?: boolean;
  /** Search aliases: the words users actually type (jargon, synonyms, tool names). */
  keywords?: string[];
  /** The technical name for analysts who know it ("DECLARE constraints"). Shown small and searchable. */
  term?: string;
  /** A good first analysis to try. */
  recommended?: boolean;
  /** The view sends the filter chips to its endpoint. */
  appliesFilters?: boolean;
}

export const HUB_ANALYSES: HubAnalysis[] = [
  {
    id: 'performance-dfg',
    label: 'Performance map',
    icon: Timer,
    description: 'Wait and work time on every step and hand-off.',
    subtitle: 'Average time between every pair of steps. Rows are where a case is, columns where it goes next.',
    keywords: ['slow', 'wait', 'duration', 'cycle time', 'dfg'],
    recommended: true,
    appliesFilters: true,
  },
  {
    id: 'temporal-profile',
    label: 'Timing variability',
    icon: Clock,
    description: 'Hand-offs with unusually variable timing.',
    subtitle: 'The usual time between two steps, and the cases that fall far outside it.',
    keywords: ['variance', 'deviation', 'outlier', 'timing', 'temporal profile'],
    appliesFilters: true,
  },
  {
    id: 'spectrum',
    label: 'Hand-off timeline',
    term: 'Performance spectrum',
    icon: Activity,
    description: 'Per-case timeline showing where time goes.',
    keywords: ['gantt', 'timeline', 'spectrum', 'perf spectrum', 'performance spectrum'],
    appliesFilters: true,
  },
  {
    id: 'case-overlap',
    label: 'Workload',
    icon: BarChart3,
    description: 'How many cases run at once over time.',
    subtitle: 'How many cases are open at the same time, from first to last event.',
    keywords: ['case overlap', 'load', 'wip', 'concurrency', 'work in progress'],
    appliesFilters: true,
  },
  {
    id: 'batch-detection',
    label: 'Batch detection',
    icon: Layers,
    description: 'Work that piles up and is handled in batches.',
    keywords: ['batching', 'queue', 'pile up'],
    appliesFilters: true,
  },
  {
    id: 'calendar-heatmap',
    label: 'Calendar',
    icon: CalendarDays,
    description: 'Activity volume by weekday and hour.',
    subtitle: 'When events happen, by weekday and hour.',
    keywords: ['heatmap', 'weekday', 'hour', 'busy', 'workload'],
  },
  {
    id: 'timed-compliance',
    label: 'SLA and timing rules',
    icon: ShieldCheck,
    description: 'No-code time limits, no model needed.',
    keywords: ['sla', 'deadline', 'compliance', 'rules'],
  },
  {
    id: 'declare',
    label: 'Rules your cases follow',
    term: 'DECLARE constraints',
    icon: FileCheck,
    description: 'Discover the rules your cases already follow.',
    keywords: ['constraints', 'rules', 'declarative', 'declare', 'declare rules'],
    appliesFilters: true,
  },
  {
    id: 'log-skeleton',
    label: 'Always or never together',
    term: 'Log skeleton',
    icon: Bone,
    description: 'Steps that always or never go together.',
    keywords: ['ordering', 'always', 'never', 'invariants', 'log skeleton'],
    appliesFilters: true,
  },
  {
    id: 'four-eyes',
    label: 'Separation of duties',
    term: 'Four-eyes principle',
    icon: Eye,
    description: 'Same person doing two steps that need two people.',
    keywords: ['segregation of duties', 'fraud', 'approval', 'audit', 'four-eyes', 'four eyes', 'sod'],
    appliesFilters: true,
  },
  {
    id: 'efg',
    label: 'What happens later',
    term: 'Eventually-follows graph',
    icon: GitFork,
    description: 'Which steps follow which, even far apart.',
    subtitle: 'How often one step happens anywhere after another in the same case, not just straight after.',
    keywords: ['order', 'precedence', 'follows', 'eventually-follows', 'eventually follows', 'efg'],
    appliesFilters: true,
  },
  {
    id: 'clustering',
    label: 'Case clusters',
    icon: PieChart,
    description: 'Group similar cases into process families.',
    subtitle: 'Too many variants to read one by one. Clustering folds near-identical cases into a few process families.',
    keywords: ['segments', 'groups', 'similar', 'clusters'],
    appliesFilters: true,
  },
  {
    id: 'org-roles',
    label: 'Org roles',
    icon: Users,
    description: 'Roles found from who does what.',
    keywords: ['teams', 'staff', 'people', 'who'],
    appliesFilters: true,
  },
  {
    id: 'sna',
    label: 'Network measures per person',
    term: 'Social network analysis',
    icon: Network,
    description: 'Centrality and reach for each person or system.',
    keywords: ['collaboration measures', 'handover', 'handoff', 'social network', 'collaboration', 'sna', 'centrality'],
    appliesFilters: true,
  },
  {
    id: 'agent-mining',
    label: 'People and bots',
    term: 'Agent mining',
    icon: Bot,
    description: 'How people and systems act on cases.',
    keywords: ['bots', 'rpa', 'robots', 'automation', 'agent mining', 'agents'],
  },
  {
    id: 'ask',
    label: 'Ask',
    icon: MessageSquare,
    description: 'Plain-English questions, answered with a chart.',
    keywords: ['ai', 'question', 'natural language', 'chat'],
    recommended: true,
  },
  {
    id: 'sql-sandbox',
    label: 'SQL sandbox',
    icon: Database,
    description: 'Run SELECT queries on the log.',
    keywords: ['query', 'duckdb', 'select'],
  },
  {
    id: 'features',
    label: 'Case table for ML',
    term: 'Feature export',
    icon: Download,
    description: 'Per-case features as CSV for ML or BI.',
    keywords: ['csv', 'ml', 'machine learning', 'export', 'download', 'feature export', 'features'],
    appliesFilters: true,
  },
  // R-006: analyses that had a backend and no page.
  { id: 'ltl-check', label: 'Rule check', icon: ListChecks, description: 'Order and must-happen rules for every case.', keywords: ['ltl', 'rule', 'before', 'after', 'compliance', 'property'], appliesFilters: true },
  { id: 'density-clusters', label: 'Outlier cases', icon: ScatterChart, description: 'Cases that fit no group.', keywords: ['dbscan', 'outliers', 'density', 'clusters', 'anomaly'], appliesFilters: true },
  { id: 'staff-assignment', label: 'Who does what', icon: UserCheck, description: 'People and teams by activity.', keywords: ['staff', 'assignment', 'people', 'resources', 'who'], appliesFilters: true },
  { id: 'predictions', label: 'Predictions', icon: Sparkles, description: 'Next step and time left for each case.', keywords: ['predict', 'next activity', 'remaining time', 'outcome', 'suffix', 'forecast'] },
  { id: 'counterfactual', label: 'Make a case fit', icon: Wand2, description: 'The smallest change that brings a case in line.', keywords: ['counterfactual', 'what if', 'fix', 'deviation'], appliesFilters: true },
  { id: 'monte-carlo', label: 'Simulation ranges', icon: Dices, description: 'Rerun a what-if to see how much it moves.', keywords: ['monte carlo', 'simulation', 'uncertainty', 'range', 'what if'] },
  { id: 'export-log', label: 'Export log', icon: FileDown, description: 'Original file, XES or simulation inputs.', keywords: ['xes', 'download', 'export', 'digital twin', 'simulation parameters'] },
  { id: 'case-tags', label: 'Case tags', icon: Tags, description: 'Label cases and see tags added by rules.', keywords: ['tags', 'labels', 'annotate'] },
  {
    id: 'blueprint',
    label: 'Blueprint',
    icon: ClipboardList,
    description: 'What to fix or automate first, with a yearly saving.',
    subtitle: 'Waits, repeats, automation candidates and off-path cases, ranked by the time or money each could save in a year.',
    keywords: ['roadmap', 'savings', 'roi', 'priorities', 'opportunities', 'fix first', 'automate', 'report', 'business case'],
    appliesFilters: true,
  },
];
export const HUB_BY_ID: Record<string, HubAnalysis> = Object.fromEntries(HUB_ANALYSES.map((i) => [i.id, i]));

// ─── Catalogue entries ─────────────────────────────────────────────────────

/** Where an entry opens, for the log it runs on. */
export type CatalogueTarget =
  /** Inside the "All analyses" tab: /process/:id?tab=analysis&analysis=:id */
  | { kind: 'hub'; id: string }
  /** Its own log route: /:path/:logId plus `search`. */
  | { kind: 'page'; path: string; search?: string }
  /** An object-centric analysis: /ocpm/:logId?tab=analysis&analysis=:id */
  | { kind: 'ocel'; id: string }
  /** Anything else that takes the log id. `path` is the first route segment. */
  | { kind: 'link'; path: string; href: (logId: string) => string };

export interface CatalogueEntry {
  key: string;
  name: string;
  /** Technical name shown small under `name`, and searchable. */
  term?: string;
  description: string;
  /** One line on when to pick this over its neighbours. */
  useWhen?: string;
  icon: LucideIcon;
  target: CatalogueTarget;
  keywords?: string[];
  /** Shown as "Opens the Map tab" on the card. */
  opensTab?: string;
}

export interface CatalogueGroup {
  title: string;
  entries: CatalogueEntry[];
}

function hub(id: string, extra: Partial<CatalogueEntry> = {}): CatalogueEntry {
  const item = HUB_BY_ID[id];
  if (!item) throw new Error(`Unknown hub analysis ${id}`);
  return {
    key: id,
    name: item.label,
    term: item.term,
    description: item.description,
    icon: item.icon,
    target: { kind: 'hub', id },
    keywords: [...(item.keywords ?? []), ...(item.term ? [item.term] : []), ...(extra.keywords ?? [])],
    ...(extra.useWhen ? { useWhen: extra.useWhen } : {}),
  };
}

function page(
  path: string,
  name: string,
  description: string,
  icon: LucideIcon,
  keywords: string[] = [],
  extra: Partial<CatalogueEntry> & { search?: string } = {},
): CatalogueEntry {
  const { search, ...rest } = extra;
  return {
    key: `${path}${search ?? ''}`,
    name,
    description,
    icon,
    target: { kind: 'page', path, search },
    keywords: [...keywords, ...(rest.term ? [rest.term] : [])],
    ...rest,
  };
}

/** The question groups of the "All analyses" catalogue, in order. */
export const ANALYSIS_CATALOGUE: CatalogueGroup[] = [
  {
    title: 'Where is time lost?',
    entries: [
      page('bottlenecks', 'Bottlenecks', 'Slowest steps and where cases queue.', AlertTriangle, ['slow', 'slow steps', 'queue', 'wait', 'delay', 'stuck', 'late', 'cycle time']),
      hub('performance-dfg'),
      page('bottlenecks', 'Waiting times', 'How long cases wait before each step, case by case.', Hourglass, ['timing', 'wait', 'waiting', 'idle', 'gantt', 'queue time'], { search: '?view=timing' }),
      hub('temporal-profile'),
      hub('spectrum'),
      hub('case-overlap'),
      hub('batch-detection'),
      hub('calendar-heatmap'),
    ],
  },
  {
    title: 'Why does it happen?',
    entries: [
      page('root-cause', 'Root cause', 'Case attributes that predict slow cases.', Search, ['why', 'drivers', 'correlation', 'factors', 'reason', 'late']),
      page('causal-map', 'Causal influence map', 'What actually drives the slowdowns.', Workflow, ['causal map', 'causality', 'cause', 'why']),
      page('comparison', 'Compare two groups', 'Split the log by an attribute and see which paths only one group takes.', GitCompareArrows, ['compare periods', 'segments', 'split', 'diff', 'before', 'after', 'periods', 'compare', 'months', 'side by side']),
      page('rework', 'Rework', 'Steps that repeat within the same case.', Repeat, ['loops', 'repeat', 'ping-pong', 'redo', 'why']),
    ],
  },
  {
    title: 'Do cases follow the rules?',
    entries: [
      page('conformance', 'Conformance', 'Check cases against your designed process.', CheckCircle2, ['fitness', 'deviations', 'compliance', 'model', 'violations', 'bpmn', 'bpmn model', 'reference model', 'designed process'], {
        useWhen: 'Use this when you have a process model to check against.',
      }),
      hub('timed-compliance', { useWhen: 'Use this when the rule is a time limit.', keywords: ['sla target', 'time limit'] }),
      hub('ltl-check', { useWhen: 'Use this when a step must or must not come before another.' }),
      hub('declare', { useWhen: 'Use this to discover rules you have not written down.' }),
      hub('log-skeleton', { useWhen: 'Use this to find steps that are linked or exclusive.' }),
      hub('four-eyes', { useWhen: 'Use this when two steps need two different people.' }),
      hub('counterfactual', { useWhen: 'Use this to see what would bring one case in line.' }),
    ],
  },
  {
    title: 'How do cases differ?',
    entries: [
      page('variants', 'Variants', 'Every distinct path cases take.', GitBranch, ['paths', 'flows', 'sequences', 'traces']),
      hub('clustering'),
      hub('density-clusters'),
      page('drift', 'Process changes over time', 'When the process changed its behaviour.', TrendingUp, ['change', 'shift', 'over time', 'drift'], { term: 'Concept drift' }),
      page('dotted-chart', 'Case timelines', 'One row per case, one mark per event.', ScatterChart, ['dotted chart', 'gantt', 'scatter', 'events', 'timeline']),
      hub('efg'),
    ],
  },
  {
    title: 'Who does the work?',
    entries: [
      hub('staff-assignment'),
      page('social-network', 'Handover network', 'Hand-offs between people.', Network, ['resource handover network', 'social network', 'handover', 'handoff', 'people', 'collaboration']),
      hub('org-roles'),
      hub('sna'),
      hub('agent-mining'),
    ],
  },
  {
    title: 'What happens next?',
    entries: [
      page('cases-at-risk', 'Cases at risk', 'Open cases likely to miss their deadline.', ShieldAlert, ['sla', 'breach', 'prediction', 'risk', 'late', 'deadline', 'overdue', 'open cases']),
      hub('predictions'),
      page('simulate', 'Simulation', 'Try a change and see the effect.', FlaskConical, ['what-if', 'what if', 'scenario', 'forecast', 'digital twin']),
      hub('monte-carlo'),
    ],
  },
  {
    title: 'What is it worth?',
    entries: [
      hub('blueprint'),
      page('automation-roi', 'Automation ROI', 'Which steps are worth automating, in money.', Bot, ['savings', 'cost', 'money', 'rpa', 'automation roi']),
      page('bottlenecks', 'Steps to automate', 'Steps that look routine enough to automate.', Sparkles, ['automation candidates', 'automate', 'rpa', 'bots', 'routine'], { search: '?view=automation' }),
      page('sustainability', 'Sustainability', 'Footprint of the process.', Leaf, ['co2', 'carbon', 'esg', 'green']),
    ],
  },
  {
    title: 'See the process',
    entries: [
      page('process', 'Process map', 'The discovered flow of this process.', MapIcon, ['flow', 'dfg', 'diagram', 'graph', 'model', 'map'], { search: '?tab=map', opensTab: 'Map' }),
      page('process', 'Happy path', 'The most common route, with the rest folded away.', Route, ['happy path', 'main path', 'typical', 'mainline', 'common path'], { search: '?tab=happy_path', opensTab: 'Map' }),
      page('process', 'BPMN model', 'The discovered process as a BPMN diagram.', GitFork, ['bpmn', 'petri', 'model', 'diagram', 'bpmn diagram'], { search: '?tab=bpmn', opensTab: 'Map' }),
      page('process', 'City view', 'The process as a 3D city.', Building2, ['process city', '3d', 'skyline', 'city'], { search: '?tab=city', opensTab: 'Map' }),
      page('animation', 'Replay', 'Watch past cases move through the process.', Film, ['animation', 'token', 'movie', 'playback', 'history']),
      page('pulse', 'Live view', 'Watch cases flow through the map as events arrive.', Radio, ['live process pulse', 'pulse', 'live', 'streaming', 'real-time']),
    ],
  },
  {
    title: 'Ask and export',
    entries: [hub('ask'), hub('sql-sandbox'), hub('features')],
  },
];

/**
 * Pages about one log that are not analyses: a summary, metadata, actions on
 * the log. The log header's "About this log" menu lists them, the catalogue links
 * them at the bottom, and the palette finds them under "This log".
 */
export const LOG_PAGES: CatalogueEntry[] = [
  page('mission-control', 'Priorities', 'The biggest problems in this log, worst first.', Gauge, ['mission control', 'dashboard', 'overview', 'kpi', 'worst', 'top problems']),
  page('health', 'Process health', 'One composite score for this log.', HeartPulse, ['score', 'grade', 'health score']),
  page('lineage', 'What uses this log', 'Dashboards, KPIs and rules that depend on this log.', Share2, ['lineage', 'data lineage', 'dependencies', 'provenance', 'impact', 'delete', 'break']),
  page('step-roles', 'Step roles', 'Mark scheduled steps, moves between units and returns.', Tags, ['step roles', 'roles', 'routine', 'transfer', 'not rework', 'log settings']),
  {
    key: 'compare-with',
    name: 'Compare with another log',
    description: 'This log and another one in detail, side by side.',
    icon: GitCompareArrows,
    target: { kind: 'link', path: 'compare', href: (id) => `/compare?mode=logs&a=${id}` },
    keywords: ['compare two logs', 'compare logs', 'diff', 'versus', 'benchmark', 'other log', 'two logs'],
  },
  { ...hub('export-log'), icon: FileDown },
  hub('case-tags'),
];

/** The analyses of an object-centric (OCEL) log, on /ocpm/:id. */
export const OCPM_ANALYSES: CatalogueEntry[] = [
  { key: 'oc-petri-net', name: 'Activity coverage', description: 'Which activities each object type takes part in.', icon: Network },
  { key: 'opera', name: 'Waits between objects', term: 'OPerA', description: 'Where time goes at each activity: waiting for objects to arrive, and waiting for each other.', icon: Timer, keywords: ['opera', 'opera timing', 'waiting', 'synchronization', 'lag'] },
  { key: 'state-aware', name: 'Object states', description: 'The states each object type moves through, and how often.', icon: Workflow },
  { key: 'object-graph', name: 'Object graph', description: 'Which objects interact with or descend from which.', icon: Share2 },
  { key: 'features', name: 'Object features', description: 'One row of numbers per object, with a CSV export.', icon: Sparkles, keywords: ['csv', 'export'] },
  { key: 'temporal', name: 'Over time', description: 'When events happen, by hour and by day.', icon: Calendar },
  { key: 'components', name: 'Connected components', description: 'Groups of objects linked through shared events.', icon: BarChart3 },
].map((e) => ({
  ...e,
  target: { kind: 'ocel' as const, id: e.key },
  keywords: [...(e.keywords ?? []), 'ocel', 'object-centric', ...(e.term ? [e.term] : [])],
}));

/** Route that opens `entry` for one log. */
export function catalogueHref(entry: CatalogueEntry, eventLogId: string): string {
  const t = entry.target;
  if (t.kind === 'hub') return `/process/${eventLogId}?tab=analysis&analysis=${t.id}`;
  if (t.kind === 'ocel') return `/ocpm/${eventLogId}?tab=analysis&analysis=${t.id}`;
  if (t.kind === 'link') return t.href(eventLogId);
  return `/${t.path}/${eventLogId}${t.search ?? ''}`;
}

/** The id analysis hints use: the hub id, or the page's route segment. */
export function catalogueHintKey(entry: CatalogueEntry): string {
  const t = entry.target;
  return t.kind === 'hub' || t.kind === 'ocel' ? t.id : t.path;
}

/** Every hub id filed in the catalogue or LOG_PAGES, for the completeness test. */
export function filedHubIds(): string[] {
  return [...ANALYSIS_CATALOGUE.flatMap((g) => g.entries), ...LOG_PAGES]
    .map((e) => e.target)
    .filter((t): t is { kind: 'hub'; id: string } => t.kind === 'hub')
    .map((t) => t.id);
}
