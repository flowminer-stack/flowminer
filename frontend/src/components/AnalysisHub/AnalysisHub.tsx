import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  Timer,
  GitFork,
  Clock,
  Layers,
  BarChart3,
  Users,
  Network,
  PieChart,
  Bone,
  FileCheck,
  Eye,
  Activity,
  Download,
  Bot,
  CalendarDays,
  Database,
  MessageSquare,
  ShieldCheck,
  Lock,
  Search,
  Sparkles,
  Wand2,
  Dices,
  ListChecks,
  UserCheck,
  ScatterChart,
  FileDown,
  Tags,
  ClipboardList,
} from 'lucide-react';
import clsx from 'clsx';
import type { LucideIcon } from 'lucide-react';

import PerformanceDFG from './PerformanceDFG';
import EventuallyFollowsGraph from './EventuallyFollowsGraph';
import TemporalProfile from './TemporalProfile';
import BatchDetection from './BatchDetection';
import CaseOverlap from './CaseOverlap';
import OrgRoles from './OrgRoles';
import SNAView from './SNAView';
import CaseClustering from './CaseClustering';
import LogSkeleton from './LogSkeleton';
import DeclareRules from './DeclareRules';
import ComplianceDashboard from './ComplianceDashboard';
import FourEyes from './FourEyes';
import PerformanceSpectrum from './PerformanceSpectrum';
import FeatureExport from './FeatureExport';
import AgentMining from './AgentMining';
import CalendarHeatmap from './CalendarHeatmap';
import SqlSandbox from './SqlSandbox';
import AskAI from './AskAI';
import Predictions from './Predictions';
import Counterfactual from './Counterfactual';
import SimulationRanges from './SimulationRanges';
import RuleCheck from './RuleCheck';
import StaffAssignment from './StaffAssignment';
import DensityClusters from './DensityClusters';
import ExportLog from './ExportLog';
import CaseTags from './CaseTags';
import Blueprint from './Blueprint';
import { useEventLogData } from '@/hooks/useProcessMining';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { getAnalysisHints } from '@/utils/analysisHints';
import { Button, ButtonLink, EmptyState, LockNote, useLockProps } from '@/components/ui';
import { AnalysisHeaderSlotProvider } from './analysisHeader';
import { Callout, calloutButtonClass } from '@/components/patterns';
import { useWriteLock } from '@/store/authStore';

interface AnalysisHubProps {
  eventLogId: string;
  /** The analysis to open, from ?analysis=. Without it the hub shows the catalogue. */
  initialAnalysisId?: string;
}

// Intent-first groups, matching the analysis palette's taxonomy. Ordered.
export const HUB_GROUP_ORDER = [
  'Plan',
  'Performance',
  'Conformance',
  'Behavior & Variants',
  'Organization',
  'Prediction & what-if',
  'Advanced & Data',
] as const;

type HubGroup = (typeof HUB_GROUP_ORDER)[number];

interface AnalysisItem {
  id: string;
  label: string;
  icon: LucideIcon;
  /** Outcome-first copy: "see / find / spot …", not the algorithm name. Shown on the catalogue card. */
  description: string;
  /** The longer line under the title when the analysis is open. Defaults to `description`. */
  subtitle?: string;
  /**
   * The module still prints its own subtitle, so the header leaves it out.
   * Drop this once the module stops doing that.
   */
  subtitleInModule?: boolean;
  /** Search aliases: the words users actually type (jargon, synonyms, tool names). */
  keywords?: string[];
  /**
   * The technical name for analysts who know it ("DECLARE constraints"),
   * when the label is a plain-words name. Shown small on the catalogue card
   * and under the title, and searchable.
   */
  term?: string;
  /** Intent group the item is filed under in the hub + palette. */
  group: HubGroup;
  /** A good first analysis to try — flagged with a "Start here" star. */
  recommended?: boolean;
  /** The view sends the filter chips to its endpoint. Others show the
   *  "doesn't apply filters" notice (A-126). */
  appliesFilters?: boolean;
  component: React.ComponentType<{ eventLogId: string }>;
}

