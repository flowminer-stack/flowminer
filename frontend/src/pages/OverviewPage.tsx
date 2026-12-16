import { useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Home,
  FolderKanban,
  FileText,
  Bell,
  Target,
  DollarSign,
  PiggyBank,
  ArrowRight,
  ArrowUpRight,
  ArrowDownRight,
  Minus,
  Clock,
  Timer,
  ShieldAlert,
  TrendingUp,
  HeartPulse,
  Info,
  RefreshCw,
  ChevronDown,
  ChevronUp,
  type LucideIcon,
} from 'lucide-react';
import clsx from 'clsx';
import { formatDistanceToNow } from 'date-fns';
import { mining } from '@/api/client';
import { overviewMetrics } from '@/api/dashboardData';
import type { OverviewResponse } from '@/types';
import type { OverviewLogMetrics, OverviewMetricsResponse } from '@/types/dashboardData';
import PageHeader from '@/components/common/PageHeader';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import EmptyState from '@/components/common/EmptyState';
import Sparkline from '@/components/common/Sparkline';
import { formatDuration, formatPercentage } from '@/utils/format';

/* ── Formatting helpers ─────────────────────────────────────────────────── */

/** "1 log", "3 logs". Pass the plural form for irregular nouns. */
function plural(n: number, singular: string, pluralForm = `${singular}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? singular : pluralForm}`;
}

const moneyCompact = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  notation: 'compact',
  maximumFractionDigits: 1,
});
const moneyWhole = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
});
const moneyCents = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function formatMoney(n: number): string {
  return Math.abs(n) >= 100_000 ? moneyCompact.format(n) : moneyWhole.format(n);
}

function formatPerCase(n: number): string {
  return Math.abs(n) < 100 ? moneyCents.format(n) : moneyWhole.format(n);
}

function formatSeconds(s: number | null | undefined): string {
  return s === null || s === undefined || !Number.isFinite(s) ? '—' : formatDuration(s);
}

function formatRate(r: number | null | undefined): string {
  return r === null || r === undefined || !Number.isFinite(r) ? '—' : formatPercentage(r, 1);
}

function errorMessage(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (e instanceof Error && e.message) return e.message;
  return fallback;
}

type HealthBand = { label: string; text: string; dot: string };

function healthBand(score: number): HealthBand {
  if (score >= 75) return { label: 'Good', text: 'text-success', dot: 'bg-success' };
  if (score >= 50) return { label: 'Fair', text: 'text-warning', dot: 'bg-warning' };
  return { label: 'Poor', text: 'text-danger', dot: 'bg-danger' };
}

function skippedReason(reason: string): string {
  if (reason === 'limit') return 'over the 25-log limit';
  return reason ? reason.charAt(0).toLowerCase() + reason.slice(1) : 'not measured';
}

/* ── SLA preference ─────────────────────────────────────────────────────── */

const SLA_OPTIONS = [7, 14, 30] as const;
const SLA_STORAGE_KEY = 'flowminer-overview-sla-days';

function initialSlaDays(): number {
  try {
    const stored = Number(localStorage.getItem(SLA_STORAGE_KEY));
    if ((SLA_OPTIONS as readonly number[]).includes(stored)) return stored;
  } catch {
    /* localStorage unavailable */
  }
  return 7;
}

/* ── Page ───────────────────────────────────────────────────────────────── */

