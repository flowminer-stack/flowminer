import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiErrorMessage } from '@/utils/apiError';
import { useParams } from 'react-router-dom';
import { Eye, LayoutDashboard, RotateCw } from 'lucide-react';
import { Logo } from '@/components/Layout/Logo';
import { Button, EmptyState, Pill } from '@/components/ui';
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
      .catch((e) => {
        if (cancelled) return;
        // 410: the link expired. The server says so in its own words.
        const status = (e as { response?: { status?: number } })?.response?.status;
        setError(
          status === 410
            ? apiErrorMessage(e, 'This share link has expired. Ask the person who sent it for a new one.')
            : 'This dashboard is not available or the share link was turned off.',
        );
      })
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
      <div className="flex min-h-screen items-center justify-center bg-surface-0 px-6">
        <EmptyState
          icon={LayoutDashboard}
          title="This dashboard isn't available"
          description={error ?? 'The link may have been turned off, or the dashboard was deleted. Ask the person who sent it for a new link.'}
          className="w-full max-w-lg"
        />
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface-0">
      <header className="border-b border-line bg-surface-2">
        <div className="mx-auto flex max-w-[1400px] items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <span className="flex items-center gap-2.5 text-fg">
            <Logo />
            <span className="text-[16px] font-semibold tracking-[-0.01em]">FlowMiner</span>
          </span>
          <Pill>
            <Eye size={12} aria-hidden />
            Shared, read-only
          </Pill>
        </div>
      </header>

      <main className="mx-auto max-w-[1400px] px-4 py-7 sm:px-6">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1.5">
            <h1 className="m-0 text-[24px] font-semibold leading-tight tracking-[-0.02em] text-fg">{dashboard.name}</h1>
            {dashboard.description && <p className="m-0 text-[14px] text-fg-secondary">{dashboard.description}</p>}
          </div>
          <Button size="sm" icon={<RotateCw size={14} />} onClick={() => setRefreshNonce((n) => n + 1)}>
            Refresh
          </Button>
        </div>
        <div className="mt-3">
          <FilterBar filters={filters} options={null} counts={counts} readOnly />
        </div>

        {dashboard.widgets.length === 0 ? (
          <EmptyState
            icon={LayoutDashboard}
            title="No widgets yet"
            description="The owner hasn't added anything to this dashboard. Check back later."
            className="mt-6"
          />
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