export const ANALYSIS_ITEMS: AnalysisItem[] = [
  {
    id: 'performance-dfg',
    label: 'Performance map',
    icon: Timer,
    description: 'Wait and work time on every step and hand-off.',
    subtitle: 'Average time between every pair of steps. Rows are where a case is, columns where it goes next.',
    keywords: ['slow', 'wait', 'duration', 'cycle time', 'dfg'],
    group: 'Performance',
    recommended: true,
    appliesFilters: true,
    component: PerformanceDFG,
  },
  {
    id: 'temporal-profile',
    label: 'Timing variability',
    icon: Clock,
    description: 'Hand-offs with unusually variable timing.',
    subtitle: 'The usual time between two steps, and the cases that fall far outside it.',
    keywords: ['variance', 'deviation', 'outlier', 'timing', 'temporal profile'],
    group: 'Performance',
    appliesFilters: true,
    component: TemporalProfile,
  },
  {
    id: 'spectrum',
    label: 'Hand-off timeline',
    term: 'Performance spectrum',
    icon: Activity,
    description: 'Per-case timeline showing where time goes.',
    keywords: ['gantt', 'timeline', 'spectrum', 'perf spectrum', 'performance spectrum'],
    group: 'Performance',
    appliesFilters: true,
    component: PerformanceSpectrum,
  },
  {
    id: 'case-overlap',
    label: 'Workload',
    icon: BarChart3,
    description: 'How many cases run at once over time.',
    subtitle: 'How many cases are open at the same time, from first to last event.',
    keywords: ['case overlap', 'load', 'wip', 'concurrency', 'work in progress'],
    group: 'Performance',
    appliesFilters: true,
    component: CaseOverlap,
  },
  {
    id: 'batch-detection',
    label: 'Batch detection',
    icon: Layers,
    description: 'Work that piles up and is handled in batches.',
    keywords: ['batching', 'queue', 'pile up'],
    group: 'Performance',
    appliesFilters: true,
    component: BatchDetection,
  },
  {
    id: 'calendar-heatmap',
    label: 'Calendar',
    icon: CalendarDays,
    description: 'Activity volume by weekday and hour.',
    subtitle: 'When events happen, by weekday and hour.',
    keywords: ['heatmap', 'weekday', 'hour', 'busy', 'workload'],
    group: 'Performance',
    component: CalendarHeatmap,
  },
  {
    id: 'timed-compliance',
    label: 'SLA and timing rules',
    icon: ShieldCheck,
    description: 'No-code time limits, no model needed.',
    keywords: ['sla', 'deadline', 'compliance', 'rules'],
    group: 'Conformance',
    component: ComplianceDashboard,
  },
  {
    id: 'declare',
    label: 'Rules your cases follow',
    term: 'DECLARE constraints',
    icon: FileCheck,
    description: 'Discover the rules your cases already follow.',
    keywords: ['constraints', 'rules', 'declarative', 'declare', 'declare rules'],
    group: 'Conformance',
    appliesFilters: true,
    component: DeclareRules,
  },
  {
    id: 'log-skeleton',
    label: 'Always or never together',
    term: 'Log skeleton',
    icon: Bone,
    description: 'Steps that always or never go together.',
    keywords: ['ordering', 'always', 'never', 'invariants', 'log skeleton'],
    group: 'Conformance',
    appliesFilters: true,
    component: LogSkeleton,
  },
  {
    id: 'four-eyes',
    label: 'Separation of duties',
    term: 'Four-eyes principle',
    icon: Eye,
    description: 'Same person doing two steps that need two people.',
    keywords: ['segregation of duties', 'fraud', 'approval', 'audit', 'four-eyes', 'four eyes', 'sod'],
    group: 'Conformance',
    appliesFilters: true,
    component: FourEyes,
  },
  {
    id: 'efg',
    label: 'What happens later',
    term: 'Eventually-follows graph',
    icon: GitFork,
    description: 'Which steps follow which, even far apart.',
    subtitle: 'How often one step happens anywhere after another in the same case, not just straight after.',
    keywords: ['order', 'precedence', 'follows', 'eventually-follows', 'eventually follows', 'efg'],
    group: 'Behavior & Variants',
    appliesFilters: true,
    component: EventuallyFollowsGraph,
  },
  {
    id: 'clustering',
    label: 'Case clusters',
    icon: PieChart,
    description: 'Group similar cases into process families.',
    subtitle: 'Too many variants to read one by one. Clustering folds near-identical cases into a few process families.',
    keywords: ['segments', 'groups', 'similar', 'clusters'],
    group: 'Behavior & Variants',
    appliesFilters: true,
    component: CaseClustering,
  },
  {
    id: 'org-roles',
    label: 'Org roles',
    icon: Users,
    description: 'Roles found from who does what.',
    keywords: ['teams', 'staff', 'people', 'who'],
    group: 'Organization',
    appliesFilters: true,
    component: OrgRoles,
  },
  {
    id: 'sna',
    label: 'Collaboration measures',
    term: 'Social network analysis',
    icon: Network,
    description: 'Network measures for each resource.',
    keywords: ['handover', 'handoff', 'social network', 'collaboration', 'sna', 'centrality'],
    group: 'Organization',
    appliesFilters: true,
    component: SNAView,
  },
  {
    id: 'agent-mining',
    label: 'People and bots',
    term: 'Agent mining',
    icon: Bot,
    description: 'How people and systems act on cases.',
    keywords: ['bots', 'rpa', 'robots', 'automation', 'agent mining', 'agents'],
    group: 'Organization',
    component: AgentMining,
  },
  {
    id: 'ask',
    label: 'Ask',
    icon: MessageSquare,
    description: 'Plain-English questions, answered with a chart.',
    keywords: ['ai', 'question', 'natural language', 'chat'],
    group: 'Advanced & Data',
    recommended: true,
    component: AskAI,
  },
  {
    id: 'sql-sandbox',
    label: 'SQL sandbox',
    icon: Database,
    description: 'Run SELECT queries on the log.',
    keywords: ['query', 'duckdb', 'select'],
    group: 'Advanced & Data',
    component: SqlSandbox,
  },
  {
    id: 'features',
    label: 'Case table for ML',
    term: 'Feature export',
    icon: Download,
    description: 'Per-case features as CSV for ML or BI.',
    keywords: ['csv', 'ml', 'machine learning', 'export', 'download', 'feature export', 'features'],
    group: 'Advanced & Data',
    appliesFilters: true,
    component: FeatureExport,
  },
  // R-006: analyses that had a backend and no page.
  { id: 'ltl-check', label: 'Rule check', icon: ListChecks, description: 'Order and must-happen rules for every case.', keywords: ['ltl', 'rule', 'before', 'after', 'compliance', 'property'], group: 'Conformance', appliesFilters: true, component: RuleCheck },
  { id: 'density-clusters', label: 'Outlier cases', icon: ScatterChart, description: 'Cases that fit no group.', keywords: ['dbscan', 'outliers', 'density', 'clusters', 'anomaly'], group: 'Behavior & Variants', appliesFilters: true, component: DensityClusters },
  { id: 'staff-assignment', label: 'Who does what', icon: UserCheck, description: 'People and teams by activity.', keywords: ['staff', 'assignment', 'people', 'resources', 'who'], group: 'Organization', appliesFilters: true, component: StaffAssignment },
  { id: 'predictions', label: 'Predictions', icon: Sparkles, description: 'Next step and time left for each case.', keywords: ['predict', 'next activity', 'remaining time', 'outcome', 'suffix', 'forecast'], group: 'Prediction & what-if', component: Predictions },
  { id: 'counterfactual', label: 'Make a case fit', icon: Wand2, description: 'The smallest change that brings a case in line.', keywords: ['counterfactual', 'what if', 'fix', 'deviation'], group: 'Prediction & what-if', appliesFilters: true, component: Counterfactual },
  { id: 'monte-carlo', label: 'Simulation ranges', icon: Dices, description: 'Rerun a what-if to see how much it moves.', keywords: ['monte carlo', 'simulation', 'uncertainty', 'range', 'what if'], group: 'Prediction & what-if', component: SimulationRanges },
  { id: 'export-log', label: 'Export log', icon: FileDown, description: 'Original file, XES or simulation inputs.', keywords: ['xes', 'download', 'export', 'digital twin', 'simulation parameters'], group: 'Advanced & Data', component: ExportLog },
  { id: 'case-tags', label: 'Case tags', icon: Tags, description: 'Label cases and see tags added by rules.', keywords: ['tags', 'labels', 'annotate'], group: 'Advanced & Data', component: CaseTags },
  {
    id: 'blueprint',
    label: 'Blueprint',
    icon: ClipboardList,
    description: 'What to fix or automate first, with a yearly saving.',
    subtitle: 'Waits, repeats, automation candidates and off-path cases, ranked by the time or money each could save in a year.',
    keywords: ['roadmap', 'savings', 'roi', 'priorities', 'opportunities', 'fix first', 'automate', 'report', 'business case'],
    group: 'Plan',
    appliesFilters: true,
    component: Blueprint,
  },
];