export default function OverviewPage() {
  const navigate = useNavigate();
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [slaDays, setSlaDays] = useState<number>(initialSlaDays);
  const [metrics, setMetrics] = useState<OverviewMetricsResponse | null>(null);
  const [metricsLoading, setMetricsLoading] = useState(false);
  const [metricsError, setMetricsError] = useState<string | null>(null);
  // Each metrics request gets a number; responses from older requests are
  // dropped so a slow 7-day answer can't overwrite a newer 30-day one.
  const metricsRequest = useRef(0);

  const loadOverview = useCallback(() => {
    setLoading(true);
    setError(null);
    mining
      .getOverview()
      .then((res) => {
        setData(res);
        setLoading(false);
      })
      .catch((e) => {
        setError(errorMessage(e, 'Failed to load overview'));
        setLoading(false);
      });
  }, []);

  const loadMetrics = useCallback((days: number) => {
    const request = ++metricsRequest.current;
    setMetricsLoading(true);
    setMetricsError(null);
    overviewMetrics
      .get(days)
      .then((res) => {
        if (request !== metricsRequest.current) return;
        setMetrics(res);
        setMetricsLoading(false);
      })
      .catch((e) => {
        if (request !== metricsRequest.current) return;
        setMetrics(null);
        setMetricsError(errorMessage(e, 'Could not load process metrics'));
        setMetricsLoading(false);
      });
  }, []);

  useEffect(loadOverview, [loadOverview]);
  useEffect(
    () => () => {
      metricsRequest.current++;
    },
    [],
  );

  // The metrics call loads every log's dataframe, so it only starts once the
  // cheap /overview payload has rendered and confirmed there is something to
  // measure.
  const hasLogs = (data?.totals.event_logs ?? 0) > 0;
  useEffect(() => {
    if (hasLogs) loadMetrics(slaDays);
  }, [hasLogs, slaDays, loadMetrics]);

  const changeSla = (days: number) => {
    setSlaDays(days);
    try {
      localStorage.setItem(SLA_STORAGE_KEY, String(days));
    } catch {
      /* ignore */
    }
  };

  if (loading) return <LoadingSpinner size="lg" text="Loading overview…" fullPage />;
  if (error) return <ErrorState message={error} onRetry={loadOverview} />;
  if (!data) return null;

  const { totals, alerts, initiatives, working_capital, recent_event_logs } = data;

  if (totals.event_logs === 0) {
    return (
      <div>
        <PageHeader
          title="Overview"
          icon={Home}
          description="Executive rollup across every project you can see."
        />
        <div className="mt-6">
          <EmptyState
            icon={FolderKanban}
            title="No event logs yet"
            description="Upload an event log to start seeing cross-project KPIs, alerts, and initiative rollups here."
            action={
              <button onClick={() => navigate('/projects')} className="btn-primary text-[12px]">
                Go to Projects
              </button>
            }
          />
        </div>
      </div>
    );
  }

  const firstLoad = metricsLoading && !metrics;
  const refreshing = metricsLoading && !!metrics;

  return (
    <div>
      <PageHeader
        title="Overview"
        icon={Home}
        description="Executive rollup across every project you can see. Select a tile or a log to drill in."
      >
        <ScopeStrip
          projects={totals.projects}
          eventLogs={totals.event_logs}
          cases={totals.total_cases}
          events={totals.total_events}
          eventsPerCase={totals.avg_events_per_case}
          activeAlerts={alerts.active}
          alertsFired24h={alerts.triggered_last_24h}
          activeInitiatives={initiatives.active}
        />
      </PageHeader>

      {/* Process health rollup */}
      <section aria-labelledby="overview-health-heading" className="mt-7">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="min-w-0">
            <h2 id="overview-health-heading" className="section-heading">
              Process health
            </h2>
            <p className="mt-0.5 text-[12px] text-fg-muted" aria-live="polite">
              {metrics
                ? `Measured on ${plural(metrics.rollup.logs_measured, 'log')} and ${plural(metrics.rollup.cases, 'case')}. Updated ${formatDistanceToNow(new Date(metrics.generated_at), { addSuffix: true })}.`
                : metricsError
                  ? 'Process metrics are unavailable right now.'
                  : 'Measuring your event logs. This can take a few seconds.'}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <SlaSelector value={slaDays} onChange={changeSla} />
            <button
              type="button"
              onClick={() => loadMetrics(slaDays)}
              disabled={metricsLoading}
              className="rounded-lg p-1.5 text-fg-faint transition-colors hover:bg-tint hover:text-fg-muted disabled:opacity-50"
              aria-label="Refresh process metrics"
              title="Refresh process metrics"
            >
              <RefreshCw size={14} className={clsx(metricsLoading && 'animate-spin')} aria-hidden />
            </button>
          </div>
        </div>

        {metricsError ? (
          <div className="mt-3">
            <ErrorState
              compact
              message={`Process metrics didn't load: ${metricsError}`}
              onRetry={() => loadMetrics(slaDays)}
            />
          </div>
        ) : (
          <div
            className={clsx(
              'mt-3 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4 transition-opacity',
              refreshing && 'opacity-60',
            )}
            aria-busy={metricsLoading}
          >
            <CycleTimeTile metrics={metrics} loading={firstLoad} />
            <SlaTile metrics={metrics} loading={firstLoad} />
            <ThroughputTile metrics={metrics} loading={firstLoad} />
            <HealthTile metrics={metrics} loading={firstLoad} />
          </div>
        )}
      </section>

      {/* Value */}
      <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-2">
        <ValueCard
          icon={PiggyBank}
          label="Estimated annual savings"
          value={initiatives.realized_savings > 0 ? formatMoney(initiatives.realized_savings) : '—'}
          description={
            initiatives.total > 0
              ? `Estimated across ${plural(initiatives.total, 'initiative')}, ${initiatives.achieved.toLocaleString()} achieved so far.`
              : 'No initiatives yet. Start one from any bottleneck or conformance finding to track the savings here.'
          }
          actionLabel={initiatives.total === 0 ? 'Create an initiative' : 'View initiatives'}
          onAction={() => navigate('/initiatives')}
          tone="success"
        />
        <CostCard
          metrics={metrics}
          metricsLoading={firstLoad}
          metricsFailed={!!metricsError}
          logsWithCostColumn={working_capital?.logs_with_cost ?? 0}
          onAction={(path) => navigate(path)}
        />
      </div>

      {/* Per-log health table */}
      <section aria-labelledby="overview-logs-heading" className="mt-6 card overflow-hidden">
        <div className="flex flex-wrap items-end justify-between gap-2 px-5 pt-5">
          <div>
            <h2 id="overview-logs-heading" className="section-heading">
              Process health by log
            </h2>
            <p className="mt-0.5 text-[12px] text-fg-muted">
              {metrics
                ? `SLA breach counts cases longer than ${plural(metrics.sla_days, 'day')}. Throughput compares each log's latest period with the one before.`
                : 'Cycle time, SLA breaches, rework and throughput for each ready log.'}
            </p>
          </div>
        </div>
        {metricsError ? (
          <p className="px-5 py-6 text-[12px] text-fg-muted">
            Per-log metrics need the metrics service. Use Retry above once it is back.
          </p>
        ) : (
          <LogHealthTable
            metrics={metrics}
            loading={firstLoad}
            refreshing={refreshing}
            onOpen={(id) => navigate(`/process/${id}`)}
          />
        )}
      </section>

      {/* Recent activity feed */}
      <div className="mt-6 card p-5">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="section-heading">Recent event logs</h2>
            <p className="mt-0.5 text-[12px] text-fg-muted">
              {recent_event_logs.length === 1
                ? 'Your most recently uploaded log.'
                : `Your ${recent_event_logs.length.toLocaleString()} most recently uploaded logs.`}
            </p>
          </div>
          <Link
            to="/projects"
            className="text-[12px] font-semibold text-accent hover:text-accent-hover"
          >
            View all →
          </Link>
        </div>
        <div className="mt-4 divide-y divide-line/60">
          {recent_event_logs.map((log) => (
            <Link
              key={log.id}
              to={`/process/${log.id}`}
              className="group flex items-center gap-3 py-3 first:pt-0 last:pb-0 transition-colors"
            >
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-accent/10">
                <FileText size={14} className="text-accent" />
              </div>
              <div className="min-w-0 flex-1">
                <p className="truncate text-[13px] font-semibold text-fg group-hover:text-accent transition-colors">
                  {log.name}
                </p>
                <div className="mt-0.5 flex items-center gap-3 text-[11px] text-fg-muted">
                  {log.project_name && <span className="truncate">{log.project_name}</span>}
                  <span className="tabular-nums">
                    {plural(log.total_cases, 'case')} · {plural(log.total_events, 'event')}
                  </span>
                  {log.created_at && (
                    <span className="flex items-center gap-0.5 text-fg-faint">
                      <Clock size={10} />
                      {formatDistanceToNow(new Date(log.created_at), { addSuffix: true })}
                    </span>
                  )}
                </div>
              </div>
              <ArrowRight
                size={14}
                className="text-fg-ghost transition-all group-hover:translate-x-0.5 group-hover:text-fg-muted"
              />
            </Link>
          ))}
          {recent_event_logs.length === 0 && (
            <p className="py-6 text-center text-[12px] text-fg-muted">No recent activity.</p>
          )}
        </div>
      </div>
    </div>
  );
}

