// ─── Shared constants & helpers for OCPM panels ───────────────────────────────

import { useCallback, useMemo } from 'react';
import { CATEGORY_COLORS, vizColor } from '@/components/viz/vizKit';
import { useResolvedColors } from '@/components/viz/echartsViz';

/**
 * One colour per object type, from the theme tokens. The first seven are the
 * shared activity categories; past that the list mixes them with the ground
 * so an eighth type still looks different.
 */
export const TYPE_COLORS = [
  ...CATEGORY_COLORS,
  ...CATEGORY_COLORS.map((c) => `color-mix(in srgb, ${c} 55%, ${vizColor.ground})`),
];

export function formatNumber(n: number): string {
  return n.toLocaleString();
}

/** CSS colour for an object type. Works in style props and color-mix. */
export function getTypeColor(types: string[], type: string): string {
  const idx = Math.max(0, types.indexOf(type));
  return TYPE_COLORS[idx % TYPE_COLORS.length];
}

/**
 * Object type colours resolved to rgb() for canvas renderers (Cytoscape,
 * ECharts), which can't read CSS variables. Re-resolves on a theme change.
 */
export function useTypeColorResolver(types: string[]): (type: string) => string {
  const resolved = useResolvedColors(TYPE_COLORS);
  return useCallback(
    (type: string) => resolved[Math.max(0, types.indexOf(type)) % resolved.length],
    [resolved, types],
  );
}

/** Theme colours for the OCPM graph panels, resolved for the canvas. */
export function useGraphColors() {
  const [nodeBg, nodeBorder, nodeText, edgeText, edgeTextBg, edge, info, infoSoft, accent] = useResolvedColors([
    vizColor.surface,
    vizColor.lineStrong,
    vizColor.fg,
    vizColor.fgMuted,
    vizColor.ground,
    vizColor.fgMuted,
    vizColor.info,
    `color-mix(in srgb, ${vizColor.info} 12%, ${vizColor.surface})`,
    vizColor.accent,
  ]);
  // One object per theme. A fresh object each render made every graph that
  // lists it as a dependency rebuild on every render.
  return useMemo(
    () => ({ nodeBg, nodeBorder, nodeText, edgeText, edgeTextBg, edge, info, infoSoft, accent }),
    [nodeBg, nodeBorder, nodeText, edgeText, edgeTextBg, edge, info, infoSoft, accent],
  );
}

// Compute a relative intensity 0–1 for heat mapping
export function intensity(value: number, max: number): number {
  if (max === 0) return 0;
  return value / max;
}
