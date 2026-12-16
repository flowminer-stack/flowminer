import { useMemo } from 'react';
import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import type { EChartsOption } from 'echarts';
import EChart, { safeHtml } from '@/components/common/EChart';
import { useResolvedColors } from '@/components/viz/echartsViz';

// The shared wrapper registers bar, sankey and heatmap. KPI and initiative
// trends are lines. echarts.use is global and idempotent.
echarts.use([LineChart]);

export interface TrendPoint {
  at: string;
  value: number;
}

/**
 * Read a stored measurement history. KPIs keep it in `filters.history` and
 * initiatives in `scope.history`, as [{ at, value }] oldest first. Anything
 * else in there is ignored.
 */
export function readHistory(bag: Record<string, unknown> | null | undefined): TrendPoint[] {
  const raw = bag?.history;
  if (!Array.isArray(raw)) return [];
  const out: TrendPoint[] = [];
  for (const p of raw) {
    if (p && typeof p === 'object') {
      const { at, value } = p as { at?: unknown; value?: unknown };
      if (typeof at === 'string' && typeof value === 'number' && Number.isFinite(value)) out.push({ at, value });
    }
  }
  return out.sort((a, b) => a.at.localeCompare(b.at));
}

/** "2026-11-03" or "2026-11-03 10:00:00+00:00" as "Nov 3". */
function shortDate(iso: string): string {
  const d = new Date(iso.replace(' ', 'T'));
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
}

/**
 * A line of measured values with an optional dashed target. `compact` is the
 * sparkline on a KPI card: no axes, no grid, a dot on the last value.
 */
export function TrendChart({
  points,
  target,
  baseline,
  format,
  height = 160,
  compact = false,
  tone = 'ink',
  label,
}: {
  points: TrendPoint[];
  target?: number | null;
  baseline?: number | null;
  /** Formats a value for the axis and the tooltip. */
  format: (v: number) => string;
  height?: number;
  compact?: boolean;
  /** Line colour: ink for a neutral measure, accent when the value is off target. */
  tone?: 'ink' | 'accent' | 'success';
  /** Accessible description of the chart. */
  label: string;
}) {
  const [ink, accent, success, faint, tick, grid, text, surface, border] = useResolvedColors([
    'rgb(var(--c-fg))',
    'rgb(var(--c-accent))',
    'rgb(var(--c-success))',
    'rgb(var(--c-fgf))',
    'rgb(var(--c-fgm))',
    'rgb(var(--c-divider))',
    'rgb(var(--c-fg2))',
    'rgb(var(--c-s2))',
    'rgb(var(--c-line))',
  ]);
  const line = tone === 'accent' ? accent : tone === 'success' ? success : ink;

  const option = useMemo<EChartsOption>(() => {
    const dates = points.map((p) => shortDate(p.at));
    const values = points.map((p) => p.value);
    const refLine = (v: number, name: string, dashed: boolean) => ({
      name,
      type: 'line' as const,
      data: points.map(() => v),
      symbol: 'none',
      silent: true,
      lineStyle: { color: faint, width: 1, type: dashed ? ('dashed' as const) : ('dotted' as const) },
      z: 1,
    });
    const series: EChartsOption['series'] = [
      {
        name: 'Measured',
        type: 'line',
        data: values,
        smooth: false,
        symbol: 'circle',
        symbolSize: (_v: unknown, p: { dataIndex: number }) => (compact ? (p.dataIndex === values.length - 1 ? 6 : 0) : 5),
        showSymbol: true,
        lineStyle: { color: line, width: compact ? 1.75 : 2 },
        itemStyle: { color: line, borderColor: surface, borderWidth: compact ? 1.5 : 1 },
        areaStyle: compact ? undefined : { color: line, opacity: 0.06 },
        z: 3,
      },
    ];
    if (target != null) series.push(refLine(target, 'Target', true));
    if (baseline != null && !compact) series.push(refLine(baseline, 'Baseline', false));

    // Keep the target in view even when every value sits far from it.
    const all = [...values, ...(target != null ? [target] : []), ...(baseline != null && !compact ? [baseline] : [])];
    const lo = Math.min(...all);
    const hi = Math.max(...all);
    const pad = (hi - lo || Math.abs(hi) || 1) * 0.12;

    return {
      animation: false,
      grid: compact
        ? { left: 2, right: 6, top: 6, bottom: 4 }
        : { left: 8, right: 12, top: 14, bottom: 4, containLabel: true },
      xAxis: {
        type: 'category',
        data: dates,
        boundaryGap: false,
        show: !compact,
        axisLine: { lineStyle: { color: grid } },
        axisTick: { show: false },
        axisLabel: { color: tick, fontSize: 11, hideOverlap: true },
      },
      yAxis: {
        type: 'value',
        show: !compact,
        min: lo - pad,
        max: hi + pad,
        splitNumber: 3,
        splitLine: { lineStyle: { color: grid } },
        axisLabel: { color: tick, fontSize: 11, formatter: (v: number) => format(v) },
      },
      tooltip: compact
        ? undefined
        : {
            trigger: 'axis',
            backgroundColor: surface,
            borderColor: border,
            borderWidth: 1,
            textStyle: { color: text, fontSize: 12 },
            formatter: (params: unknown) => {
              const arr = params as Array<{ dataIndex: number }>;
              const i = arr?.[0]?.dataIndex ?? 0;
              const p = points[i];
              if (!p) return '';
              return safeHtml`${shortDate(p.at)}<br/><b>${format(p.value)}</b>`;
            },
          },
      series,
    };
  }, [points, target, baseline, format, compact, line, faint, tick, grid, text, surface, border]);

  return (
    <div role="img" aria-label={label}>
      <EChart option={option} height={height} />
    </div>
  );
}
