import { useMemo } from 'react';
import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import type { EChartsOption } from 'echarts';
import EChart, { safeHtml } from '@/components/common/EChart';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { vizColor } from '@/components/viz/vizKit';

// The shared EChart wrapper registers bars only. The OCPM temporal summary
// also draws a line. echarts.use is global and idempotent.
echarts.use([LineChart]);

export interface OcpmSeries {
  name: string;
  values: number[];
  /** CSS colour, tokens allowed. Resolved for the canvas. */
  color: string;
}

/**
 * Small bar or line chart for the OCPM panels, on the shared EChart wrapper
 * with theme token colours. `horizontal` puts categories on the y axis.
 * Several series stack.
 */
export default function OcpmChart({
  categories,
  series,
  kind = 'bar',
  horizontal = false,
  height = 180,
  format = (v: number) => v.toLocaleString(),
  label = (c: string) => c,
  axisLabel,
}: {
  categories: string[];
  series: OcpmSeries[];
  kind?: 'bar' | 'line';
  horizontal?: boolean;
  height?: number;
  format?: (v: number) => string;
  /** Tooltip title for a category. */
  label?: (category: string) => string;
  /** Short tick text for a category. */
  axisLabel?: (category: string) => string;
}) {
  const colors = useResolvedColors(series.map((s) => s.color));
  const [tick, grid, tipBg, tipBorder, tipText] = useResolvedColors([
    vizColor.fgMuted,
    vizColor.divider,
    vizColor.surface,
    vizColor.line,
    vizColor.fgSecondary,
  ]);

  const option = useMemo<EChartsOption>(() => {
    const catAxis = {
      type: 'category' as const,
      data: categories,
      inverse: horizontal,
      axisTick: { show: false },
      axisLine: { lineStyle: { color: grid } },
      axisLabel: {
        color: tick,
        fontSize: 11,
        formatter: (v: string) => (axisLabel ? axisLabel(v) : v),
      },
    };
    const valAxis = {
      type: 'value' as const,
      splitLine: { lineStyle: { color: grid } },
      // Long duration ticks collide on a phone; ECharts drops the ones that overlap.
      axisLabel: { color: tick, fontSize: 11, hideOverlap: true, formatter: (v: number) => format(v) },
    };
    return {
      animation: false,
      grid: { left: 8, right: 16, top: 12, bottom: 8, containLabel: true },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: kind === 'line' ? 'line' : 'shadow' },
        backgroundColor: tipBg,
        borderColor: tipBorder,
        textStyle: { color: tipText, fontSize: 12 },
        formatter: (params: unknown) => {
          const ps = (Array.isArray(params) ? params : [params]) as Array<{
            name: string;
            seriesName: string;
            value: number;
          }>;
          // At most four series, spelled out so every row stays escaped.
          const [a, b, c, d] = ps;
          const row = (p: (typeof ps)[number]) => `${p.seriesName}: ${format(Number(p.value))}`;
          return [
            safeHtml`<b>${label(a?.name ?? '')}</b>`,
            a ? safeHtml`<br/>${row(a)}` : '',
            b ? safeHtml`<br/>${row(b)}` : '',
            c ? safeHtml`<br/>${row(c)}` : '',
            d ? safeHtml`<br/>${row(d)}` : '',
          ].join('');
        },
      },
      xAxis: horizontal ? valAxis : catAxis,
      yAxis: horizontal ? catAxis : valAxis,
      series: series.map((s, i) => ({
        type: kind,
        name: s.name,
        data: s.values,
        stack: series.length > 1 ? 'all' : undefined,
        itemStyle: { color: colors[i] },
        lineStyle: { color: colors[i], width: 1.5 },
        showSymbol: false,
        barMaxWidth: 28,
      })),
    } as EChartsOption;
  }, [categories, series, kind, horizontal, colors, tick, grid, tipBg, tipBorder, tipText, format, label, axisLabel]);

  return <EChart option={option} height={height} />;
}