/* ── Scope strip (counts, kept small on purpose) ────────────────────────── */

function ScopeStrip({
  projects,
  eventLogs,
  cases,
  events,
  eventsPerCase,
  activeAlerts,
  alertsFired24h,
  activeInitiatives,
}: {
  projects: number;
  eventLogs: number;
  cases: number;
  events: number;
  eventsPerCase: number;
  activeAlerts: number;
  alertsFired24h: number;
  activeInitiatives: number;
}) {
  const chip =
    'inline-flex items-center gap-1.5 rounded-md border border-line/70 bg-surface-2 px-2 py-1 tabular-nums transition-colors';
  const linkChip = `${chip} hover:border-line-strong hover:text-fg`;
  return (
    <ul aria-label="Scope" className="mt-3 flex flex-wrap items-center gap-1.5 text-[12px] text-fg-muted">
      <li>
        <Link to="/projects" className={linkChip}>
          <FolderKanban size={12} aria-hidden className="text-fg-faint" />
          {plural(projects, 'project')}
        </Link>
      </li>
      <li>
        <Link to="/projects" className={linkChip}>
          <FileText size={12} aria-hidden className="text-fg-faint" />
          {plural(eventLogs, 'event log')}
        </Link>
      </li>
      <li className={chip}>{plural(cases, 'case')}</li>
      <li className={chip}>{plural(events, 'event')}</li>
      {eventsPerCase > 0 && (
        <li className={chip}>
          {eventsPerCase.toFixed(1)} avg events per case
        </li>
      )}
      <li>
        <Link
          to="/alerts"
          className={clsx(linkChip, alertsFired24h > 0 && 'border-warning/40 text-warning hover:text-warning')}
        >
          <Bell size={12} aria-hidden className={alertsFired24h > 0 ? 'text-warning' : 'text-fg-faint'} />
          {plural(activeAlerts, 'active alert')}
          {alertsFired24h > 0 && <span>· {alertsFired24h.toLocaleString()} fired in 24h</span>}
        </Link>
      </li>
      <li>
        <Link to="/initiatives" className={linkChip}>
          <Target size={12} aria-hidden className="text-fg-faint" />
          {plural(activeInitiatives, 'active initiative')}
        </Link>
      </li>
    </ul>
  );
}

