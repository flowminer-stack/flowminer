import dagre from 'dagre';
import type { ProcessEdge, ProcessNode } from '@/types';
import { detailLevels } from './mapControlsConfig';

/**
 * Layout of the process map. Pure functions, no DOM.
 *
 *  1. flowOrder(): put the activities in the order that makes most hand-offs
 *     run forward.
 *  2. pickFlow(): choose what to show at a detail level. Every step that is
 *     shown keeps its strongest way in and out.
 *  3. placeFlow(): dagre places the steps and routes the lines around them.
 *     The map draws those routes, so a line never runs behind a step it has
 *     nothing to do with.
 */

export const START_ID = '__flow_start__';
export const END_ID = '__flow_end__';

/** One line on the map: the hand-offs between two steps, in both directions. */
export interface FlowLink {
  /** The step drawn higher up. */
  a: string;
  /** The step drawn lower down. */
  b: string;
  down: ProcessEdge | null;
  up: ProcessEdge | null;
  /** Hand-offs shown on this line. */
  n: number;
}

/** A line from Start or to End. `n` is null when the counts are unknown. */
export interface FlowTerminal {
  a: string;
  b: string;
  n: number | null;
}

export interface FlowSelection {
  nodes: ProcessNode[];
  links: FlowLink[];
  terminals: FlowTerminal[];
}

const pairKey = (a: string, b: string) => `${a}\n${b}`;

/**
 * Average number of hand-offs before each step, from the counts alone. A
 * run of T that follows a run of S sits one hand-off deeper than that run of
 * S, so depths spread along the edges by their share. Repeated until stable.
 */
function averageDepth(nodes: ProcessNode[], edges: ProcessEdge[]): Float64Array {
  const at = new Map(nodes.map((n, i) => [n.id, i]));
  const src: number[] = [];
  const dst: number[] = [];
  const freq: number[] = [];
  const into = new Float64Array(nodes.length);
  const outOf = new Float64Array(nodes.length);
  for (const e of edges) {
    const s = at.get(e.source);
    const t = at.get(e.target);
    if (s === undefined || t === undefined) continue;
    src.push(s);
    dst.push(t);
    freq.push(e.frequency);
    into[t] += e.frequency;
    outOf[s] += e.frequency;
  }
  // In a full directly-follows graph neither side can exceed the runs. A
  // model-based map can break that, and the sum would then never settle.
  const runs = nodes.map((n, i) => Math.max(1, n.frequency, into[i], outOf[i]));
  let sum = new Float64Array(nodes.length);
  for (let pass = 0; pass < 400; pass++) {
    const next = new Float64Array(nodes.length);
    for (let k = 0; k < src.length; k++) {
      const s = src[k];
      next[dst[k]] += (freq[k] / runs[s]) * (sum[s] + runs[s]);
    }
    let change = 0;
    for (let i = 0; i < next.length; i++) change = Math.max(change, Math.abs(next[i] - sum[i]) / runs[i]);
    sum = next;
    if (change < 1e-3) break;
  }
  return sum.map((v, i) => v / runs[i]);
}

/** Position of every activity from the start of the process to its end. */
export function flowOrder(nodes: ProcessNode[], edges: ProcessEdge[]): Map<string, number> {
  const depth = averageDepth(nodes, edges);
  const depthOf = new Map(nodes.map((n, i) => [n.id, depth[i]]));
  const seq = nodes.map((n) => n.id).sort((a, b) => depthOf.get(a)! - depthOf.get(b)!);
  const freq = new Map(edges.map((e) => [pairKey(e.source, e.target), e.frequency]));
  const f = (a: string, b: string) => freq.get(pairKey(a, b)) ?? 0;
  // Swap neighbours only where clearly more work runs the other way.
  for (let pass = 0, moved = true; moved && pass < 200; pass++) {
    moved = false;
    for (let i = 1; i < seq.length; i++) {
      const a = seq[i - 1];
      const b = seq[i];
      if (f(b, a) > f(a, b) * 1.1) {
        seq[i - 1] = b;
        seq[i] = a;
        moved = true;
      }
    }
  }
  return new Map(seq.map((id, i) => [id, i]));
}

