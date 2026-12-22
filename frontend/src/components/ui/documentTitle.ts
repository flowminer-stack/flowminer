import { useEffect, useId } from 'react';

/**
 * The browser tab title, as "page · log or project · FlowMiner".
 *
 * Headers claim the title while they are mounted. When several are mounted at
 * once (the log frame and an analysis inside it) the claim with the higher
 * priority wins, and the newest one among equals.
 */
const APP = 'FlowMiner';
const claims = new Map<string, { parts: string[]; priority: number; at: number }>();
let clock = 0;

function apply() {
  let best: { parts: string[]; priority: number; at: number } | null = null;
  for (const c of claims.values()) {
    if (!best || c.priority > best.priority || (c.priority === best.priority && c.at > best.at)) best = c;
  }
  if (typeof document !== 'undefined') document.title = formatDocumentTitle(best?.parts ?? []);
}

/** "Bottlenecks · sepsis.csv · FlowMiner". Empty parts and repeats are dropped. */
export function formatDocumentTitle(parts: Array<string | null | undefined>): string {
  const out: string[] = [];
  for (const p of parts) {
    const t = p?.trim();
    if (t && !out.includes(t)) out.push(t);
  }
  return [...out, APP].join(' · ');
}

/** Claim the browser title while the calling component is mounted. */
export function useDocumentTitle(parts: Array<string | null | undefined>, priority = 1) {
  const id = useId();
  const key = parts.map((p) => p ?? '').join('\u0000');
  useEffect(() => {
    claims.set(id, { parts: parts.filter((p): p is string => !!p), priority, at: ++clock });
    apply();
    return () => {
      claims.delete(id);
      apply();
    };
    // `key` stands for `parts`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, key, priority]);
}