/* ── SLA selector ───────────────────────────────────────────────────────── */

function SlaSelector({ value, onChange }: { value: number; onChange: (days: number) => void }) {
  const labelId = useId();
  return (
    <div className="flex items-center gap-2">
      <span id={labelId} className="text-[11px] font-medium text-fg-muted">
        SLA target
      </span>
      <div role="group" aria-labelledby={labelId} className="segment-group">
        {SLA_OPTIONS.map((days) => (
          <button
            key={days}
            type="button"
            aria-pressed={value === days}
            onClick={() => onChange(days)}
            className={clsx('segment-btn tabular-nums', value === days && 'segment-btn-active')}
            title={`Count a case as breached when it takes longer than ${days} days`}
          >
            {days}d
          </button>
        ))}
      </div>
    </div>
  );
}

/* ── Metric tiles ───────────────────────────────────────────────────────── */

function InfoTip({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  return (
    <span className="group/tip relative inline-flex">
      <button
        type="button"
        aria-label={label}
        aria-describedby={id}
        onKeyDown={(e) => {
          if (e.key === 'Escape') (e.currentTarget as HTMLButtonElement).blur();
        }}
        className="rounded p-0.5 text-fg-faint transition-colors hover:text-fg-muted focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
      >
        <Info size={13} aria-hidden />
      </button>
      <span
        role="tooltip"
        id={id}
        className="invisible absolute right-0 top-full z-20 mt-1.5 w-72 rounded-lg border border-line bg-surface-2 p-3 text-left text-[11px] font-normal leading-relaxed text-fg-secondary opacity-0 shadow-popover transition-opacity group-hover/tip:visible group-hover/tip:opacity-100 group-focus-within/tip:visible group-focus-within/tip:opacity-100"
      >
        {children}
      </span>
    </span>
  );
}

function MetricTile({
  icon: Icon,
  label,
  info,
  loading,
  value,
  unit,
  sub,
  footer,
}: {
  icon: LucideIcon;
  label: string;
  info?: ReactNode;
  loading: boolean;
  value: ReactNode;
  unit?: string;
  sub: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <div className="card flex min-h-[148px] flex-col p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-2 text-[12px] font-medium text-fg-muted">
          <span className="flex h-6 w-6 items-center justify-center rounded-md bg-accent/10 text-accent">
            <Icon size={13} aria-hidden />
          </span>
          {label}
        </p>
        {info}
      </div>
      {loading ? (
        <div aria-hidden>
          <div className="skeleton mt-4 h-7 w-28" />
          <div className="skeleton mt-2.5 h-3 w-40" />
          <div className="skeleton mt-4 h-4 w-24" />
        </div>
      ) : (
        <>
          <p className="mt-3 flex items-baseline gap-1 text-[26px] font-bold leading-none tracking-tight tabular-nums text-fg">
            {value}
            {unit && <span className="text-[13px] font-semibold text-fg-muted">{unit}</span>}
          </p>
          <p className="mt-1.5 text-[12px] leading-snug text-fg-muted">{sub}</p>
          {footer && <div className="mt-auto pt-3">{footer}</div>}
        </>
      )}
    </div>
  );
}

function ChangeBadge({ pct, higherIsBetter = true }: { pct: number | null; higherIsBetter?: boolean }) {
  if (pct === null || !Number.isFinite(pct)) return null;
  const flat = Math.abs(pct) < 0.5;
  const better = higherIsBetter ? pct > 0 : pct < 0;
  const Icon = flat ? Minus : pct > 0 ? ArrowUpRight : ArrowDownRight;
  return (
    <span
      className={clsx(
        'inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 text-[11px] font-semibold tabular-nums',
        flat ? 'bg-tint text-fg-muted' : better ? 'bg-success/10 text-success' : 'bg-danger/10 text-danger',
      )}
    >
      <Icon size={11} aria-hidden />
      {pct > 0 ? '+' : ''}
      {pct.toFixed(1)}%
      <span className="sr-only">{flat ? ' (about the same)' : better ? ' (better)' : ' (worse)'}</span>
    </span>
  );
}

/** Why a period change is not shown: the periods don't make a trend (A-016). */
function TrendNote({ note }: { note: string }) {
  return (
    <span className="inline-flex items-center gap-1" title={note}>
      <span className="rounded border border-line px-1 text-[10px] font-medium text-fg-muted">No trend</span>
      <span className="line-clamp-2">{note}</span>
    </span>
  );
}

function CycleTimeTile({ metrics, loading }: { metrics: OverviewMetricsResponse | null; loading: boolean }) {
  const medians = (metrics?.logs ?? [])
    .map((l) => l.median_cycle_time_s)
    .filter((v): v is number => v !== null && Number.isFinite(v));
  return (
    <MetricTile
      icon={Timer}
      label="Typical cycle time"
      loading={loading}
      value={formatSeconds(metrics?.rollup.typical_cycle_time_s)}
      sub="Median time from first to last event, weighted by each log's cases."
      footer={
        metrics ? (
          <div className="space-y-1">
            <p className="flex flex-wrap items-center gap-1.5 text-[11px] text-fg-faint">
              {metrics.rollup.cycle_time_change_pct !== null ? (
                <>
                  {/* Shorter cycle times are better. */}
                  <ChangeBadge pct={metrics.rollup.cycle_time_change_pct} higherIsBetter={false} />
                  {/* The headline covers all cases; this compares the latest
                      period with the one before, so name both values. */}
                  <span className="tabular-nums">
                    Latest period {formatSeconds(metrics.rollup.typical_cycle_time_current_s)}, vs{' '}
                    {formatSeconds(metrics.rollup.typical_cycle_time_previous_s)} the period before
                  </span>
                </>
              ) : metrics.rollup.trend_note && metrics.rollup.typical_cycle_time_previous_s !== null ? (
                <TrendNote note={metrics.rollup.trend_note} />
              ) : (
                <span>No earlier period to compare with.</span>
              )}
            </p>
            {metrics.rollup.cycle_time_change_pct !== null && metrics.rollup.trend_note && (
              <TrendNote note={metrics.rollup.trend_note} />
            )}
            {medians.length > 1 && (
              <p className="text-[11px] text-fg-faint tabular-nums">
                Fastest log {formatDuration(Math.min(...medians))} · slowest {formatDuration(Math.max(...medians))}
              </p>
            )}
          </div>
        ) : null
      }
    />
  );
}

function SlaTile({ metrics, loading }: { metrics: OverviewMetricsResponse | null; loading: boolean }) {
  const rate = metrics?.rollup.sla_breach_rate ?? null;
  const days = metrics?.sla_days ?? 7;
  return (
    <MetricTile
      icon={ShieldAlert}
      label="SLA breach rate"
      loading={loading}
      value={formatRate(rate)}
      sub={`Cases that took longer than ${plural(days, 'day')}.`}
      footer={
        rate !== null ? (
          <div
            className="h-1.5 w-full overflow-hidden rounded-full bg-tint"
            role="meter"
            aria-label="Share of cases over the SLA"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(rate * 100)}
          >
            <div
              className={clsx('h-full rounded-full', rate > 0.25 ? 'bg-danger' : rate > 0.1 ? 'bg-warning' : 'bg-success')}
              style={{ width: `${Math.min(100, Math.max(0, rate * 100))}%` }}
            />
          </div>
        ) : null
      }
    />
  );
}

