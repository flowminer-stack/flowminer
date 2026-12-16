import { useEffect, useMemo, useState } from 'react';
import ChartA11y from '@/components/common/ChartA11y';
import { useParams } from 'react-router-dom';
import { Bot, Clock } from 'lucide-react';
import {
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  ZAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Cell,
} from 'recharts';
import { PageLoading, PageError } from '@/components/common/PageStates';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { VizPageHeader } from '@/components/viz/vizKit';
import { HowItWorks } from '@/components/Benchmark/HowItWorks';
import { Card, CardHeader, EmptyState, Page, Pill, StatCard } from '@/components/ui';
import { competitive } from '@/api/client';
import type { AutomationCandidatesResponse, WorkTimeBasis } from '@/types';
import { formatDate, formatDuration, formatNumber } from '@/utils/format';

/* ── Automation ROI bubble chart ──────────────────────────────────────────
 *
 * Each activity is a bubble: Y = how often it runs, bubble area = money
 * automation could save, colour = tier. Savings count hands-on work only:
 * runs x work time per run x automatable share x hourly cost. The wait
 * between events is never priced (it is mostly queue time).
 *
 * Work time comes from the log when it records it (start timestamps or
 * start/complete events). Otherwise the user enters the minutes one run
 * takes, and nothing is priced until they do. The backend returns the work
 * time totals; hourly cost and automatable share re-price client-side.
 * All figures cover the whole log, not a year.
 */

const CURRENCY = '$';

