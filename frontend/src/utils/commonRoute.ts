/** The route most cases share, and how a case's steps line up with it. */

interface VariantLike {
  activities: string[];
  frequency: number;
}

/** Every activity at least half of the cases have, in its average position. */
export function commonRoute(variants: VariantLike[], totalCases: number): string[] {
  const stats = new Map<string, { cases: number; pos: number }>();
  for (const v of variants) {
    const seen = new Set<string>();
    v.activities.forEach((a, i) => {
      if (seen.has(a)) return;
      seen.add(a);
      const s = stats.get(a) ?? { cases: 0, pos: 0 };
      s.cases += v.frequency;
      s.pos += (i / Math.max(1, v.activities.length - 1)) * v.frequency;
      stats.set(a, s);
    });
  }
  const total = totalCases || variants.reduce((n, v) => n + v.frequency, 0);
  return [...stats.entries()]
    .filter(([, s]) => s.cases >= total * 0.5)
    .sort((a, b) => a[1].pos / a[1].cases - b[1].pos / b[1].cases)
    .map(([a]) => a);
}

/**
 * Line the steps up with a reference path (longest common subsequence), so
 * one extra step doesn't mark everything after it as different. `missing`
 * holds the reference steps the case never has; a step that comes at another
 * moment is off the path, not missing.
 */
export function alignTo(reference: string[], steps: string[]): { onPath: boolean[]; missing: string[] } {
  const m = reference.length;
  const n = steps.length;
  const len = Array.from({ length: m + 1 }, () => new Uint32Array(n + 1));
  for (let i = m - 1; i >= 0; i--)
    for (let j = n - 1; j >= 0; j--)
      len[i][j] = reference[i] === steps[j] ? len[i + 1][j + 1] + 1 : Math.max(len[i + 1][j], len[i][j + 1]);
  const onPath = new Array<boolean>(n).fill(false);
  const missing: string[] = [];
  let i = 0;
  let j = 0;
  while (i < m) {
    if (j < n && reference[i] === steps[j]) {
      onPath[j++] = true;
      i++;
    } else if (j < n && len[i][j + 1] >= len[i + 1][j]) j++;
    else missing.push(reference[i++]);
  }
  const has = new Set(steps);
  return { onPath, missing: missing.filter((a) => !has.has(a)) };
}
