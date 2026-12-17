import { useMemo } from 'react';
import * as echarts from 'echarts/core';
import { ScatterChart } from 'echarts/charts';
import { DataZoomInsideComponent, DataZoomSliderComponent } from 'echarts/components';
import { useUIStore } from '@/store';

// The shared EChart wrapper registers only the chart types other pages use.
// The case timelines page also draws a scatter of every event, so register
// that here. echarts.use is global and idempotent.
echarts.use([ScatterChart, DataZoomInsideComponent, DataZoomSliderComponent]);

let probe: CanvasRenderingContext2D | null = null;

/**
 * Turn a CSS colour that may use variables or color-mix into "rgb(r, g, b)",
 * for the canvas, which can't read CSS variables. Draws one pixel with the
 * computed colour and reads it back.
 */
function resolveColor(css: string): string {
  if (typeof document === 'undefined') return css;
  const el = document.createElement('span');
  el.style.color = css;
  el.style.display = 'none';
  document.body.appendChild(el);
  const computed = getComputedStyle(el).color;
  el.remove();
  if (!probe) {
    const canvas = document.createElement('canvas');
    canvas.width = 1;
    canvas.height = 1;
    probe = canvas.getContext('2d', { willReadFrequently: true });
  }
  if (!probe) return computed;
  probe.clearRect(0, 0, 1, 1);
  probe.fillStyle = computed;
  probe.fillRect(0, 0, 1, 1);
  const [r, g, b, a] = probe.getImageData(0, 0, 1, 1).data;
  return a === 255 ? `rgb(${r}, ${g}, ${b})` : `rgba(${r}, ${g}, ${b}, ${(a / 255).toFixed(2)})`;
}

/** The given CSS colours resolved for the current theme. */
export function useResolvedColors(colors: string[]): string[] {
  const theme = useUIStore((s) => s.theme);
  const key = colors.join('|');
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => colors.map(resolveColor), [key, theme]);
}

const tok = (name: string, alpha?: number) =>
  alpha === undefined ? `rgb(var(${name}))` : `rgb(var(${name}) / ${alpha})`;

/**
 * Categorical series colours from the theme tokens, for charts with several
 * series or slices. The accent is left out: it marks findings. Past the end,
 * cycle with seriesColor(i).
 */
export const SERIES_COLORS = [
  tok('--c-info'),
  tok('--c-success'),
  tok('--c-warning'),
  `color-mix(in srgb, ${tok('--c-info')} 50%, ${tok('--c-danger')})`,
  tok('--c-fgm'),
  `color-mix(in srgb, ${tok('--c-info')} 45%, ${tok('--c-success')})`,
  `color-mix(in srgb, ${tok('--c-warning')} 55%, ${tok('--c-danger')})`,
  `color-mix(in srgb, ${tok('--c-info')} 55%, ${tok('--c-s2')})`,
  `color-mix(in srgb, ${tok('--c-success')} 55%, ${tok('--c-s2')})`,
  `color-mix(in srgb, ${tok('--c-warning')} 50%, ${tok('--c-s2')})`,
  `color-mix(in srgb, ${tok('--c-danger')} 45%, ${tok('--c-s2')})`,
  tok('--c-fg'),
];

/** SERIES_COLORS[i], wrapping round. */
export function seriesColor(i: number): string {
  return SERIES_COLORS[((i % SERIES_COLORS.length) + SERIES_COLORS.length) % SERIES_COLORS.length];
}

const THEME_KEYS = {
  text: tok('--c-fg'),
  textSecondary: tok('--c-fg2'),
  textMuted: tok('--c-fgm'),
  grid: 'var(--chart-grid)',
  tick: 'var(--chart-tick)',
  axis: tok('--c-lines'),
  surface: tok('--c-s2'),
  tint: tok('--c-tint'),
  tooltipBg: 'var(--chart-tooltip-bg)',
  tooltipBorder: 'var(--chart-tooltip-border)',
  tooltipText: 'var(--chart-tooltip-text)',
  accent: tok('--c-accent'),
  info: tok('--c-info'),
  good: tok('--c-success'),
  warn: tok('--c-warning'),
  bad: tok('--c-danger'),
} as const;

export type ChartTheme = Record<keyof typeof THEME_KEYS, string> & {
  isDark: boolean;
  /** SERIES_COLORS resolved for the canvas. */
  categorical: string[];
};

/**
 * Theme colours resolved to rgb() for ECharts options (the canvas can't read
 * CSS variables). Re-resolves when the theme flips.
 *
 *   const c = useChartTheme();
 *   option = { textStyle: { color: c.textMuted }, color: c.categorical, ... }
 */
export function useChartTheme(): ChartTheme {
  const isDark = useUIStore((s) => s.theme === 'dark');
  const keys = Object.keys(THEME_KEYS) as (keyof typeof THEME_KEYS)[];
  const resolved = useResolvedColors([...keys.map((k) => THEME_KEYS[k]), ...SERIES_COLORS]);
  return useMemo(() => {
    const out = { isDark, categorical: resolved.slice(keys.length) } as ChartTheme;
    keys.forEach((k, i) => {
      out[k] = resolved[i];
    });
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resolved, isDark]);
}

/**
 * The common pieces of an ECharts option in the design's look: muted ticks,
 * grid lines in --chart-grid, and the token tooltip. Spread it into an option.
 */
export function baseChartOption(c: ChartTheme) {
  return {
    backgroundColor: 'transparent',
    textStyle: { color: c.textMuted, fontFamily: 'inherit', fontSize: 12 },
    color: c.categorical,
    tooltip: {
      backgroundColor: c.tooltipBg,
      borderColor: c.tooltipBorder,
      textStyle: { color: c.tooltipText, fontSize: 12 },
      extraCssText: 'border-radius:8px;box-shadow:none;',
    },
    legend: { textStyle: { color: c.textSecondary, fontSize: 12 }, icon: 'roundRect', itemWidth: 10, itemHeight: 10 },
  };
}

/** Axis styling for value and category axes. */
export function chartAxis(c: ChartTheme) {
  return {
    axisLine: { lineStyle: { color: c.axis } },
    axisTick: { show: false },
    axisLabel: { color: c.tick, fontSize: 11 },
    splitLine: { lineStyle: { color: c.grid } },
  };
}
