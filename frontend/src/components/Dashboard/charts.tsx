// Small chart building blocks for dashboard widgets. Colors come from the
// theme's CSS variables, so the charts follow light and dark mode without
// re-rendering. One series per chart means one accent color and no legend.

import { useId, useMemo } from 'react';
import type { ReactNode } from 'react';
import clsx from 'clsx';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { TooltipProps } from 'recharts';
import type { BucketUnit, MetricUnit, SeriesPoint } from '@/types/dashboardData';
import { formatAxis, formatMetric, timeFormatters } from './format';

export const ACCENT = 'rgb(var(--c-accent))';
const TICK = { fontSize: 11, fill: 'var(--chart-tick)' };

// ── Tooltip ──────────────────────────────────────────────────────────────────

export function ChartTooltipBox({ title, children }: { title?: string; children: ReactNode }) {
  return (
    <div
      className="rounded-lg px-3 py-2 text-[12px]"
      style={{
        background: 'var(--chart-tooltip-bg)',
        border: '1px solid var(--chart-tooltip-border)',
        color: 'var(--chart-tooltip-text)',
        boxShadow: 'var(--shadow-md)',
      }}
    >
      {title && <p className="mb-0.5 text-[11px] text-fg-muted">{title}</p>}
      {children}
    </div>
  );
}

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
  const gradientId = useId().replace(/:/g, '');
  const fmt = useMemo(() => timeFormatters(series.map((p) => p.t), bucket), [series, bucket]);
  const data = useMemo(() => series.map((p) => ({ t: p.t, value: p.value })), [series]);
  const showDots = series.length <= 24;

  const tooltip = (props: TooltipProps<number, string>) => {
    if (!props.active || !props.payload?.length) return null;
    const point = props.payload[0];
    const v = point.value as number | null;
    return (
      <ChartTooltipBox title={fmt.full(String(props.label))}>
        <span className="font-semibold text-fg">{v == null ? 'No cases' : formatMetric(v, unit)}</span>{' '}
        <span className="text-fg-muted">{label.toLowerCase()}</span>
      </ChartTooltipBox>
    );
  };

  const common = {
    data,
    margin: { top: 8, right: 12, bottom: 0, left: 0 },
  };
  const axes = (
    <>
      <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
      <XAxis
        dataKey="t"
        tickFormatter={fmt.tick}
        tick={TICK}
        tickLine={false}
        axisLine={{ stroke: 'var(--chart-grid)' }}
        minTickGap={24}
      />
      <YAxis
        tickFormatter={(v: number) => formatAxis(v, unit)}
        tick={TICK}
        tickLine={false}
        axisLine={false}
        width={44}
        allowDecimals={unit !== 'count'}
        domain={unit === 'ratio' ? [0, 'auto'] : [0, 'auto']}
      />
      <Tooltip content={tooltip} cursor={{ stroke: 'var(--chart-tick)', strokeDasharray: '3 3' }} />
    </>
  );

  return (
    <ResponsiveContainer width="100%" height="100%">
      {area ? (
        <AreaChart {...common}>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={ACCENT} stopOpacity={0.28} />
              <stop offset="100%" stopColor={ACCENT} stopOpacity={0.02} />
            </linearGradient>
          </defs>
          {axes}
          <Area
            type="linear"
            dataKey="value"
            name={label}
            stroke={ACCENT}
            strokeWidth={2}
            fill={`url(#${gradientId})`}
            dot={false}
            activeDot={{ r: 4, fill: ACCENT, stroke: 'var(--chart-tooltip-bg)', strokeWidth: 2 }}
            isAnimationActive={false}
            connectNulls={false}
          />
        </AreaChart>
      ) : (
        <LineChart {...common}>
          {axes}
          <Line
            type="linear"
            dataKey="value"
            name={label}
            stroke={ACCENT}
            strokeWidth={2}
            dot={showDots ? { r: 3, fill: ACCENT, strokeWidth: 0 } : false}
            activeDot={{ r: 4.5, fill: ACCENT, stroke: 'var(--chart-tooltip-bg)', strokeWidth: 2 }}
            isAnimationActive={false}
            connectNulls={false}
          />
        </LineChart>
      )}
    </ResponsiveContainer>
  );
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
          stroke={ACCENT}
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
          fill={ACCENT}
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
                  row.muted ? 'bg-fg-ghost/50' : 'bg-accent',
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
  const data = bins.map((b, i) => ({ i, mid: (b.start + b.end) / 2, ...b }));
  // Place a marker on the bin that contains it, as a category position.
  const markerAt = (v: number) => {
    const idx = bins.findIndex((b) => v >= b.start && v <= b.end);
    return idx >= 0 ? idx : v < (bins[0]?.start ?? 0) ? 0 : bins.length - 1;
  };
  const tooltip = (props: TooltipProps<number, string>) => {
    if (!props.active || !props.payload?.length) return null;
    const p = props.payload[0].payload as (typeof data)[number];
    return (
      <ChartTooltipBox title={`${formatEdge(p.start)} to ${formatEdge(p.end)}`}>
        <span className="font-semibold text-fg">{p.count.toLocaleString('en-US')}</span>{' '}
        <span className="text-fg-muted">{p.count === 1 ? 'case' : 'cases'}</span>
      </ChartTooltipBox>
    );
  };
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={data} margin={{ top: 18, right: 12, bottom: 0, left: 0 }} barCategoryGap={2}>
        <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
        <XAxis
          dataKey="i"
          tickFormatter={(i: number) => formatEdge(bins[i]?.start ?? 0)}
          tick={TICK}
          tickLine={false}
          axisLine={{ stroke: 'var(--chart-grid)' }}
          minTickGap={16}
        />
        <YAxis tick={TICK} tickLine={false} axisLine={false} width={36} allowDecimals={false} />
        <Tooltip content={tooltip} cursor={{ fill: 'var(--chart-grid)', opacity: 0.5 }} />
        <Bar dataKey="count" fill={ACCENT} radius={[4, 4, 0, 0]} isAnimationActive={false} />
        {markers.map((m) => (
          <ReferenceLine
            key={m.label}
            x={markerAt(m.value)}
            stroke="var(--chart-tick)"
            strokeDasharray="4 3"
            label={{ value: m.label, position: 'top', fill: 'var(--chart-tick)', fontSize: 10 }}
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}
