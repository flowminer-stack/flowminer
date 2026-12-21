import { useCallback, useEffect, useId, useMemo, useState, type ReactNode } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Check, ChevronDown, ChevronUp, FolderKanban, Info, Sparkles } from 'lucide-react';
import clsx from 'clsx';
import { formatDistanceToNow } from 'date-fns';
import { mining } from '@/api/client';
import type { OverviewResponse } from '@/types';
import type { OverviewLogMetrics, OverviewMetricsResponse } from '@/types/dashboardData';
import { useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { DemoWelcomeSlot } from '@/components/Onboarding/DemoWelcome';
import ErrorState from '@/components/common/ErrorState';
import {
  Button,
  ButtonLink,
  Card,
  CardHeader,
  Dot,
  EmptyState,
  Page,
  PageHeader,
  Pill,
  SegmentedControl,
  StatBar,
  StatCard,
  StatRange,
  Table,
  num,
  type PillTone,
} from '@/components/ui';
import {
  SLA_OPTIONS,
  errorMessage,
  formatRate,
  formatSeconds,
  groupBand,
  logBand,
  plural,
  readSlaDays,
  slaSourceText,
  healthPartsText,
  useWorkspaceMetrics,
  writeSlaDays,
} from '@/components/Project/workspaceMetrics';
import { findingPath, rankFindings, useLogInsights } from '@/components/Project/logFindings';
import { formatDuration } from '@/utils/format';

/* ── Money ──────────────────────────────────────────────────────────────── */

const moneyCompact = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  notation: 'compact',
  maximumFractionDigits: 1,
});
const moneyWhole = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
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

function skippedReason(reason: string): string {
  if (reason === 'limit') return 'over the 25-log limit';
  return reason ? reason.charAt(0).toLowerCase() + reason.slice(1) : 'not measured';
}

/* ── Page ───────────────────────────────────────────────────────────────── */

