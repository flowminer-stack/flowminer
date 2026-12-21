import { useEffect, useMemo, useState } from 'react';
import type { EChartsOption } from 'echarts';
import EChart from '@/components/common/EChart';
import { useChartTheme, useResolvedColors } from '@/components/viz/echartsViz';
import { useParams } from 'react-router-dom';
import { Activity, HeartPulse, Clock, ShieldCheck, Repeat, Gauge, TrendingUp } from 'lucide-react';
import clsx from 'clsx';
import { VizPageHeader } from '@/components/viz/vizKit';
import { HowItWorks } from '@/components/Benchmark/HowItWorks';
import { Card, CardHeader, Page, Pill, type PillTone } from '@/components/ui';
import { PageLoading, PageError } from '@/components/common/PageStates';
import CostOfQualityCard from '@/components/Scorecards/CostOfQualityCard';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { useActiveProcessFilter } from '@/store/filterStore';
import { mining } from '@/api/client';
import { overviewMetrics } from '@/api/dashboardData';
import type { ConformanceResponse, ReworkResponse, ProcessStatistics } from '@/types';
import type { LogHealthResponse } from '@/types/dashboardData';
import { formatDuration, formatNumber } from '@/utils/format';
import { describeApiError } from '@/utils/apiError';

/* ── Process health ───────────────────────────────────────────────────────
 *
 * The log's one health score, the same number the Overview and the project
 * page show (GET /overview/metrics/logs/{id}), broken into its parts with
 * their weights. Conformance and flow consistency are shown as tiles beside
 * it; they are not part of the score.
 */

type Band = 'good' | 'warn' | 'bad';
// The same cut-offs as the score's band on every page: Good 75+, Fair 50+.
function band(score0to100: number): Band {
  return score0to100 >= 75 ? 'good' : score0to100 >= 50 ? 'warn' : 'bad';
}
const SERVER_BAND: Record<'Good' | 'Fair' | 'Poor', Band> = { Good: 'good', Fair: 'warn', Poor: 'bad' };
// Fills for rings and bars. The accent marks the bad band, as a finding.
const BAND_COLOR: Record<Band, string> = {
  good: 'rgb(var(--c-success))',
  warn: 'rgb(var(--c-warning))',
  bad: 'rgb(var(--c-accent))',
};
// Text in a band's colour uses tokens that meet 4.5:1.
const BAND_TEXT: Record<Band, string> = {
  good: 'rgb(var(--c-success))',
  warn: 'rgb(var(--c-warning))',
  bad: 'rgb(var(--c-accent-h))',
};
const BAND_TONE: Record<Band, PillTone> = { good: 'success', warn: 'warning', bad: 'accent' };
const BAND_LABEL: Record<Band, string> = { good: 'Good', warn: 'Fair', bad: 'Poor' };

