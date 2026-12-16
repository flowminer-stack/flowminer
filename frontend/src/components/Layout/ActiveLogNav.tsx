import { useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
  Map,
  GitBranch,
  AlertTriangle,
  CheckCircle2,
  ShieldAlert,
  LayoutGrid,
  Boxes,
  Gauge,
  HeartPulse,
  Search,
  Repeat,
  TrendingUp,
  Workflow,
  FlaskConical,
  Bot,
  ChevronDown,
} from 'lucide-react';
import clsx from 'clsx';
import { useUIStore, useEventLogsStore } from '@/store';
import { getActiveLogId } from '@/utils/activeLog';
import { PALETTE_SHORTCUT_LABEL } from './paletteShortcut';

// The most-used analyses, surfaced inline whenever the user is inside a log so
// the core catalog is one click away — no drilling into the process view and
// hunting the Analysis tab. "All analyses" opens the full command palette.
const QUICK_LINKS: { label: string; icon: React.ElementType; to: (id: string) => string }[] = [
  // ?tab=map: a link that says "Process Map" must open the 2D map, never the
  // City tab that large logs otherwise auto-land on.
  { label: 'Process Map', icon: Map, to: (id) => `/process/${id}?tab=map` },
  { label: 'Variants', icon: GitBranch, to: (id) => `/variants/${id}` },
  { label: 'Bottlenecks', icon: AlertTriangle, to: (id) => `/bottlenecks/${id}` },
  { label: 'Conformance', icon: CheckCircle2, to: (id) => `/conformance/${id}` },
  { label: 'Cases at Risk', icon: ShieldAlert, to: (id) => `/cases-at-risk/${id}` },
];

// The next tier: still page-level analyses people ask for by name. They sit
// behind a "More analyses" toggle so the sidebar stays short. Everything else
// (and the in-page Analysis Hub items) is one search away in the palette.
const MORE_LINKS: { label: string; icon: React.ElementType; segment: string }[] = [
  { label: 'Mission Control', icon: Gauge, segment: 'mission-control' },
  { label: 'Process Health', icon: HeartPulse, segment: 'health' },
  { label: 'Root Cause', icon: Search, segment: 'root-cause' },
  { label: 'Rework', icon: Repeat, segment: 'rework' },
  { label: 'Concept Drift', icon: TrendingUp, segment: 'drift' },
  { label: 'Causal Map', icon: Workflow, segment: 'causal-map' },
  { label: 'Simulate', icon: FlaskConical, segment: 'simulate' },
  { label: 'Automation ROI', icon: Bot, segment: 'automation-roi' },
];

const MORE_KEY = 'flowminer-sidebar-more-analyses';

function loadMoreOpen(): boolean {
  try {
    return localStorage.getItem(MORE_KEY) === '1';
  } catch {
    return false;
  }
}