// ─── The All analyses catalogue ───────────────────────────────────────────
// Every analysis the app has for one log, grouped by the question it answers
// (Analyses.dc.html). Hub analyses open inside this tab; full-page analyses
// open their own route. The dev guard below fails loudly when a hub item or
// a palette page is missing, so the catalogue stays complete.

export type CatalogueTarget =
  | { kind: 'hub'; id: string }
  | { kind: 'page'; path: string; search?: string };

export interface CatalogueEntry {
  key: string;
  name: string;
  /** Technical name shown small under `name`, see AnalysisItem.term. */
  term?: string;
  description: string;
  target: CatalogueTarget;
  keywords?: string[];
}

export interface CatalogueGroup {
  title: string;
  entries: CatalogueEntry[];
}

const HUB_ITEM_BY_ID = Object.fromEntries(ANALYSIS_ITEMS.map((i) => [i.id, i]));

function hubEntry(id: string): CatalogueEntry {
  const item = HUB_ITEM_BY_ID[id];
  return {
    key: id,
    name: item.label,
    term: item.term,
    description: item.description,
    target: { kind: 'hub', id },
    keywords: item.term ? [...(item.keywords ?? []), item.term] : item.keywords,
  };
}

function pageEntry(
  path: string,
  name: string,
  description: string,
  keywords: string[] = [],
  search?: string,
): CatalogueEntry {
  return { key: `${path}${search ?? ''}`, name, description, target: { kind: 'page', path, search }, keywords };
}