export interface PickOptions {
  /** Steps that stay on the map at every level, such as bottlenecks. */
  keep?: Set<string>;
  /** Steps the user took off the map. */
  hidden?: Set<string>;
  /**
   * The edges are every hand-off in the log. Then the runs with nothing
   * before them are case starts and can be counted. Model-based maps leave
   * hand-offs out, so there Start and End carry no number.
   */
  complete?: boolean;
}

/** What the map shows at a detail level (0 = Simple, 4 = Full). */
export function pickFlow(
  allNodes: ProcessNode[],
  allEdges: ProcessEdge[],
  level: number,
  { keep, hidden, complete = false }: PickOptions = {},
): FlowSelection {
  const rule = detailLevels[Math.max(0, Math.min(detailLevels.length - 1, level))];
  const rank = flowOrder(allNodes, allEdges);

  const into = new Map<string, number>();
  const outOf = new Map<string, number>();
  for (const e of allEdges) {
    into.set(e.target, (into.get(e.target) ?? 0) + e.frequency);
    outOf.set(e.source, (outOf.get(e.source) ?? 0) + e.frequency);
  }
  const starts = (n: ProcessNode) => (complete ? Math.max(0, n.frequency - (into.get(n.id) ?? 0)) : 0);
  const ends = (n: ProcessNode) => (complete ? Math.max(0, n.frequency - (outOf.get(n.id) ?? 0)) : 0);
  const cases = allNodes.reduce((s, n) => s + starts(n), 0);

  const isHidden = (n: ProcessNode) => !!hidden && (hidden.has(n.id) || hidden.has(n.label));
  const candidates = allNodes.filter((n) => !isHidden(n));
  const busiest = candidates.reduce((m, n) => Math.max(m, n.frequency), 0);
  let nodes = candidates.filter((n) => n.frequency >= busiest * rule.minNodeShare || keep?.has(n.id) || keep?.has(n.label));
  const shown = new Set(nodes.map((n) => n.id));

  // Both directions between two steps become one line with two numbers.
  const pairs = new Map<string, FlowLink>();
  const bestIn = new Map<string, { link: FlowLink; edge: ProcessEdge }>();
  const bestOut = new Map<string, { link: FlowLink; edge: ProcessEdge }>();
  for (const e of allEdges) {
    if (e.source === e.target || !shown.has(e.source) || !shown.has(e.target)) continue;
    const forward = rank.get(e.source)! < rank.get(e.target)!;
    const a = forward ? e.source : e.target;
    const b = forward ? e.target : e.source;
    const key = pairKey(a, b);
    let link = pairs.get(key);
    if (!link) {
      link = { a, b, down: null, up: null, n: 0 };
      pairs.set(key, link);
    }
    link[forward ? 'down' : 'up'] = e;
    link.n += e.frequency;
    if (e.frequency > (bestIn.get(e.target)?.edge.frequency ?? 0)) bestIn.set(e.target, { link, edge: e });
    if (e.frequency > (bestOut.get(e.source)?.edge.frequency ?? 0)) bestOut.set(e.source, { link, edge: e });
  }

  // A model-based map can leave a step without any path (the Alpha Miner does
  // on noisy logs). Those would bury the connected process, so they drop out.
  if (!complete) {
    const linked = nodes.filter((n) => bestIn.has(n.id) || bestOut.has(n.id));
    if (linked.length > 0) nodes = linked;
  }

  const ranked = [...pairs.values()].sort((x, y) => y.n - x.n);
  const chosen = new Set(ranked.slice(0, Math.min(rule.maxLinks, ranked.length)));
  const must = new Set<ProcessEdge>();
  const terminals: FlowTerminal[] = [];
  for (const n of nodes) {
    const s = starts(n);
    const t = ends(n);
    const wayIn = bestIn.get(n.id);
    const wayOut = bestOut.get(n.id);
    if (complete) {
      if (s > 0 && (s >= cases * 0.05 || s >= (wayIn?.edge.frequency ?? 0))) terminals.push({ a: START_ID, b: n.id, n: s });
      if (t > 0 && (t >= cases * 0.05 || t >= (wayOut?.edge.frequency ?? 0))) terminals.push({ a: n.id, b: END_ID, n: t });
    } else {
      if (n.is_start && !wayIn) terminals.push({ a: START_ID, b: n.id, n: null });
      if (n.is_end && !wayOut) terminals.push({ a: n.id, b: END_ID, n: null });
    }
    // Every step keeps its strongest way in and out, whichever way it runs.
    if (wayIn && wayIn.edge.frequency > s) {
      chosen.add(wayIn.link);
      must.add(wayIn.edge);
    }
    if (wayOut && wayOut.edge.frequency > t) {
      chosen.add(wayOut.link);
      must.add(wayOut.edge);
    }
  }
  if (!complete) {
    // Without counts, mark the earliest start and the latest end.
    const byRank = [...nodes].sort((x, y) => rank.get(x.id)! - rank.get(y.id)!);
    const first = byRank.find((n) => n.is_start);
    const last = byRank.reverse().find((n) => n.is_end);
    if (first && !terminals.some((x) => x.a === START_ID)) terminals.push({ a: START_ID, b: first.id, n: null });
    if (last && !terminals.some((x) => x.b === END_ID)) terminals.push({ a: last.id, b: END_ID, n: null });
  }

  // A trickle one way next to a stream the other way is noise, unless it is
  // the only way into or out of a step, or the user asked for everything.
  const links = [...chosen].map((link): FlowLink => {
    const { down, up } = link;
    if (!down || !up || rule.minNodeShare === 0) return link;
    if (up.frequency < down.frequency * 0.1 && !must.has(up)) return { ...link, up: null, n: down.frequency };
    if (down.frequency < up.frequency * 0.1 && !must.has(down)) return { ...link, down: null, n: up.frequency };
    return link;
  });
  links.sort((x, y) => y.n - x.n);
  return { nodes, links, terminals };
}