export default function ActiveLogNav() {
  const [moreOpen, setMoreOpen] = useState(loadMoreOpen);
  const location = useLocation();
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);
  const openPalette = useUIStore((s) => s.openPalette);
  const currentEventLog = useEventLogsStore((s) => s.currentEventLog);

  const logId = getActiveLogId(location.pathname);
  if (!logId) return null;

  const logName = currentEventLog?.id === logId ? currentEventLog.name : null;
  // The quick links are standard-log analyses; on an OCEL log each one
  // fails with a 400. Offer the object-centric view instead.
  const isOcel =
    location.pathname.startsWith('/ocpm/') ||
    (currentEventLog?.id === logId && currentEventLog.log_type === 'ocel');
  const links = isOcel
    ? [{ label: 'Object-centric view', icon: Boxes, to: (id: string) => `/ocpm/${id}` }]
    : QUICK_LINKS;
  // The group with the current page stays open, like the sidebar sections.
  const moreHoldsActive = MORE_LINKS.some((l) => location.pathname === `/${l.segment}/${logId}`);
  const showMore = !isOcel && (moreOpen || moreHoldsActive);

  const labelClasses = clsx(
    'whitespace-nowrap transition-opacity duration-150',
    sidebarOpen ? 'opacity-100' : 'opacity-0 lg:opacity-0 max-lg:opacity-100',
  );

  return (
    <div className="mb-4">
      <p
        className={clsx(
          'truncate px-2.5 pb-1 text-[10px] font-bold uppercase tracking-widest text-accent transition-opacity duration-150',
          sidebarOpen ? 'opacity-100' : 'opacity-0 lg:opacity-0 max-lg:opacity-100',
        )}
        title={logName ?? undefined}
      >
        {logName ? `Log · ${logName}` : isOcel ? 'OCEL log' : 'Active log'}
      </p>
      <div className="space-y-0.5">
        {links.map(({ label, icon: Icon, to }) => {
          const path = to(logId);
          // Compare without the query string — pathname never includes it.
          const isActive = location.pathname === path.split('?')[0];
          return (
            <NavLink
              key={label}
              to={path}
              onClick={() => {
                if (window.innerWidth < 1024) setSidebarOpen(false);
              }}
              title={!sidebarOpen ? label : undefined}
              aria-current={isActive ? 'page' : undefined}
              className={clsx(
                'flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[12px] font-medium transition-colors',
                isActive ? 'bg-accent/10 text-accent' : 'text-fg-muted hover:bg-surface-3 hover:text-fg',
              )}
            >
              <Icon size={15} strokeWidth={1.8} className="shrink-0" />
              <span className={labelClasses}>{label}</span>
            </NavLink>
          );
        })}
        {!isOcel && (
          <>
            <button
              type="button"
              onClick={() => {
                if (moreHoldsActive) return;
                const next = !moreOpen;
                setMoreOpen(next);
                try {
                  localStorage.setItem(MORE_KEY, next ? '1' : '0');
                } catch {
                  /* localStorage unavailable */
                }
              }}
              aria-expanded={showMore}
              aria-controls="sidebar-more-analyses"
              aria-disabled={moreHoldsActive || undefined}
              title={!sidebarOpen ? 'More analyses' : undefined}
              className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-fg-muted transition-colors hover:bg-surface-3 hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
            >
              <ChevronDown
                size={15}
                strokeWidth={1.8}
                aria-hidden
                className={clsx('shrink-0 transition-transform duration-150', !showMore && '-rotate-90')}
              />
              <span className={labelClasses}>More analyses</span>
            </button>
            {showMore && (
              <div id="sidebar-more-analyses" className="space-y-0.5">
                {MORE_LINKS.map(({ label, icon: Icon, segment }) => {
                  const path = `/${segment}/${logId}`;
                  const isActive = location.pathname === path;
                  return (
                    <NavLink
                      key={segment}
                      to={path}
                      onClick={() => {
                        if (window.innerWidth < 1024) setSidebarOpen(false);
                      }}
                      title={!sidebarOpen ? label : undefined}
                      aria-current={isActive ? 'page' : undefined}
                      className={clsx(
                        'flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[12px] font-medium transition-colors',
                        isActive ? 'bg-accent/10 text-accent' : 'text-fg-muted hover:bg-surface-3 hover:text-fg',
                      )}
                    >
                      <Icon size={15} strokeWidth={1.8} className="shrink-0" />
                      <span className={labelClasses}>{label}</span>
                    </NavLink>
                  );
                })}
              </div>
            )}
          </>
        )}
        {isOcel && (
          <p
            className={clsx(
              'px-2.5 pb-1 text-[10px] leading-snug text-fg-faint',
              sidebarOpen ? 'block' : 'hidden max-lg:block',
            )}
          >
            Process map, variants and the other analyses run on one object type: use Analyze by
            object type on the OCEL page.
          </p>
        )}
        <button
          onClick={() => {
            if (!sidebarOpen) setSidebarOpen(true);
            openPalette();
          }}
          title={!sidebarOpen ? `All analyses (${PALETTE_SHORTCUT_LABEL})` : undefined}
          className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-fg-faint transition-colors hover:bg-surface-3 hover:text-fg-muted"
        >
          <LayoutGrid size={15} strokeWidth={1.8} className="shrink-0" />
          <span className={labelClasses}>All analyses</span>
          <kbd
            className={clsx(
              'ml-auto rounded border border-line bg-surface-1 px-1 py-px text-[11px] font-medium text-fg-muted',
              sidebarOpen ? 'inline-block' : 'hidden max-lg:inline-block',
            )}
          >
            {PALETTE_SHORTCUT_LABEL}
          </kbd>
        </button>
      </div>
    </div>
  );
}
