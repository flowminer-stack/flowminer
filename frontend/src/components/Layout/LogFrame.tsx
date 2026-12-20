import { Suspense, useEffect, type ReactNode } from 'react';
import { create } from 'zustand';
import { Outlet, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { LayoutGrid, MoreHorizontal, Sparkles } from 'lucide-react';
import clsx from 'clsx';
import { useUIStore } from '@/store';
import { formatDate } from '@/utils/format';
import { Breadcrumb, type Crumb } from '@/components/ui/Breadcrumb';
import { Button } from '@/components/ui/Button';
import { SectionTabs, type SectionTab } from '@/components/ui/SectionTabs';
import { usePageHeader } from '@/components/ui/usePageHeader';
import { useDocumentTitle } from '@/components/ui/documentTitle';
import { MenuButton } from '@/components/Project/MenuButton';
import { LOG_PAGES, catalogueHref } from '@/components/AnalysisHub/catalogue';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import LogExportShare from '@/components/Filters/LogExportShare';
import { useActiveContextStore } from './useActiveContext';
import { useFilterStore } from '@/store/filterStore';

/** The log tabs, in the redesign's order. */
export type LogTabId = 'map' | 'variants' | 'performance' | 'conformance' | 'cases' | 'analyses';

/** Sub-views shown as pills under the tabs, per tab. */
export type LogSubviewId =
  | 'bottlenecks'
  | 'rework'
  | 'root-cause'
  | 'timing'
  | 'automation'
  | 'all-cases'
  | 'at-risk'
  | 'outliers'
  | 'tagged';

/** Hub analyses that are also a Cases pill. They open in the hub but light up Cases. */
const CASE_ANALYSES: Record<string, LogSubviewId> = {
  'density-clusters': 'outliers',
  'case-tags': 'tagged',
};

/** BottlenecksPage views picked with ?view=, each its own Performance pill. */
const BOTTLENECK_VIEWS: Record<string, LogSubviewId> = {
  timing: 'timing',
  automation: 'automation',
};

/** Which tab (and pill) a log route belongs to. Pages not listed fall under "All analyses". */
const ROUTE_TABS: Record<string, { tab: LogTabId; subview?: LogSubviewId }> = {
  variants: { tab: 'variants' },
  bottlenecks: { tab: 'performance', subview: 'bottlenecks' },
  rework: { tab: 'performance', subview: 'rework' },
  'root-cause': { tab: 'performance', subview: 'root-cause' },
  conformance: { tab: 'conformance' },
  'cases-at-risk': { tab: 'cases', subview: 'at-risk' },
};

/**
 * The tab and pill for a log page. /process/:id uses its ?tab= parameter:
 * cases and analysis have their own tabs, every other view is the map.
 */
export function logTabFor(pathname: string, search: URLSearchParams): { tab: LogTabId; subview?: LogSubviewId } {
  const segment = pathname.split('/').filter(Boolean)[0] ?? '';
  if (segment === 'process') {
    const t = search.get('tab');
    if (t === 'cases') return { tab: 'cases', subview: 'all-cases' };
    if (t === 'analysis') {
      const sub = CASE_ANALYSES[search.get('analysis') ?? ''];
      return sub ? { tab: 'cases', subview: sub } : { tab: 'analyses' };
    }
    return { tab: 'map' };
  }
  if (segment === 'bottlenecks') {
    return { tab: 'performance', subview: BOTTLENECK_VIEWS[search.get('view') ?? ''] ?? 'bottlenecks' };
  }
  return ROUTE_TABS[segment] ?? { tab: 'analyses' };
}

export function logTabs(logId: string, badges?: Partial<Record<LogTabId, ReactNode>>): SectionTab[] {
  return [
    // The Map tab passes ?tab=map so it always opens the 2D map, never the
    // City view that large logs otherwise land on.
    { id: 'map', label: 'Map', to: `/process/${logId}?tab=map` },
    { id: 'variants', label: 'Variants', to: `/variants/${logId}` },
    { id: 'performance', label: 'Performance', to: `/bottlenecks/${logId}`, badge: badges?.performance },
    { id: 'conformance', label: 'Conformance', to: `/conformance/${logId}` },
    { id: 'cases', label: 'Cases', to: `/process/${logId}?tab=cases` },
    {
      id: 'analyses',
      label: 'All analyses',
      to: `/process/${logId}?tab=analysis`,
      icon: <LayoutGrid size={14} />,
      alignEnd: true,
    },
  ];
}

const SUBVIEWS: Partial<Record<LogTabId, { id: LogSubviewId; label: string; to: (id: string) => string }[]>> = {
  performance: [
    { id: 'bottlenecks', label: 'Bottlenecks', to: (id) => `/bottlenecks/${id}` },
    { id: 'rework', label: 'Rework', to: (id) => `/rework/${id}` },
    { id: 'root-cause', label: 'Root cause', to: (id) => `/root-cause/${id}` },
    { id: 'timing', label: 'Waiting times', to: (id) => `/bottlenecks/${id}?view=timing` },
    { id: 'automation', label: 'Steps to automate', to: (id) => `/bottlenecks/${id}?view=automation` },
  ],
  cases: [
    { id: 'all-cases', label: 'All cases', to: (id) => `/process/${id}?tab=cases` },
    { id: 'at-risk', label: 'At risk', to: (id) => `/cases-at-risk/${id}` },
    { id: 'outliers', label: 'Outliers', to: (id) => `/process/${id}?tab=analysis&analysis=density-clusters` },
    { id: 'tagged', label: 'Tagged', to: (id) => `/process/${id}?tab=analysis&analysis=case-tags` },
  ],
};

interface HeaderSlot {
  actions: ReactNode;
  badges: Partial<Record<LogTabId, ReactNode>> | undefined;
}
const useHeaderSlot = create<HeaderSlot>()(() => ({ actions: null, badges: undefined }));

/**
 * Lets a page inside LogFrame put buttons (and tab badges) into the shared
 * header. Pass `deps` like a useEffect dependency list; the slot clears when
 * the page unmounts.
 *
 *   useLogHeaderActions(<Button size="md" onClick={exportCsv}>Export</Button>, [exportCsv]);
 */
export function useLogHeaderActions(
  actions: ReactNode,
  deps: unknown[] = [],
  badges?: Partial<Record<LogTabId, ReactNode>>,
) {
  useEffect(() => {
    useHeaderSlot.setState({ actions, badges });
    return () => useHeaderSlot.setState({ actions: null, badges: undefined });
    // The caller lists what the actions depend on, as with useMemo.
  }, deps);
}

export interface LogPageHeaderProps {
  logId: string;
  /** Current tab. Derived from the URL when left out. */
  active?: LogTabId | null;
  /** Replaces the metadata line under the title. */
  meta?: ReactNode;
  /** Buttons before "Ask about this log", e.g. Export and Share. */
  actions?: ReactNode;
  /** Small badge per tab, e.g. the number of findings on Performance. */
  badges?: Partial<Record<LogTabId, ReactNode>>;
  /** Hide the tab bar (object-centric logs have no log tabs). */
  hideTabs?: boolean;
}

/**
 * Header of every log page: breadcrumb (Projects / project), the log's file
 * name in mono, a metadata line, actions, and the log tab bar.
 *
 * The log and project come from the shell's resolved context, so the header
 * costs no extra requests.
 */
export function LogPageHeader({ logId, active, meta, actions, badges, hideTabs }: LogPageHeaderProps) {
  usePageHeader();
  const location = useLocation();
  const [search] = useSearchParams();
  const toggleAiChat = useUIStore((s) => s.toggleAiChat);
  const ctx = useActiveContextStore();
  const log = ctx.log?.id === logId ? ctx.log : null;
  const project = log && ctx.project?.id === log.project_id ? ctx.project : null;
  const where = logTabFor(location.pathname, search);
  const current = active === undefined ? where.tab : active;
  const isOcel = log?.log_type === 'ocel';
  const navigate = useNavigate();

  // Browser tab: the pill or tab name and the log. A page inside the frame
  // with its own title (an analysis) claims a higher priority.
  const tabLabel =
    (where.subview && SUBVIEWS[where.tab]?.find((p) => p.id === where.subview)?.label) ||
    logTabs(logId).find((t) => t.id === current)?.label;
  useDocumentTitle([typeof tabLabel === 'string' ? tabLabel : null, log?.name]);

  // Pages about this log that are not tabs: priorities, health, what uses it,
  // step roles and comparing it with another log. Export and Share sit next
  // to this menu, tags under the Cases tab.
  const logPages = LOG_PAGES.filter((p) => p.key !== 'export-log' && p.key !== 'case-tags');

  const crumbs: Crumb[] = [{ label: 'Projects', to: '/projects' }];
  if (log) crumbs.push({ label: project?.name ?? 'Project', to: `/projects/${log.project_id}` });

  return (
    <div className="flex flex-col gap-3.5">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <Breadcrumb items={crumbs} />
          <div className="flex min-w-0 flex-wrap items-center gap-x-2.5 gap-y-1">
            <h1 className="m-0 min-w-0 truncate font-mono text-[22px] font-medium tracking-[-0.02em] text-fg">
              {log ? log.name : <span className="skeleton inline-block h-6 w-48 align-middle" aria-label="Loading log" />}
            </h1>
            {meta ??
              (log && (
                <span className="text-[13px] text-fg-secondary">
                  <span className="font-mono">{log.total_events.toLocaleString()}</span> events ·{' '}
                  <span className="font-mono">{log.total_activities.toLocaleString()}</span> activities · ingested{' '}
                  {formatDate(log.created_at)}
                </span>
              ))}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {actions}
          {!isOcel && (
            <MenuButton
              label="This log"
              icon={<MoreHorizontal size={14} aria-hidden />}
              size="md"
              heading="About this log"
              items={logPages.map((p) => ({
                key: p.key,
                label: p.name,
                hint: p.description,
                icon: <p.icon size={14} aria-hidden />,
                onSelect: () => navigate(catalogueHref(p, logId)),
              }))}
            />
          )}
          <Button variant="primary" icon={<Sparkles size={14} />} onClick={toggleAiChat} data-tour="ask-ai">
            Ask about this log
          </Button>
        </div>
      </header>
      {!hideTabs && !isOcel && (
        <SectionTabs label="Log views" tabs={logTabs(logId, badges)} active={current} />
      )}
    </div>
  );
}

/**
 * Layout route for log pages. Renders LogPageHeader, the sub-view pills for
 * tabs that have them, then the page. `fill` makes the page take the rest of
 * the viewport (the process map needs a fixed-height canvas).
 *
 * In App.tsx:
 *   <Route element={<LogFrame />}>  <Route path="/variants/:eventLogId" ... />  </Route>
 */
export default function LogFrame({ fill = false }: { fill?: boolean }) {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const location = useLocation();
  const [search] = useSearchParams();
  const slot = useHeaderSlot();
  const { tab, subview } = logTabFor(location.pathname, search);
  // Chips scoped to one tab (see FilterChip.scope) go when you leave it.
  useEffect(() => {
    if (eventLogId) useFilterStore.getState().dropScopedChips(tab);
  }, [eventLogId, tab]);
  if (!eventLogId) return <Outlet />;
  const pills = SUBVIEWS[tab];

  return (
    <div className={clsx('mx-auto flex w-full max-w-[1320px] flex-col gap-3.5', fill && 'h-canvas-page')}>
      {/* Every log tab gets Export and Share. A page that sets no actions gets
          the plain pair, whose Export menu offers the event log file. */}
      <LogPageHeader
        logId={eventLogId}
        actions={slot.actions ?? <LogExportShare eventLogId={eventLogId} />}
        badges={slot.badges}
      />
      {pills && subview && (
        <SectionTabs
          label={tab === 'performance' ? 'Performance views' : 'Case views'}
          variant="pills"
          active={subview}
          tabs={pills.map((p) => ({ id: p.id, label: p.label, to: p.to(eventLogId) }))}
        />
      )}
      <div className={clsx('min-w-0', fill && 'flex min-h-0 flex-1 flex-col')}>
        {/* Its own boundary, so the header stays put while a page chunk loads. */}
        <Suspense
          fallback={
            <div className="flex min-h-[40vh] items-center justify-center">
              <LoadingSpinner size="md" />
            </div>
          }
        >
          <Outlet />
        </Suspense>
      </div>
    </div>
  );
}
