// Small chart building blocks for dashboard widgets. Time series and the
// histogram draw with the shared EChart wrapper and useChartTheme, so they
// follow light and dark mode. One series per chart means one colour and no
// legend. Tooltips build HTML with safeHtml (see common/escapeHtml.ts).

import { useMemo } from 'react';
import clsx from 'clsx';
import EChart, { safeHtml } from '@/components/common/EChart';
import { baseChartOption, chartAxis, useChartTheme } from '@/components/viz/echartsViz';
import type { ChartTheme } from '@/components/viz/echartsViz';
import type { BucketUnit, MetricUnit, SeriesPoint } from '@/types/dashboardData';
import { formatAxis, formatMetric, timeFormatters } from './format';
import { plural } from '@/utils/format';

/** The one series colour on dashboard charts. The accent is kept for findings. */
export const SERIES = 'rgb(var(--c-info))';

/** "rgb(r, g, b)" from the chart theme with an alpha, for canvas gradients. */
function withAlpha(color: string, alpha: number): string {
  const m = color.match(/\d+(\.\d+)?/g);
  if (!m || m.length < 3) return color;
  return `rgba(${m[0]}, ${m[1]}, ${m[2]}, ${alpha})`;
}

type TipParam = { name?: string; value?: unknown; dataIndex?: number };

// ── Time series ──────────────────────────────────────────────────────────────

export function TimeSeriesChart({
  series,
  unit,
  bucket,
  label,
  area = false,
}: {
  series: SeriesPoint[];
  unit: MetricUnit;
  bucket: BucketUnit;
  label: string;
  area?: boolean;
}) {
  const c: ChartTheme = useChartTheme();
  const fmt = useMemo(() => timeFormatters(series.map((p) => p.t), bucket), [series, bucket]);
  const showDots = series.length <= 24;
  const color = c.info;

  const option = useMemo(
    () => ({
      ...baseChartOption(c),
      animation: false,
      grid: { top: 8, right: 12, bottom: 0, left: 0, containLabel: true },
      tooltip: {
        ...baseChartOption(c).tooltip,
        trigger: 'axis' as const,
        axisPointer: { type: 'line' as const, lineStyle: { color: c.tick, type: 'dashed' as const } },
        formatter: (raw: unknown) => {
          const p = (Array.isArray(raw) ? raw[0] : raw) as TipParam;
          const v = p.value as number | null | undefined;
          return safeHtml`<div style="font-size:11px;opacity:0.7;margin-bottom:2px">${fmt.full(String(p.name))}</div><b>${
            v == null ? 'No cases' : formatMetric(v, unit)
          }</b> <span style="opacity:0.7">${label.toLowerCase()}</span>`;
        },
      },
      xAxis: {
        type: 'category' as const,
        data: series.map((p) => p.t),
        boundaryGap: false,
        ...chartAxis(c),
        axisLine: { lineStyle: { color: c.grid } },
        splitLine: { show: false },
        axisLabel: { color: c.tick, fontSize: 11, hideOverlap: true, formatter: (t: string) => fmt.tick(t) },
      },
      yAxis: {
        type: 'value' as const,
        min: 0,
        minInterval: unit === 'count' ? 1 : undefined,
        ...chartAxis(c),
        axisLine: { show: false },
        axisLabel: { color: c.tick, fontSize: 11, formatter: (v: number) => formatAxis(v, unit) },
      },
      series: [
        {
          type: 'line' as const,
          name: label,
          data: series.map((p) => p.value),
          connectNulls: false,
          symbol: 'circle',
          symbolSize: showDots && !area ? 6 : 8,
          showSymbol: showDots && !area,
          lineStyle: { width: 2, color },
          itemStyle: { color, borderColor: c.surface, borderWidth: 0 },
          emphasis: { itemStyle: { color, borderColor: c.surface, borderWidth: 2 } },
          areaStyle: area
            ? {
                color: {
                  type: 'linear' as const,
                  x: 0,
                  y: 0,
                  x2: 0,
                  y2: 1,
                  colorStops: [
                    { offset: 0, color: withAlpha(color, 0.28) },
                    { offset: 1, color: withAlpha(color, 0.02) },
                  ],
                },
              }
            : undefined,
        },
      ],
    }),
    [c, series, unit, label, fmt, showDots, area, color],
  );

  const first = series[0]?.t;
  const last = series[series.length - 1]?.t;
  const ariaLabel = `${area ? 'Area' : 'Line'} chart of ${label.toLowerCase()}${
    first && last ? `, ${fmt.tick(first)} to ${fmt.tick(last)}` : ''
  }`;

  return <EChart option={option} height="100%" ariaLabel={ariaLabel} />;
}

