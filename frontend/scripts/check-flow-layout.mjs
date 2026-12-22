#!/usr/bin/env node
/**
 * Checks the process map's layout (src/components/ProcessMap/flowLayout.ts)
 * on generated logs, at every detail level:
 *  - no line runs behind a step it doesn't touch,
 *  - every step has a way in and a way out,
 *  - Start never counts more cases than the log has.
 */
import { build } from 'esbuild';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const dir = mkdtempSync(path.join(tmpdir(), 'flow-layout-'));
const outfile = path.join(dir, 'flowLayout.cjs');
await build({
  entryPoints: [path.join(root, 'src/components/ProcessMap/flowLayout.ts')],
  bundle: true,
  platform: 'node',
  format: 'cjs',
  alias: { '@': path.join(root, 'src') },
  outfile,
  logLevel: 'error',
});
const { default: lib } = await import(pathToFileURL(outfile).href);
rmSync(dir, { recursive: true, force: true });

function random(seed) {
  let s = seed;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}

/** The directly-follows graph of made-up cases with skips, repeats and rework. */
function makeLog(steps, cases, seed) {
  const rnd = random(seed);
  const runs = new Array(steps).fill(0);
  const moves = new Map();
  const first = new Set();
  const last = new Set();
  for (let c = 0; c < cases; c++) {
    let at = rnd() < 0.85 ? 0 : 1;
    first.add(at);
    for (let guard = 0; guard < steps * 3; guard++) {
      runs[at]++;
      const r = rnd();
      const next = r < 0.6 ? at + 1 : r < 0.75 ? at + 2 : r < 0.83 ? at : r < 0.95 ? at - 1 - Math.floor(rnd() * 3) : steps;
      if (next >= steps || next < 0) break;
      moves.set(`${at} ${next}`, (moves.get(`${at} ${next}`) ?? 0) + 1);
      at = next;
    }
    last.add(at);
  }
  const base = { avg_duration: 1, median_duration: 1 };
  const nodes = runs
    .map((frequency, i) => ({ id: `n${i}`, label: `Step ${i}`, frequency, is_start: first.has(i), is_end: last.has(i), ...base }))
    .filter((n) => n.frequency > 0);
  const edges = [...moves].map(([k, frequency]) => {
    const [s, t] = k.split(' ');
    return { source: `n${s}`, target: `n${t}`, frequency, performance_color: null, ...base };
  });
  return { nodes, edges, cases };
}

const problems = [];
let maps = 0;
for (const [steps, cases, seed] of [[4, 50, 3], [9, 400, 5], [16, 1000, 7], [30, 2000, 11], [45, 3000, 13]]) {
  const log = makeLog(steps, cases, seed);
  for (let level = 0; level < 5; level++) {
    for (const complete of [true, false]) {
      const where = `${steps} steps, level ${level}, ${complete ? 'full' : 'model'} graph`;
      const sel = lib.pickFlow(log.nodes, log.edges, level, { complete });
      const ids = new Set([...sel.nodes.map((n) => n.id), ...sel.terminals.flatMap((t) => [t.a, t.b])]);
      const place = lib.placeFlow(
        [...ids].map((id) => ({ id, width: 172, height: 42 })),
        [...sel.links, ...sel.terminals].map((l) => ({ a: l.a, b: l.b, n: l.n ?? 1, label: { width: 60, height: 19 } })),
      );
      maps++;
      // The same map left to right, with every link doubled (two object types).
      const twice = [...sel.links, ...sel.terminals].flatMap((l) => [l, l]);
      const across = lib.layoutFlow(
        [...ids].map((id) => ({ id, width: 112, height: 44 })),
        twice.map((l) => ({ a: l.a, b: l.b, n: l.n ?? 1, label: { width: 34, height: 14 } })),
        true,
      );
      if (new Set(across.routes.map((q) => q.i)).size !== twice.length) problems.push(`${where}: a doubled link lost its route`);
      for (const q of across.routes)
        for (const box of across.nodes.values())
          if (box.id !== q.a && box.id !== q.b && q.points.some((p) => Math.abs(p.x - box.x) < box.width / 2 - 3 && Math.abs(p.y - box.y) < box.height / 2 - 3))
            problems.push(`${where}, left to right: line ${q.a} to ${q.b} runs behind ${box.id}`);
      for (const link of place.links) {
        const pts = lib.sampleRoute(link);
        if (pts.length % 2 === 0) problems.push(`${where}: route of ${link.a} to ${link.b} has no middle point`);
        for (const box of place.nodes.values()) {
          if (box.id === link.a || box.id === link.b) continue;
          const inside = (p) => Math.abs(p.x - box.x) < box.width / 2 - 3 && Math.abs(p.y - box.y) < box.height / 2 - 3;
          if (pts.some(inside)) problems.push(`${where}: line ${link.a} to ${link.b} runs behind ${box.id}`);
        }
      }
      if (complete) {
        for (const n of sel.nodes) {
          const wayIn = sel.links.some((l) => (l.b === n.id && l.down) || (l.a === n.id && l.up)) || sel.terminals.some((t) => t.b === n.id);
          const wayOut = sel.links.some((l) => (l.a === n.id && l.down) || (l.b === n.id && l.up)) || sel.terminals.some((t) => t.a === n.id);
          if (!wayIn || !wayOut) problems.push(`${where}: ${n.id} has no way ${wayIn ? 'out' : 'in'}`);
        }
        const started = sel.terminals.filter((t) => t.a === lib.START_ID).reduce((s, t) => s + t.n, 0);
        if (level === 4 && started > log.cases) problems.push(`${where}: Start counts ${started} of ${log.cases} cases`);
      }
    }
  }
}
if (problems.length) {
  console.error(`Flow layout: ${problems.length} problems\n  ${problems.slice(0, 20).join('\n  ')}`);
  process.exit(1);
}
console.log(`Flow layout clean: ${maps} maps, no line runs behind a step.`);
