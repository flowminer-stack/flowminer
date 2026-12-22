/**
 * Colours for the process map renderers (Cytoscape and Sigma draw on a
 * canvas, so they need literal colours rather than Tailwind classes).
 *
 * Light values come from the redesign artboard (ProcessMap.dc.html). Dark
 * values keep the same order on the dark ground: busy paths are the
 * brightest, quiet ones fade toward the background.
 */

export type MapMetric = 'frequency' | 'time';

/** How slow a step is, from the bottleneck analysis. */
export type StepSeverity = 'critical' | 'medium' | 'low';

export interface MapPalette {
  /** Stage background, used for the label halo. */
  stage: string;
  nodeBg: string;
  nodeBorder: string;
  nodeText: string;
  /** Quieter text for unflagged steps in time mode. */
  nodeTextMuted: string;
  nodeBorderMuted: string;
  /** The ink bar under a step in frequency mode. */
  bar: string;
  /** Selection ring. */
  select: string;
  /** Edge greys by traffic: busiest, middle, quiet. */
  edgeStrong: string;
  edgeMid: string;
  edgeLow: string;
  edgeLabel: string;
  /** Time mode. */
  edgeQuiet: string;
  edgeSlow: string;
  edgeSlowest: string;
  slowLabel: string;
  critBg: string;
  critBorder: string;
  critText: string;
  medBg: string;
  medBorder: string;
  medText: string;
}

const LIGHT: MapPalette = {
  stage: '#FBFBFA',
  nodeBg: '#FFFFFF',
  nodeBorder: '#C9CCC7',
  nodeText: '#111312',
  nodeTextMuted: '#474C49',
  nodeBorderMuted: '#D9DBD6',
  bar: '#111312',
  select: '#111312',
  edgeStrong: '#474C49',
  edgeMid: '#8A8F8B',
  edgeLow: '#B9BDB8',
  edgeLabel: '#474C49',
  edgeQuiet: '#C9CCC7',
  edgeSlow: '#E8936A',
  edgeSlowest: '#D9480F',
  slowLabel: '#B83D0D',
  critBg: '#D9480F',
  critBorder: '#B83D0D',
  critText: '#FFFFFF',
  medBg: '#FFE2D3',
  medBorder: '#F0B595',
  medText: '#6E2A08',
};

const DARK: MapPalette = {
  stage: '#171816',
  nodeBg: '#1B1C1A',
  nodeBorder: '#4A4C47',
  nodeText: '#EDEDEA',
  nodeTextMuted: '#C4C6C1',
  nodeBorderMuted: '#3A3C38',
  bar: '#EDEDEA',
  select: '#EDEDEA',
  edgeStrong: '#C4C6C1',
  edgeMid: '#8A8F8B',
  edgeLow: '#5A5F5C',
  edgeLabel: '#C4C6C1',
  edgeQuiet: '#4A4C47',
  edgeSlow: '#B8673F',
  edgeSlowest: '#E0561C',
  slowLabel: '#F2884F',
  critBg: '#E0561C',
  critBorder: '#F2884F',
  critText: '#121311',
  medBg: '#3A2216',
  medBorder: '#6E3A1E',
  medText: '#F5C7AB',
};

export function mapPalette(isDark: boolean): MapPalette {
  return isDark ? DARK : LIGHT;
}

const DAY = 86_400;

/** From quiet grey to the slowest orange, `t` in 0..1. */
export function waitColour(p: MapPalette, t: number): string {
  const at = (hex: string, i: number) => parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16);
  const c = [0, 1, 2].map((i) => Math.round(at(p.edgeQuiet, i) + (at(p.edgeSlowest, i) - at(p.edgeQuiet, i)) * t));
  return `rgb(${c.join(',')})`;
}

/** Waits past a day get the warm label. */
export const isSlow = (seconds: number | null | undefined) => seconds != null && seconds > DAY;

/** Bottleneck severities from the API folded into the map's three looks. */
export function stepSeverity(sev: string | undefined, flagged: boolean | undefined): StepSeverity {
  if (!flagged) return 'low';
  if (sev === 'critical') return 'critical';
  if (sev === 'high' || sev === 'medium') return 'medium';
  return 'low';
}
