import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  Check,
  Download,
  FileDown,
  Globe2,
  History,
  ImageDown,
  LayoutDashboard,
  LayoutGrid,
  Mail,
  Move,
  Plus,
} from 'lucide-react';
import { useDashboard } from '@/hooks/useProcessMining';
import { useDashboardCollab } from '@/hooks/useDashboardCollab';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import WidgetGrid from '@/components/Dashboard/WidgetGrid';
import AddWidgetDialog from '@/components/Dashboard/AddWidgetDialog';
import type { WidgetDraft } from '@/components/Dashboard/AddWidgetDialog';
import WidgetSettingsDialog from '@/components/Dashboard/WidgetSettingsDialog';
import ScheduleEmailDialog from '@/components/Dashboard/ScheduleEmailDialog';
import SharePopover, { shareExpiryText, shareState } from '@/components/Dashboard/SharePopover';
import FilterBar from '@/components/Dashboard/FilterBar';
import type { CaseCounts } from '@/components/Dashboard/FilterBar';
import {
  MenuButton,
  RefreshControl,
  asRefreshInterval,
  exportPng,
  printDashboard,
} from '@/components/Dashboard/Toolbar';
import type { RefreshInterval } from '@/components/Dashboard/Toolbar';
import {
  DashboardRuntimeProvider,
  mergeFilters,
  normalizeFilters,
  stableKey,
} from '@/components/Dashboard/runtime';
import type { DrillTarget, EnvelopeSummary } from '@/components/Dashboard/runtime';
import { resolveWidget } from '@/components/Dashboard/registry';
import { autoArrange, findSlot, newWidgetId } from '@/components/Dashboard/layout';
import DashboardVersionsPanel from '@/components/Versions/DashboardVersionsPanel';
import { dashboardData } from '@/api/dashboardData';
import { useEventLogsStore, useProjectsStore, useUIStore } from '@/store';
import { useAuthStore, useWriteLock } from '@/store/authStore';
import { PageHeader, Button, EmptyState, Pill } from '@/components/ui';
import type { Dashboard } from '@/types';
import type { ProcessFilter, WidgetConfig } from '@/types';
import type { DashboardFilterOptions, DataSourceLog } from '@/types/dashboardData';

/** A visible "Public" state in the header while the link works (P2-8). */
function PublicLinkPill({ dashboard }: { dashboard: Dashboard }) {
  const state = shareState(dashboard);
  if (state === 'off') return null;
  return state === 'live' ? (
    <Pill tone="info" shape="tag" className="text-[12px] font-medium tracking-normal">
      <Globe2 size={11} aria-hidden /> Public · {shareExpiryText(dashboard, true)}
    </Pill>
  ) : (
    <Pill tone="neutral" shape="tag" className="text-[12px] font-medium tracking-normal">
      Public link expired
    </Pill>
  );
}

