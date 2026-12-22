/**
 * Matching for the command palette and the "All analyses" search.
 *
 * A query is split into words. Every word has to match somewhere (label,
 * technical term, keywords or description), in any order. Filler words
 * ("why are", "show me") are dropped when other words remain, simple plurals
 * match their singular, and a few synonyms stand in for each other. Label
 * matches rank above keyword and description matches.
 */

export interface SearchFields {
  label: string;
  term?: string | null;
  keywords?: readonly string[] | null;
  description?: string | null;
}

const STOPWORDS = new Set([
  'a', 'an', 'the', 'is', 'are', 'was', 'do', 'does', 'did', 'my', 'our', 'of', 'in', 'on', 'for', 'to',
  'and', 'or', 'why', 'how', 'what', 'where', 'which', 'who', 'when', 'i', 'we', 'can', 'show', 'me',
  'find', 'see', 'with', 'get', 'list', 'this', 'that', 'it', 'there', 'by', 'at', 'from', 'open',
]);

/** Words that stand in for each other. Each list is one group. */
const SYNONYM_GROUPS: string[][] = [
  ['slow', 'bottleneck', 'delay', 'wait', 'stuck'],
  ['late', 'overdue', 'breach', 'deadline'],
  ['people', 'person', 'resource', 'staff', 'employee', 'user'],
  ['cost', 'money', 'savings', 'roi'],
  ['rule', 'compliance', 'conformance', 'constraint'],
  ['step', 'activity', 'task'],
  ['log', 'dataset', 'file'],
  ['create', 'new', 'add'],
  ['diagram', 'model', 'map'],
];

const SYNONYMS = new Map<string, string[]>();
for (const group of SYNONYM_GROUPS) for (const w of group) SYNONYMS.set(w, group);

/** The meaningful words of a query, lower case. */
export function queryWords(query: string): string[] {
  const words = query
    .toLowerCase()
    .split(/[^a-z0-9.+#-]+/)
    .filter(Boolean);
  const meaningful = words.filter((w) => !STOPWORDS.has(w));
  return meaningful.length ? meaningful : words;
}

/** The forms of a word to look for: itself, its singular, and its synonyms. */
function variants(word: string): string[] {
  const out = new Set([word]);
  if (word.length > 3 && word.endsWith('s')) out.add(word.slice(0, -1));
  for (const v of [...out]) for (const s of SYNONYMS.get(v) ?? []) out.add(s);
  return [...out];
}

function fieldsOf(f: SearchFields) {
  return {
    label: f.label.toLowerCase(),
    term: (f.term ?? '').toLowerCase(),
    keywords: (f.keywords ?? []).join(' | ').toLowerCase(),
    description: (f.description ?? '').toLowerCase(),
  };
}

function startsWord(hay: string, needle: string): boolean {
  const i = hay.indexOf(needle);
  if (i < 0) return false;
  if (i === 0) return true;
  return new RegExp(`(^|[^a-z0-9])${needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`).test(hay);
}

/** Score of one word against the fields, or 0 when it matches nowhere. */
function wordScore(word: string, f: ReturnType<typeof fieldsOf>): number {
  let best = 0;
  for (const v of variants(word)) {
    const exact = v === word ? 1 : 0.8;
    if (startsWord(f.label, v)) best = Math.max(best, 10 * exact);
    else if (f.label.includes(v)) best = Math.max(best, 6 * exact);
    if (f.term.includes(v)) best = Math.max(best, 6 * exact);
    if (startsWord(f.keywords, v)) best = Math.max(best, 5 * exact);
    else if (f.keywords.includes(v)) best = Math.max(best, 3 * exact);
    if (startsWord(f.description, v)) best = Math.max(best, 2 * exact);
  }
  return best;
}

/**
 * How well `query` matches, or null when some word matches nowhere. Higher is
 * better. An empty query matches everything with score 0.
 */
export function scoreMatch(query: string, fields: SearchFields): number | null {
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const f = fieldsOf(fields);
  let total = 0;
  for (const w of queryWords(q)) {
    const s = wordScore(w, f);
    if (!s) return null;
    total += s;
  }
  if (f.label === q) total += 30;
  else if (f.label.startsWith(q)) total += 20;
  else if (f.label.includes(q) || f.keywords.split(' | ').includes(q)) total += 12;
  return total;
}

/** True when every word of `query` matches one of `fields`. */
export function matchesAllWords(query: string, fields: Array<string | null | undefined>): boolean {
  const [label, ...rest] = fields;
  return scoreMatch(query, { label: label ?? '', keywords: rest.filter((x): x is string => !!x) }) !== null;
}

/** Sort matching items best first. Items that do not match are dropped. */
export function rankMatches<T>(query: string, items: readonly T[], fields: (item: T) => SearchFields): T[] {
  return items
    .map((item, i) => ({ item, i, score: scoreMatch(query, fields(item)) }))
    .filter((r): r is { item: T; i: number; score: number } => r.score !== null)
    .sort((a, b) => b.score - a.score || a.i - b.i)
    .map((r) => r.item);
}

function editDistance(a: string, b: string): number {
  const dp = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    let prev = dp[0];
    dp[0] = i;
    for (let j = 1; j <= b.length; j++) {
      const tmp = dp[j];
      dp[j] = Math.min(dp[j] + 1, dp[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = tmp;
    }
  }
  return dp[b.length];
}

/**
 * For a query with no full match: items that match some of its words, or a
 * word with a typo in it ("bottlenek"). Best first, at most `limit`.
 */
export function closestMatches<T>(
  query: string,
  items: readonly T[],
  fields: (item: T) => SearchFields,
  limit = 4,
): T[] {
  const words = queryWords(query);
  if (!words.length) return [];
  const scored = items.map((item, i) => {
    const f = fieldsOf(fields(item));
    const tokens = `${f.label} ${f.term} ${f.keywords}`.split(/[^a-z0-9-]+/).filter((t) => t.length > 2);
    let score = 0;
    for (const w of words) {
      const s = wordScore(w, f);
      if (s) {
        score += s;
        continue;
      }
      if (w.length >= 4 && tokens.some((t) => editDistance(w, t) <= (w.length >= 7 ? 2 : 1))) score += 4;
    }
    return { item, i, score };
  });
  return scored
    .filter((r) => r.score > 0)
    .sort((a, b) => b.score - a.score || a.i - b.i)
    .slice(0, limit)
    .map((r) => r.item);
}
