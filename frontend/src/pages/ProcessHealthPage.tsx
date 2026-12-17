import { useEffect, useMemo, useState } from 'react';
import type { EChartsOption } from 'echarts';
import EChart from '@/components/common/EChart';
import { useChartTheme, useResolvedColors } from '@/components/viz/echartsViz';
import { Link, useParams } from 'react-router-dom';
import { Activity, HeartPulse, Clock, ShieldCheck, Repeat, Gauge, TrendingUp } from 'lucide-react';
import clsx from 'clsx';
import { VizPageHeader } from '@/components/viz/vizKit';
import { HowItWorks } from '@/components/Benchmark/HowItWorks';
import { Card, CardHeader, Page, Pill, type PillTone } from '@/components/ui';
import { PageLoading, PageError } from '@/components/common/PageStates';
import CostOfQualityCard from '@/components/Scorecards/CostOfQualityCard';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { useActiveProcessFilter } from '@/store/filterStore';
import { conformanceMethodLabel } from '@/components/Conformance/AlignmentPanel';
import { mining } from '@/api/client';
import type { ConformanceResponse, ReworkResponse, ProcessStatistics } from '@/types';
import { formatDuration, formatNumber } from '@/utils/format';
import { describeApiError } from '@/utils/apiError';

/* ── Process Health Score Ring + KPI Command Bar ──────────────────────────
 *
 * One number a CEO grasps in three seconds. A composite 0-100 health score
 * (weighted conformance + SLA + flow consistency + rework) rendered as a
 * multi-ring radial gauge, above a command bar of KPI tiles that go amber/
 * red when a dimension slips. Every input is an existing endpoint; the score
 * is a pure frontend roll-up. A dimension whose endpoint fails is dropped
 * and its weight redistributed.
 */

type Band = 'good' | 'warn' | 'bad';
function band(score0to100: number): Band {
  return score0to100 >= 80 ? 'good' : score0to100 >= 60 ? 'warn' : 'bad';
}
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
const BAND_LABEL: Record<Band, string> = { good: 'Healthy', warn: 'Needs attention', bad: 'At risk' };

