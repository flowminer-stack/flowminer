import type { ProcessEdge, ProcessNode } from '@/types/mining';

/**
 * Folding a large BPMN model into stages.
 *
 * A mined model of a real log (BPIC 2019 has 42 tasks and nearly 100
 * gateways) is unreadable as one diagram. The stage view groups the tasks
 * into about six stages a person can open one at a time.
 *
 * The model's own structure doesn't help here: the inductive miner puts most
 * of a real log under one big parallel block. So the grouping uses two plain
 * signals instead.
 *
 * 1. Shared names. Activities that share a prefix ("SRM: Created",
 *    "SRM: Held") or a first word ("Change Price", "Change Quantity") form a
 *    stage when there are at least three of them.
 * 2. Position. The rest are put in the order they typically happen (from the
 *    directly-follows graph) and cut into runs of at most seven.
 *
 * Stages are then ordered by where their steps typically happen in a case.
 */

export interface StageTask {
  name: string;
  /** Typical position in a case, 0 first. */
  rank: number;
  /** The activity can follow itself directly. */
  repeats: boolean;
}

export interface Stage {
  id: string;
  name: string;
  tasks: StageTask[];
  /** Median rank of the tasks, used to order the stages. */
  rank: number;
}

/** Task names of a BPMN 2.0 document, in document order. */
export function bpmnTaskNames(xml: string): string[] {
  try {
    const doc = new DOMParser().parseFromString(xml, 'application/xml');
    const out: string[] = [];
    const all = doc.getElementsByTagName('*');
    for (let i = 0; i < all.length; i++) {
      const el = all[i];
      const local = el.localName;
      if (local === 'task' || local.endsWith('Task')) {
        const name = el.getAttribute('name');
        if (name) out.push(name);
      }
    }
    return [...new Set(out)];
  } catch {
    return [];
  }
}

/**
 * Typical position of each activity in a case: the expected number of events
 * before it, read off the directly-follows graph. An activity's events are
 * either case starts (position 0) or follow another activity, so
 *
 *   pos(n) = sum over edges m -> n of share(edge) * (pos(m) + 1)
 *
 * where share is the edge's count over n's event count. The events that no
 * edge accounts for are the case starts. Solved by plain iteration.
 */
export function typicalRanks(nodes: ProcessNode[], edges: ProcessEdge[]): Map<string, number> {
  const idx = new Map(nodes.map((n, i) => [n.id, i]));
  const inc: Array<Array<{ from: number; share: number }>> = nodes.map(() => []);
  for (const e of edges) {
    const s = idx.get(e.source);
    const t = idx.get(e.target);
    if (s === undefined || t === undefined) continue;
    const total = Math.max(nodes[t].frequency, 1);
    inc[t].push({ from: s, share: Math.min(1, e.frequency / total) });
  }
  let pos = new Float64Array(nodes.length);
  for (let it = 0; it < 300; it++) {
    const next = new Float64Array(nodes.length);
    let delta = 0;
    for (let i = 0; i < nodes.length; i++) {
      let v = 0;
      for (const { from, share } of inc[i]) v += share * (pos[from] + 1);
      // Damp runaway loops so one rework cycle can't push a step to the end.
      next[i] = Math.min(v, 1e4);
      delta = Math.max(delta, Math.abs(next[i] - pos[i]));
    }
    pos = next;
    if (delta < 1e-3) break;
  }
  const out = new Map<string, number>();
  nodes.forEach((n, i) => out.set(n.label, pos[i]));
  return out;
}

function prefixOf(name: string): { key: string; label: string } {
  const colon = name.indexOf(':');
  if (colon > 0 && colon <= 12) {
    const p = name.slice(0, colon).trim();
    return { key: `${p}:`, label: p };
  }
  const word = name.trim().split(/\s+/)[0] ?? name;
  return { key: word.toLowerCase(), label: word };
}

const median = (xs: number[]) => {
  if (xs.length === 0) return 0;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.floor((s.length - 1) / 2)];
};

export function buildStages(taskNames: string[], nodes: ProcessNode[], edges: ProcessEdge[]): Stage[] {
  const ranks = typicalRanks(nodes, edges);
  const maxRank = Math.max(0, ...ranks.values());
  const selfLoops = new Set(
    edges.filter((e) => e.source === e.target).map((e) => nodes.find((n) => n.id === e.source)?.label ?? e.source),
  );
  const tasks: StageTask[] = taskNames.map((name) => ({
    name,
    rank: ranks.get(name) ?? maxRank + 1,
    repeats: selfLoops.has(name),
  }));

  // 1. Shared-name groups.
  const groups = new Map<string, { label: string; tasks: StageTask[] }>();
  for (const t of tasks) {
    const p = prefixOf(t.name);
    if (!groups.has(p.key)) groups.set(p.key, { label: p.label, tasks: [] });
    groups.get(p.key)!.tasks.push(t);
  }
  const stages: Stage[] = [];
  const grouped = new Set<string>();
  for (const [key, g] of groups) {
    if (g.tasks.length < 3 || g.tasks.length > tasks.length * 0.6) continue;
    g.tasks.forEach((t) => grouped.add(t.name));
    stages.push({ id: `p-${key}`, name: `${g.label} steps`, tasks: g.tasks, rank: median(g.tasks.map((t) => t.rank)) });
  }

  // 2. The rest, in typical order, cut into even runs of at most seven.
  const rest = tasks.filter((t) => !grouped.has(t.name)).sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name));
  if (rest.length) {
    const runs = Math.ceil(rest.length / 7);
    const size = Math.ceil(rest.length / runs);
    const names =
      runs === 1
        ? ['Other steps']
        : runs === 2
          ? ['Early steps', 'Later steps']
          : runs === 3
            ? ['Early steps', 'Middle steps', 'Late steps']
            : Array.from({ length: runs }, (_, i) => `Steps, part ${i + 1}`);
    for (let i = 0; i < runs; i++) {
      const chunk = rest.slice(i * size, (i + 1) * size);
      if (chunk.length) stages.push({ id: `r-${i}`, name: names[i], tasks: chunk, rank: median(chunk.map((t) => t.rank)) });
    }
  }

  stages.forEach((s) => s.tasks.sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name)));
  return stages.sort((a, b) => a.rank - b.rank || a.name.localeCompare(b.name));
}