/** The edges behind a selection, one per direction, plus the self-repeats. */
export function shownEdges(sel: FlowSelection, allEdges: ProcessEdge[]): ProcessEdge[] {
  const ids = new Set(sel.nodes.map((n) => n.id));
  const out: ProcessEdge[] = [];
  for (const l of sel.links) {
    if (l.down) out.push(l.down);
    if (l.up) out.push(l.up);
  }
  for (const e of allEdges) if (e.source === e.target && ids.has(e.source)) out.push(e);
  return out;
}

/* ── Placing ──────────────────────────────────────────────────────────── */

export interface Point {
  x: number;
  y: number;
}

export interface Size {
  width: number;
  height: number;
}

export interface PlacedNode extends Point, Size {
  id: string;
}

export interface PlacedLink extends Point {
  /** Position in the list of links that was placed. */
  i: number;
  a: string;
  b: string;
  /** Route from the bottom of `a` to the top of `b`. */
  points: Point[];
  /** Space reserved for the label, centred on x, y. */
  label: Size;
}

export interface FlowPlacement {
  nodes: Map<string, PlacedNode>;
  links: PlacedLink[];
  width: number;
  height: number;
}

export interface PlaceNode extends Size {
  id: string;
}

export interface PlaceLink {
  a: string;
  b: string;
  n: number;
  label: Size;
}

