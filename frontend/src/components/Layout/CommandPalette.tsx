import { useEffect, useId, useMemo, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  ArrowLeft,
  CornerDownLeft,
  FileText,
  FolderKanban,
  LayoutDashboard,
  Loader2,
  ChevronDown,
  ChevronRight,
  LayoutGrid,
  Lock,
  MessageSquare,
  Search,
  Star,
  X,
  type LucideIcon,
} from 'lucide-react';
import clsx from 'clsx';
import { useAuthStore, useUIStore } from '@/store';
import { search as searchApi } from '@/api/search';
import { dashboards as dashboardsApi } from '@/api/dashboards';
import { dashboardData } from '@/api/dashboardData';
import type { Dashboard, EventLog, SearchResult } from '@/types';
import type { DataSourceLog } from '@/types/dashboardData';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import { getCached } from '@/store/analysisCache';
import { getActiveLogId, getActiveProjectId } from '@/utils/activeLog';
import { getAnalysisHints } from '@/utils/analysisHints';
import { markOnboardingStep } from '@/utils/onboarding';
import {
  ANALYSIS_PALETTE_GROUPS,
  analysisHintKey,
  analysisPath,
  type AnalysisPaletteItem,
} from '@/components/ProcessMap/AnalysisPalette';
import { useWriteLock } from '@/store/authStore';
import { NAV_SECTIONS } from './navConfig';
import { closestMatches, rankMatches, scoreMatch, type SearchFields } from './paletteSearch';
import { buildCommands, type Command } from './paletteCommands';

/* ── Command palette ──────────────────────────────────────────────────────
 * The one search in the app. Layout mounts it once; it opens from the header
 * trigger, "/", Cmd/Ctrl+K, the process-view "Analyze" button and the
 * active-log quick links, all through useUIStore().openPalette.
 *
 * Sources:
 *   - Go to: top-level pages from navConfig (filtered client side)
 *   - Analyses: the registry in ProcessMap/AnalysisPalette
 *   - Projects, event logs, activities: GET /search (debounced)
 *   - Dashboards: GET /dashboards, fetched once per open, filtered here
 *   - Ask AI: hands the query to the "ask" analysis
 *
 * Analyses run on a target log: the log in the current route, else a log
 * picked in this palette, else the last opened log. With no usable target,
 * choosing an analysis switches the palette to a log picker
 * (GET /dashboard-data/sources, falling back to search results).
 */

type Row = {
  id: string;
  label: string;
  detail?: string | null;
  meta?: string;
  icon: LucideIcon;
  tone: 'accent' | 'muted';
  blocked?: boolean;
  recommended?: boolean;
  /** A group header row that opens or folds its group. */
  expanded?: boolean;
  onSelect: () => void;
};

type Section = { id: string; label: string; rows: Row[] };

/** What the log picker is choosing a log for. */
type Picker = { analysis: AnalysisPaletteItem | null; ask: string | null; sla?: boolean; browse?: boolean };

type Load<T> = { status: 'idle' | 'loading' | 'ok' | 'error'; data: T };

const LIMIT = { pages: 5, projects: 5, logs: 6, dashboards: 5, activities: 5, sources: 50 };
const SEARCH_DEBOUNCE_MS = 200;
/** Sections that hold real matches, as opposed to suggestions and Ask AI. */
const DIRECT_SECTIONS = new Set(['analyses', 'pages', 'settings', 'projects', 'logs', 'dashboards', 'activities', 'ocel-only']);

function isTypingTarget(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  if (!el || !el.tagName) return false;
  return (
    el.tagName === 'INPUT' ||
    el.tagName === 'TEXTAREA' ||
    el.tagName === 'SELECT' ||
    el.isContentEditable
  );
}

function includes(q: string, ...fields: Array<string | null | undefined>): boolean {
  return fields.some((f) => !!f && f.toLowerCase().includes(q));
}

function itemFields(i: AnalysisPaletteItem): SearchFields {
  return { label: i.label, term: i.term, keywords: i.keywords, description: i.description };
}