// ── Sparkline ────────────────────────────────────────────────────────────────

export function Sparkline({
  points,
  className,
  ariaLabel,
}: {
  points: SeriesPoint[];
  className?: string;
  ariaLabel?: string;
}) {
  const values = points.map((p) => p.value);
  const finite = values.filter((v): v is number => v != null && Number.isFinite(v));
  // A line through fewer than four values is a stroke, not a trend (U-038).
  if (finite.length < 4) return null;
  const min = Math.min(...finite);
  const max = Math.max(...finite);
  const range = max - min || 1;
  const W = 100;
  const H = 28;
  const step = values.length > 1 ? W / (values.length - 1) : W;
  // Join the values on either side of an empty bucket into one line, so a
  // small log with a few empty buckets does not break into fragments.
  const segments: string[] = [];
  const line: string[] = [];
  values.forEach((v, i) => {
    if (v == null || !Number.isFinite(v)) return;
    const x = i * step;
    const y = H - 2 - ((v - min) / range) * (H - 4);
    line.push(`${x.toFixed(2)},${y.toFixed(2)}`);
  });
  segments.push(line.join(' '));
  const lastIdx = values.length - 1 - [...values].reverse().findIndex((v) => v != null);
  const last = values[lastIdx];
  const lastY = last == null ? null : H - 2 - ((last - min) / range) * (H - 4);

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="none"
      className={clsx('block w-full overflow-visible', className)}
      role="img"
      aria-label={ariaLabel}
    >
      {segments.map((seg, i) => (
        <polyline
          key={i}
          points={seg}
          fill="none"
          stroke={SERIES}
          strokeWidth={1.5}
          strokeLinejoin="round"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
      ))}
      {lastY != null && (
        <circle
          cx={lastIdx * step}
          cy={lastY}
          r={2.5}
          fill={SERIES}
          vectorEffect="non-scaling-stroke"
        />
      )}
    </svg>
  );
}

// ── Horizontal bar list ──────────────────────────────────────────────────────

export interface BarRow {
  key: string;
  label: string;
  value: number;
  /** Text after the bar. Defaults to the formatted value. */
  valueText?: string;
  /** Tooltip text for the whole row. */
  title?: string;
  muted?: boolean;
}

/**
 * Horizontal bars as HTML so long activity names get the full width, truncate
 * cleanly and show in full on hover. Rows are buttons when `onSelect` is set.
 */