function ThroughputTile({ metrics, loading }: { metrics: OverviewMetricsResponse | null; loading: boolean }) {
  const rollup = metrics?.rollup;
  const periods = new Set((metrics?.logs ?? []).map((l) => l.period_days).filter((d): d is number => d !== null));
  const sharedPeriod = periods.size === 1 ? [...periods][0] : null;
  const sub =
    sharedPeriod !== null
      ? `Cases completed in the last ${plural(sharedPeriod, 'day')}.`
      : "Cases completed in each log's latest period.";
  return (
    <MetricTile
      icon={TrendingUp}
      label="Throughput"
      loading={loading}
      info={
        <InfoTip label="How the throughput period is chosen">
          Each log is split by its own timeline. The latest period is a quarter of the log's time
          span, between 1 and 90 days, ending at its last event. A case counts in the period where
          its last event falls.
        </InfoTip>
      }
      value={rollup ? rollup.throughput_current.toLocaleString() : '—'}
      unit={rollup ? (rollup.throughput_current === 1 ? 'case' : 'cases') : undefined}
      sub={sub}
      footer={
        rollup ? (
          <p className="flex flex-wrap items-center gap-1.5 text-[11px] text-fg-faint">
            {rollup.throughput_change_pct !== null ? (
              <>
                <ChangeBadge pct={rollup.throughput_change_pct} />
                <span className="tabular-nums">vs {rollup.throughput_previous.toLocaleString()} in the period before</span>
              </>
            ) : rollup.trend_note ? (
              <TrendNote note={rollup.trend_note} />
            ) : (
              <span>No earlier period to compare with.</span>
            )}
          </p>
        ) : null
      }
    />
  );
}

