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
