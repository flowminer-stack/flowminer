/**
 * Colours for the visualisation views, built from the theme tokens with
 * CSS color-mix so they follow light and dark mode without new hex values.
 */

export const TOKEN = {
  accent: 'rgb(var(--c-accent))',
  accentStrong: 'rgb(var(--c-accent-h))',
  info: 'rgb(var(--c-info))',
  fg: 'rgb(var(--c-fg))',
  fgSecondary: 'rgb(var(--c-fg2))',
  fgFaint: 'rgb(var(--c-fgf))',
  surface0: 'rgb(var(--c-s0))',
  surface1: 'rgb(var(--c-s1))',
  surface2: 'rgb(var(--c-s2))',
  surface3: 'rgb(var(--c-s3))',
  line: 'rgb(var(--c-line))',
  lineStrong: 'rgb(var(--c-lines))',
  success: 'rgb(var(--c-success))',
  warning: 'rgb(var(--c-warning))',
} as const;

/** `pct` percent of `a`, the rest `b`. */
export function mix(a: string, pct: number, b: string): string {
  const p = Math.max(0, Math.min(100, pct));
  return `color-mix(in srgb, ${a} ${p.toFixed(1)}%, ${b})`;
}

/**
 * Sequential ramp for the hand-off matrix, from a pale accent wash (fast) to
 * a deep accent (slow). t is 0..1.
 */
export function heatColor(t: number): string {
  const c = Math.max(0, Math.min(1, t));
  if (c <= 0.75) return mix(TOKEN.accent, 6 + (c / 0.75) * 94, TOKEN.surface2);
  return mix(TOKEN.accent, 100 - ((c - 0.75) / 0.25) * 40, 'black');
}

/** CSS gradient that matches heatColor, for the legend. */
export const HEAT_GRADIENT = `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1].map(heatColor).join(', ')})`;
