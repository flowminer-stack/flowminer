import { useEffect, useMemo, useState } from 'react';
import ChartA11y from '@/components/common/ChartA11y';
import { useParams } from 'react-router-dom';
import { Sparkles, Coins, Bot, ShieldCheck, Clock } from 'lucide-react';
import FeatureGuide from '@/components/common/FeatureGuide';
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
import PageHeader from '@/components/common/PageHeader';
import { PageLoading, PageError } from '@/components/common/PageStates';
import EmptyState from '@/components/common/EmptyState';
import { competitive } from '@/api/client';
import { useEventLogData } from '@/hooks/useProcessMining';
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
const TIERS = [
  { key: 'prime', label: 'Prime target', color: '#e11d48' }, // rose
  { key: 'strong', label: 'Strong', color: '#f59e0b' }, // amber
  { key: 'moderate', label: 'Moderate', color: '#06b6d4' }, // cyan
  { key: 'low', label: 'Low', color: '#64748b' }, // slate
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
  const { eventLog } = useEventLogData(eventLogId);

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

  return (
    <div>
      <PageHeader
        title="Automation ROI"
        icon={Bot}
        backTo={eventLogId ? `/process/${eventLogId}` : -1}
        description="Where automation could take over hands-on work. Each bubble is an activity. Savings count work time only, never the wait between steps."
        subtitle={eventLog?.name ?? 'Event Log'}
      />

      <FeatureGuide
        storageKey="automation-roi"
        icon={Bot}
        title="Where automation pays off"
        lead="Estimates the hands-on work in each activity and what automating part of it would save over this log. The wait between steps is not counted as work."
        steps={[
          { label: 'Read the ranking', detail: 'activities ordered by the work automation could take over' },
          {
            label: 'Set the assumptions',
            detail: 'hourly cost, automatable share and, when the log has no work time, the minutes one run takes',
          },
          { label: 'Build the case', detail: 'use the top candidates to justify an improvement initiative' },
        ]}
      />

      {rows.length === 0 ? (
        <EmptyState
          icon={Bot}
          title="No automation candidates"
          description="This log has no activities to score."
        />
      ) : (
        <>
          {/* Headline + assumptions */}
          <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="flex flex-col gap-4 lg:col-span-1">
              {priced.length > 0 ? (
                <div className="card relative overflow-hidden p-5 flex-1">
                  <div className="flex items-center gap-2 text-fg-muted">
                    <Coins size={15} className="text-success" />
                    <span className="text-[11px] font-semibold uppercase tracking-wider">Recoverable in this log</span>
                  </div>
                  <p className="mt-2 text-4xl font-bold tabular-nums text-fg">{money(totalRecoverable)}</p>
                  <p className="mt-1 text-[12px] text-fg-muted">
                    ≈ {formatNumber(Math.round(totalHours))} hours of hands-on work across {priced.length}{' '}
                    {priced.length === 1 ? 'activity' : 'activities'}, at {CURRENCY}
                    {hourlyCost}/h and {Math.round(automationRate * 100)}% automatable
                  </p>
                  {span && (
                    <p className="mt-2 text-[11px] text-fg-faint">{span}. This is the total for the log, not a yearly figure.</p>
                  )}
                  <Sparkles size={64} className="pointer-events-none absolute -bottom-3 -right-3 text-success/10" />
                </div>
              ) : (
                <div className="card p-5 flex-1">
                  <div className="flex items-center gap-2 text-fg-muted">
                    <Clock size={15} className="text-warning" />
                    <span className="text-[11px] font-semibold uppercase tracking-wider">Work time not recorded</span>
                  </div>
                  <p className="mt-2 text-[12px] text-fg-secondary">{data ? SOURCE_TEXT[data.work_time_source] : null}</p>
                  <p className="mt-2 text-[12px] text-fg-secondary">
                    Enter the hands-on minutes one run takes to estimate what automation would save.
                  </p>
                </div>
              )}
              {ranked.length > 0 &&
                (() => {
                  const top = [...ranked].sort((a, b) => b.readiness - a.readiness)[0];
                  return (
                    <div className="card p-5">
                      <div className="flex items-center gap-2 text-fg-muted">
                        <ShieldCheck size={15} className="text-accent" />
                        <span className="text-[11px] font-semibold uppercase tracking-wider">Highest readiness</span>
                      </div>
                      <p className="mt-2 text-lg font-semibold text-fg truncate">{top.activity}</p>
                      <div className="mt-2 flex items-center gap-3">
                        <div>
                          <p className="text-[10px] text-fg-faint">Readiness score</p>
                          <p className="text-2xl font-bold tabular-nums text-accent">
                            {top.readiness.toFixed(0)}
                            <span className="text-sm font-normal text-fg-muted">/100</span>
                          </p>
                        </div>
                        <div className="border-l border-line pl-3">
                          <p className="text-[10px] text-fg-faint">Recoverable in log</p>
                          <p className="text-2xl font-bold tabular-nums text-success">
                            {top.cost != null ? money(top.cost) : '—'}
                          </p>
                        </div>
                      </div>
                    </div>
                  );
                })()}
            </div>

            <div className="card p-5 lg:col-span-2">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-fg-faint">Your assumptions</p>
              <div className="mt-4 grid grid-cols-1 gap-5 sm:grid-cols-2">
                <label className="block">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="text-fg-muted">Loaded hourly cost</span>
                    <span className="font-semibold tabular-nums text-fg">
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
                    className="mt-2 w-full accent-accent"
                  />
                </label>
                <label className="block">
                  <div className="flex items-center justify-between text-[12px]">
                    <span className="text-fg-muted">Automatable share of the work</span>
                    <span className="font-semibold tabular-nums text-fg">{Math.round(automationRate * 100)}%</span>
                  </div>
                  <input
                    type="range"
                    min={5}
                    max={100}
                    step={5}
                    value={Math.round(automationRate * 100)}
                    onChange={(e) => setAutomationRate(Number(e.target.value) / 100)}
                    className="mt-2 w-full accent-accent"
                  />
                </label>
                {anyUnmeasured && (
                  <label className="block sm:col-span-2">
                    <div className="flex items-center justify-between gap-3 text-[12px]">
                      <span className="text-fg-muted">
                        Hands-on minutes per run
                        {measuredLog ? ' (for activities the log has no work time for)' : ''}
                      </span>
                      <input
                        type="number"
                        min={0}
                        step={1}
                        placeholder="e.g. 5"
                        value={minutesInput}
                        onChange={(e) => setMinutesInput(e.target.value)}
                        className="input w-24 py-1 text-right text-[12px]"
                        aria-label="Hands-on minutes per run"
                      />
                    </div>
                  </label>
                )}
              </div>
              <ul className="mt-4 list-disc space-y-1 pl-4 text-[11px] text-fg-muted">
                {data && <li>{SOURCE_TEXT[data.work_time_source]}</li>}
                {minutesPerRun != null && (
                  <li>
                    Runs without a measured work time take {minutesPerRun} minutes of hands-on work each (your input).
                  </li>
                )}
                <li>
                  Savings = runs × work time per run × {Math.round(automationRate * 100)}% automatable × {CURRENCY}
                  {hourlyCost} per hour.
                </li>
                <li>Figures cover the whole log, not one year.</li>
              </ul>
              <div className="mt-3 flex flex-wrap gap-3">
                {TIERS.map((t) => (
                  <div key={t.key} className="flex items-center gap-1.5 text-[11px] text-fg-muted">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: t.color }} />
                    {t.label}
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Bubble chart + ranked list */}
          <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="card p-4 lg:col-span-2">
              <ChartA11y className="h-[460px] w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ScatterChart margin={{ top: 16, right: 24, bottom: 36, left: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgb(var(--c-line) / 0.5)" />
                    <XAxis
                      type="number"
                      dataKey="x"
                      name={measuredLog ? 'Work time per run' : 'Wait until the next step'}
                      scale="log"
                      domain={['auto', 'auto']}
                      tickFormatter={(v) => formatDuration(v)}
                      tick={{ fontSize: 10, fill: 'rgb(var(--c-fgm))' }}
                      stroke="rgb(var(--c-line))"
                    />
                    <YAxis
                      type="number"
                      dataKey="y"
                      name="Runs"
                      tickFormatter={(v) => formatNumber(v)}
                      tick={{ fontSize: 10, fill: 'rgb(var(--c-fgm))' }}
                      stroke="rgb(var(--c-line))"
                    />
                    <ZAxis
                      type="number"
                      dataKey="z"
                      range={[80, 2600]}
                      name={priced.length > 0 ? 'Recoverable' : 'Runs'}
                    />
                    <Tooltip
                      cursor={{ strokeDasharray: '3 3' }}
                      content={({ active, payload }) => {
                        if (!active || !payload?.length) return null;
                        const d = payload[0].payload as BubbleDatum;
                        return (
                          <div className="rounded-md border border-line bg-surface-0 px-3 py-2 text-[11px] shadow-lg">
                            <div className="font-semibold text-fg">{d.activity}</div>
                            <div className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-fg-muted">
                              <span>Recoverable</span>
                              <span className="tabular-nums text-success">{d.cost != null ? money(d.cost) : 'not priced'}</span>
                              <span>Hours saved</span>
                              <span className="tabular-nums text-fg-secondary">
                                {d.hours != null ? formatNumber(Math.round(d.hours)) : '—'}
                              </span>
                              <span>Work per run</span>
                              <span className="tabular-nums text-fg-secondary">
                                {d.workPerRun != null ? `${formatDuration(d.workPerRun)} (${d.basis})` : 'unknown'}
                              </span>
                              <span>Wait until next step</span>
                              <span className="tabular-nums text-fg-secondary">
                                {d.gap != null ? formatDuration(d.gap) : '—'}
                              </span>
                              <span>Runs</span>
                              <span className="tabular-nums text-fg-secondary">{formatNumber(d.runs)}</span>
                            </div>
                          </div>
                        );
                      }}
                    />
                    <Scatter data={bubbles} fillOpacity={0.72}>
                      {bubbles.map((b, i) => (
                        <Cell key={i} fill={TIERS[b.tierIdx].color} stroke={TIERS[b.tierIdx].color} />
                      ))}
                    </Scatter>
                  </ScatterChart>
                </ResponsiveContainer>
              </ChartA11y>
              <p className="mt-1 pl-2 text-center text-[10px] text-fg-faint">
                {measuredLog
                  ? 'X: measured work time per run (log scale)'
                  : 'X: average wait until the next step (log scale, context only, not priced)'}{' '}
                · Y: runs · bubble size: {priced.length > 0 ? '$ recoverable' : 'runs'}
              </p>
            </div>

            {/* Ranked target list */}
            <div className="card p-4 lg:col-span-1">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-fg-faint">
                {priced.length > 0 ? 'Top targets' : 'Most frequent activities'}
              </p>
              <div className="mt-3 space-y-2">
                {ranked.slice(0, 8).map((r, i) => {
                  const rBadgeColor =
                    r.readiness >= 70 ? 'text-success' : r.readiness >= 40 ? 'text-warning' : 'text-fg-faint';
                  const tierIdx = tierOf(r);
                  return (
                    <div key={r.activity} className="flex items-center gap-3">
                      <div
                        className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-[11px] font-bold text-white"
                        style={{ backgroundColor: TIERS[tierIdx].color }}
                      >
                        {i + 1}
                      </div>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-[12px] font-medium text-fg">{r.activity}</p>
                        <div className="flex items-center gap-2 text-[10px] text-fg-muted">
                          <span>
                            {formatNumber(r.runs)} runs ·{' '}
                            {r.workPerRun != null
                              ? `${formatDuration(r.workPerRun)} work each${r.basis === 'assumed' ? ' (assumed)' : ''}`
                              : 'work time unknown'}
                          </span>
                          <span className={`flex items-center gap-0.5 ${rBadgeColor}`}>
                            <ShieldCheck size={9} />
                            {r.readiness.toFixed(0)}
                          </span>
                        </div>
                      </div>
                      <span className="shrink-0 text-[12px] font-semibold tabular-nums text-success">
                        {r.cost != null ? money(r.cost) : '—'}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