export const ANALYSIS_CATALOGUE: CatalogueGroup[] = [
  {
    title: 'Where is time lost?',
    entries: [
      pageEntry('bottlenecks', 'Bottlenecks', 'Slowest steps and where cases queue.', ['slow', 'queue', 'wait', 'delay', 'stuck']),
      hubEntry('performance-dfg'),
      pageEntry('rework', 'Rework', 'Steps that repeat within the same case.', ['loops', 'repeat', 'ping-pong', 'redo']),
      pageEntry('root-cause', 'Root cause', 'Case attributes that predict slow cases.', ['why', 'drivers', 'correlation', 'factors']),
      pageEntry('causal-map', 'Causal influence map', 'What actually drives the slowdowns.', ['causal map', 'causality', 'cause', 'why']),
      hubEntry('temporal-profile'),
      hubEntry('spectrum'),
      hubEntry('case-overlap'),
      hubEntry('batch-detection'),
      hubEntry('calendar-heatmap'),
    ],
  },
  {
    title: 'Do cases follow the rules?',
    entries: [
      pageEntry('conformance', 'Conformance', 'Check cases against your designed process.', ['fitness', 'deviations', 'compliance', 'model', 'violations', 'bpmn']),
      hubEntry('timed-compliance'),
      hubEntry('ltl-check'),
      hubEntry('declare'),
      hubEntry('log-skeleton'),
      hubEntry('counterfactual'),
      hubEntry('four-eyes'),
    ],
  },
  {
    title: 'How do cases differ?',
    entries: [
      pageEntry('variants', 'Variants', 'Every distinct path cases take.', ['paths', 'flows', 'sequences', 'traces']),
      hubEntry('clustering'),
      hubEntry('density-clusters'),
      pageEntry('drift', 'Concept drift', 'When the process changed its behaviour.', ['change', 'shift', 'over time']),
      pageEntry('comparison', 'Compare two groups', 'Split the log by an attribute and see which paths only one group takes.', ['compare periods', 'segments', 'split', 'diff', 'before', 'after', 'periods', 'compare']),
      pageEntry('compare-logs', 'Compare two logs', 'Map, variants and numbers side by side.', ['diff', 'versus', 'benchmark', 'compare']),
      pageEntry('dotted-chart', 'Case timelines', 'One row per case, one mark per event.', ['dotted chart', 'gantt', 'scatter', 'events', 'timeline']),
      hubEntry('efg'),
    ],
  },
  {
    title: 'What happens next?',
    entries: [
      pageEntry('cases-at-risk', 'Cases at risk', 'Open cases likely to breach the SLA.', ['sla', 'breach', 'prediction', 'risk', 'late']),
      hubEntry('predictions'),
      pageEntry('simulate', 'Simulation', 'Try a change and see the effect.', ['what-if', 'scenario', 'forecast']),
      hubEntry('monte-carlo'),
      pageEntry('health', 'Process health', 'One composite score for this log.', ['score', 'grade']),
      pageEntry('mission-control', 'Mission control', 'Priorities, risks and ROI in one place.', ['dashboard', 'overview', 'kpi']),
    ],
  },
  {
    title: 'See it move',
    entries: [
      pageEntry('process', 'Process map', 'The discovered flow of this process.', ['flow', 'dfg', 'diagram', 'graph', 'model'], '?tab=map'),
      pageEntry('process', 'Happy path', 'The most common route, with the rest folded away.', ['main path', 'typical', 'mainline'], '?tab=happy_path'),
      pageEntry('process', 'BPMN model', 'The discovered process as a BPMN diagram.', ['bpmn', 'petri', 'model', 'diagram'], '?tab=bpmn'),
      pageEntry('process-city', 'Process city', 'The process as a 3D city.', ['3d', 'skyline', 'city']),
      pageEntry('animation', 'Replay', 'Watch cases move through the process.', ['animation', 'token', 'movie', 'playback']),
      pageEntry('pulse', 'Live process pulse', 'Watch cases flow through the map.', ['live pulse', 'live', 'streaming', 'real-time']),
    ],
  },
  {
    title: 'Who does the work?',
    entries: [
      hubEntry('staff-assignment'),
      pageEntry('social-network', 'Resource handover network', 'Hand-offs between people.', ['social network', 'handover', 'handoff', 'people', 'collaboration']),
      hubEntry('org-roles'),
      hubEntry('sna'),
      hubEntry('agent-mining'),
    ],
  },
  {
    title: 'Money and impact',
    entries: [
      hubEntry('blueprint'),
      pageEntry('automation-roi', 'Automation ROI', 'Which steps are worth automating.', ['savings', 'cost', 'money', 'rpa']),
      pageEntry('sustainability', 'Sustainability', 'Footprint of the process.', ['co2', 'carbon', 'esg', 'green']),
    ],
  },
  {
    title: 'Data and export',
    entries: [
      hubEntry('ask'),
      hubEntry('sql-sandbox'),
      hubEntry('features'),
      hubEntry('export-log'),
      pageEntry('lineage', 'Lineage and impact', 'What depends on this log.', ['data lineage', 'dependencies', 'provenance']),
      hubEntry('case-tags'),
    ],
  },
];