export default function CommandPalette() {
  const navigate = useNavigate();
  const location = useLocation();
  const baseId = useId();
  const listboxId = `${baseId}-listbox`;
  const titleId = `${baseId}-title`;

  const open = useUIStore((s) => s.paletteOpen);
  const openPalette = useUIStore((s) => s.openPalette);
  const closePalette = useUIStore((s) => s.closePalette);
  const togglePalette = useUIStore((s) => s.togglePalette);
  const lastEventLogId = useUIStore((s) => s.lastEventLogId);
  const lastProjectId = useUIStore((s) => s.lastProjectId);
  const setLastEventLogId = useUIStore((s) => s.setLastEventLogId);
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin');
  const canWrite = useAuthStore((s) => !s.demoMode && (s.user?.role === 'admin' || s.user?.role === 'analyst'));
  const logout = useAuthStore((s) => s.logout);
  const theme = useUIStore((s) => s.theme);
  const toggleTheme = useUIStore((s) => s.toggleTheme);
  const recentLogs = useUIStore((s) => s.recentLogs);
  const writeLock = useWriteLock();
  const [expanded, setExpanded] = useState<string | null>(null);

  const [query, setQuery] = useState('');
  const [picker, setPicker] = useState<Picker | null>(null);
  const [pickedLogId, setPickedLogId] = useState<string | null>(null);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [entities, setEntities] = useState<Load<SearchResult[]>>({ status: 'idle', data: [] });
  const [dashboardList, setDashboardList] = useState<Load<Dashboard[]>>({ status: 'idle', data: [] });
  const [sources, setSources] = useState<Load<DataSourceLog[]>>({ status: 'idle', data: [] });

  const inputRef = useRef<HTMLInputElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const session = useRef(0);
  const dashboardsRequested = useRef(false);
  const sourcesRequested = useRef(false);

  // ── Target log for analyses ────────────────────────────────────────────
  const routeLogId = getActiveLogId(location.pathname);
  const candidateLogId = pickedLogId ?? routeLogId ?? lastEventLogId;
  const [candidate, setCandidate] = useState<{ id: string; log: EventLog | null; failed: boolean } | null>(null);
  // Only the log's metadata is needed here (name, mapped columns). This reads
  // the shared cache but never writes it: useEventLogData treats a cached log
  // as "preview and summary already loaded", so a write would starve the
  // process view.
  useEffect(() => {
    if (!open || !candidateLogId) return;
    const cached = getCached<EventLog>(candidateLogId, 'eventLog');
    if (cached) {
      setCandidate({ id: candidateLogId, log: cached, failed: false });
      return;
    }
    let cancelled = false;
    eventLogsApi
      .get(candidateLogId)
      .then((log) => {
        if (!cancelled) setCandidate({ id: candidateLogId, log, failed: false });
      })
      .catch(() => {
        if (!cancelled) setCandidate({ id: candidateLogId, log: null, failed: true });
      });
    return () => {
      cancelled = true;
    };
  }, [open, candidateLogId]);
  const candidateLog = candidate?.id === candidateLogId ? candidate.log : null;
  const candidateError = candidate?.id === candidateLogId && candidate.failed;
  // A remembered log that no longer loads (deleted, access revoked) is not a
  // usable target; the palette asks for a log instead of routing to a 404.
  const fallbackBroken = !routeLogId && !pickedLogId && candidateError;
  // The analyses here need a standard log: on an OCEL log they all fail
  // with a 400. The OCPM route is OCEL by definition; elsewhere the loaded
  // log says so.
  const routeSegment = location.pathname.split('/').filter(Boolean)[0];
  const candidateIsOcel =
    candidateLog?.log_type === 'ocel' ||
    (!!routeLogId && candidateLogId === routeLogId && routeSegment === 'ocpm');
  const targetLogId = fallbackBroken || candidateIsOcel ? null : candidateLogId;
  const targetLog = candidateLog && candidateLog.id === targetLogId ? candidateLog : null;
  const hints = useMemo(() => (targetLog ? getAnalysisHints(targetLog) : null), [targetLog]);

  // On a project page, the project's logs: each gets a "Change SLA target"
  // command (N11).
  const routeProjectId = routeSegment === 'projects' ? getActiveProjectId(location.pathname) : null;
  const [projectLogs, setProjectLogs] = useState<{ projectId: string; logs: EventLog[] } | null>(null);
  useEffect(() => {
    if (!open || !routeProjectId || projectLogs?.projectId === routeProjectId) return;
    let cancelled = false;
    eventLogsApi
      .list(routeProjectId)
      .then((logs) => {
        if (!cancelled) setProjectLogs({ projectId: routeProjectId, logs });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [open, routeProjectId, projectLogs]);

  // Forget a remembered OCEL log (stored before this check existed, or
  // opened on a standard-log route).
  useEffect(() => {
    if (candidateLog?.log_type === 'ocel' && candidateLog.id === lastEventLogId) setLastEventLogId(null);
  }, [candidateLog, lastEventLogId, setLastEventLogId]);

  // Remember the active log so analyses have a target after the user moves to
  // a page without one (Overview, Projects), and tick the onboarding steps.
  useEffect(() => {
    if (!routeLogId) return;
    const seg = location.pathname.split('/').filter(Boolean)[0];
    // An OCEL log is never a target for these analyses, so don't remember it.
    if (seg === 'ocpm') return;
    setLastEventLogId(routeLogId);
    if (seg === 'process') markOnboardingStep('map');
    else markOnboardingStep('analysis');
  }, [routeLogId, location.pathname, setLastEventLogId]);

  // ── Global shortcuts: "/" opens, Cmd/Ctrl+K toggles ────────────────────
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const typing = isTypingTarget(e.target);
      const inPalette = !!dialogRef.current && dialogRef.current.contains(e.target as Node);
      if ((e.metaKey || e.ctrlKey) && !e.altKey && (e.key === 'k' || e.key === 'K')) {
        // Leave Cmd/Ctrl+K alone in other fields (editors bind it too).
        if (typing && !inPalette) return;
        e.preventDefault();
        togglePalette();
        return;
      }
      if (e.key === '/' && !e.metaKey && !e.ctrlKey && !e.altKey && !typing) {
        if (useUIStore.getState().paletteOpen) return;
        e.preventDefault();
        openPalette();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [openPalette, togglePalette]);

  // ── Open / close lifecycle ─────────────────────────────────────────────
  useEffect(() => {
    if (!open) return;
    setQuery('');
    setPicker(null);
    setPickedLogId(null);
    setActiveId(null);
    setExpanded(null);
    setDashboardList({ status: 'idle', data: [] });
    setSources({ status: 'idle', data: [] });
    session.current++;
    dashboardsRequested.current = false;
    sourcesRequested.current = false;

    const previouslyFocused = document.activeElement as HTMLElement | null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const raf = requestAnimationFrame(() => inputRef.current?.focus());
    return () => {
      session.current++;
      cancelAnimationFrame(raf);
      document.body.style.overflow = previousOverflow;
      if (previouslyFocused && document.body.contains(previouslyFocused)) previouslyFocused.focus();
    };
  }, [open]);

  // Entity search, debounced. Stale responses are dropped by the cleanup flag.
  const trimmed = query.trim();
  // The picker only needs /search when the log list failed to load.
  const needEntities = !picker || sources.status === 'error';
  useEffect(() => {
    if (!open || !trimmed || !needEntities) {
      setEntities({ status: 'idle', data: [] });
      return;
    }
    let cancelled = false;
    setEntities((prev) => ({ status: 'loading', data: prev.data }));
    const handle = setTimeout(() => {
      searchApi
        .query(trimmed)
        .then((res) => {
          if (!cancelled) setEntities({ status: 'ok', data: res.results });
        })
        .catch(() => {
          if (!cancelled) setEntities({ status: 'error', data: [] });
        });
    }, SEARCH_DEBOUNCE_MS);
    return () => {
      cancelled = true;
      clearTimeout(handle);
    };
  }, [trimmed, open, needEntities]);

  // Dashboards are not in /search. Fetch the list once per open, on the first
  // query, and filter it here. The session number drops answers that arrive
  // after the palette closed.
  useEffect(() => {
    if (!open || !trimmed || picker || dashboardsRequested.current) return;
    dashboardsRequested.current = true;
    const token = session.current;
    setDashboardList({ status: 'loading', data: [] });
    dashboardsApi
      .list()
      .then((list) => {
        if (session.current === token) setDashboardList({ status: 'ok', data: list });
      })
      .catch(() => {
        if (session.current === token) setDashboardList({ status: 'error', data: [] });
      });
  }, [open, trimmed, picker]);

  // Log list for the picker, also once per open.
  useEffect(() => {
    if (!open || !picker || sourcesRequested.current) return;
    sourcesRequested.current = true;
    const token = session.current;
    setSources({ status: 'loading', data: [] });
    dashboardData
      .listSources()
      .then((list) => {
        if (session.current === token) {
          setSources({ status: 'ok', data: list.filter((l) => l.log_type !== 'ocel') });
        }
      })
      .catch(() => {
        if (session.current === token) setSources({ status: 'error', data: [] });
      });
  }, [open, picker]);

  // ── Actions ────────────────────────────────────────────────────────────
  const go = (path: string) => {
    closePalette();
    navigate(path);
  };

  // Go to a page, then scroll to one card on it once it has rendered.
  const goTo = (path: string, elementId: string) => {
    go(path);
    let tries = 0;
    const find = () => {
      const el = document.getElementById(elementId);
      if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
      else if (++tries < 20) window.setTimeout(find, 100);
    };
    window.setTimeout(find, 50);
  };

  const runAnalysis = (item: AnalysisPaletteItem, logId: string) => {
    markOnboardingStep('analysis');
    go(analysisPath(item, logId));
  };

  const runAsk = (q: string, logId: string) => {
    markOnboardingStep('analysis');
    go(`/process/${logId}?tab=analysis&analysis=ask&q=${encodeURIComponent(q)}`);
  };

  // The trigger of a mode switch (the footer "Change" button) unmounts, so
  // focus goes back to the input after every switch.
  const focusInput = () => requestAnimationFrame(() => inputRef.current?.focus());

  const startPicker = (next: Picker) => {
    setPicker(next);
    setQuery('');
    setActiveId(null);
    focusInput();
  };

  // Project tools work on a project. Use the one in the route, then the one
  // the target log belongs to, then the last project opened. With none of
  // those, the project list is the place to pick one.
  const openProjectTool = (item: AnalysisPaletteItem) => {
    const projectId =
      getActiveProjectId(location.pathname) ??
      targetLog?.project_id ??
      candidateLog?.project_id ??
      lastProjectId;
    markOnboardingStep('analysis');
    go(projectId ? analysisPath(item, projectId) : '/projects');
  };

  const openAnalysis = (item: AnalysisPaletteItem) => {
    if (item.kind === 'project') openProjectTool(item);
    else if (item.kind === 'ocel') {
      // Object-centric analyses run on an OCEL log: the one open, else pick one on /ocpm.
      if (candidateIsOcel && candidateLogId) runAnalysis(item, candidateLogId);
      else go('/ocpm');
    } else if (targetLogId) runAnalysis(item, targetLogId);
    else startPicker({ analysis: item, ask: null });
  };

  const openAsk = (q: string) => {
    if (targetLogId) runAsk(q, targetLogId);
    else startPicker({ analysis: null, ask: q });
  };

  const chooseLog = (logId: string, projectId?: string) => {
    setLastEventLogId(logId);
    if (picker?.sla) return go(projectId ? `/projects/${projectId}?sla=${logId}` : `/process/${logId}`);
    if (picker?.browse) return go(`/process/${logId}?tab=analysis`);
    if (picker?.analysis) return runAnalysis(picker.analysis, logId);
    if (picker?.ask) return runAsk(picker.ask, logId);
    setPickedLogId(logId);
    leavePicker();
  };

  const leavePicker = () => {
    setPicker(null);
    setQuery('');
    setActiveId(null);
    focusInput();
  };

  // ── Rows ───────────────────────────────────────────────────────────────
  const q = trimmed.toLowerCase();

  const sections: Section[] = useMemo(() => {
    const analysisRow = (item: AnalysisPaletteItem, group: string, prefix: string): Row => {
      const key = analysisHintKey(item);
      const blocked = hints?.disabledReason(key) ?? null;
      return {
        id: `${prefix}analysis-${item.kind}-${item.key}`,
        label: item.label,
        detail: blocked ?? item.description,
        meta: q ? group : undefined,
        icon: item.icon,
        tone: 'accent',
        blocked: !!blocked,
        recommended: !blocked && !!hints?.isRecommended(key),
        onSelect: () => openAnalysis(item),
      };
    };

    if (picker) {
      const rows: Row[] =
        sources.status === 'ok'
          ? sources.data
              .filter((l) => !q || includes(q, l.name, l.project_name))
              .slice(0, LIMIT.sources)
              .map((l) => ({
                id: `source-${l.id}`,
                label: l.name,
                detail: `${l.project_name} · ${l.total_cases.toLocaleString()} ${l.total_cases === 1 ? 'case' : 'cases'}`,
                icon: FileText,
                tone: 'muted' as const,
                onSelect: () => chooseLog(l.id, l.project_id),
              }))
          : sources.status === 'error'
            ? entities.data
                .filter((r) => r.type === 'event_log')
                .map((r) => ({
                  id: `source-${r.id}`,
                  label: r.name,
                  detail: r.parent_name ? `in ${r.parent_name}` : null,
                  icon: FileText,
                  tone: 'muted' as const,
                  onSelect: () => chooseLog(r.id, r.parent_id ?? undefined),
                }))
            : [];
      const browse: Row = {
        id: 'browse-projects',
        label: 'Browse projects',
        detail: 'Open a project and pick a log from there',
        icon: FolderKanban,
        tone: 'muted',
        onSelect: () => go('/projects'),
      };
      return [
        { id: 'logs', label: 'Event logs', rows },
        { id: 'browse', label: 'Browse', rows: [browse] },
      ].filter((s) => s.rows.length > 0);
    }

    const out: Section[] = [];

    // The project commands point at: the one in the route, else the one the
    // target log belongs to, else the last one opened.
    const scopeProjectId =
      getActiveProjectId(location.pathname) ?? targetLog?.project_id ?? candidateLog?.project_id ?? lastProjectId;
    // "Change SLA target" opens the target editor on the project page: for the
    // log in the route on a log page, for each log on a project page, and
    // through the log picker anywhere else.
    const slaLogs: EventLog[] =
      routeLogId && candidateLog && candidateLog.id === routeLogId && candidateLog.log_type !== 'ocel'
        ? [candidateLog]
        : routeProjectId && projectLogs?.projectId === routeProjectId
          ? projectLogs.logs.filter((l) => l.status === 'ready' && l.log_type !== 'ocel')
          : [];
    const commands = buildCommands({
      go,
      goTo,
      theme,
      toggleTheme: () => {
        toggleTheme();
        closePalette();
      },
      signOut: () => {
        closePalette();
        logout();
        navigate('/login');
      },
      projectId: scopeProjectId,
      slaLogs,
      pickSlaLog: () => startPicker({ analysis: null, ask: null, sla: true }),
    }).filter((c) => !c.adminOnly || isAdmin);
    const commandRow = (c: Command): Row => {
      const locked = c.writeOnly && !canWrite ? writeLock ?? 'Needs write access' : null;
      return {
        id: `command-${c.id}`,
        label: c.label,
        detail: locked ?? c.detail,
        icon: c.icon,
        tone: 'muted' as const,
        blocked: !!locked,
        // A locked action stays visible with its reason, and does nothing.
        onSelect: locked ? () => {} : c.run,
      };
    };

    const navPages = NAV_SECTIONS.flatMap((s) =>
      s.items.filter((i) => !i.adminOnly || isAdmin).map((i) => ({ item: i, section: s.label })),
    );
    const pageRow = ({ item: i, section }: (typeof navPages)[number]): Row => ({
      id: `page-${i.path}`,
      label: i.label,
      detail: i.hint ?? null,
      meta: section,
      icon: i.icon,
      tone: 'muted' as const,
      onSelect: () => go(i.path),
    });

    const allItems = ANALYSIS_PALETTE_GROUPS.flatMap((g) => g.items.map((item) => ({ item, group: g.label })));

    if (!q) {
      // Empty palette: where you were, where you can go, a few good starts,
      // then every analysis group folded to one row.
      const recent = recentLogs.slice(0, 3).map<Row>((l) => ({
        id: `recent-${l.id}`,
        label: l.name,
        detail: l.ocel ? 'Object-centric log' : 'Event log',
        icon: FileText,
        tone: 'muted',
        onSelect: () => go(l.ocel ? `/ocpm/${l.id}` : `/process/${l.id}`),
      }));
      if (recent.length) out.push({ id: 'recent', label: 'Recent logs', rows: recent });
      out.push({ id: 'pages', label: 'Go to', rows: navPages.filter((p) => p.section !== 'Settings').map(pageRow) });
      const isRec = (item: AnalysisPaletteItem) => {
        if (item.kind !== 'log') return false;
        const key = analysisHintKey(item);
        if (hints) return hints.isRecommended(key) && !hints.disabledReason(key);
        return !!item.recommended;
      };
      const rec = allItems.filter((r) => isRec(r.item)).map((r) => analysisRow(r.item, r.group, 'rec-'));
      if (rec.length) out.push({ id: 'start', label: 'Start here', rows: rec });
      const browse: Row[] = [];
      for (const g of ANALYSIS_PALETTE_GROUPS) {
        const open = expanded === g.label;
        browse.push({
          id: `group-${g.label}`,
          label: g.label,
          detail: `${g.items.length} ${g.items.length === 1 ? 'item' : 'items'}`,
          icon: open ? ChevronDown : ChevronRight,
          tone: 'muted',
          expanded: open,
          onSelect: () => setExpanded(open ? null : g.label),
        });
        if (open) browse.push(...g.items.map((i) => analysisRow(i, g.label, 'open-')));
      }
      out.push({ id: 'browse-groups', label: 'Analyses and tools', rows: browse });
      return out;
    }

    const pages = rankMatches(q, navPages, (p) => ({ label: p.item.label, keywords: p.item.keywords, description: p.item.hint }))
      .slice(0, LIMIT.pages)
      .map(pageRow);
    const commandRows = rankMatches(q, commands, (c) => ({ label: c.label, keywords: c.keywords, description: c.detail })).map(commandRow);
    // On a standard log the object-centric analyses can't run, so they are
    // not offered as results. A search that finds one says why instead.
    const onStandardLog = !!targetLogId;
    const searchable = onStandardLog ? allItems.filter((r) => r.item.kind !== 'ocel') : allItems;
    const analyses = rankMatches(q, searchable, (r) => itemFields(r.item)).map((r) => analysisRow(r.item, r.group, ''));
    const ocelOnly: Row[] = onStandardLog
      ? rankMatches(
          q,
          allItems.filter((r) => r.item.kind === 'ocel'),
          (r) => itemFields(r.item),
        )
          .slice(0, 2)
          .map((r) => ({
            id: `ocel-only-${r.item.key}`,
            label: `${r.item.label} needs an object-centric log`,
            detail: `${targetLog?.name ?? 'This log'} is a standard event log. Open the list of object-centric logs.`,
            icon: r.item.icon,
            tone: 'muted' as const,
            onSelect: () => go('/ocpm'),
          }))
      : [];

    // The best kind of match goes first: an exact page or action name beats a
    // keyword hit on an analysis.
    const best = (rows: Row[]) => (rows.length ? scoreMatch(q, { label: rows[0].label }) ?? 0 : -1);
    const ordered = [
      { id: 'analyses', label: 'Analyses', rows: analyses },
      { id: 'pages', label: 'Go to', rows: pages },
      { id: 'settings', label: 'Settings and actions', rows: commandRows },
    ]
      .filter((sct) => sct.rows.length > 0)
      .sort((x, y) => best(y.rows) - best(x.rows));
    out.push(...ordered);
    if (ocelOnly.length) out.push({ id: 'ocel-only', label: 'Object-centric logs only', rows: ocelOnly });

    // Nothing in the app's own lists: suggest the nearest ones and the catalogue.
    if (!pages.length && !commandRows.length && !analyses.length && !ocelOnly.length) {
      const near = closestMatches(q, searchable, (r) => itemFields(r.item), 4).map((r) =>
        analysisRow(r.item, r.group, 'near-'),
      );
      const nearCommands = closestMatches(q, commands, (c) => ({ label: c.label, keywords: c.keywords }), 2).map(commandRow);
      const rows = [...near, ...nearCommands];
      if (rows.length) out.push({ id: 'closest', label: 'Did you mean', rows });
      else {
        // Nothing close either: offer the usual starting points.
        const starts = searchable.filter((r) => r.item.recommended).map((r) => analysisRow(r.item, r.group, 'start-'));
        if (starts.length) out.push({ id: 'closest', label: 'Good places to start', rows: starts });
      }
      out.push({
        id: 'browse-all',
        label: 'Browse',
        rows: [
          {
            id: 'browse-catalogue',
            label: 'Browse all analyses',
            detail: targetLog ? `The catalogue for ${targetLog.name}, grouped by question` : 'Pick a log, then see every analysis grouped by question',
            icon: LayoutGrid,
            tone: 'muted',
            onSelect: () =>
              targetLogId ? go(`/process/${targetLogId}?tab=analysis`) : startPicker({ analysis: null, ask: null, browse: true }),
          },
        ],
      });
    }

    const byType = (type: SearchResult['type']) => entities.data.filter((r) => r.type === type);
    const projects = byType('project').slice(0, LIMIT.projects).map<Row>((r) => ({
      id: `project-${r.id}`,
      label: r.name,
      detail: r.description,
      icon: FolderKanban,
      tone: 'muted',
      onSelect: () => go(`/projects/${r.id}`),
    }));
    if (projects.length) out.push({ id: 'projects', label: 'Projects', rows: projects });

    const logs = byType('event_log').slice(0, LIMIT.logs).map<Row>((r) => ({
      id: `log-${r.id}`,
      label: r.name,
      detail: r.parent_name ? `in ${r.parent_name}` : null,
      icon: FileText,
      tone: 'muted',
      onSelect: () => go(`/process/${r.id}`),
    }));
    if (logs.length) out.push({ id: 'logs', label: 'Event logs', rows: logs });

    const boards = dashboardList.data
      .filter((d) => includes(q, d.name, d.description))
      .slice(0, LIMIT.dashboards)
      .map<Row>((d) => ({
        id: `dashboard-${d.id}`,
        label: d.name,
        detail: d.description ?? (d.project_id ? 'Project dashboard' : 'Cross-project dashboard'),
        icon: LayoutDashboard,
        tone: 'muted',
        onSelect: () => go(`/dashboards/${d.id}`),
      }));
    if (boards.length) out.push({ id: 'dashboards', label: 'Dashboards', rows: boards });

    // Activity ids are "<event log id>::<activity>"; parent_id is the project.
    const activities = byType('activity').slice(0, LIMIT.activities).map<Row>((r) => {
      const logId = r.id.split('::')[0];
      return {
        id: `activity-${r.id}`,
        label: r.name,
        detail: r.parent_name ? `Activity in ${r.parent_name}` : 'Activity',
        icon: Activity,
        tone: 'muted',
        onSelect: () => go(`/process/${logId}`),
      };
    });
    if (activities.length) out.push({ id: 'activities', label: 'Activities', rows: activities });

    out.push({
      id: 'ask',
      label: 'Ask AI',
      rows: [
        {
          id: 'ask-ai',
          label: `Ask AI: "${trimmed}"`,
          detail: targetLog
            ? `Get an answer and a chart from ${targetLog.name}`
            : 'Get an answer and a chart from a log, in plain English',
          icon: MessageSquare,
          tone: 'accent',
          onSelect: () => openAsk(trimmed),
        },
      ],
    });
    return out;
    // The row callbacks read the latest state through closures rebuilt here.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, trimmed, picker, sources, entities, dashboardList, hints, targetLogId, targetLog, candidateLog, lastProjectId, location.pathname, isAdmin, canWrite, theme, projectLogs, recentLogs, expanded, writeLock]);

  const rows = useMemo(() => sections.flatMap((s) => s.rows), [sections]);

  // Count a search that settled with no real match (count only, no text), so
  // the next review of search has numbers. Not in the demo, whose server
  // takes no writes.
  const demoMode = useAuthStore((s) => s.demoMode);
  const noMatch = !!trimmed && !picker && entities.status === 'ok' && !sections.some((sc) => DIRECT_SECTIONS.has(sc.id));
  const counted = useRef<string | null>(null);
  useEffect(() => {
    if (!noMatch || demoMode || counted.current === trimmed) return;
    const handle = setTimeout(() => {
      counted.current = trimmed;
      searchApi.countNoResults().catch(() => {});
    }, 1500);
    return () => clearTimeout(handle);
  }, [noMatch, demoMode, trimmed]);
  const foundIdx = activeId ? rows.findIndex((r) => r.id === activeId) : -1;
  const activeIdx = rows.length ? (foundIdx >= 0 ? foundIdx : 0) : -1;
  const optionId = (i: number) => `${baseId}-opt-${i}`;

  useEffect(() => {
    if (!open || activeIdx < 0) return;
    document.getElementById(optionId(activeIdx))?.scrollIntoView({ block: 'nearest' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeIdx, open]);

  // ── Keyboard inside the dialog ─────────────────────────────────────────
  // Escape listens on the document so it works wherever focus is: it leaves
  // the log picker first, then closes.
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      if (picker) leavePicker();
      else closePalette();
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, picker, closePalette]);

  const onDialogKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'Tab') {
      // Keep focus inside the dialog.
      const focusables = Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>(
          'input:not([disabled]), button:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      );
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  };

  const onInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Backspace' && !query && picker) {
      e.preventDefault();
      leavePicker();
      return;
    }
    if (rows.length === 0) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const delta = e.key === 'ArrowDown' ? 1 : -1;
      const next = (activeIdx + delta + rows.length) % rows.length;
      setActiveId(rows[next].id);
    } else if (e.key === 'PageDown' || e.key === 'PageUp') {
      e.preventDefault();
      const next = Math.max(0, Math.min(rows.length - 1, activeIdx + (e.key === 'PageDown' ? 8 : -8)));
      setActiveId(rows[next].id);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (activeIdx >= 0) rows[activeIdx].onSelect();
    }
  };

  if (!open) return null;

  const searching = !!trimmed && (entities.status === 'loading' || (!picker && dashboardList.status === 'loading'));
  const pickerTitle = picker?.analysis
    ? `Choose a log to open ${picker.analysis.label}`
    : picker?.ask
      ? 'Choose a log to ask about'
      : picker?.sla
        ? 'Choose a log to change its SLA target'
        : 'Choose the log that analyses open in';

  let rowCursor = 0;

  return (
    <div className="fixed inset-0 z-[60] flex items-start justify-center p-4 pt-[12vh]">
      <div
        className="absolute inset-0 animate-fade-in bg-black/60 backdrop-blur-sm"
        onClick={closePalette}
        aria-hidden="true"
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        onKeyDown={onDialogKeyDown}
        className="relative flex max-h-[76vh] w-full max-w-2xl animate-slide-up flex-col overflow-hidden rounded-2xl border border-line bg-surface-2"
        style={{ boxShadow: 'var(--shadow-xl)' }}
      >
        <h2 id={titleId} className="sr-only">
          {picker ? pickerTitle : 'Search FlowMiner'}
        </h2>

        {picker && (
          <div className="flex items-center gap-2 border-b border-line px-3 py-2">
            <button
              type="button"
              onClick={leavePicker}
              className="inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] font-medium text-fg-muted transition-colors hover:bg-tint hover:text-fg"
            >
              <ArrowLeft size={12} aria-hidden />
              Back
            </button>
            <p className="truncate text-[12px] font-semibold text-fg">{pickerTitle}</p>
          </div>
        )}

        {/* Search input */}
        <div className="flex items-center gap-2.5 border-b border-line px-4 py-3">
          {searching ? (
            <Loader2 size={15} className="shrink-0 animate-spin text-fg-faint" aria-hidden />
          ) : (
            <Search size={15} className="shrink-0 text-fg-faint" aria-hidden />
          )}
          <input
            ref={inputRef}
            role="combobox"
            aria-expanded="true"
            aria-controls={listboxId}
            aria-autocomplete="list"
            aria-activedescendant={activeIdx >= 0 ? optionId(activeIdx) : undefined}
            aria-label={picker ? 'Filter event logs' : 'Search projects, logs, dashboards and analyses'}
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveId(null);
            }}
            onKeyDown={onInputKeyDown}
            placeholder={picker ? 'Filter logs by name or project…' : 'Search projects, logs, dashboards, analyses…'}
            className="flex-1 bg-transparent text-[13px] text-fg placeholder:text-fg-faint focus:outline-none"
            autoComplete="off"
            spellCheck={false}
          />
          <button
            type="button"
            onClick={closePalette}
            aria-label="Close search"
            className="rounded-lg p-1 text-fg-faint transition-colors hover:bg-tint hover:text-fg-muted"
          >
            <X size={15} aria-hidden="true" />
          </button>
        </div>

        {/* Results */}
        <div tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto px-2 py-2">
          <div id={listboxId} role="listbox" aria-label={picker ? 'Event logs' : 'Search results'}>
            {sections.map((section) => {
              const headerId = `${baseId}-group-${section.id}`;
              return (
                <div key={section.id} role="group" aria-labelledby={headerId} className="mb-1.5 last:mb-0">
                  <div
                    id={headerId}
                    role="presentation"
                    className="px-2.5 pb-1 pt-2 text-[12px] font-medium text-fg-muted"
                  >
                    {section.label}
                  </div>
                  {section.rows.map((row) => {
                    const idx = rowCursor++;
                    const active = idx === activeIdx;
                    return (
                      <div
                        key={row.id}
                        id={optionId(idx)}
                        role="option"
                        aria-selected={active}
                        onClick={row.onSelect}
                        onMouseMove={() => {
                          if (!active) setActiveId(row.id);
                        }}
                        className={clsx(
                          'flex cursor-pointer items-start gap-2.5 rounded-lg px-2.5 py-2 transition-colors',
                          active && 'bg-tint',
                          row.blocked && 'opacity-70',
                        )}
                      >
                        <div
                          className={clsx(
                            'mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-md',
                            row.tone === 'accent' ? 'bg-accent/10 text-accent' : 'bg-surface-3 text-fg-muted',
                          )}
                          aria-hidden
                        >
                          <row.icon size={12} />
                        </div>
                        <div className="min-w-0 flex-1">
                          <p className="flex items-center gap-1.5 truncate text-[12px] font-semibold leading-tight text-fg">
                            <span className="truncate">{row.label}</span>
                            {row.blocked && <Lock size={10} className="shrink-0 text-fg-faint" aria-label="Missing a required column" />}
                            {row.recommended && (
                              <Star size={10} className="shrink-0 text-accent" aria-label="Recommended starting point" />
                            )}
                          </p>
                          {row.detail && (
                            <p
                              className={clsx(
                                'mt-0.5 line-clamp-1 text-[11px] leading-tight',
                                row.blocked ? 'text-warning' : 'text-fg-muted',
                              )}
                            >
                              {row.detail}
                            </p>
                          )}
                        </div>
                        {row.meta && (
                          <span className="shrink-0 self-center text-[10px] text-fg-faint">{row.meta}</span>
                        )}
                        <CornerDownLeft
                          size={12}
                          aria-hidden
                          className={clsx('shrink-0 self-center text-fg-faint', active ? 'opacity-100' : 'opacity-0')}
                        />
                      </div>
                    );
                  })}
                </div>
              );
            })}
          </div>

          {/* Status lines sit outside the listbox so they are never options. */}
          {searching && (
            <p className="flex items-center gap-2 px-2.5 py-2 text-[11px] text-fg-muted">
              <Loader2 size={11} className="animate-spin" aria-hidden />
              {picker ? 'Searching logs…' : 'Searching projects, logs and dashboards…'}
            </p>
          )}
          {!picker && entities.status === 'error' && (
            <p className="px-2.5 py-2 text-[11px] text-warning">
              Couldn't search projects and logs right now. Analyses and pages still work.
            </p>
          )}
          {picker && sources.status === 'loading' && (
            <p className="flex items-center gap-2 px-2.5 py-2 text-[11px] text-fg-muted">
              <Loader2 size={11} className="animate-spin" aria-hidden />
              Loading your event logs…
            </p>
          )}
          {picker && sources.status === 'error' && !trimmed && (
            <p className="px-2.5 py-2 text-[11px] text-fg-muted">Type part of a log name to find it.</p>
          )}
          {picker && sources.status === 'ok' && sources.data.length === 0 && (
            <p className="px-2.5 py-2 text-[11px] text-fg-muted">
              No event logs yet. Upload one from a project first.
            </p>
          )}
          {!picker && !!trimmed && !searching && !sections.some((sc) => DIRECT_SECTIONS.has(sc.id)) && (
            <p className="px-2.5 py-2 text-[11px] text-fg-muted">
              Nothing matches "{trimmed}". Pick a suggestion, browse all analyses or ask AI.
            </p>
          )}
          <p className="sr-only" aria-live="polite">
            {rows.length === 1 ? '1 result' : `${rows.length} results`}
          </p>
        </div>

        {/* Footer: keys and which log analyses open in */}
        <div className="flex items-center justify-between gap-3 border-t border-line px-4 py-2">
          <p className="shrink-0 text-[10px] text-fg-faint">
            <kbd className="rounded border border-line bg-surface-1 px-1 py-px">↑↓</kbd> move{'  '}
            <kbd className="rounded border border-line bg-surface-1 px-1 py-px">↵</kbd> open{'  '}
            <kbd className="rounded border border-line bg-surface-1 px-1 py-px">esc</kbd> {picker ? 'back' : 'close'}
          </p>
          {!picker && (
            <p className="flex min-w-0 items-center gap-1.5 text-[10px] text-fg-faint">
              {targetLogId ? (
                <span className="truncate">
                  Analyses open in{' '}
                  <span className="font-semibold text-fg-muted">{targetLog?.name ?? 'the selected log'}</span>
                  {!routeLogId && !pickedLogId && ' (last opened)'}
                </span>
              ) : candidateIsOcel ? (
                <span className="truncate">
                  {candidateLog?.name ?? 'This log'} is an OCEL log. Analyses ask you to pick a standard log.
                </span>
              ) : (
                <span className="truncate">No log open. Analyses ask you to pick one.</span>
              )}
              <button
                type="button"
                onClick={() => startPicker({ analysis: null, ask: null })}
                className="shrink-0 rounded px-1 font-semibold text-accent hover:bg-accent/10"
              >
                {targetLogId ? 'Change' : 'Pick a log'}
              </button>
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