interface Dimension {
  key: string;
  label: string;
  weight: number;
  value: number | null; // 0..1, higher = healthier; null = unavailable
  /** How the value was measured, shown under the bar. */
  detail?: string;
}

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
    ]).then((results) => {
      if (cancelled) return;
      const [c, r, s] = results;
      if (c.status === 'fulfilled') setConf(c.value);
      if (r.status === 'fulfilled') setRework(r.value);
      if (s.status === 'fulfilled') setStats(s.value);
      // Only a hard error if EVERYTHING failed.
      if (results.every((x) => x.status === 'rejected')) {
        const failed = results.find((x): x is PromiseRejectedResult => x.status === 'rejected');
        setError(describeApiError(failed?.reason, 'Could not load any health signals for this log.').message);
      }
      setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, filters, retryTick]);

  const dimensions = useMemo<Dimension[]>(() => {
    const flowConsistency =
      stats && stats.avg_case_duration > 0
        ? Math.max(0, Math.min(1, stats.median_case_duration / stats.avg_case_duration))
        : null;
    return [
      // A model mined from the same log fits it by construction, so its
      // fitness is left out of the score rather than counted as health.
      conf?.model_source === 'discovered_from_log'
        ? {
            key: 'conformance',
            label: 'Conformance',
            weight: 0.3,
            value: null,
            detail: 'left out, since there is no reference model and a model found in the log always fits it',
          }
        : {
            key: 'conformance',
            label: 'Conformance',
            weight: 0.3,
            value: conf ? clamp01(conf.fitness) : null,
            detail: conf
              ? `fitness by ${conformanceMethodLabel(conf.method)} against ${
                  conf.model_name ? `"${conf.model_name}"` : 'the stored reference model'
                }`
              : undefined,
          },
      { key: 'sla', label: 'SLA adherence', weight: 0.3, value: stats?.sla_compliance != null ? clamp01(stats.sla_compliance) : null },
      { key: 'flow', label: 'Flow consistency', weight: 0.2, value: flowConsistency },
      // overall_rework_rate is a PERCENTAGE (0-100) from the backend.
      { key: 'rework', label: 'Rework-free', weight: 0.2, value: rework ? clamp01(1 - rework.overall_rework_rate / 100) : null },
    ];
  }, [conf, rework, stats]);

  const score = useMemo(() => {
    const avail = dimensions.filter((d) => d.value != null);
    if (avail.length === 0) return null;
    const wsum = avail.reduce((s, d) => s + d.weight, 0);
    const val = avail.reduce((s, d) => s + d.weight * (d.value as number), 0) / wsum;
    return Math.round(val * 100);
  }, [dimensions]);

  const tiles = useMemo<Tile[]>(() => {
    const throughput = (stats?.cases_over_time ?? []).map((p) => p.count);
    const t: Tile[] = [];
    if (stats) {
      t.push({ label: 'Cases', value: formatNumber(stats.total_cases), icon: Activity });
      t.push({ label: 'Avg cycle time', value: formatDuration(stats.avg_case_duration), icon: Clock });
      const lastThroughput = throughput.length ? throughput[throughput.length - 1] : 0;
      t.push({ label: 'Throughput', value: `${formatNumber(lastThroughput)}/period`, icon: TrendingUp, spark: throughput });
    }
    if (conf && conf.model_source !== 'discovered_from_log') {
      const pct = Math.round(conf.fitness * 100);
      t.push({ label: 'Conformance', value: `${pct}%`, icon: ShieldCheck, band: band(pct) });
    }
    if (stats?.sla_compliance != null) {
      const pct = Math.round(stats.sla_compliance * 100);
      t.push({ label: 'SLA', value: `${pct}%`, icon: Gauge, band: band(pct) });
    }
    if (rework) {
      // overall_rework_rate is already a percentage (0-100).
      const pct = Math.round(rework.overall_rework_rate);
      t.push({ label: 'Rework', value: `${pct}%`, icon: Repeat, band: band(100 - pct) });
    }
    return t;
  }, [stats, conf, rework]);

  const c = useChartTheme();
  const bandColors = useResolvedColors([BAND_COLOR.good, BAND_COLOR.warn, BAND_COLOR.bad]);
  const ringOption = useMemo((): EChartsOption => {
    const rings = dimensions
      .filter((d) => d.value != null)
      .map((d) => ({ name: d.label, value: Math.round((d.value as number) * 100) }));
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
  }, [dimensions, bandColors, c.tint]);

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

  const b = band(score);
  const ringLabel = dimensions
    .filter((d) => d.value != null)
    .map((d) => `${d.label} ${Math.round((d.value as number) * 100)}%`)
    .join(', ');

  return (
    <Page width="narrow" gap="md">
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Process health"
        subtitle="One score from 0 to 100 for how well this process runs, built from conformance, SLA, flow and rework."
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
          <p className="m-0 mt-2 text-center text-[12px] text-fg-muted">Each ring is one part of the score.</p>
        </Card>

        <Card aria-labelledby="health-dim-h" className="flex-[2_1_440px]">
          <CardHeader id="health-dim-h" title="What makes up the score" subtitle="A part that can't be measured drops out and the others share its weight." />
          <div className="space-y-4 px-5 py-4">
            {dimensions.map((d) => {
              const pct = d.value == null ? null : Math.round(d.value * 100);
              const db = pct == null ? null : band(pct);
              return (
                <div key={d.key}>
                  <div className="flex items-center justify-between text-[13px]">
                    <span className="font-medium text-fg">{d.label}</span>
                    {pct == null ? (
                      <span className="text-fg-muted">not scored</span>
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
                    Weight <span className="font-mono">{Math.round(d.weight * 100)}%</span>
                    {d.detail && <>. {d.detail.charAt(0).toUpperCase() + d.detail.slice(1)}</>}
                    {d.key === 'conformance' && d.value != null && eventLogId && conf?.method !== 'alignment' && (
                      <>
                        {'. '}
                        <Link to={`/conformance/${eventLogId}`} className="text-fg underline-offset-2 hover:underline">
                          Run the exact alignment check
                        </Link>
                      </>
                    )}
                  </p>
                </div>
              );
            })}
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
        lead="The score blends four signals. Each counts for its weight, and higher is healthier."
        steps={[
          'Read the score and its label. 80 and up is healthy, under 60 is at risk.',
          'Look at the parts to see which one pulls the score down.',
          'Open that analysis, such as conformance or rework, to act on it.',
        ]}
      />
    </Page>
  );
}

function clamp01(n: number): number {
  return Math.max(0, Math.min(1, n));
}
function bandText(b: Band): string {
  return b === 'good' ? 'text-success' : b === 'warn' ? 'text-warning' : 'text-accent-strong';
}