if (import.meta.env?.DEV) {
  const hubIds = new Set(
    ANALYSIS_CATALOGUE.flatMap((g) => g.entries)
      .map((e) => e.target)
      .filter((t): t is { kind: 'hub'; id: string } => t.kind === 'hub')
      .map((t) => t.id),
  );
  const missing = ANALYSIS_ITEMS.filter((i) => !hubIds.has(i.id)).map((i) => i.id);
  if (missing.length) {
    // eslint-disable-next-line no-console
    console.warn('[AnalysisHub] hub analyses missing from the All analyses catalogue:', missing);
  }
}

/** Route that opens a catalogue entry for this log. */
export function catalogueHref(entry: CatalogueEntry, eventLogId: string): string {
  const t = entry.target;
  if (t.kind === 'hub') return `/process/${eventLogId}?tab=analysis&analysis=${t.id}`;
  return `/${t.path}/${eventLogId}${t.search ?? ''}`;
}

/** The id analysis hints use: the hub id, or the page's route segment. */
function hintKey(entry: CatalogueEntry): string {
  return entry.target.kind === 'hub' ? entry.target.id : entry.target.path;
}

/** "Needs a resource column", without the hint's longer explanation. */
function shortLockReason(reason: string): string {
  if (/resource/i.test(reason)) return 'Needs a resource column';
  if (/cost/i.test(reason)) return 'Needs a cost column';
  return reason;
}