export default function OverviewPage() {
  const navigate = useNavigate();
  const toggleAiChat = useUIStore((s) => s.toggleAiChat);
  const [data, setData] = useState<OverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // null: each log against its own target. A number overrides every log.
  const [slaDays, setSlaDays] = useState<number | null>(readSlaDays);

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

  useEffect(loadOverview, [loadOverview]);

  // The metrics call loads every log's dataframe, so it only starts once the
  // cheap /overview payload has confirmed there is something to measure.
  const hasLogs = (data?.totals.measured_logs ?? data?.totals.event_logs ?? 0) > 0;
  const { metrics, loading: metricsLoading, error: metricsError, reload } = useWorkspaceMetrics(slaDays, hasLogs);

  const changeSla = (value: string) => {
    const days = value === 'log' ? null : Number(value);
    setSlaDays(days);
    writeSlaDays(days);
  };

  if (loading) return <LoadingSpinner size="lg" text="Loading overview…" fullPage />;
  if (error) return <ErrorState message={error} onRetry={loadOverview} />;
  if (!data) return null;

  const { totals, alerts, initiatives, working_capital, recent_event_logs } = data;

  if ((totals.measured_logs ?? totals.event_logs) === 0) {
    const onlyOcel = totals.event_logs > 0;
    return (
      <Page>
        <PageHeader title="Overview" subtitle="Process health across every project you can see." />
        <EmptyState
          icon={FolderKanban}
          title={onlyOcel ? 'No logs to measure yet' : 'No event logs yet'}
          description={
            onlyOcel
              ? 'Your logs are object-centric, and this page measures case-based logs. Open them from Projects.'
              : 'Upload an event log and its health, SLA breaches and findings show up here.'
          }
          action={
            <Button variant="primary" onClick={() => navigate('/projects')}>
              Go to projects
            </Button>
          }
        />
      </Page>
    );
  }

  const firstLoad = metricsLoading && !metrics;
  const refreshing = metricsLoading && !!metrics;
  const createdAt = new Map(recent_event_logs.map((l) => [l.id, l.created_at]));

  return (
    <Page>
      <PageHeader
        title="Overview"
        subtitle={
          <>
            {plural(totals.event_logs, 'event log')}
            {(totals.ocel_logs ?? 0) > 0 && <> ({totals.ocel_logs?.toLocaleString()} object-centric)</>} in{' '}
            {plural(totals.projects, 'project')} ·{' '}
            <span className="font-mono text-[13px]">{totals.total_cases.toLocaleString()}</span> cases ·{' '}
            <span className="font-mono text-[13px]">{totals.total_events.toLocaleString()}</span> events
            {metrics && <> · updated {formatDistanceToNow(new Date(metrics.generated_at), { addSuffix: true })}</>}
          </>
        }
        actions={
          <>
            <SegmentedControl
              label="SLA target on this page"
              showLabel
              value={slaDays === null ? 'log' : String(slaDays)}
              onChange={changeSla}
              options={[
                {
                  value: 'log',
                  label: 'Per log',
                  title: "Each log's own target: the one you set on its project page, or else its typical duration",
                },
                ...SLA_OPTIONS.map((d) => ({
                  value: String(d),
                  label: `${d}d`,
                  title: `On the Overview only, count a case as breached in every log when it takes longer than ${plural(d, 'day')}. Project pages keep each log's own target.`,
                })),
              ]}
            />
            <Button variant="primary" size="lg" icon={<Sparkles size={15} />} onClick={toggleAiChat}>
              Ask about your processes
            </Button>
          </>
        }
      />

      <DemoWelcomeSlot />

      <section aria-label="Process health" aria-busy={metricsLoading}>
        {metricsError ? (
          <ErrorState compact message={`Process metrics didn't load: ${metricsError}`} onRetry={reload} />
        ) : (
          <div
            className={clsx(
              'grid grid-cols-[repeat(auto-fit,minmax(230px,1fr))] gap-3.5 transition-opacity',
              refreshing && 'opacity-60',
            )}
          >
            {firstLoad || !metrics ? (
              [0, 1, 2, 3].map((i) => <TileSkeleton key={i} />)
            ) : (
              <>
                <HealthTile metrics={metrics} />
                <CycleTimeTile metrics={metrics} />
                <SlaTile metrics={metrics} />
                <ThroughputTile metrics={metrics} />
              </>
            )}
          </div>
        )}
      </section>

      <div className="flex flex-wrap items-start gap-5">
        <Card aria-labelledby="logs-h" className="flex-[2_1_560px]">
          <CardHeader
            id="logs-h"
            title="Event logs"
            subtitle="Worst health first. Open a log to explore its process."
            action={
              <Link to="/projects" className="text-fg hover:text-accent-strong">
                All logs →
              </Link>
            }
          />
          {metricsError ? (
            <p className="px-5 py-6 text-[13px] text-fg-muted">
              Per-log metrics need the metrics service. Use Retry above once it is back.
            </p>
          ) : (
            <LogHealthTable metrics={metrics} loading={firstLoad} refreshing={refreshing} createdAt={createdAt} />
          )}
        </Card>

        <div className="flex min-w-0 flex-[1_1_300px] flex-col gap-5">
          <NeedsAttention
            metrics={metrics}
            loading={firstLoad}
            alertsFired={alerts.triggered_last_24h}
          />
          <UnlockMore
            logsWithCost={working_capital?.logs_with_cost ?? 0}
            metrics={metrics}
            initiatives={initiatives}
            alerts={alerts}
          />
        </div>
      </div>
    </Page>
  );
}

/* ── Tiles ──────────────────────────────────────────────────────────────── */

function TileSkeleton() {
  return (
    <div aria-hidden className="flex flex-col gap-2.5 rounded-xl border border-line bg-surface-2 px-5 py-[18px]">
      <div className="skeleton h-3.5 w-24" />
      <div className="skeleton h-8 w-28" />
      <div className="skeleton h-1.5 w-full" />
      <div className="skeleton h-3 w-40" />
    </div>
  );
}

function InfoTip({ label, children }: { label: string; children: ReactNode }) {
  const id = useId();
  return (
    <span className="group/tip relative inline-flex align-middle">
      <button
        type="button"
        aria-label={label}
        aria-describedby={id}
        onKeyDown={(e) => {
          if (e.key === 'Escape') (e.currentTarget as HTMLButtonElement).blur();
        }}
        className="rounded p-0.5 text-fg-muted transition-colors hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
      >
        <Info size={13} aria-hidden />
      </button>
      <span
        role="tooltip"
        id={id}
        className="absolute left-0 top-full z-20 mt-1.5 hidden w-[min(18rem,calc(100vw-64px))] rounded-lg border border-line bg-surface-2 p-3 text-left text-[12px] font-normal leading-relaxed text-fg-secondary shadow-popover group-focus-within/tip:block group-hover/tip:block"
      >
        {children}
      </span>
    </span>
  );
}

