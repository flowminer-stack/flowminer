// Colours for the per-event ticks in the case list. Activities carry no
// category in the data, so the most frequent activities get a colour each
// and the rest share a faint "other" colour. The accent is kept for the
// one end activity the list calls out (a finding), never for a plain step.

const PALETTE = [
  'bg-fg-muted',
  'bg-info',
  'bg-success',
  'bg-warning',
  'bg-ink',
  'bg-info/45',
  'bg-success/45',
  'bg-warning/45',
] as const;

export const OTHER_COLOR = 'bg-fg-faint/60';
export const CALLOUT_COLOR = 'bg-accent';

export interface PathColors {
  colorOf: (activity: string) => string;
  /** Activities with their own colour, most frequent first, for the legend. */
  legend: { activity: string; color: string }[];
  /** True when some activities fall into the shared "other" colour. */
  hasOther: boolean;
}

export function splitPath(variant: string): string[] {
  return variant ? variant.split(' → ') : [];
}

/** Assign colours by how often each activity appears across the given paths. */
export function buildPathColors(paths: string[][], callout: string | null): PathColors {
  const freq = new Map<string, number>();
  for (const p of paths) for (const a of p) freq.set(a, (freq.get(a) ?? 0) + 1);
  const ranked = [...freq.entries()]
    .filter(([a]) => a !== callout)
    .sort((x, y) => y[1] - x[1])
    .map(([a]) => a);
  const map = new Map<string, string>();
  ranked.slice(0, PALETTE.length).forEach((a, i) => map.set(a, PALETTE[i]));
  const legend = ranked.slice(0, PALETTE.length).map((a) => ({ activity: a, color: map.get(a)! }));
  if (callout && freq.has(callout)) legend.push({ activity: callout, color: CALLOUT_COLOR });
  return {
    colorOf: (a) => (a === callout ? CALLOUT_COLOR : map.get(a) ?? OTHER_COLOR),
    legend,
    hasOther: ranked.length > PALETTE.length,
  };
}

/** Activities that run more than once, most repeated first, as "CRP 5×". */
export function repeatedSteps(path: string[], limit = 2): string[] {
  const counts = new Map<string, number>();
  for (const a of path) counts.set(a, (counts.get(a) ?? 0) + 1);
  return [...counts.entries()]
    .filter(([, n]) => n > 1)
    .sort((x, y) => y[1] - x[1])
    .slice(0, limit)
    .map(([a, n]) => `${a} ${n}×`);
}

export function hasRepeat(path: string[]): boolean {
  return new Set(path).size < path.length;
}