function money(n: number): string {
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${CURRENCY}${(n / 1_000_000).toFixed(2)}M`;
  if (abs >= 1_000) return `${CURRENCY}${(n / 1_000).toFixed(0)}k`;
  return `${CURRENCY}${Math.round(n)}`;
}

// Tiers by share of the largest value on screen. Drives bubble colour.
// Theme tokens, so both themes work. The accent marks the best targets.
const TIERS = [
  { key: 'prime', label: 'Prime target', color: 'rgb(var(--c-accent))' },
  { key: 'strong', label: 'Strong', color: 'rgb(var(--c-warning))' },
  { key: 'moderate', label: 'Moderate', color: 'rgb(var(--c-info))' },
  { key: 'low', label: 'Low', color: 'rgb(var(--c-fgf))' },
] as const;

interface Row {
  activity: string;
  runs: number;
  basis: WorkTimeBasis | null;
  workPerRun: number | null;
  gap: number | null;
  hours: number | null;
  cost: number | null;
  readiness: number;
}

interface BubbleDatum extends Row {
  x: number;
  y: number;
  z: number;
  tierIdx: number;
}

const SOURCE_TEXT: Record<AutomationCandidatesResponse['work_time_source'], string> = {
  start_timestamps: "Work time per run is measured from each event's start timestamp to its completion.",
  lifecycle: 'Work time per run is measured from each "start" event to its matching "complete" event.',
  none:
    'This log has one timestamp per event, so it does not show how long anyone worked on a step. ' +
    'The time between events is mostly waiting, and it is not priced.',
};

export default function AutomationRoiPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();

  const [data, setData] = useState<AutomationCandidatesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retryTick, setRetryTick] = useState(0);

  // Hourly cost and automatable share re-price client-side, no refetch.
  const [hourlyCost, setHourlyCost] = useState(50);
  const [automationRate, setAutomationRate] = useState(0.7);
  // Minutes per run is applied by the server (it changes the ranking), so
  // it refetches, debounced.
  const [minutesInput, setMinutesInput] = useState('');
  const [minutesPerRun, setMinutesPerRun] = useState<number | null>(null);

  useEffect(() => {
    const t = window.setTimeout(() => {
      const n = Number(minutesInput);
      setMinutesPerRun(minutesInput.trim() !== '' && Number.isFinite(n) && n > 0 ? n : null);
    }, 300);
    return () => window.clearTimeout(t);
  }, [minutesInput]);

  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    setError(null);
    setLoading(true);
    // Neutral price inputs: total_work_seconds doesn't depend on them.
    competitive
      .automationCandidates(eventLogId, 1, 1, minutesPerRun)
      .then((res) => {
        if (!cancelled) setData(res);
      })
      .catch((e) => {
        if (!cancelled) setError(e?.response?.data?.detail ?? e?.message ?? 'Failed to load automation candidates');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, minutesPerRun, retryTick]);

  const rows: Row[] = useMemo(
    () =>
      (data?.candidates ?? []).map((c) => {
        const hours = c.total_work_seconds != null ? (c.total_work_seconds / 3600) * automationRate : null;
        return {
          activity: c.activity,
          runs: c.frequency,
          basis: c.work_time_basis,
          workPerRun: c.work_seconds_per_run,
          gap: c.avg_gap_to_next_seconds,
          hours,
          cost: hours != null ? hours * hourlyCost : null,
          readiness: c.readiness_score ?? 0,
        };
      }),
    [data, hourlyCost, automationRate],
  );

  const measuredLog = data != null && data.work_time_source !== 'none';
  const priced = rows.filter((r) => r.cost != null);
  const anyUnmeasured = rows.some((r) => r.basis !== 'measured');
  const totalRecoverable = priced.reduce((s, r) => s + (r.cost ?? 0), 0);
  const totalHours = priced.reduce((s, r) => s + (r.hours ?? 0), 0);

  const bubbles: BubbleDatum[] = useMemo(() => {
    // X: measured work per run when the log has it, otherwise the wait until
    // the next step, shown for context only.
    const plotted = rows.filter((r) =>
      measuredLog ? r.basis === 'measured' && (r.workPerRun ?? 0) > 0 : (r.gap ?? 0) > 0,
    );
    const size = (r: Row) => (priced.length > 0 ? r.cost ?? 0 : r.runs);
    const max = Math.max(...plotted.map(size), 1);
    return plotted.map((r) => {
      const share = size(r) / max;
      return {
        ...r,
        x: measuredLog ? (r.workPerRun as number) : (r.gap as number),
        y: r.runs,
        z: Math.max(Math.round(size(r)), 1),
        tierIdx: share > 0.66 ? 0 : share > 0.33 ? 1 : share > 0.12 ? 2 : 3,
      };
    });
  }, [rows, measuredLog, priced.length]);

  const ranked = useMemo(
    () =>
      [...rows].sort((a, b) =>
        priced.length > 0 ? (b.cost ?? -1) - (a.cost ?? -1) || b.runs - a.runs : b.runs - a.runs,
      ),
    [rows, priced.length],
  );
  const maxRanked = Math.max(...ranked.map((r) => (priced.length > 0 ? r.cost ?? 0 : r.runs)), 1);
  const tierOf = (r: Row) => {
    const share = (priced.length > 0 ? r.cost ?? 0 : r.runs) / maxRanked;
    return share > 0.66 ? 0 : share > 0.33 ? 1 : share > 0.12 ? 2 : 3;
  };

  const header = (
    <>
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Automation ROI"
        subtitle="Where automation could take over hands-on work, and what it would save. The wait between steps is never priced."
      />
      <FilterScopeNotice eventLogId={eventLogId} applied={false} className="mt-0" />
    </>
  );

  if (loading) {
    return <PageLoading title="Automation ROI" icon={Bot} what="automation candidates" />;
  }
  if (error) {
    return <PageError title="Automation ROI" icon={Bot} message={error} onRetry={() => setRetryTick((t) => t + 1)} />;
  }

  const span =
    data && data.log_start && data.log_end
      ? `${formatNumber(data.total_cases)} cases from ${formatDate(data.log_start)} to ${formatDate(data.log_end)}`
      : null;
  const topReady = [...ranked].sort((a, b) => b.readiness - a.readiness)[0];

  return (
    <Page width="wide" gap="md">
      {header}
      <HowItWorks
        lead="FlowMiner estimates the hands-on work in each activity and what automating part of it would save over this log."
        steps={[
          'Read the ranking. Activities are ordered by the work automation could take over.',
          'Set the hourly cost and the share of work a bot could do. If the log has no work time, enter the minutes one run takes.',
          'Use the top candidates to make the case for an improvement initiative.',
        ]}
      />

      {rows.length === 0 ? (
        <EmptyState icon={Bot} title="No automation candidates" description="This log has no activities to score." />
      ) : (
        <>
          <div className="flex flex-wrap items-stretch gap-3.5">
            <div className="flex min-w-0 flex-[1_1_300px] flex-col gap-3.5">
              {priced.length > 0 ? (
                <StatCard
                  className="flex-1"
                  label="Recoverable in this log"
                  value={money(totalRecoverable)}
                  footnote={
                    <>
                      About <span className="font-mono">{formatNumber(Math.round(totalHours))}</span> hours of hands-on
                      work across <span className="font-mono">{priced.length}</span>{' '}
                      {priced.length === 1 ? 'activity' : 'activities'}.
                      {span ? ` ${span}. This is the total for the log, not a year.` : ''}
                    </>
                  }
                />
              ) : (
                <Card padding="md" className="flex-1">
                  <h2 className="m-0 flex items-center gap-2 text-[14px] font-semibold text-fg">
                    <Clock size={15} className="text-warning" aria-hidden />
                    Work time not recorded
                  </h2>
                  <p className="m-0 mt-2 text-[13px] text-fg-secondary">{data ? SOURCE_TEXT[data.work_time_source] : null}</p>
                  <p className="m-0 mt-2 text-[13px] text-fg-secondary">
                    Enter the hands-on minutes one run takes to estimate what automation would save.
                  </p>
                </Card>
              )}
              {topReady && (
                <StatCard
                  label="Highest readiness"
                  value={topReady.readiness.toFixed(0)}
                  unit="/ 100"
                  pill={<Pill tone="success">{topReady.activity}</Pill>}
                  footnote={
                    topReady.cost != null ? (
                      <>
                        <span className="font-mono">{money(topReady.cost)}</span> recoverable in the log
                      </>
                    ) : (
                      'Not priced yet.'
                    )
                  }
                />
              )}
            </div>

            <Card aria-labelledby="roi-ass-h" className="flex-[2_1_520px]">
              <CardHeader id="roi-ass-h" title="Your assumptions" subtitle="Change these and the savings update." />
              <div className="grid grid-cols-[repeat(auto-fit,minmax(220px,1fr))] gap-5 px-5 py-4">
                <label className="block">
                  <div className="flex items-center justify-between text-[13px]">
                    <span className="text-fg-secondary">Loaded hourly cost</span>
                    <span className="font-mono text-fg">
                      {CURRENCY}
                      {hourlyCost}/h
                    </span>
                  </div>
                  <input
                    type="range"
                    min={10}
                    max={250}
                    step={5}
                    value={hourlyCost}
                    onChange={(e) => setHourlyCost(Number(e.target.value))}
                    className="mt-2 w-full accent-ink"
                  />
                </label>
                <label className="block">
                  <div className="flex items-center justify-between text-[13px]">
                    <span className="text-fg-secondary">Share a bot could do</span>
                    <span className="font-mono text-fg">{Math.round(automationRate * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min={5}
                    max={100}
                    step={5}
                    value={Math.round(automationRate * 100)}
                    onChange={(e) => setAutomationRate(Number(e.target.value) / 100)}
                    className="mt-2 w-full accent-ink"
                  />
                </label>
                {anyUnmeasured && (
                  <label className="col-span-full flex flex-wrap items-center justify-between gap-3 text-[13px]">
                    <span className="text-fg-secondary">
                      Hands-on minutes per run
                      {measuredLog ? ', for activities the log has no work time for' : ''}
                    </span>
                    <input
                      type="number"
                      min={0}
                      step={1}
                      placeholder="5"
                      value={minutesInput}
                      onChange={(e) => setMinutesInput(e.target.value)}
                      className="h-9 w-24 rounded-lg border border-line-strong bg-surface-2 px-3 text-right font-mono text-[13px] text-fg focus:border-ink focus:outline-none"
                      aria-label="Hands-on minutes per run"
                    />
                  </label>
                )}
              </div>
              <ul className="m-0 list-disc space-y-1 border-t border-line-divider py-3 pl-9 pr-5 text-[12px] text-fg-muted">
                {data && <li>{SOURCE_TEXT[data.work_time_source]}</li>}
                {minutesPerRun != null && (
                  <li>Runs without a measured work time take {minutesPerRun} minutes of hands-on work each, as you set.</li>
                )}
                <li>
                  Savings are runs × work per run × {Math.round(automationRate * 100)}% × {CURRENCY}
                  {hourlyCost} an hour.
                </li>
                <li>Figures cover the whole log, not one year.</li>
              </ul>
            </Card>
          </div>

          <div className="flex flex-wrap items-start gap-3.5">
            <Card aria-labelledby="roi-chart-h" className="min-w-0 flex-[2_1_560px]">
              <CardHeader
                id="roi-chart-h"
                title="Candidates"
                subtitle={`${
                  measuredLog ? 'Across, work time per run' : 'Across, average wait until the next step (context only, not priced)'
                }. Up, runs. Size, ${priced.length > 0 ? 'money recoverable' : 'runs'}. Log scale.`}
                action={
                  <div className="flex flex-wrap gap-3">
                    {TIERS.map((t) => (
                      <span key={t.key} className="flex items-center gap-1.5 text-[12px] font-normal text-fg-secondary">
                        <span aria-hidden className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: t.color }} />
                        {t.label}
                      </span>
                    ))}
                  </div>
                }
              />
              <ChartA11y className="h-[380px] w-full px-2 py-3 sm:h-[440px]">
                <ResponsiveContainer width="100%" height="100%">
                  <ScatterChart margin={{ top: 16, right: 24, bottom: 16, left: 8 }}>
                    <CartesianGrid stroke="var(--chart-grid)" />
                    <XAxis
                      type="number"
                      dataKey="x"
                      name={measuredLog ? 'Work time per run' : 'Wait until the next step'}
                      scale="log"
                      domain={['auto', 'auto']}
                      tickFormatter={(v) => formatDuration(v)}
                      tick={{ fontSize: 11, fill: 'var(--chart-tick)' }}
                      stroke="var(--chart-grid)"
                    />
                    <YAxis
                      type="number"
                      dataKey="y"
                      name="Runs"
                      tickFormatter={(v) => formatNumber(v)}
                      tick={{ fontSize: 11, fill: 'var(--chart-tick)' }}
                      stroke="var(--chart-grid)"
                      width={48}
                    />
                    <ZAxis type="number" dataKey="z" range={[60, 1800]} name={priced.length > 0 ? 'Recoverable' : 'Runs'} />
                    <Tooltip
                      cursor={{ strokeDasharray: '3 3' }}
                      content={({ active, payload }) => {
                        if (!active || !payload?.length) return null;
                        const d = payload[0].payload as BubbleDatum;
                        return (
                          <div className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-[12px] shadow-card">
                            <div className="font-semibold text-fg">{d.activity}</div>
                            <div className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-fg-muted">
                              <span>Recoverable</span>
                              <span className="font-mono text-fg">{d.cost != null ? money(d.cost) : 'not priced'}</span>
                              <span>Hours saved</span>
                              <span className="font-mono text-fg-secondary">
                                {d.hours != null ? formatNumber(Math.round(d.hours)) : 'none'}
                              </span>
                              <span>Work per run</span>
                              <span className="font-mono text-fg-secondary">
                                {d.workPerRun != null ? `${formatDuration(d.workPerRun)} (${d.basis})` : 'unknown'}
                              </span>
                              <span>Wait until next step</span>
                              <span className="font-mono text-fg-secondary">{d.gap != null ? formatDuration(d.gap) : 'none'}</span>
                              <span>Runs</span>
                              <span className="font-mono text-fg-secondary">{formatNumber(d.runs)}</span>
                            </div>
                          </div>
                        );
                      }}
                    />
                    <Scatter data={bubbles} fillOpacity={0.7}>
                      {bubbles.map((b, i) => (
                        <Cell key={i} fill={TIERS[b.tierIdx].color} stroke={TIERS[b.tierIdx].color} />
                      ))}
                    </Scatter>
                  </ScatterChart>
                </ResponsiveContainer>
              </ChartA11y>
            </Card>

            <Card aria-labelledby="roi-rank-h" className="flex-[1_1_320px]">
              <CardHeader id="roi-rank-h" title={priced.length > 0 ? 'Top targets' : 'Most frequent activities'} />
              <ol className="m-0 list-none p-0">
                {ranked.slice(0, 8).map((r, i) => (
                  <li
                    key={r.activity}
                    className="flex items-center gap-3 border-b border-line-divider px-5 py-2.5 last:border-b-0"
                  >
                    <span
                      aria-hidden
                      className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border font-mono text-[11px] font-semibold"
                      style={{ borderColor: TIERS[tierOf(r)].color, color: TIERS[tierOf(r)].color }}
                    >
                      {i + 1}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="m-0 truncate text-[13px] font-medium text-fg">{r.activity}</p>
                      <p className="m-0 text-[12px] text-fg-muted">
                        <span className="font-mono">{formatNumber(r.runs)}</span> runs ·{' '}
                        {r.workPerRun != null
                          ? `${formatDuration(r.workPerRun)} work each${r.basis === 'assumed' ? ', assumed' : ''}`
                          : 'work time unknown'}{' '}
                        · readiness <span className="font-mono">{r.readiness.toFixed(0)}</span>
                      </p>
                    </div>
                    <span className="shrink-0 font-mono text-[13px] text-fg">{r.cost != null ? money(r.cost) : ''}</span>
                  </li>
                ))}
              </ol>
            </Card>
          </div>
        </>
      )}
    </Page>
  );
}
