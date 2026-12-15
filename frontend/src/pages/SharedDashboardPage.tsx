import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Activity, Eye, LayoutDashboard, RotateCw } from 'lucide-react';
import { dashboards } from '@/api/client';
import type { Dashboard, ProcessFilter } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import WidgetGrid from '@/components/Dashboard/WidgetGrid';
import FilterBar from '@/components/Dashboard/FilterBar';
import type { CaseCounts } from '@/components/Dashboard/FilterBar';
import { DashboardRuntimeProvider, normalizeFilters } from '@/components/Dashboard/runtime';
import type { EnvelopeSummary } from '@/components/Dashboard/runtime';
import { asRefreshInterval } from '@/components/Dashboard/Toolbar';

/**
 * Public, read-only view of a shared dashboard. Each widget asks the server
 * for its data by widget id; the server reads the log, the parameters and
 * the filters from the stored dashboard. No drill-down here.
 */
export default function SharedDashboardPage() {
  const { shareToken } = useParams<{ shareToken: string }>();
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [envelopes, setEnvelopes] = useState<Record<string, EnvelopeSummary>>({});

  useEffect(() => {
    if (!shareToken) return;
    let cancelled = false;
    setLoading(true);
    dashboards
      .getShared(shareToken)
      .then((d) => !cancelled && setDashboard(d))
      .catch(() => !cancelled && setError('This dashboard is not available or the share link was turned off.'))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [shareToken]);

  const layout = (dashboard?.layout ?? {}) as Record<string, unknown>;
  const filters = useMemo(
    () => normalizeFilters(layout.filters as ProcessFilter | null | undefined),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [JSON.stringify(layout.filters ?? null)],
  );
  const refreshInterval = asRefreshInterval(layout.refresh_interval_s);

  useEffect(() => {
    if (!refreshInterval) return;
    const t = window.setInterval(() => {
      if (!document.hidden) setRefreshNonce((n) => n + 1);
    }, refreshInterval * 1000);
    return () => window.clearInterval(t);
  }, [refreshInterval]);

  const onEnvelope = useCallback((widgetId: string, s: EnvelopeSummary) => {
    setEnvelopes((prev) => ({ ...prev, [widgetId]: s }));
  }, []);

  const counts: CaseCounts | null = useMemo(() => {
    const byLog = new Map<string, EnvelopeSummary>();
    Object.values(envelopes).forEach((s) => byLog.set(s.eventLogId, s));
    if (byLog.size === 0) return null;
    let filtered = 0;
    let total = 0;
    byLog.forEach((s) => {
      filtered += s.filteredCases;
      total += s.totalCases;
    });
    return { filtered, total, logs: byLog.size };
  }, [envelopes]);

  const runtime = useMemo(
    () => ({
      mode: 'shared' as const,
      shareToken,
      projectId: dashboard?.project_id ?? null,
      filters,
      refreshNonce,
      sources: new Map(),
      showProjectNames: false,
      onEnvelope,
    }),
    [shareToken, dashboard?.project_id, filters, refreshNonce, onEnvelope],
  );

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-surface-0">
        <LoadingSpinner size="lg" text="Loading shared dashboard..." />
      </div>
    );
  }

  if (error || !dashboard) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center bg-surface-0 px-6 text-center">
        <div className="rounded-full bg-tint p-4">
          <LayoutDashboard size={32} className="text-fg-faint" />
        </div>
        <h2 className="mt-4 text-xl font-semibold text-fg">Dashboard not available</h2>
        <p className="mt-2 text-[12px] text-fg-muted">{error ?? 'This shared dashboard could not be found.'}</p>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface-0">
      <header className="border-b border-line bg-surface-2">
        <div className="mx-auto flex max-w-[1400px] items-center justify-between px-6 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent">
              <Activity className="text-white" size={16} />
            </div>
            <span className="text-[15px] font-bold tracking-tight text-fg">FlowMiner</span>
          </div>
          <span className="inline-flex items-center gap-1.5 text-[12px] text-fg-muted">
            <Eye className="h-3.5 w-3.5" />
            Shared, read-only
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-[1400px] px-6 py-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0">
            <h1 className="truncate text-xl font-bold tracking-tight text-fg">{dashboard.name}</h1>
            {dashboard.description && <p className="mt-0.5 text-[12px] text-fg-muted">{dashboard.description}</p>}
          </div>
          <button
            type="button"
            onClick={() => setRefreshNonce((n) => n + 1)}
            className="btn-secondary h-8 px-2.5 py-0 text-[12px]"
          >
            <RotateCw className="h-3.5 w-3.5" />
            Refresh
          </button>
        </div>
        <div className="mt-3">
          <FilterBar filters={filters} options={null} counts={counts} readOnly />
        </div>

        {dashboard.widgets.length === 0 ? (
          <div className="mt-16 flex flex-col items-center">
            <LayoutDashboard size={40} className="text-fg-ghost" />
            <p className="mt-4 text-sm text-fg-muted">This dashboard has no widgets yet.</p>
          </div>
        ) : (
          <div className="mt-4" data-print-root>
            <DashboardRuntimeProvider value={runtime}>
              <WidgetGrid widgets={dashboard.widgets} editable={false} readOnly />
            </DashboardRuntimeProvider>
          </div>
        )}
      </main>
    </div>
  );
}