function Sparkline({ points, color }: { points: number[]; color: string }) {
  if (points.length < 2) return null;
  const w = 84;
  const h = 24;
  const max = Math.max(...points);
  const min = Math.min(...points);
  const span = max - min || 1;
  const d = points
    .map((p, i) => {
      const x = (i / (points.length - 1)) * w;
      const y = h - ((p - min) / span) * h;
      return `${i === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg width={w} height={h} className="overflow-visible">
      <path d={d} fill="none" stroke={color} strokeWidth={1.5} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

interface Tile {
  label: string;
  value: string;
  icon: typeof Activity;
  band?: Band;
  spark?: number[];
}

export default function ProcessHealthPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  // The chips scope conformance, rework and statistics, so the score (A-007).
  const filters = useActiveProcessFilter(eventLogId);

  const [conf, setConf] = useState<ConformanceResponse | null>(null);
  const [rework, setRework] = useState<ReworkResponse | null>(null);
  const [stats, setStats] = useState<ProcessStatistics | null>(null);
  const [health, setHealth] = useState<LogHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [retryTick, setRetryTick] = useState(0);

  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.allSettled([
      mining.getConformance(eventLogId, { filters }),
      mining.getRework(eventLogId, filters),
      mining.getStatistics(eventLogId, filters),
      overviewMetrics.log(eventLogId, filters),
    ]).then((results) => {
      if (cancelled) return;
      const [c, r, s, h] = results;
      if (c.status === 'fulfilled') setConf(c.value);
      if (r.status === 'fulfilled') setRework(r.value);
      if (s.status === 'fulfilled') setStats(s.value);
      // The score comes from one place; without it there is nothing to show.
      if (h.status === 'fulfilled') setHealth(h.value);
      else setError(describeApiError(h.reason, 'Could not load the health score for this log.').message);
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, filters, retryTick]);

  const parts = useMemo(() => health?.health_parts ?? [], [health]);
  const score = health?.health_score != null ? Math.round(health.health_score) : null;
  const flowConsistency =
    stats && stats.avg_case_duration > 0
      ? Math.round(Math.max(0, Math.min(1, stats.median_case_duration / stats.avg_case_duration)) * 100)
      : null;

  const tiles = useMemo<Tile[]>(() => {
    const throughput = (stats?.cases_over_time ?? []).map((p) => p.count);
    const t: Tile[] = [];
    if (stats) {
      t.push({ label: 'Cases', value: formatNumber(stats.total_cases), icon: Activity });
      t.push({ label: 'Avg cycle time', value: formatDuration(stats.avg_case_duration), icon: Clock });
      const lastThroughput = throughput.length ? throughput[throughput.length - 1] : 0;
      t.push({ label: 'Throughput', value: `${formatNumber(lastThroughput)}/period`, icon: TrendingUp, spark: throughput });
    }
    if (health?.sla_breach_rate != null) {
      const pct = Math.round((1 - health.sla_breach_rate) * 100);
      t.push({ label: 'On time', value: `${pct}%`, icon: Gauge, band: band(pct) });
    }
    if (health?.rework_rate != null) {
      const pct = Math.round(health.rework_rate * 100);
      t.push({ label: 'Rework', value: `${pct}%`, icon: Repeat, band: band(100 - pct) });
    } else if (rework) {
      // overall_rework_rate is already a percentage (0-100).
      const pct = Math.round(rework.overall_rework_rate);
      t.push({ label: 'Rework', value: `${pct}%`, icon: Repeat, band: band(100 - pct) });
    }
    if (conf && conf.model_source !== 'discovered_from_log') {
      const pct = Math.round(conf.fitness * 100);
      t.push({ label: 'Conformance, not in the score', value: `${pct}%`, icon: ShieldCheck, band: band(pct) });
    }
    if (flowConsistency != null) {
      t.push({ label: 'Flow consistency, not in the score', value: `${flowConsistency}%`, icon: Activity });
    }
    return t;
  }, [stats, conf, rework, health, flowConsistency]);

  const c = useChartTheme();
  const bandColors = useResolvedColors([BAND_COLOR.good, BAND_COLOR.warn, BAND_COLOR.bad]);
  const ringOption = useMemo((): EChartsOption => {
    const rings = parts.filter((p) => p.scored).map((p) => ({ name: p.label, value: Math.round(p.value * 100) }));
    const ringBand = (v: number) => bandColors[['good', 'warn', 'bad'].indexOf(band(v))];
    return {
      animation: false,
      // One gauge per ring. The first part is the innermost ring.
      series: rings.map((r, i) => ({
        type: 'gauge' as const,
        name: r.name,
        startAngle: 90,
        endAngle: -270,
        min: 0,
        max: 100,
        radius: `${100 - (rings.length - 1 - i) * 14}%`,
        pointer: { show: false },
        progress: { show: true, roundCap: true, width: 12, itemStyle: { color: ringBand(r.value) } },
        axisLine: { roundCap: true, lineStyle: { width: 12, color: [[1, c.tint]] } },
        axisTick: { show: false },
        splitLine: { show: false },
        axisLabel: { show: false },
        title: { show: false },
        detail: { show: false },
        data: [{ value: r.value, name: r.name }],
      })),
    };
  }, [parts, bandColors, c.tint]);

  if (loading) {
    return <PageLoading title="Process health" icon={HeartPulse} backTo={eventLogId ? `/process/${eventLogId}` : -1} what="process health" />;
  }
  if (error || score == null) {
    return (
      <PageError
        title="Process health"
        icon={HeartPulse}
        backTo={eventLogId ? `/process/${eventLogId}` : -1}
        message={error ?? 'This log has no signals to score yet.'}
        onRetry={() => setRetryTick((t) => t + 1)}
      />
    );
  }

  const b = health?.health_band ? SERVER_BAND[health.health_band] : band(score);
  const ringLabel = parts
    .map((p) => (p.scored ? `${p.label} ${Math.round(p.value * 100)}%` : `${p.label} not scored`))
    .join(', ');

  return (
    <Page width="narrow" gap="md">
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Process health"
        subtitle="This log's health score, the same one the Overview and the project page show, broken into its parts."
      />
      <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />

      <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3">
        {tiles.map((tile) => (
          <div key={tile.label} className="flex min-w-0 flex-col gap-1.5 rounded-xl border border-line bg-surface-2 px-4 py-3">
            <span className="text-[13px] text-fg-secondary">{tile.label}</span>
            <div className="flex items-end justify-between gap-1">
              <span
                className={clsx(
                  'text-[22px] font-semibold leading-none tracking-[-0.02em] tabular-nums',
                  tile.band ? bandText(tile.band) : 'text-fg',
                )}
              >
                {tile.value}
              </span>
              {tile.spark && <Sparkline points={tile.spark} color="rgb(var(--c-info))" />}
            </div>
          </div>
        ))}
      </div>

      <div className="flex flex-wrap items-stretch gap-3.5">
        <Card padding="md" className="flex min-w-0 flex-[1_1_280px] flex-col items-center justify-center">
          <div className="relative h-[240px] w-full">
            <EChart option={ringOption} height={240} ariaLabel={`Health score ${score} out of 100. ${ringLabel}.`} />
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1">
              <span className="text-[44px] font-semibold leading-none tracking-[-0.03em] tabular-nums" style={{ color: BAND_TEXT[b] }}>
                {score}
              </span>
              <span className="text-[13px] text-fg-muted">/ 100</span>
              <Pill tone={BAND_TONE[b]}>{BAND_LABEL[b]}</Pill>
            </div>
          </div>
          <p className="m-0 mt-2 text-center text-[12px] text-fg-muted">Each ring is one scored part of the score.</p>
          {health?.health_note && <p className="m-0 mt-1 text-center text-[12px] text-fg-muted">{health.health_note}</p>}
        </Card>

        <Card aria-labelledby="health-dim-h" className="flex-[2_1_440px]">
          <CardHeader
            id="health-dim-h"
            title="What makes up the score"
            subtitle={health?.sla_label ? `${health.sla_label}.` : 'Each part counts for its weight.'}
          />
          <div className="space-y-4 px-5 py-4">
            {parts.map((p) => {
              const pct = p.scored ? Math.round(p.value * 100) : null;
              const db = pct == null ? null : band(pct);
              return (
                <div key={p.key}>
                  <div className="flex items-center justify-between text-[13px]">
                    <span className="font-medium text-fg">{p.label}</span>
                    {pct == null ? (
                      <span className="text-fg-muted">Not scored</span>
                    ) : (
                      <span className="font-mono font-semibold" style={{ color: BAND_TEXT[db as Band] }}>
                        {pct}%
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-tint">
                    {pct != null && (
                      <div className="h-full rounded-full" style={{ width: `${pct}%`, backgroundColor: BAND_COLOR[db as Band] }} />
                    )}
                  </div>
                  <p className="m-0 mt-1 text-[12px] text-fg-muted">
                    Weight <span className="font-mono">{Math.round(p.weight * 100)}%</span>
                    {'. '}
                    {p.note ?? PART_HELP[p.key]}
                  </p>
                </div>
              );
            })}
            {health?.health_formula && (
              <p className="m-0 border-t border-line-divider pt-3 text-[12px] text-fg-muted">
                <span className="font-medium text-fg-secondary">Formula.</span> {health.health_formula}.
              </p>
            )}
          </div>
        </Card>
      </div>

      {eventLogId && (
        <div className="flex flex-col gap-2">
          <FilterScopeNotice eventLogId={eventLogId} subject="The cost of quality card" className="mt-0" />
          <CostOfQualityCard eventLogId={eventLogId} />
        </div>
      )}

      <HowItWorks
        lead="The score blends three parts. Each counts for its weight, and higher is healthier."
        steps={[
          'Read the score and its label. 75 and up is Good, 50 and up is Fair. A log is only Poor with enough cases and a clear miss.',
          'Look at the parts to see which one pulls the score down.',
          'Open that analysis, such as conformance or rework, to act on it.',
        ]}
      />
    </Page>
  );
}

const PART_HELP: Record<string, string> = {
  sla: "Share of cases that finish within the log's target, not counting time between visits.",
  rework: 'Share of cases with no step done again, leaving out steps repeated by design and moves between units.',
  trend: 'Cases finished in the latest period against the one before.',
};
function bandText(b: Band): string {
  return b === 'good' ? 'text-success' : b === 'warn' ? 'text-warning' : 'text-accent-strong';
}