function HealthTile({ metrics, loading }: { metrics: OverviewMetricsResponse | null; loading: boolean }) {
  const score = metrics?.rollup.health_score ?? null;
  const band = score !== null ? healthBand(score) : null;
  return (
    <MetricTile
      icon={HeartPulse}
      label="Health score"
      loading={loading}
      info={
        metrics ? (
          <InfoTip label="How the health score is calculated">
            <span className="block font-semibold text-fg">How it's calculated</span>
            <span className="mt-1 block font-mono text-[10.5px] text-fg">{metrics.health_formula}</span>
            <span className="mt-1.5 block">
              Throughput trend score is 0.5 plus half the throughput change, capped between 0 and 1.
              It stays at 0.5 for a log with fewer than 30 cases per period or whose last event is
              more than one period old, because that change is noise, not a trend. The rollup
              weights each log by its case count. SLA target: {plural(metrics.sla_days, 'day')}.
            </span>
          </InfoTip>
        ) : null
      }
      value={
        score !== null && band ? (
          <span className="inline-flex items-center gap-2">
            <span className={clsx('h-2.5 w-2.5 rounded-full', band.dot)} aria-hidden />
            {Math.round(score)}
          </span>
        ) : (
          '—'
        )
      }
      unit={score !== null ? '/ 100' : undefined}
      sub={
        band ? (
          <>
            <span className={clsx('font-semibold', band.text)}>{band.label}.</span> Combines SLA
            breaches, rework and the throughput trend.
          </>
        ) : (
          'Not enough data to score yet.'
        )
      }
      footer={
        metrics?.rollup.rework_rate !== null && metrics?.rollup.rework_rate !== undefined ? (
          <p className="text-[11px] text-fg-faint tabular-nums">
            Rework in {formatRate(metrics.rollup.rework_rate)} of cases
          </p>
        ) : null
      }
    />
  );
}

/* ── Value cards ────────────────────────────────────────────────────────── */

function ValueCard({
  icon: Icon,
  label,
  value,
  valueLoading,
  description,
  actionLabel,
  onAction,
  tone,
}: {
  icon: LucideIcon;
  label: string;
  value: ReactNode;
  valueLoading?: boolean;
  description: ReactNode;
  actionLabel: string;
  onAction: () => void;
  tone: 'accent' | 'success' | 'warning';
}) {
  const iconColor =
    tone === 'success'
      ? 'text-success bg-success/10'
      : tone === 'warning'
        ? 'text-warning bg-warning/10'
        : 'text-accent bg-accent/10';

  return (
    <button
      onClick={onAction}
      className="card group block w-full p-5 text-left transition-colors hover:border-line-strong"
    >
      <div className="flex items-start gap-3">
        <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${iconColor}`}>
          <Icon size={16} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-fg-faint">{label}</p>
          {valueLoading ? (
            <div className="skeleton mt-1.5 h-6 w-40" aria-hidden />
          ) : (
            <div className="mt-1 text-[22px] font-bold tabular-nums text-fg leading-tight">{value}</div>
          )}
        </div>
      </div>
      <p className="mt-3 text-[12px] text-fg-muted leading-relaxed">{description}</p>
      <span className="mt-3 inline-flex text-[12px] font-semibold text-fg-muted transition-colors group-hover:text-accent">
        {actionLabel} →
      </span>
    </button>
  );
}

function CostCard({
  metrics,
  metricsLoading,
  metricsFailed,
  logsWithCostColumn,
  onAction,
}: {
  metrics: OverviewMetricsResponse | null;
  metricsLoading: boolean;
  metricsFailed: boolean;
  logsWithCostColumn: number;
  onAction: (path: string) => void;
}) {
  const costPath = '/projects?filter=has_cost';
  const totalCost = metrics?.rollup.total_cost ?? null;
  const perCase = metrics?.rollup.cost_per_case ?? null;
  const costLogs = (metrics?.logs ?? []).filter((l) => l.total_cost !== null).length;

  let value: ReactNode;
  let description: ReactNode;
  let actionLabel: string;
  let target: string;

  if (metricsLoading) {
    value = null;
    description =
      logsWithCostColumn > 0
        ? `Adding up cost on ${plural(logsWithCostColumn, 'log')} with a cost column.`
        : 'Checking your logs for cost data.';
    actionLabel = logsWithCostColumn > 0 ? 'See cost-tracked projects' : 'Go to projects';
    target = logsWithCostColumn > 0 ? costPath : '/projects';
  } else if (totalCost !== null) {
    value = (
      <span className="flex flex-wrap items-baseline gap-x-2">
        {formatMoney(totalCost)}
        <span className="text-[13px] font-semibold text-fg-muted">total</span>
        {perCase !== null && (
          <span className="text-[15px] font-semibold text-fg-secondary">
            · {formatPerCase(perCase)}
            <span className="ml-1 text-[13px] text-fg-muted">per case</span>
          </span>
        )}
      </span>
    );
    description = `Summed from the cost column on ${plural(costLogs, 'log')}${
      metrics && metrics.rollup.logs_measured > costLogs ? ` of the ${metrics.rollup.logs_measured.toLocaleString()} measured` : ''
    }. Cost per case divides by the cases in those logs.`;
    actionLabel = 'See cost-tracked projects';
    target = costPath;
  } else if (metricsFailed) {
    value = '—';
    description =
      logsWithCostColumn > 0
        ? `Cost figures didn't load. ${plural(logsWithCostColumn, 'log')} ${logsWithCostColumn === 1 ? 'has' : 'have'} a cost column mapped.`
        : "Cost figures didn't load.";
    actionLabel = logsWithCostColumn > 0 ? 'See cost-tracked projects' : 'Go to projects';
    target = logsWithCostColumn > 0 ? costPath : '/projects';
  } else if (logsWithCostColumn > 0) {
    value = 'No cost values';
    description = `${plural(logsWithCostColumn, 'log')} ${logsWithCostColumn === 1 ? 'has' : 'have'} a cost column mapped, but none of the measured logs had numeric cost values.`;
    actionLabel = 'See cost-tracked projects';
    target = costPath;
  } else {
    value = 'Not tracked';
    description =
      'None of your logs has a cost column. Map one when you upload a log or edit its column mapping, and total cost and cost per case show up here.';
    actionLabel = 'Go to projects';
    target = '/projects';
  }

  return (
    <ValueCard
      icon={DollarSign}
      label="Process cost"
      value={value}
      valueLoading={metricsLoading}
      description={description}
      actionLabel={actionLabel}
      onAction={() => onAction(target)}
      tone="warning"
    />
  );
}

