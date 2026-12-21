import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigationType } from 'react-router-dom';
import { Lock, Search } from 'lucide-react';
import clsx from 'clsx';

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
import { useDocumentTitle } from '@/components/ui/documentTitle';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import {
  ANALYSIS_CATALOGUE,
  HUB_ANALYSES,
  LOG_PAGES,
  catalogueHintKey,
  catalogueHref,
  type CatalogueEntry,
  type HubAnalysis,
} from './catalogue';
import { closestMatches, matchesAllWords } from '@/components/Layout/paletteSearch';

export { ANALYSIS_CATALOGUE, catalogueHref } from './catalogue';
export type { CatalogueEntry, CatalogueGroup, CatalogueTarget } from './catalogue';

interface AnalysisHubProps {
  eventLogId: string;
  /** The analysis to open, from ?analysis=. Without it the hub shows the catalogue. */
  initialAnalysisId?: string;
}

type AnalysisItem = HubAnalysis & { component: React.ComponentType<{ eventLogId: string }> };

/** The module behind each hub analysis. The copy lives in ./catalogue. */
const COMPONENTS: Record<string, React.ComponentType<{ eventLogId: string }>> = {
  'performance-dfg': PerformanceDFG,
  'temporal-profile': TemporalProfile,
  spectrum: PerformanceSpectrum,
  'case-overlap': CaseOverlap,
  'batch-detection': BatchDetection,
  'calendar-heatmap': CalendarHeatmap,
  'timed-compliance': ComplianceDashboard,
  declare: DeclareRules,
  'log-skeleton': LogSkeleton,
  'four-eyes': FourEyes,
  efg: EventuallyFollowsGraph,
  clustering: CaseClustering,
  'org-roles': OrgRoles,
  sna: SNAView,
  'agent-mining': AgentMining,
  ask: AskAI,
  'sql-sandbox': SqlSandbox,
  features: FeatureExport,
  'ltl-check': RuleCheck,
  'density-clusters': DensityClusters,
  'staff-assignment': StaffAssignment,
  predictions: Predictions,
  counterfactual: Counterfactual,
  'monte-carlo': SimulationRanges,
  'export-log': ExportLog,
  'case-tags': CaseTags,
  blueprint: Blueprint,
};

export const ANALYSIS_ITEMS: AnalysisItem[] = HUB_ANALYSES.map((m) => ({ ...m, component: COMPONENTS[m.id] }));


/** "Needs a resource column", without the hint's longer explanation. */
function shortLockReason(reason: string): string {
  if (/resource/i.test(reason)) return 'Needs a resource column';
  if (/cost/i.test(reason)) return 'Needs a cost column';
  return reason;
}

function entryFields(e: CatalogueEntry) {
  return { label: e.name, term: e.term, keywords: e.keywords, description: e.description };
}

function matches(entry: CatalogueEntry, q: string): boolean {
  return !q || matchesAllWords(q, [entry.name, entry.term, entry.description, ...(entry.keywords ?? [])]);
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

/**
 * Back to the catalogue lands where it was scrolled to. The page scrolls as
 * a whole and the catalogue renders after the log loads, so the browser's
 * own restoration finds a short page and stops at the top.
 */
function useCatalogueScroll(eventLogId: string) {
  const navType = useNavigationType();
  useEffect(() => {
    const key = `flowminer-catalogue-scroll::${eventLogId}`;
    let frame = 0;
    if (navType === 'POP') {
      const y = Number(sessionStorage.getItem(key) ?? 0);
      let tries = 0;
      const restore = () => {
        const room = document.documentElement.scrollHeight - window.innerHeight;
        if (room >= y || tries++ > 60) window.scrollTo(0, y);
        else frame = requestAnimationFrame(restore);
      };
      if (y > 0) frame = requestAnimationFrame(restore);
    }
    let pending = 0;
    const save = () => {
      if (pending) return;
      pending = requestAnimationFrame(() => {
        pending = 0;
        try {
          sessionStorage.setItem(key, String(Math.round(window.scrollY)));
        } catch {
          /* sessionStorage unavailable */
        }
      });
    };
    window.addEventListener('scroll', save, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      cancelAnimationFrame(pending);
      window.removeEventListener('scroll', save);
    };
    // Once per visit to the catalogue.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId]);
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
  useCatalogueScroll(eventLogId);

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
  const lockOf = (e: CatalogueEntry) => hints.disabledReason(catalogueHintKey(e));
  const lockedCount = all.filter((e) => lockOf(e)).length;
  const needResource = all.filter((e) => /resource/i.test(lockOf(e) ?? '')).length;
  const needCost = all.filter((e) => /cost/i.test(lockOf(e) ?? '')).length;

  // A search also looks at the log pages under the catalogue.
  const searchable = q ? [...ANALYSIS_CATALOGUE, { title: 'Also for this log', entries: LOG_PAGES }] : ANALYSIS_CATALOGUE;
  const groups = searchable.map((g) => ({ ...g, entries: g.entries.filter((e) => matches(e, q)) })).filter(
    (g) => g.entries.length > 0,
  );
  const closest = groups.length === 0 && q ? closestMatches(q, [...all, ...LOG_PAGES], entryFields, 3) : [];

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
                      {e.useWhen && <span className="text-[12px] leading-[1.4] text-fg-muted">{e.useWhen}</span>}
                      {e.opensTab && <span className="text-[11.5px] text-fg-muted">Opens the {e.opensTab} tab</span>}
                    </Link>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}

      {!q && (
        <nav aria-labelledby="log-pages-h" className="flex flex-wrap items-baseline gap-x-3 gap-y-1.5 border-t border-line-divider pt-3.5">
          <h3 id="log-pages-h" className="m-0 text-[13px] font-medium text-fg-secondary">
            Also for this log
          </h3>
          {LOG_PAGES.map((p) => (
            <Link key={p.key} to={catalogueHref(p, eventLogId)} title={p.description} className="text-[13px] font-medium text-fg underline-offset-2 hover:underline">
              {p.name}
            </Link>
          ))}
        </nav>
      )}

      {groups.length === 0 && (
        <div className="rounded-xl border border-dashed border-line-strong p-8 text-center text-[14px] text-fg-secondary">
          Nothing matches "{query.trim()}".{' '}
          {closest.length > 0 && (
            <>
              Did you mean{' '}
              {closest.map((c, i) => (
                <span key={c.key}>
                  {i > 0 && (i === closest.length - 1 ? ' or ' : ', ')}
                  <Link to={catalogueHref(c, eventLogId)} className="font-medium text-fg underline">
                    {c.name}
                  </Link>
                </span>
              ))}
              ?{' '}
            </>
          )}
          Or try{' '}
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
  const logName = useActiveContextStore((st) => (st.log?.id === eventLogId ? st.log.name : null));
  useDocumentTitle([item.label, logName], 2);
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