export function placeFlow(nodes: PlaceNode[], links: PlaceLink[]): FlowPlacement {
  // Two links may join the same steps, one per object type.
  const g = new dagre.graphlib.Graph({ multigraph: true });
  // Above this many lines dagre's default ranker takes seconds.
  const big = links.length > 260;
  g.setGraph({ rankdir: 'TB', nodesep: 34, edgesep: 22, ranksep: 32, marginx: 14, marginy: 10, ...(big ? { ranker: 'longest-path' } : {}) });
  g.setDefaultEdgeLabel(() => ({}));
  for (const n of nodes) g.setNode(n.id, { width: n.width, height: n.height });
  const top = links.reduce((m, l) => Math.max(m, l.n), 1);
  links.forEach((l, i) => {
    g.setEdge(l.a, l.b, { width: l.label.width, height: l.label.height, labelpos: 'c', weight: 1 + Math.round((24 * l.n) / top), i }, String(i));
  });
  dagre.layout(g);

  const placed = new Map<string, PlacedNode>();
  for (const n of nodes) {
    const p = g.node(n.id);
    placed.set(n.id, { id: n.id, x: p.x, y: p.y, width: n.width, height: n.height });
  }
  type Raw = { l: PlaceLink; i: number; points: Point[]; x: number; y: number; ax: number; bx: number };
  const raw: Raw[] = g.edges().map((k) => {
    const e = g.edge(k) as unknown as { points: Point[]; x: number; y: number; i: number };
    return { l: links[e.i], i: e.i, points: e.points, x: e.x, y: e.y, ax: 0, bx: 0 };
  });

  // Spread the line ends along the edge of a box, in the order they arrive.
  const byNode = (side: 'a' | 'b') => {
    const m = new Map<string, Raw[]>();
    for (const e of raw) {
      const id = e.l[side];
      const list = m.get(id);
      if (list) list.push(e);
      else m.set(id, [e]);
    }
    return m;
  };
  const spread = (m: Map<string, Raw[]>, next: (e: Raw) => Point, set: (e: Raw, x: number) => void) => {
    m.forEach((list, id) => {
      const n = placed.get(id)!;
      list.sort((p, q) => next(p).x - next(q).x);
      const room = Math.min(n.width - Math.min(36, n.width * 0.4), (list.length - 1) * 30);
      list.forEach((e, i) => set(e, n.x + (list.length > 1 ? -room / 2 + (room * i) / (list.length - 1) : 0)));
    });
  };
  spread(byNode('a'), (e) => e.points[1], (e, x) => (e.ax = x));
  spread(byNode('b'), (e) => e.points[e.points.length - 2], (e, x) => (e.bx = x));

  const out = raw.map((e): PlacedLink => {
    const a = placed.get(e.l.a)!;
    const b = placed.get(e.l.b)!;
    const first = { x: e.ax, y: a.y + a.height / 2 };
    const last = { x: e.bx, y: b.y - b.height / 2 };
    const mid = e.points.slice(1, -1);
    let x = e.x;
    let points = [first, ...mid, last];
    if (mid.length === 1 && Math.abs(first.x - last.x) < 14) {
      // Nearly straight down: make it straight.
      x = last.x;
      points = [{ x, y: first.y }, { x, y: mid[0].y }, last];
    }
    return { i: e.i, a: e.l.a, b: e.l.b, points, x, y: e.y, label: e.l.label };
  });
  return { nodes: placed, links: out, width: g.graph().width ?? 0, height: g.graph().height ?? 0 };
}

/** The curve between two route points leaves and arrives vertically. */
function curveAt(p: Point, q: Point, t: number): Point {
  const m = (p.y + q.y) / 2;
  const u = 1 - t;
  const c0 = u * u * u + 3 * u * u * t;
  const c1 = 3 * u * t * t + t * t * t;
  return { x: c0 * p.x + c1 * q.x, y: u * u * u * p.y + (3 * u * u * t + 3 * u * t * t) * m + t * t * t * q.y };
}

/** Length of the straight run at both ends, so arrowheads point into the box. */
const LEAD = 11;

/**
 * A route as a dense line, ends included. Its middle entry is the point next
 * to the label, because Cytoscape writes a label at the middle point.
 */