/* ── Per-log health table ───────────────────────────────────────────────── */

type SortKey = 'name' | 'cases' | 'cycle' | 'breach' | 'rework' | 'throughput' | 'health';
type SortDir = 'asc' | 'desc';

const SORT_VALUE: Record<SortKey, (l: OverviewLogMetrics) => number | string | null> = {
  name: (l) => l.name.toLowerCase(),
  cases: (l) => l.cases,
  cycle: (l) => l.median_cycle_time_s,
  breach: (l) => l.sla_breach_rate,
  rework: (l) => l.rework_rate,
  throughput: (l) => l.throughput_change_pct,
  health: (l) => l.health_score,
};

const COLUMNS: Array<{ key: SortKey; label: string; align: 'left' | 'right'; firstDir: SortDir }> = [
  { key: 'name', label: 'Log', align: 'left', firstDir: 'asc' },
  { key: 'cases', label: 'Cases', align: 'right', firstDir: 'desc' },
  { key: 'cycle', label: 'Median cycle time', align: 'right', firstDir: 'desc' },
  { key: 'breach', label: 'SLA breach', align: 'right', firstDir: 'desc' },
  { key: 'rework', label: 'Rework', align: 'right', firstDir: 'desc' },
  { key: 'throughput', label: 'Throughput', align: 'right', firstDir: 'asc' },
  { key: 'health', label: 'Health', align: 'right', firstDir: 'asc' },
];