function HealthTile({ metrics }: { metrics: OverviewMetricsResponse }) {
  const score = metrics.rollup.health_score;
  const band = groupBand(metrics.logs, score);
  return (
    <StatCard
      label={
        <span className="inline-flex items-center gap-1">
          Health score
          <InfoTip label="How the health score is calculated">
            <span className="block font-semibold text-fg">How it's calculated</span>
            <span className="mt-1 block font-mono text-[11px] text-fg">{metrics.health_formula}</span>
            <span className="mt-1.5 block">
              Throughput trend score is 0.5 plus half the throughput change, capped between 0 and 1. It is not
              scored, and counts as 0.5, for a log with fewer than 30 cases per period or whose last event is more
              than one period old. Process health shows each log's parts. The rollup weights each log by its case
              count.
            </span>
            <span className="mt-1.5 block">{slaSourceText(metrics)}</span>
            <span className="mt-1.5 block">
              A log is only called Poor with at least 20 cases and a clear miss: a quarter of its cases over the
              target, or rework in half of them.
            </span>
          </InfoTip>
        </span>
      }
      value={score !== null ? Math.round(score) : '—'}
      unit={score !== null ? '/ 100' : undefined}
      pill={band ? <Pill tone={band.pill}>{band.label}</Pill> : undefined}
      meter={score !== null ? <StatBar value={score / 100} target={0.75} /> : undefined}
      footnote={
        score !== null
          ? `SLA breaches, rework and throughput trend. Aim for 75+. ${
              metrics.sla_days != null ? `SLA is ${plural(metrics.sla_days, 'day')} for every log.` : "SLA is each log's own target."
            }`
          : 'Not enough data to score yet.'
      }
    />
  );
}

function CycleTimeTile({ metrics }: { metrics: OverviewMetricsResponse }) {
  const typical = metrics.rollup.typical_cycle_time_s;
  const medians = metrics.logs
    .map((l) => l.median_cycle_time_s)
    .filter((v): v is number => v !== null && Number.isFinite(v));
  const fastest = medians.length ? Math.min(...medians) : null;
  const slowest = medians.length ? Math.max(...medians) : null;
  const showRange = typical !== null && fastest !== null && slowest !== null && slowest > 0 && medians.length > 1;
  return (
    <StatCard
      label="Typical cycle time"
      value={formatSeconds(typical)}
      meter={
        showRange ? <StatRange position={typical / slowest} from={fastest / slowest} to={1} /> : undefined
      }
      footnote={
        showRange ? (
          <span className="flex justify-between gap-2">
            <span>Fastest log {formatDuration(fastest)}</span>
            <span>Slowest {formatDuration(slowest)}</span>
          </span>
        ) : (
          "Median time from first to last event, weighted by each log's cases."
        )
      }
    />
  );
}

function SlaTile({ metrics }: { metrics: OverviewMetricsResponse }) {
  const rate = metrics.rollup.sla_breach_rate;
  return (
    <StatCard
      label="SLA breach rate"
      value={formatRate(rate)}
      // Against a target taken from the log itself about 1 in 5 cases go
      // over by design, so only a quarter or more stands out.
      emphasis={rate !== null && rate >= 0.25}
      meter={rate !== null ? <StatBar value={rate} /> : undefined}
      footnote={
        metrics.sla_days != null
          ? `Cases that took longer than ${plural(metrics.sla_days, 'day')}, the Overview setting for every log.`
          : "Cases over each log's target. Unless you set one, a log's target is its typical duration, so about 1 in 5 cases go over it."
      }
    />
  );
}