export default function DashboardViewPage() {
  const { dashboardId } = useParams<{ dashboardId: string }>();
  const navigate = useNavigate();
  const addNotification = useUIStore((s) => s.addNotification);
  const { dashboard, loading, error, updateDashboard, reload } = useDashboard(dashboardId);

  const projectLogs = useEventLogsStore((s) => s.eventLogs);
  const fetchEventLogs = useEventLogsStore((s) => s.fetchEventLogs);
  const projects = useProjectsStore((s) => s.projects);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);

  // Viewers and demo visitors read dashboards. Editing, sharing and
  // scheduling are writes: they stay visible but off, with the reason.
  const lock = useWriteLock();
  const canWrite = !lock;
  // Filter and refresh changes a locked user makes apply here only.
  const [localSettings, setLocalSettings] = useState<Record<string, unknown>>({});
  const [editMode, setEditMode] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [settingsWidget, setSettingsWidget] = useState<WidgetConfig | null>(null);
  const [showSchedule, setShowSchedule] = useState(false);
  const [showVersions, setShowVersions] = useState(false);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [spinRefresh, setSpinRefresh] = useState(false);
  const [envelopes, setEnvelopes] = useState<Record<string, EnvelopeSummary>>({});
  const [sources, setSources] = useState<DataSourceLog[] | null>(null);
  const [filterOptions, setFilterOptions] = useState<DashboardFilterOptions | null>(null);
  const [filterOptionsLoading, setFilterOptionsLoading] = useState(false);
  const exportRef = useRef<HTMLDivElement>(null);

  const crossProject = !!dashboard && dashboard.project_id == null;
  const layoutSettings = { ...((dashboard?.layout ?? {}) as Record<string, unknown>), ...localSettings };
  const filters = useMemo(
    () => normalizeFilters(layoutSettings.filters as ProcessFilter | null | undefined),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [stableKey(normalizeFilters(layoutSettings.filters as ProcessFilter | null | undefined))],
  );
  const refreshInterval = asRefreshInterval(layoutSettings.refresh_interval_s);
  const widgets = useMemo(() => dashboard?.widgets ?? [], [dashboard?.widgets]);

  // Log choices: the project's logs, or every readable log for a
  // cross-project dashboard.
  useEffect(() => {
    if (dashboard?.project_id) fetchEventLogs(dashboard.project_id);
  }, [dashboard?.project_id, fetchEventLogs]);

  useEffect(() => {
    if (!crossProject) return;
    let cancelled = false;
    dashboardData
      .listSources()
      .then((s) => !cancelled && setSources(s))
      .catch(() => !cancelled && setSources([]));
    return () => {
      cancelled = true;
    };
  }, [crossProject]);

  useEffect(() => {
    if (dashboard?.project_id && projects.length === 0) fetchProjects();
  }, [dashboard?.project_id, projects.length, fetchProjects]);

  // Filter options over every log the widgets read.
  const widgetLogIds = useMemo(() => {
    const ids = new Set<string>();
    for (const w of widgets) {
      const id = resolveWidget(w).eventLogId;
      if (id) ids.add(id);
    }
    return Array.from(ids).sort();
  }, [widgets]);
  const logIdsKey = widgetLogIds.join(',');

  useEffect(() => {
    if (widgetLogIds.length === 0) {
      setFilterOptions(null);
      return;
    }
    let cancelled = false;
    setFilterOptionsLoading(true);
    dashboardData
      .getFilterOptions(widgetLogIds)
      .then((o) => !cancelled && setFilterOptions(o))
      .catch(() => !cancelled && setFilterOptions(null))
      .finally(() => !cancelled && setFilterOptionsLoading(false));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [logIdsKey]);

  // Auto-refresh. Skips ticks while the tab is hidden.
  useEffect(() => {
    if (!refreshInterval) return;
    const t = window.setInterval(() => {
      if (!document.hidden) setRefreshNonce((n) => n + 1);
    }, refreshInterval * 1000);
    return () => window.clearInterval(t);
  }, [refreshInterval]);

  // Collaboration: presence, and a reload when a peer saves a change. The
  // public demo refuses the live connection, so it doesn't try (and doesn't
  // show a "paused" notice that would never clear).
  const demoMode = useAuthStore((s) => s.demoMode);
  const { viewers, connected, reconnecting, broadcast, subscribe } =
    useDashboardCollab(demoMode ? undefined : dashboardId);
  useEffect(
    () =>
      subscribe((msg) => {
        if (msg.type !== 'presence') reload();
      }),
    [subscribe, reload],
  );

  const onEnvelope = useCallback((widgetId: string, summary: EnvelopeSummary) => {
    setEnvelopes((prev) => {
      const old = prev[widgetId];
      if (
        old &&
        old.eventLogId === summary.eventLogId &&
        old.totalCases === summary.totalCases &&
        old.filteredCases === summary.filteredCases &&
        summary.at - old.at < 1000
      ) {
        return prev;
      }
      return { ...prev, [widgetId]: summary };
    });
  }, []);

  const counts: CaseCounts | null = useMemo(() => {
    const byLog = new Map<string, EnvelopeSummary>();
    const ids = new Set(widgets.map((w) => w.id));
    for (const [wid, s] of Object.entries(envelopes)) {
      if (!ids.has(wid)) continue;
      const prev = byLog.get(s.eventLogId);
      if (!prev || s.at > prev.at) byLog.set(s.eventLogId, s);
    }
    if (byLog.size === 0) return null;
    let filtered = 0;
    let total = 0;
    byLog.forEach((s) => {
      filtered += s.filteredCases;
      total += s.totalCases;
    });
    return { filtered, total, logs: byLog.size };
  }, [envelopes, widgets]);

  const lastUpdated = useMemo(() => {
    const ids = new Set(widgets.map((w) => w.id));
    let max = 0;
    for (const [wid, s] of Object.entries(envelopes)) if (ids.has(wid) && s.at > max) max = s.at;
    return max || null;
  }, [envelopes, widgets]);

  const onDrill = useCallback(
    (target: DrillTarget) => {
      const merged = normalizeFilters(mergeFilters(filters, target.filters)) ?? {};
      const qs = new URLSearchParams();
      qs.set('filters', JSON.stringify(merged));
      if (target.tab) qs.set('tab', target.tab);
      if (target.caseId) qs.set('case', target.caseId);
      navigate(`/process/${target.eventLogId}?${qs.toString()}`);
    },
    [filters, navigate],
  );

  const sourceMap = useMemo(() => new Map((sources ?? []).map((s) => [s.id, s])), [sources]);

  const runtime = useMemo(
    () => ({
      mode: 'live' as const,
      projectId: dashboard?.project_id ?? null,
      filters,
      refreshNonce,
      sources: sourceMap,
      showProjectNames: crossProject,
      onDrill,
      onEnvelope,
    }),
    [dashboard?.project_id, filters, refreshNonce, sourceMap, crossProject, onDrill, onEnvelope],
  );

  const choices = useMemo(
    () => ({ logs: projectLogs, sources: crossProject ? sources ?? [] : null }),
    [projectLogs, crossProject, sources],
  );

  if (loading && !dashboard) {
    return <LoadingSpinner size="lg" text="Loading dashboard..." fullPage />;
  }

  if (error || !dashboard) {
    return (
      <div className="flex flex-col items-center justify-center py-20">
        <p className="text-fg-muted">Dashboard not found.</p>
        <Button variant="primary" className="mt-4" onClick={() => navigate('/dashboards')}>
          Go to dashboards
        </Button>
      </div>
    );
  }

  // ── Persistence ────────────────────────────────────────────────────────

  const saveWidgets = async (next: WidgetConfig[], failTitle: string): Promise<boolean> => {
    try {
      await updateDashboard({ widgets: next });
      broadcast({ type: 'widgets_changed' });
      return true;
    } catch {
      addNotification({ type: 'error', title: failTitle, message: 'Your change was not saved. Try again.' });
      return false;
    }
  };

  const saveSettings = async (patch: Record<string, unknown>, failTitle: string) => {
    if (lock) {
      setLocalSettings((prev) => ({ ...prev, ...patch }));
      return;
    }
    try {
      await updateDashboard({ layout: { ...(dashboard.layout ?? {}), ...patch } });
      broadcast({ type: 'settings_changed' });
    } catch {
      addNotification({ type: 'error', title: failTitle });
    }
  };

  const addWidget = async (draft: WidgetDraft): Promise<boolean> => {
    const slot = findSlot(
      widgets.map((w) => w.position),
      draft.size.w,
      draft.size.h,
    );
    const widget: WidgetConfig = {
      id: newWidgetId(),
      type: draft.type,
      title: draft.title,
      config: draft.config,
      position: { ...slot, ...draft.size },
    };
    return saveWidgets([...widgets, widget], 'Could not add the widget');
  };

  const duplicateWidget = (w: WidgetConfig) => {
    const slot = findSlot(
      widgets.map((x) => x.position),
      w.position.w,
      w.position.h,
    );
    const copy: WidgetConfig = {
      ...w,
      id: newWidgetId(),
      title: `${w.title} (copy)`,
      config: JSON.parse(JSON.stringify(w.config ?? {})),
      position: { ...w.position, ...slot },
    };
    saveWidgets([...widgets, copy], 'Could not duplicate the widget');
  };

  const deleteWidget = (w: WidgetConfig) => {
    saveWidgets(
      widgets.filter((x) => x.id !== w.id),
      'Could not delete the widget',
    );
  };

  const renameWidget = (w: WidgetConfig, title: string) => {
    saveWidgets(
      widgets.map((x) => (x.id === w.id ? { ...x, title } : x)),
      'Could not rename the widget',
    );
  };

  const saveWidget = (w: WidgetConfig) =>
    saveWidgets(
      widgets.map((x) => (x.id === w.id ? w : x)),
      'Could not save the widget',
    );

  const setFilters = (next: ProcessFilter | null) => saveSettings({ filters: next }, 'Could not save the filters');
  const setRefreshInterval = (v: RefreshInterval) =>
    saveSettings({ refresh_interval_s: v }, 'Could not save the refresh setting');

  const refreshNow = () => {
    setRefreshNonce((n) => n + 1);
    setSpinRefresh(true);
    window.setTimeout(() => setSpinRefresh(false), 700);
  };

  const doExportPng = async () => {
    if (!exportRef.current) return;
    try {
      await exportPng(exportRef.current, dashboard.name);
    } catch {
      addNotification({ type: 'error', title: 'PNG export failed', message: 'Try the PDF export instead.' });
    }
  };

  const projectName = dashboard.project_id
    ? projects.find((p) => p.id === dashboard.project_id)?.name
    : null;

  return (
    <div className="fm-dashboard-page">
      <PageHeader
        level="sub"
        breadcrumb={[{ label: 'Dashboards', to: '/dashboards' }]}
        title={
          <span className="flex flex-wrap items-center gap-2.5">
            {dashboard.name}
            <PublicLinkPill dashboard={dashboard} />
          </span>
        }
        subtitle={
            <span className="flex flex-wrap items-center gap-x-2 text-[14px] text-fg-secondary">
              {crossProject ? (
                <span className="inline-flex items-center gap-1">
                  <Globe2 className="h-3 w-3" /> All projects
                </span>
              ) : (
                projectName && <span>{projectName}</span>
              )}
              {dashboard.description && (
                <>
                  <span className="text-fg-muted">·</span>
                  <span className="truncate">{dashboard.description}</span>
                </>
              )}
            </span>
        }
        actions={
        <div className="flex flex-wrap items-center gap-1.5">
          {reconnecting && (
            <span
              className="rounded-full bg-tint px-2 py-0.5 text-[11px] text-fg-muted"
              title="Changes from other viewers will appear once the connection is back."
              role="status"
            >
              Live updates paused, reconnecting
            </span>
          )}
          {connected && viewers.length > 1 && (
            <div className="flex -space-x-1.5" title={`${viewers.length} people viewing`}>
              {viewers.slice(0, 5).map((email, i) => {
                const initials = (email || '?')
                  .split('@')[0]
                  .split(/[._-]/)
                  .map((p) => p[0])
                  .join('')
                  .slice(0, 2)
                  .toUpperCase();
                return (
                  <span
                    key={`${email}-${i}`}
                    className="flex h-6 w-6 items-center justify-center rounded-full border-2 border-surface-1 bg-accent/20 text-[9px] font-bold text-accent"
                    title={email}
                  >
                    {initials}
                  </span>
                );
              })}
              {viewers.length > 5 && (
                <span className="flex h-6 w-6 items-center justify-center rounded-full border-2 border-surface-1 bg-tint text-[9px] font-medium text-fg-muted">
                  +{viewers.length - 5}
                </span>
              )}
            </div>
          )}
          {(
            <SharePopover
              dashboard={dashboard}
              disabledReason={lock}
              onShare={async (change) => {
                try {
                  await updateDashboard(change);
                  if (change.is_shared === true) addNotification({ type: 'success', title: 'Public link created' });
                  if (change.is_shared === false) addNotification({ type: 'success', title: 'Public link turned off' });
                } catch {
                  addNotification({ type: 'error', title: 'Could not change sharing' });
                }
              }}
            />
          )}
          <MenuButton
            label="Export"
            icon={<Download className="h-3.5 w-3.5" />}
            items={[
              {
                label: 'PNG image',
                hint: 'The whole dashboard as one picture',
                icon: <ImageDown className="h-4 w-4" />,
                onSelect: doExportPng,
                disabled: widgets.length === 0,
              },
              {
                label: 'PDF',
                hint: 'Opens the print dialog; choose Save as PDF',
                icon: <FileDown className="h-4 w-4" />,
                onSelect: () => exportRef.current && printDashboard(exportRef.current),
                disabled: widgets.length === 0,
              },
            ]}
          />
          <Button
            size="sm"
            icon={<Mail size={14} />}
            onClick={() => setShowSchedule(true)}
            lockReason={lock}
            disabled={widgets.length === 0}
          >
            Schedule email
          </Button>
          <Button
            size="sm"
            variant={showVersions ? 'secondary' : 'ghost'}
            iconOnly
            onClick={() => setShowVersions((v) => !v)}
            aria-pressed={showVersions}
            title="Version history"
            aria-label="Version history"
            icon={<History size={14} />}
          />
          <span className="mx-1 h-6 w-px bg-line" aria-hidden="true" />
          {widgets.length > 0 && (
            <Button
              size="sm"
              variant={editMode ? 'primary' : 'secondary'}
              icon={editMode ? <Check size={14} /> : <Move size={14} />}
              onClick={() => setEditMode((v) => !v)}
              aria-pressed={editMode}
              lockReason={lock}
            >
              {editMode ? 'Done' : 'Edit layout'}
            </Button>
          )}
          <Button
            size="sm"
            variant={editMode ? 'secondary' : 'primary'}
            icon={<Plus size={14} />}
            onClick={() => setShowAdd(true)}
            lockReason={lock}
          >
            Add widget
          </Button>
        </div>
        }
      />

      {/* Filters, case count and refresh */}
      <div className="mt-5 border-b border-line-divider pb-3">
        <FilterBar
          filters={filters}
          options={filterOptions}
          optionsLoading={filterOptionsLoading}
          onChange={setFilters}
          counts={counts}
          trailing={
            <RefreshControl
              interval={refreshInterval}
              onIntervalChange={setRefreshInterval}
              onRefresh={refreshNow}
              lastUpdated={lastUpdated}
              busy={spinRefresh}
            />
          }
        />
      </div>

      {showVersions && (
        <div className="mt-4 rounded-xl border border-line bg-surface-2 p-4">
          <DashboardVersionsPanel
            dashboardId={dashboard.id}
            currentSnapshot={{
              name: dashboard.name,
              description: dashboard.description,
              layout: dashboard.layout,
              widgets: dashboard.widgets,
            }}
            onRestored={() => window.location.reload()}
          />
        </div>
      )}

      {editMode && (
        <div
          className="mt-4 flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface-1 px-3 py-2 text-[13px] text-fg-secondary"
        >
          <Move className="h-3.5 w-3.5 text-fg-muted" aria-hidden />
          <span className="flex-1">
            Drag a widget by its header, resize it from the right or bottom edge. Each change saves when you let go.
            Double-click a title to rename it.
          </span>
          <Button
            size="sm"
            onClick={() => saveWidgets(autoArrange(widgets), 'Could not rearrange the widgets')}
            icon={<LayoutGrid size={14} />}
          >
            Auto-arrange
          </Button>
        </div>
      )}

      <div ref={exportRef} className="fm-dashboard-export mt-4" data-print-root>
        <div className="fm-export-heading mb-3">
          <p className="text-[16px] font-bold text-fg">{dashboard.name}</p>
          <FilterBar filters={filters} options={null} counts={counts} readOnly />
        </div>
        <DashboardRuntimeProvider value={runtime}>
          {widgets.length === 0 ? (
            <EmptyState
              icon={LayoutDashboard}
              title="This dashboard has no widgets"
              description="Add KPIs, trends, tables and a process map. Each widget reads one event log and follows the filters above."
              action={
                <Button
                  variant="secondary"
                  icon={<Plus size={14} />}
                  onClick={() => setShowAdd(true)}
                  lockReason={lock}
                >
                  Add a widget
                </Button>
              }
            />
          ) : (
            <WidgetGrid
              widgets={widgets}
              editable={editMode}
              readOnly={!canWrite}
              onLayoutCommit={(next) => saveWidgets(next, 'Could not save the layout')}
              onEdit={setSettingsWidget}
              onDuplicate={duplicateWidget}
              onDelete={deleteWidget}
              onRename={renameWidget}
            />
          )}
        </DashboardRuntimeProvider>
      </div>

      <AddWidgetDialog isOpen={showAdd} onClose={() => setShowAdd(false)} choices={choices} onAdd={addWidget} />
      <WidgetSettingsDialog
        widget={settingsWidget}
        onClose={() => setSettingsWidget(null)}
        choices={choices}
        onSave={saveWidget}
      />
      <ScheduleEmailDialog dashboard={dashboard} isOpen={showSchedule} onClose={() => setShowSchedule(false)} />
    </div>
  );
}
