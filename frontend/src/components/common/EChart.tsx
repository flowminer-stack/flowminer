import { useEffect, useRef } from 'react';
// Tree-shaken ECharts: register only the chart types + components we use so the
// bundle carries a fraction of the full library (~1.1MB) instead of all of it.
import * as echarts from 'echarts/core';
import { SankeyChart, HeatmapChart, BarChart, LineChart, PieChart, ScatterChart, GaugeChart } from 'echarts/charts';
import {
  TooltipComponent,
  GridComponent,
  VisualMapComponent,
  LegendComponent,
  MarkLineComponent,
  MarkAreaComponent,
  AriaComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { EChartsOption } from 'echarts';
import { useUIStore } from '@/store';

echarts.use([
  SankeyChart,
  HeatmapChart,
  BarChart,
  LineChart,
  PieChart,
  ScatterChart,
  GaugeChart,
  TooltipComponent,
  GridComponent,
  VisualMapComponent,
  LegendComponent,
  MarkLineComponent,
  MarkAreaComponent,
  AriaComponent,
  CanvasRenderer,
]);

// Tooltip formatters return HTML: build it with safeHtml (see escapeHtml.ts).
export { escapeHtml, safeHtml } from './escapeHtml';

type EChartsInstance = ReturnType<typeof echarts.init>;

/**
 * Thin, theme-aware Apache ECharts wrapper. ECharts ships no first-party React
 * component, so this handles init / setOption / resize / dispose. Callers build
 * a theme-aware `option` (use `useChartTheme()` from components/viz/echartsViz
 * for colours resolved from the theme tokens). Charts re-create on theme flip so axis/text
 * colours stay correct.
 */
interface EChartProps {
  option: EChartsOption;
  height?: number | string;
  className?: string;
  /** notMerge for setOption — default true so option swaps replace cleanly. */
  notMerge?: boolean;
  /** Receives the chart instance after init (e.g. to bind click events). */
  onInit?: (chart: EChartsInstance) => void;
  /** Short description for screen readers. The chart is drawn on a canvas. */
  ariaLabel?: string;
}

export default function EChart({
  option,
  height = 320,
  className,
  notMerge = true,
  onInit,
  ariaLabel,
}: EChartProps) {
  const isDark = useUIStore((s) => s.theme === 'dark');
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<EChartsInstance | null>(null);
  const onInitRef = useRef(onInit);
  onInitRef.current = onInit;

  // Re-init on theme change — the simplest way to fully re-style the canvas.
  useEffect(() => {
    if (!containerRef.current) return;
    const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    onInitRef.current?.(chart);
    const ro = new ResizeObserver(() => chart.resize());
    ro.observe(containerRef.current);
    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, [isDark]);

  // Push option whenever it (or the chart, after re-init) changes.
  useEffect(() => {
    chartRef.current?.setOption(option, { notMerge });
  }, [option, notMerge, isDark]);

  return (
    <div
      ref={containerRef}
      className={className}
      style={{ width: '100%', height }}
      role={ariaLabel ? 'img' : undefined}
      aria-label={ariaLabel}
    />
  );
}
