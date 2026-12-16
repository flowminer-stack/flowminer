/**
 * Short column labels in the design's style ("Reg.", "Leuco.", "Rel A",
 * "Adm NC"); the full name is in the header's title. A first word that
 * starts three or more activities ("ER", "Release") is dropped or shortened,
 * long words are cut to a few letters with a full stop.
 */
export function shortLabels(names: string[]): Map<string, string> {
  const firstCount = new Map<string, number>();
  for (const n of names) {
    const f = n.trim().split(/\s+/)[0];
    firstCount.set(f, (firstCount.get(f) ?? 0) + 1);
  }
  const cut = (w: string, n: number) => (w.length <= n + 1 ? w : `${w.slice(0, n)}.`);
  const short = (name: string): string => {
    if (name.length <= 7) return name;
    let words = name.trim().split(/\s+/);
    if (words.length > 1 && (firstCount.get(words[0]) ?? 0) >= 3) {
      const rest = words.slice(1).join(' ');
      if (rest.length <= 2) return `${cut(words[0], 3).replace(/\.$/, '')} ${rest}`;
      words = words.slice(1);
    }
    const joined = words.join(' ');
    if (joined.length <= 8) return joined;
    if (words.length === 1) return cut(words[0], 5);
    const [a, b] = words;
    if (b.length <= 3 && /^[A-Z0-9]+$/.test(b)) return `${cut(a, 3).replace(/\.$/, '')} ${b}`;
    if (a.length <= 3) return `${a} ${cut(b, 3)}`;
    if (words.length >= 3) return `${cut(a, 3).replace(/\.$/, '')} ${words.slice(1).map((w) => w[0].toUpperCase()).join('')}`;
    return `${cut(a, 6)} ${b[0]}.`;
  };
  const out = new Map<string, string>();
  const used = new Map<string, number>();
  for (const n of names) {
    let s = short(n);
    const k = used.get(s) ?? 0;
    used.set(s, k + 1);
    if (k > 0) s = `${s}${k + 1}`;
    out.set(n, s);
  }
  return out;
}