export function sampleRoute(link: PlacedLink): Point[] {
  const n = link.points.length;
  const first = link.points[0];
  const last = link.points[n - 1];
  const points = [
    { x: first.x, y: first.y + LEAD },
    ...link.points.slice(1, -1),
    { x: last.x, y: last.y - LEAD },
  ];
  let label = 1;
  for (let i = 1; i < points.length - 1; i++) {
    const d = (p: Point) => Math.abs(p.x - link.x) + Math.abs(p.y - link.y);
    if (d(points[i]) < d(points[label])) label = i;
  }
  const half = (from: number, to: number, steps: number): Point[] => {
    const out: Point[] = [];
    const spans = to - from;
    for (let k = 0; k < steps; k++) {
      const pos = (k / steps) * spans;
      const i = Math.min(spans - 1, Math.floor(pos));
      out.push(curveAt(points[from + i], points[from + i + 1], pos - i));
    }
    return out;
  };
  // Straight spans need no extra points.
  const straight = points.every((p) => Math.abs(p.x - points[0].x) < 0.5);
  const steps = straight ? 1 : 9 * Math.max(label, points.length - 1 - label);
  return [
    first,
    ...half(0, label, steps),
    points[label],
    ...half(label, points.length - 1, steps).slice(1),
    points[points.length - 1],
    last,
  ];
}

export interface FlowRoute extends Point {
  i: number;
  a: string;
  b: string;
  /** The whole line, ends included. */
  points: Point[];
}

/**
 * Place steps and sample every route, top to bottom or (`across`) left to
 * right. Links must run from the earlier step to the later one.
 */
export function layoutFlow(nodes: PlaceNode[], links: PlaceLink[], across: boolean) {
  const turn = <T extends Size>(v: T): T => (across ? { ...v, width: v.height, height: v.width } : v);
  const flip = <T extends Point>(p: T): T => (across ? { ...p, x: p.y, y: p.x } : p);
  const place = placeFlow(nodes.map(turn), links.map((l) => ({ ...l, label: turn(l.label) })));
  return {
    nodes: new Map([...place.nodes].map(([id, n]) => [id, flip(turn(n))])),
    routes: place.links.map((l): FlowRoute => flip({ i: l.i, a: l.a, b: l.b, x: l.x, y: l.y, points: sampleRoute(l).map(flip) })),
    width: across ? place.height : place.width,
    height: across ? place.width : place.height,
  };
}

/** A route as Cytoscape's segment weights, distances and endpoints. */
export function routeSegments(a: Point, b: Point, pts: Point[]) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const len = Math.hypot(dx, dy) || 1;
  const weights: string[] = [];
  const distances: string[] = [];
  for (const p of pts.slice(1, -1)) {
    const px = p.x - a.x;
    const py = p.y - a.y;
    weights.push(((px * dx + py * dy) / (len * len)).toFixed(5));
    distances.push(((py * dx - px * dy) / len).toFixed(2));
  }
  const last = pts[pts.length - 1];
  return {
    weights: weights.join(' '),
    distances: distances.join(' '),
    from: `${(pts[0].x - a.x).toFixed(1)}px ${(pts[0].y - a.y).toFixed(1)}px`,
    to: `${(last.x - b.x).toFixed(1)}px ${(last.y - b.y).toFixed(1)}px`,
  };
}

/** The same route as an SVG path. */
export function routePath(points: Point[]): string {
  const r = (v: number) => v.toFixed(1);
  let d = `M${r(points[0].x)},${r(points[0].y)}`;
  for (let i = 1; i < points.length; i++) {
    const p = points[i - 1];
    const q = points[i];
    const m = r((p.y + q.y) / 2);
    d += `C${r(p.x)},${m} ${r(q.x)},${m} ${r(q.x)},${r(q.y)}`;
  }
  return d;
}

/** Line width for a volume. It means volume in every mode. */
export function lineWidth(n: number, top: number): number {
  return 1.4 + 8 * Math.sqrt(n / Math.max(1, top));
}

/** How warm a wait is drawn, 0 (4 hours or less) to 1 (30 days or more). */
export function waitHeat(seconds: number | null | undefined): number {
  if (seconds == null) return 0;
  const lo = 4 * 3600;
  const hi = 30 * 86_400;
  return Math.max(0, Math.min(1, Math.log(Math.max(seconds, 1) / lo) / Math.log(hi / lo)));
}