function matches(entry: CatalogueEntry, q: string): boolean {
  if (!q) return true;
  const hay = `${entry.name} ${entry.description} ${(entry.keywords ?? []).join(' ')}`.toLowerCase();
  return q.split(/\s+/).every((w) => hay.includes(w));
}

/** The three "Start here" tiles. The first is drawn in ink. */
const START_HERE: { key: string; description: string }[] = [
  { key: 'performance-dfg', description: 'Average wait and work time on every step and hand-off.' },
  { key: 'clustering', description: 'Group similar cases to find the real process families.' },
  { key: 'ask', description: 'Ask a question in plain English and get a chart back.' },
];

// ─── Component ─────────────────────────────────────────────────────────────

export default function AnalysisHub({ eventLogId, initialAnalysisId }: AnalysisHubProps) {
  const { eventLog } = useEventLogData(eventLogId);
  const hints = useMemo(() => getAnalysisHints(eventLog), [eventLog]);
  const active = initialAnalysisId ? ANALYSIS_ITEMS.find((a) => a.id === initialAnalysisId) ?? null : null;
  const top = useRef<HTMLDivElement>(null);

  // A new view starts at its top, not where the catalogue was scrolled to.
  // The page scrolls as a whole, so bring the hub's top back into view.
  useEffect(() => {
    const el = top.current;
    if (el && el.getBoundingClientRect().top < 0) el.scrollIntoView({ block: 'start' });
  }, [active?.id]);

  return (
    <div ref={top} className="mt-3 scroll-mt-16">
      {active ? (
        <AnalysisView eventLogId={eventLogId} item={active} blockedReason={hints.disabledReason(active.id)} projectId={eventLog?.project_id} />
      ) : (
        <Catalogue eventLogId={eventLogId} hints={hints} projectId={eventLog?.project_id} />
      )}
    </div>
  );
}