function ThroughputTile({ metrics }: { metrics: OverviewMetricsResponse }) {
  const r = metrics.rollup;
  let pill: ReactNode = null;
  if (r.throughput_change_pct !== null && Number.isFinite(r.throughput_change_pct)) {
    const pct = r.throughput_change_pct;
    const flat = Math.abs(pct) < 0.5;
    const tone: PillTone = flat ? 'neutral' : pct > 0 ? 'success' : 'accent';
    pill = (
      <Pill tone={tone} title={`vs ${r.throughput_previous.toLocaleString()} in the period before`}>
        <span className="font-mono">
          {pct > 0 ? '+' : ''}
          {pct.toFixed(1)}%
        </span>
      </Pill>
    );
  } else {
    pill = (
      <Pill tone="neutral" title={r.trend_note ?? 'No earlier period to compare with.'}>
        No trend yet
      </Pill>
    );
  }
  return (
    <StatCard
      label="Throughput"
      value={r.throughput_current.toLocaleString()}
      unit={r.throughput_current === 1 ? 'case' : 'cases'}
      pill={pill}
      footnote={
        <>
          Completed in each log's latest period.
          {r.rework_rate !== null && <> Rework appears in {formatRate(r.rework_rate)} of cases.</>}
        </>
      }
    />
  );
}

/* ── Event logs table ───────────────────────────────────────────────────── */

type SortKey = 'name' | 'cases' | 'cycle' | 'breach' | 'rework' | 'health';
type SortDir = 'asc' | 'desc';

const SORT_VALUE: Record<SortKey, (l: OverviewLogMetrics) => number | string | null> = {
  name: (l) => l.name.toLowerCase(),
  cases: (l) => l.cases,
  cycle: (l) => l.median_cycle_time_s,
  breach: (l) => l.sla_breach_rate,
  rework: (l) => l.rework_rate,
  health: (l) => l.health_score,
};

const COLUMNS: Array<{ key: SortKey; label: string; align: 'left' | 'right'; firstDir: SortDir; width: string }> = [
  { key: 'name', label: 'Log', align: 'left', firstDir: 'asc', width: '34%' },
  { key: 'cases', label: 'Cases', align: 'right', firstDir: 'desc', width: '12%' },
  { key: 'cycle', label: 'Median cycle', align: 'right', firstDir: 'desc', width: '14%' },
  { key: 'breach', label: 'SLA breach', align: 'left', firstDir: 'desc', width: '16%' },
  { key: 'rework', label: 'Rework', align: 'right', firstDir: 'desc', width: '11%' },
  { key: 'health', label: 'Health', align: 'right', firstDir: 'asc', width: '13%' },
];