function LogHealthTable({
  metrics,
  loading,
  refreshing,
  onOpen,
}: {
  metrics: OverviewMetricsResponse | null;
  loading: boolean;
  refreshing: boolean;
  onOpen: (id: string) => void;
}) {
  // Lowest health first: the logs that need attention lead the table.
  const [sort, setSort] = useState<{ key: SortKey; dir: SortDir }>({ key: 'health', dir: 'asc' });

  const rows = useMemo(() => {
    const logs = [...(metrics?.logs ?? [])];
    const pick = SORT_VALUE[sort.key];
    logs.sort((a, b) => {
      const av = pick(a);
      const bv = pick(b);
      // Missing values sort last in both directions.
      if (av === null && bv === null) return 0;
      if (av === null) return 1;
      if (bv === null) return -1;
      const cmp = typeof av === 'string' ? av.localeCompare(String(bv)) : av - (bv as number);
      return sort.dir === 'asc' ? cmp : -cmp;
    });
    return logs;
  }, [metrics, sort]);

  const toggleSort = (key: SortKey, firstDir: SortDir) =>
    setSort((s) =>
      s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: firstDir },
    );

  if (loading) {
    return (
      <div className="mt-4 space-y-3 px-5 pb-5" aria-label="Loading per-log metrics" role="status">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="flex items-center gap-4">
            <div className="flex-1 space-y-1.5">
              <div className="skeleton h-3.5 w-48" />
              <div className="skeleton h-2.5 w-24" />
            </div>
            <div className="skeleton h-3.5 w-14" />
            <div className="skeleton h-3.5 w-16" />
            <div className="skeleton h-3.5 w-12" />
            <div className="skeleton hidden h-3.5 w-12 md:block" />
            <div className="skeleton hidden h-3.5 w-20 md:block" />
            <div className="skeleton h-5 w-12" />
            <div className="skeleton hidden h-6 w-24 lg:block" />
          </div>
        ))}
      </div>
    );
  }

  if (!metrics) return null;

  return (
    <>
      {rows.length === 0 ? (
        <p className="px-5 py-6 text-[12px] text-fg-muted">
          No ready standard event logs to measure. Object-centric logs are not part of this rollup.
        </p>
      ) : (
        <div className={clsx('relative mt-3 overflow-x-auto transition-opacity', refreshing && 'opacity-60')}>
          <table className="w-full min-w-[860px] text-[12px]">
            <thead>
              <tr className="border-y border-line/70 bg-surface-1/60 text-[11px] text-fg-muted">
                {COLUMNS.map((col) => {
                  const active = sort.key === col.key;
                  const SortIcon = active && sort.dir === 'asc' ? ChevronUp : ChevronDown;
                  return (
                    <th
                      key={col.key}
                      scope="col"
                      aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
                      className={clsx(
                        'py-2 font-semibold',
                        col.key === 'name' ? 'pl-5 pr-3' : 'px-3',
                        col.align === 'right' ? 'text-right' : 'text-left',
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => toggleSort(col.key, col.firstDir)}
                        className={clsx(
                          'inline-flex items-center gap-0.5 rounded transition-colors hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40',
                          active && 'text-fg',
                        )}
                      >
                        {col.label}
                        <SortIcon size={11} aria-hidden className={active ? 'opacity-100' : 'opacity-0'} />
                      </button>
                    </th>
                  );
                })}
                <th scope="col" className="py-2 pl-3 pr-5 text-left font-semibold">
                  Throughput trend
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((log) => {
                const band = log.health_score !== null ? healthBand(log.health_score) : null;
                return (
                  <tr
                    key={log.event_log_id}
                    onClick={() => onOpen(log.event_log_id)}
                    className="group cursor-pointer border-b border-line/50 transition-colors last:border-b-0 hover:bg-surface-3/60"
                  >
                    <td className="py-2.5 pl-5 pr-3">
                      <Link
                        to={`/process/${log.event_log_id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="block max-w-[280px] truncate text-[13px] font-semibold text-fg transition-colors group-hover:text-accent focus:outline-none focus-visible:underline"
                        title={log.name}
                      >
                        {log.name}
                      </Link>
                      <span className="block max-w-[280px] truncate text-[11px] text-fg-muted">
                        {log.project_name ?? 'Unknown project'}
                      </span>
                    </td>
                    <td className="px-3 text-right tabular-nums text-fg-secondary">
                      {log.cases.toLocaleString()}
                    </td>
                    <td className="px-3 text-right tabular-nums text-fg-secondary">
                      {formatSeconds(log.median_cycle_time_s)}
                    </td>
                    <td className="px-3 text-right tabular-nums text-fg-secondary">
                      {formatRate(log.sla_breach_rate)}
                    </td>
                    <td className="px-3 text-right tabular-nums text-fg-secondary">
                      {formatRate(log.rework_rate)}
                    </td>
                    <td
                      className="px-3 text-right tabular-nums text-fg-secondary"
                      title={
                        log.period_days
                          ? `${log.throughput_current.toLocaleString()} completed in the last ${plural(log.period_days, 'day')}, ${log.throughput_previous.toLocaleString()} in the ${plural(log.period_days, 'day')} before`
                          : undefined
                      }
                    >
                      <span className="inline-flex items-center justify-end gap-1.5">
                        {log.throughput_current.toLocaleString()}
                        {log.throughput_change_pct !== null ? (
                          <ChangeBadge pct={log.throughput_change_pct} />
                        ) : (
                          <span
                            className="w-[52px] text-fg-faint"
                            title={log.trend_note ?? 'No earlier period to compare with.'}
                          >
                            {log.trend_note ? 'no trend' : '—'}
                          </span>
                        )}
                      </span>
                    </td>
                    <td className="px-3 text-right">
                      {band && log.health_score !== null ? (
                        <span className="inline-flex items-center gap-1.5 font-semibold tabular-nums text-fg">
                          <span className={clsx('h-2 w-2 rounded-full', band.dot)} aria-hidden />
                          {Math.round(log.health_score)}
                          <span className="sr-only"> out of 100, {band.label}</span>
                        </span>
                      ) : (
                        <span className="text-fg-faint">—</span>
                      )}
                    </td>
                    <td className="py-2 pl-3 pr-5">
                      <Sparkline
                        values={log.sparkline.map((p) => p.value)}
                        label="Completed cases over time"
                        className="text-accent"
                      />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {metrics.skipped.length > 0 && (
        <p className="border-t border-line/60 px-5 py-3 text-[11px] text-fg-faint">
          Not measured ({metrics.skipped.length.toLocaleString()}):{' '}
          {metrics.skipped.map((s, i) => (
            <span key={s.event_log_id}>
              {i > 0 && ', '}
              <span className="text-fg-muted">{s.name}</span> ({skippedReason(s.reason)})
            </span>
          ))}
          .
        </p>
      )}
    </>
  );
}