function Catalogue({
  eventLogId,
  hints,
  projectId,
}: {
  eventLogId: string;
  hints: ReturnType<typeof getAnalysisHints>;
  projectId?: string;
}) {
  const writeLock = useWriteLock();
  const writeLocked = useLockProps(writeLock);
  const [query, setQuery] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const q = query.trim().toLowerCase();

  // "/" focuses this search while the catalogue is open. The listener runs
  // in the capture phase so the global palette (which also opens on "/")
  // doesn't take the key first.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
      const el = e.target as HTMLElement | null;
      const typing = !!el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable);
      if (typing) return;
      e.preventDefault();
      e.stopPropagation();
      input.current?.focus();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, []);

  const all = ANALYSIS_CATALOGUE.flatMap((g) => g.entries);
  const lockOf = (e: CatalogueEntry) => hints.disabledReason(hintKey(e));
  const lockedCount = all.filter((e) => lockOf(e)).length;
  const needResource = all.filter((e) => /resource/i.test(lockOf(e) ?? '')).length;
  const needCost = all.filter((e) => /cost/i.test(lockOf(e) ?? '')).length;

  const groups = ANALYSIS_CATALOGUE.map((g) => ({ ...g, entries: g.entries.filter((e) => matches(e, q)) })).filter(
    (g) => g.entries.length > 0,
  );

  const lockParts = [
    needResource ? `${needResource} need${needResource === 1 ? 's' : ''} a resource column (who did each step)` : '',
    needCost ? `${needCost} need${needCost === 1 ? 's' : ''} a cost column` : '',
  ].filter(Boolean);

  return (
    <div className="mx-auto flex w-full max-w-[1320px] flex-col gap-3.5 pb-6">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
        <div className="flex flex-[1_1_360px] flex-col gap-1">
          <h2 className="m-0 text-[20px] font-semibold tracking-[-0.02em] text-fg">What do you want to know?</h2>
          <span className="text-[14px] text-fg-secondary">
            {all.length} analyses, grouped by the question they answer. {all.length - lockedCount} are ready for this log.
          </span>
        </div>
        <label className="flex h-11 flex-[0_1_380px] items-center gap-2.5 rounded-[10px] border border-line-strong bg-surface-2 px-3.5 text-[14px] text-fg-muted focus-within:border-fg-faint">
          <Search size={16} aria-hidden />
          <input
            ref={input}
            type="search"
            aria-label="Search analyses"
            placeholder="Search, e.g. rework, SLA, compare…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') setQuery('');
            }}
            className="min-w-0 flex-1 border-0 bg-transparent text-[14px] text-fg outline-none placeholder:text-fg-muted"
          />
          <kbd className="rounded-[5px] border border-line px-1.5 py-px font-mono text-[11px]">/</kbd>
        </label>
      </div>

      {!q && (
        <>
          <section aria-label="Start here" className="grid grid-cols-[repeat(auto-fit,minmax(240px,1fr))] gap-3">
            {START_HERE.map((s, i) => {
              const entry = all.find((e) => e.key === s.key);
              if (!entry) return null;
              const dark = i === 0;
              return (
                <Link
                  key={s.key}
                  to={catalogueHref(entry, eventLogId)}
                  className={clsx(
                    'flex flex-col gap-1.5 rounded-xl border px-[18px] py-4 no-underline transition-colors',
                    dark
                      ? 'border-ink bg-ink text-ink-fg hover:bg-ink/90'
                      : 'border-line bg-surface-2 text-fg hover:border-fg-faint',
                  )}
                >
                  <span
                    className={clsx(
                      'text-[11px] font-medium uppercase tracking-[0.06em]',
                      dark ? 'text-ink-fg/75' : 'text-fg-muted',
                    )}
                  >
                    Start here
                  </span>
                  <span className="text-[16px] font-semibold">{entry.name}</span>
                  <span className={clsx('text-[13px] leading-[1.45]', dark ? 'text-ink-fg/85' : 'text-fg-secondary')}>
                    {s.description}
                  </span>
                </Link>
              );
            })}
          </section>
          {lockedCount > 0 && (
            <Callout
              tone="info"
              action={
                projectId ? (
                  writeLock ? (
                    <button type="button" {...writeLocked.props} className={clsx(calloutButtonClass('info'), 'cursor-not-allowed opacity-50 hover:bg-surface-2')}>
                      Map columns
                      {writeLocked.description}
                    </button>
                  ) : (
                    <Link to={`/upload/${projectId}`} className={calloutButtonClass('info')}>
                      Map columns
                    </Link>
                  )
                ) : undefined
              }
            >
              {lockedCount} {lockedCount === 1 ? 'analysis is' : 'analyses are'} locked. {capitalise(lockParts.join(' and '))}.
            </Callout>
          )}
        </>
      )}

      {groups.map((g) => (
        <section key={g.title} aria-labelledby={`grp-${slug(g.title)}`} className="flex flex-col gap-2.5 pt-2">
          <div className="flex items-baseline gap-2.5">
            <h3 id={`grp-${slug(g.title)}`} className="m-0 text-[15px] font-semibold text-fg">
              {g.title}
            </h3>
            <span className="text-[12px] text-fg-muted">
              {g.entries.length} {g.entries.length === 1 ? 'analysis' : 'analyses'}
            </span>
          </div>
          <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-2.5 p-0">
            {g.entries.map((e) => {
              const lock = lockOf(e);
              return (
                <li key={e.key} className="flex">
                  {lock ? (
                    <div
                      aria-disabled="true"
                      aria-describedby={`lock-${e.key}`}
                      title={lock}
                      className="flex w-full flex-col gap-1 rounded-[10px] border border-dashed border-line-strong bg-surface-0 px-3.5 py-3 text-fg-muted"
                    >
                      <span className="flex items-center gap-1.5 text-[14px] font-medium">
                        {e.name}
                        <Lock size={12} aria-hidden />
                      </span>
                      {e.term && <span className="text-[11.5px]">{e.term}</span>}
                      <span className="text-[12.5px] leading-[1.4] text-fg-secondary">{e.description}</span>
                      <span className="text-[12px] font-medium text-fg-muted">{shortLockReason(lock)}</span>
                      <span id={`lock-${e.key}`} hidden>
                        {lock}
                      </span>
                    </div>
                  ) : (
                    <Link
                      to={catalogueHref(e, eventLogId)}
                      className="flex w-full flex-col gap-1 rounded-[10px] border border-line bg-surface-2 px-3.5 py-3 text-fg no-underline transition-colors hover:border-fg-faint hover:text-fg"
                    >
                      <span className="text-[14px] font-medium">{e.name}</span>
                      {e.term && <span className="text-[11.5px] text-fg-muted">{e.term}</span>}
                      <span className="text-[12.5px] leading-[1.4] text-fg-secondary">{e.description}</span>
                    </Link>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}

      {groups.length === 0 && (
        <div className="rounded-xl border border-dashed border-line-strong p-8 text-center text-[14px] text-fg-secondary">
          Nothing matches "{query.trim()}". Try{' '}
          <Link to={`/process/${eventLogId}?tab=analysis&analysis=ask`} className="font-medium text-fg underline">
            Ask
          </Link>
          . It answers questions the list doesn't cover.
        </div>
      )}
    </div>
  );
}

/**
 * One hub analysis on its own: title, subtitle, the module's controls on the
 * right (see analysisHeader.tsx), then the analysis. It sits inside the log
 * frame, whose header and "All analyses" tab already say where you are, so it
 * draws no breadcrumb and uses an h2 under the log's h1.
 */
function AnalysisView({
  eventLogId,
  item,
  blockedReason,
  projectId,
}: {
  eventLogId: string;
  item: AnalysisItem;
  blockedReason: string | null;
  projectId?: string;
}) {
  const writeLock = useWriteLock();
  const [slot, setSlot] = useState<HTMLDivElement | null>(null);
  const [subtitleOverride, setSubtitleOverride] = useState<string | null>(null);
  const Component = item.component;
  let body: ReactNode;
  if (blockedReason) {
    body = (
      <EmptyState
        icon={Lock}
        title={shortLockReason(blockedReason)}
        description={`Column mapping is set when a log is imported. Upload this log again, or rebuild it in the log builder, and map the missing column to unlock ${item.label.toLowerCase()}.`}
        action={
          projectId ? (
            writeLock ? (
              <div className="flex flex-col items-center gap-2">
                <Button variant="primary" lockReason={writeLock}>
                  Map columns
                </Button>
                <LockNote reason={writeLock} />
              </div>
            ) : (
              <ButtonLink to={`/upload/${projectId}`} variant="primary">
                Map columns
              </ButtonLink>
            )
          ) : undefined
        }
      />
    );
  } else {
    body = (
      <>
        <FilterScopeNotice eventLogId={eventLogId} applied={!!item.appliesFilters} subject={item.label} className="mt-0" />
        <Component key={`${item.id}-${eventLogId}`} eventLogId={eventLogId} />
      </>
    );
  }
  const subtitle = subtitleOverride ?? (item.subtitleInModule ? null : item.subtitle ?? item.description);
  return (
    <div className="mx-auto flex w-full max-w-[1140px] flex-col gap-4 pb-6">
      <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-[1_1_320px] flex-col gap-1.5">
          <h2 className="m-0 text-[24px] font-semibold leading-tight tracking-[-0.02em] text-fg">{item.label}</h2>
          {item.term && <p className="m-0 text-[12px] text-fg-muted">Also known as {item.term}</p>}
          {subtitle && <p className="m-0 text-[14px] text-fg-secondary">{subtitle}</p>}
        </div>
        <div ref={setSlot} className="flex flex-wrap items-center gap-2.5 empty:hidden" />
      </header>
      <AnalysisHeaderSlotProvider target={slot} onSubtitle={setSubtitleOverride}>
        {body}
      </AnalysisHeaderSlotProvider>
    </div>
  );
}

function slug(s: string): string {
  return s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}

function capitalise(s: string): string {
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}