export function BarList({
  rows,
  onSelect,
  selectHint,
}: {
  rows: BarRow[];
  onSelect?: (row: BarRow) => void;
  selectHint?: string;
}) {
  const max = Math.max(...rows.map((r) => r.value), 0) || 1;
  return (
    <ul className="flex flex-col gap-1">
      {rows.map((row) => {
        const pct = Math.max((row.value / max) * 100, row.value > 0 ? 1.5 : 0);
        const inner = (
          <>
            <span
              className={clsx(
                'min-w-0 truncate text-left text-[12px]',
                row.muted ? 'text-fg-muted' : 'text-fg-secondary',
              )}
            >
              {row.label}
            </span>
            <span className="relative h-3.5 min-w-0 rounded-sm" aria-hidden="true">
              <span
                className={clsx(
                  'absolute inset-y-0 left-0 rounded-r',
                  row.muted ? 'bg-fg-ghost/50' : 'bg-info',
                )}
                style={{ width: `${pct}%` }}
              />
            </span>
            <span className="text-right text-[11px] font-medium tabular-nums text-fg-muted">
              {row.valueText ?? row.value.toLocaleString('en-US')}
            </span>
          </>
        );
        const cls =
          'grid w-full grid-cols-[minmax(0,2fr)_minmax(0,3fr)_auto] items-center gap-2.5 rounded-md px-1.5 py-1';
        const tip = row.title ?? `${row.label}: ${row.valueText ?? row.value.toLocaleString('en-US')}`;
        return (
          <li key={row.key}>
            {onSelect && !row.muted ? (
              <button
                type="button"
                onClick={() => onSelect(row)}
                className={clsx(cls, 'transition-colors hover:bg-tint focus-visible:bg-tint focus-visible:outline-none')}
                title={selectHint ? `${tip}\n${selectHint}` : tip}
              >
                {inner}
              </button>
            ) : (
              <div className={cls} title={tip}>
                {inner}
              </div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

// ── Histogram ────────────────────────────────────────────────────────────────

export function Histogram({
  bins,
  markers,
  formatEdge,
}: {
  bins: Array<{ start: number; end: number; count: number }>;
  markers: Array<{ value: number; label: string }>;
  formatEdge: (v: number) => string;
}) {
  const c: ChartTheme = useChartTheme();
  // Place a marker on the bin that contains it, as a category position.
  const markerAt = (v: number) => {
    const idx = bins.findIndex((b) => v >= b.start && v <= b.end);
    return idx >= 0 ? idx : v < (bins[0]?.start ?? 0) ? 0 : bins.length - 1;
  };

  const option = useMemo(
    () => ({
      ...baseChartOption(c),
      animation: false,
      grid: { top: 22, right: 12, bottom: 0, left: 0, containLabel: true },
      tooltip: {
        ...baseChartOption(c).tooltip,
        trigger: 'axis' as const,
        axisPointer: { type: 'shadow' as const, shadowStyle: { color: c.grid, opacity: 0.5 } },
        formatter: (raw: unknown) => {
          const p = (Array.isArray(raw) ? raw[0] : raw) as TipParam;
          const b = bins[p.dataIndex ?? 0];
          const n = b?.count ?? 0;
          return safeHtml`<div style="font-size:11px;opacity:0.7;margin-bottom:2px">${formatEdge(b?.start ?? 0)} to ${formatEdge(
            b?.end ?? 0,
          )}</div><b>${n.toLocaleString('en-US')}</b> <span style="opacity:0.7">${n === 1 ? 'case' : 'cases'}</span>`;
        },
      },
      xAxis: {
        type: 'category' as const,
        data: bins.map((_, i) => String(i)),
        ...chartAxis(c),
        axisLine: { lineStyle: { color: c.grid } },
        splitLine: { show: false },
        axisLabel: {
          color: c.tick,
          fontSize: 11,
          hideOverlap: true,
          formatter: (i: string) => formatEdge(bins[Number(i)]?.start ?? 0),
        },
      },
      yAxis: {
        type: 'value' as const,
        minInterval: 1,
        ...chartAxis(c),
        axisLine: { show: false },
      },
      series: [
        {
          type: 'bar' as const,
          data: bins.map((b) => b.count),
          barCategoryGap: '8%',
          itemStyle: { color: c.info, borderRadius: [4, 4, 0, 0] },
          markLine: {
            silent: true,
            symbol: 'none',
            lineStyle: { color: c.tick, type: 'dashed' as const, width: 1 },
            label: { position: 'end' as const, color: c.tick, fontSize: 10, formatter: '{b}' },
            data: markers.map((m) => ({ name: m.label, xAxis: markerAt(m.value) })),
          },
        },
      ],
    }),
    // markerAt closes over bins only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [c, bins, markers, formatEdge],
  );

  const total = bins.reduce((s, b) => s + b.count, 0);
  return (
    <EChart
      option={option}
      height="100%"
      ariaLabel={`Histogram of case durations, ${plural(total, 'case')} in ${bins.length} bins`}
    />
  );
}