function LogHealthTable({
  metrics,
  loading,
  refreshing,
  createdAt,
}: {
  metrics: OverviewMetricsResponse | null;
  loading: boolean;
  refreshing: boolean;
  createdAt: Map<string, string | null>;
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
    setSort((s) => (s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: firstDir }));

  if (loading) {
    return (
      <div className="space-y-4 px-5 py-5" aria-label="Loading per-log metrics" role="status">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="flex items-center gap-4">
            <div className="flex-1 space-y-1.5">
              <div className="skeleton h-3.5 w-48" />
              <div className="skeleton h-2.5 w-32" />
            </div>
            <div className="skeleton h-3.5 w-14" />
            <div className="skeleton h-3.5 w-16" />
            <div className="skeleton hidden h-3.5 w-24 sm:block" />
            <div className="skeleton h-3.5 w-10" />
          </div>
        ))}
      </div>
    );
  }

  if (!metrics) return null;

  if (rows.length === 0) {
    return (
      <p className="px-5 py-6 text-[13px] text-fg-muted">
        No ready event logs to measure. Object-centric logs are not part of this rollup.
      </p>
    );
  }

  return (
    <>
      <div className={clsx('transition-opacity', refreshing && 'opacity-60')}>
        <Table minWidth={660} className="table-fixed">
          <thead>
            <tr>
              {COLUMNS.map((col) => {
                const active = sort.key === col.key;
                const SortIcon = active && sort.dir === 'asc' ? ChevronUp : ChevronDown;
                return (
                  <th
                    key={col.key}
                    scope="col"
                    style={{ width: col.width }}
                    aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
                    className={col.align === 'right' ? 'text-right' : 'text-left'}
                  >
                    <button
                      type="button"
                      onClick={() => toggleSort(col.key, col.firstDir)}
                      className={clsx(
                        'inline-flex items-center gap-0.5 whitespace-nowrap rounded font-medium transition-colors hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40',
                        col.align === 'right' && 'flex-row-reverse',
                      )}
                    >
                      {col.label}
                      <SortIcon size={11} aria-hidden className={active ? 'opacity-100' : 'opacity-0'} />
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((log) => {
              const band = logBand(log);
              const created = createdAt.get(log.event_log_id);
              const rate = log.sla_breach_rate;
              return (
                <tr key={log.event_log_id}>
                  <th scope="row">
                    <div className="flex min-w-0 flex-col gap-[3px]">
                      <Link
                        to={`/process/${log.event_log_id}`}
                        className="truncate font-mono text-[13px] font-medium text-fg hover:text-accent-strong"
                        title={log.name}
                      >
                        {log.name}
                      </Link>
                      <span className="text-[12px] leading-snug text-fg-muted">
                        {log.project_name ?? 'Unknown project'}
                        {created && <> · {formatDistanceToNow(new Date(created), { addSuffix: true })}</>}
                      </span>
                    </div>
                  </th>
                  <td className={num}>{log.cases.toLocaleString()}</td>
                  <td className={num}>{formatSeconds(log.median_cycle_time_s)}</td>
                  <td title={log.sla_label ?? undefined}>
                    <div className="flex items-center gap-2">
                      <span className="min-w-[46px] font-mono tabular-nums">{formatRate(rate)}</span>
                      {rate !== null && (
                        <span aria-hidden className="h-1 flex-1 overflow-hidden rounded-full bg-tint">
                          <span
                            className="block h-1 bg-accent"
                            style={{ width: `${Math.min(100, Math.max(0, rate * 100))}%` }}
                          />
                        </span>
                      )}
                    </div>
                    {log.sla_label && (
                      <span className="mt-0.5 block text-[11px] leading-tight text-fg-muted">{shortTarget(log)}</span>
                    )}
                  </td>
                  <td className={num}>{formatRate(log.rework_rate)}</td>
                  <td
                    className="relative text-right"
                    title={[healthPartsText(log), log.health_note].filter(Boolean).join('. ') || undefined}
                  >
                    {band && log.health_score !== null ? (
                      <span className="inline-flex items-center gap-1.5 font-mono font-medium tabular-nums text-fg">
                        <Dot tone={band.dot} />
                        {Math.round(log.health_score)}
                        <span className="sr-only">
                          {' '}
                          out of 100, {band.label}
                          {healthPartsText(log) ? `. ${healthPartsText(log)}` : ''}
                          {log.health_note ? `. ${log.health_note}` : ''}
                        </span>
                      </span>
                    ) : (
                      <span className="text-fg-muted">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      </div>
      {metrics.skipped.length > 0 && (
        <p className="border-t border-line-divider px-5 py-3 text-[12px] text-fg-muted">
          Not measured ({metrics.skipped.length.toLocaleString()}):{' '}
          {metrics.skipped.map((s, i) => (
            <span key={s.event_log_id}>
              {i > 0 && ', '}
              <span className="font-mono text-fg-secondary">{s.name}</span> ({skippedReason(s.reason)})
            </span>
          ))}
          .
        </p>
      )}
    </>
  );
}

/** "Target 9d (typical)" under a log's breach rate. The full label is the cell's title. */
function shortTarget(log: OverviewLogMetrics): string {
  const days = log.sla_days;
  const amount = days == null ? '' : days >= 1 ? `${Math.round(days * 10) / 10}d` : `${Math.round(days * 24 * 10) / 10}h`;
  const from = log.sla_source === 'custom' ? 'yours' : log.sla_source === 'override' ? 'all logs' : 'typical';
  return `Target ${amount} (${from})`;
}

/** "9-day " for a title, or nothing when the target is unknown. */
function targetWords(log: OverviewLogMetrics, metrics: OverviewMetricsResponse): string {
  const days = log.sla_days ?? metrics.sla_days;
  if (days == null) return '';
  return days >= 1 ? `${Math.round(days * 10) / 10}-day ` : `${Math.round(days * 24 * 10) / 10}-hour `;
}

/* ── Needs attention ────────────────────────────────────────────────────── */

interface AttentionItem {
  key: string;
  tag: string;
  tone: PillTone;
  title: string;
  detail: string;
  to: string;
}

function NeedsAttention({
  metrics,
  loading,
  alertsFired,
}: {
  metrics: OverviewMetricsResponse | null;
  loading: boolean;
  alertsFired: number;
}) {
  // Insights for the three least healthy logs supply the critical findings.
  const worst = useMemo(
    () =>
      [...(metrics?.logs ?? [])]
        .filter((l) => l.health_score !== null)
        .sort((a, b) => (a.health_score ?? 0) - (b.health_score ?? 0))
        .slice(0, 3),
    [metrics],
  );
  const insights = useLogInsights(worst.map((l) => l.event_log_id));

  const items = useMemo(() => {
    const out: AttentionItem[] = [];
    if (!metrics) return out;

    // One critical finding, from the least healthy log that has one. Rework
    // gets its own row below, so it is skipped here.
    for (const log of worst) {
      const list = insights[log.event_log_id];
      if (!Array.isArray(list)) continue;
      const f = rankFindings(list).find((x) => x.severity === 'critical' && x.category !== 'rework');
      if (f) {
        out.push({
          key: `finding-${log.event_log_id}`,
          tag: 'Critical',
          tone: 'critical',
          title: f.title,
          detail: `${log.name} · ${f.category.replace(/_/g, ' ')}`,
          to: findingPath(log.event_log_id, f),
        });
        break;
      }
    }

    const bySla = [...metrics.logs]
      .filter((l) => l.sla_breach_rate !== null && l.sla_breach_rate > 0.25)
      .sort((a, b) => (b.sla_breach_rate ?? 0) - (a.sla_breach_rate ?? 0))[0];
    if (bySla && bySla.sla_breach_rate !== null) {
      const breached = Math.round(bySla.sla_breach_rate * bySla.cases);
      out.push({
        key: 'sla',
        tag: 'SLA',
        tone: 'accent',
        title:
          breached >= bySla.cases
            ? `Every case misses its ${targetWords(bySla, metrics)}target`
            : `${formatRate(bySla.sla_breach_rate)} of cases miss the ${targetWords(bySla, metrics)}target`,
        detail: `${bySla.name} · ${breached.toLocaleString()} of ${plural(bySla.cases, 'case')} · ${
          bySla.sla_label ?? 'Overview setting'
        }`,
        to: `/process/${bySla.event_log_id}?tab=cases`,
      });
    }

    const byRework = [...metrics.logs]
      .filter((l) => l.rework_rate !== null && l.rework_rate > 0.2)
      .sort((a, b) => (b.rework_rate ?? 0) - (a.rework_rate ?? 0))[0];
    if (byRework && byRework.rework_rate !== null) {
      out.push({
        key: 'rework',
        tag: 'Rework',
        tone: 'accent',
        title: `Steps repeat in ${formatRate(byRework.rework_rate)} of cases`,
        detail: `${byRework.name} · ${plural(Math.round(byRework.rework_rate * byRework.cases), 'case')}`,
        to: `/rework/${byRework.event_log_id}`,
      });
    }

    if (alertsFired > 0) {
      out.push({
        key: 'alerts',
        tag: 'Alert',
        tone: 'accent',
        title: `${plural(alertsFired, 'alert')} fired in the last 24 hours`,
        detail: 'Inbox and alerts',
        to: '/alerts',
      });
    }
    return out.slice(0, 4);
  }, [metrics, worst, insights, alertsFired]);

  const findingsPending = worst.some((l) => insights[l.event_log_id] === 'loading');

  return (
    <Card aria-labelledby="att-h" className="px-5 pb-2 pt-4">
      <h2 id="att-h" className="mb-1.5 text-[16px] font-semibold text-fg">
        Needs attention
      </h2>
      {loading ? (
        <div className="space-y-4 py-3" aria-hidden>
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex gap-3">
              <div className="skeleton h-4 w-12" />
              <div className="flex-1 space-y-1.5">
                <div className="skeleton h-3.5 w-full" />
                <div className="skeleton h-2.5 w-32" />
              </div>
            </div>
          ))}
        </div>
      ) : items.length === 0 ? (
        <p className="py-3 text-[13px] text-fg-muted">
          {findingsPending ? 'Looking for findings in your logs…' : 'Nothing needs attention right now.'}
        </p>
      ) : (
        <ul>
          {items.map((it) => (
            <li key={it.key} className="border-b border-line-divider last:border-b-0">
              <Link to={it.to} className="group flex items-start gap-3 py-3">
                <Pill tone={it.tone} shape="tag" className="mt-[3px]">
                  {it.tag}
                </Pill>
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className="text-[14px] font-medium text-fg group-hover:text-accent-strong">{it.title}</span>
                  <span className="truncate text-[12px] text-fg-muted">{it.detail}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/* ── Unlock more ────────────────────────────────────────────────────────── */

function UnlockMore({
  logsWithCost,
  metrics,
  initiatives,
  alerts,
}: {
  logsWithCost: number;
  metrics: OverviewMetricsResponse | null;
  initiatives: OverviewResponse['initiatives'];
  alerts: OverviewResponse['alerts'];
}) {
  const lock = useWriteLock();
  const totalCost = metrics?.rollup.total_cost ?? null;
  const perCase = metrics?.rollup.cost_per_case ?? null;

  const steps: Array<{ key: string; done: boolean; title: string; detail: string; action: string; to: string }> = [
    {
      key: 'cost',
      done: logsWithCost > 0,
      title: 'Track process cost',
      detail:
        logsWithCost === 0
          ? 'No log has a cost column yet'
          : totalCost !== null
            ? `${formatMoney(totalCost)} total${perCase !== null ? ` · ${formatPerCase(perCase)} per case` : ''}`
            : `${plural(logsWithCost, 'log')} with a cost column, no cost values yet`,
      action: logsWithCost === 0 ? 'Map column' : 'View',
      to: logsWithCost === 0 ? '/projects' : '/projects?filter=has_cost',
    },
    {
      key: 'savings',
      done: initiatives.total > 0,
      title: 'Track savings',
      detail:
        initiatives.total === 0
          ? 'Start an initiative from any finding'
          : initiatives.realized_savings > 0
            ? `${formatMoney(initiatives.realized_savings)} estimated across ${plural(initiatives.total, 'initiative')}${
                (initiatives.projects ?? 0) > 1 ? ` in ${plural(initiatives.projects ?? 0, 'project')}` : ''
              }`
            : `${plural(initiatives.total, 'initiative')}, ${initiatives.achieved.toLocaleString()} achieved`,
      action: initiatives.total === 0 ? 'New initiative' : (initiatives.projects ?? 0) > 1 ? 'Pick a project' : 'View',
      // One project: open its initiatives. Several: the project list, so the
      // page that opens doesn't show one project's share as the total.
      to: initiatives.project_id
        ? `/initiatives/${initiatives.project_id}`
        : (initiatives.projects ?? 0) > 1
          ? '/initiatives?pick=1'
          : '/initiatives',
    },
    {
      key: 'alerts',
      done: alerts.total > 0,
      title: 'Get alerted',
      detail:
        alerts.total === 0
          ? 'No alerts are watching your logs'
          : `${plural(alerts.active, 'active alert')} watching your logs`,
      action: alerts.total === 0 ? 'Create alert' : 'View',
      to: '/alerts',
    },
  ];
  const doneCount = steps.filter((s) => s.done).length;

  return (
    <Card aria-labelledby="setup-h" className="px-5 pb-2 pt-4">
      <div className="flex items-center justify-between">
        <h2 id="setup-h" className="text-[16px] font-semibold text-fg">
          Unlock more
        </h2>
        <span className="font-mono text-[12px] text-fg-muted">
          {doneCount} of {steps.length}
        </span>
      </div>
      <ul>
        {steps.map((s) => (
          <li key={s.key} className="flex items-center gap-3 border-b border-line-divider py-3 last:border-b-0">
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="inline-flex items-center gap-1.5 text-[14px] font-medium leading-[normal] text-fg">
                {s.done && <Check size={14} className="text-success" aria-label="Done" />}
                {s.title}
              </span>
              <span className="text-[12px] leading-[normal] text-fg-muted">{s.detail}</span>
            </span>
            {lock && !s.done ? (
              <Button variant="secondary" size="sm" lockReason={lock}>
                {s.action}
              </Button>
            ) : (
              <ButtonLink to={s.to} variant={s.done ? 'ghost' : 'secondary'} size="sm">
                {s.action}
              </ButtonLink>
            )}
          </li>
        ))}
      </ul>
    </Card>
  );
}
