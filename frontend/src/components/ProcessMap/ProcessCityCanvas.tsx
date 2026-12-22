import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type WheelEvent } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Minus, Plus, RotateCcw, RotateCw, X } from 'lucide-react';
import type { ProcessNode, ProcessEdge } from '@/types/mining';
import type { BottleneckResponse, ProcessFilter } from '@/types';
import { mining } from '@/api/client';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { formatDuration, formatNumber, pluralWord } from '@/utils/format';
import { Button, ButtonLink, Pill, SegmentedControl } from '@/components/ui';
import { TOKEN, mix } from '@/components/MapViz/vizColor';
import { InSlot, type ViewSlots } from '@/components/MapViz/ViewSlots';
import { DEFAULT_DETAIL } from './mapControlsConfig';
import { END_ID, START_ID, flowOrder, lineWidth, pickFlow, placeFlow, sampleRoute, type FlowLink, type Point } from './flowLayout';

/* ── Process city ──────────────────────────────────────────────────────────
 *
 * The process map as a city. The street plan is the map's own layout laid on
 * the ground, so work enters at Start, moves along the streets to End, and no
 * street runs under a building it has nothing to do with.
 *
 * Height is the average wait before a step and the base area is how many waits
 * were measured there, so a building's volume is the total time work waits.
 *
 * It is a small 3D model drawn in SVG with its own projection. Each frame
 * projects about 8 corners per building and sorts them back to front, which
 * is cheap for the size guard below, so there is no GPU context and nothing
 * runs while the city stands still.
 */

type Metric = 'duration' | 'frequency';
type Flag = 'crit' | 'med' | 'few' | 'low';
type Show = 'main' | 'all';

/** Size guard. Past this many activities the city shows the busiest ones. */
const MAX_BUILDINGS = 120;
/** Side of the busiest building and of the smallest one, in grid units. */
const FOOT = 0.62;
const MIN_FOOT = 0.2;
/** Tallest building, in grid units. */
const MAX_TOWER = 3.6;
// The page gives the stage the room left on screen, which is short on a laptop.
const STAGE_H = 260;
/** Layout units per grid unit. */
const GRID = 100;
/** Room under each building in the layout. */
const LOT = { width: 100, height: 62 };

interface View {
  azimuth: number;
  elevation: number;
  zoom: number;
  /** Shift of the whole city on screen, in pixels. */
  panX: number;
  panY: number;
}

/** Opens with the longer side of the city across the screen. */
const openingView = (half?: { x: number; z: number }): View => ({
  azimuth: half && half.z > half.x * 1.1 ? Math.PI / 2 - 0.3 : 0.36,
  elevation: 0.72,
  zoom: 1,
  panX: 0,
  panY: 0,
});
const MIN_ELEV = 0.25;
const MAX_ELEV = 1.35;

interface Placed {
  node: ProcessNode;
  /** World position of the footprint centre. The process runs along x. */
  x: number;
  z: number;
}

interface Street {
  link: FlowLink;
  /** Ground route from the earlier step to the later one, as x, z. */
  route: [number, number][];
}

interface City {
  placed: Placed[];
  streets: Street[];
  gates: { id: string; label: string; x: number; z: number; route: { id: string; pts: [number, number][]; n: number }[] }[];
  half: { x: number; z: number };
  busiestStreet: number;
}

/**
 * Every step in blocks: rows in process order, from the back left to the
 * front right. A street plan for 40 steps or more would leave the buildings
 * too small to read, so streets only show for the building in hand.
 */
function buildBlocks(nodes: ProcessNode[], edges: ProcessEdge[]): City {
  const rank = flowOrder(nodes, edges);
  const order = [...nodes].sort((a, b) => rank.get(a.id)! - rank.get(b.id)!);
  const cols = Math.max(2, Math.ceil(Math.sqrt(order.length * 1.7)));
  const rows = Math.ceil(order.length / cols);
  const placed = order.map((node, i) => ({
    node,
    x: (i % cols) - (cols - 1) / 2,
    z: (Math.floor(i / cols) - (rows - 1) / 2) * 1.2,
  }));
  const at = new Map(placed.map((p) => [p.node.id, p]));
  const pairs = new Map<string, FlowLink>();
  for (const e of edges) {
    if (e.source === e.target || !at.has(e.source) || !at.has(e.target)) continue;
    const forward = rank.get(e.source)! < rank.get(e.target)!;
    const [a, b] = forward ? [e.source, e.target] : [e.target, e.source];
    const link = pairs.get(`${a}\n${b}`) ?? { a, b, down: null, up: null, n: 0 };
    link[forward ? 'down' : 'up'] = e;
    link.n += e.frequency;
    pairs.set(`${a}\n${b}`, link);
  }
  const streets = [...pairs.values()].map((link): Street => {
    const p = at.get(link.a)!;
    const q = at.get(link.b)!;
    // Stop short of both buildings, so the arrowheads stay in sight.
    const len = Math.hypot(q.x - p.x, q.z - p.z) || 1;
    const dx = ((q.x - p.x) / len) * 0.36;
    const dz = ((q.z - p.z) / len) * 0.36;
    return {
      link,
      route: [
        [p.x + dx, p.z + dz],
        [q.x - dx, q.z - dz],
      ],
    };
  });
  return {
    placed,
    streets,
    gates: [],
    half: { x: (cols - 1) / 2 + 0.55, z: ((rows - 1) / 2) * 1.2 + 0.6 },
    busiestStreet: streets.reduce((m, st) => Math.max(m, st.link.n), 1),
  };
}

/** The map's selection, placed on the ground. */
function buildCity(nodes: ProcessNode[], edges: ProcessEdge[], keep: Set<string>, complete: boolean): City {
  const sel = pickFlow(nodes, edges, DEFAULT_DETAIL, { keep, complete });
  const gateIds = [START_ID, END_ID].filter((id) => sel.terminals.some((t) => t.a === id || t.b === id));
  const place = placeFlow(
    [...sel.nodes.map((n) => ({ id: n.id, ...LOT })), ...gateIds.map((id) => ({ id, width: 60, height: 40 }))],
    [...sel.links, ...sel.terminals].map((l) => ({ a: l.a, b: l.b, n: l.n ?? 1, label: { width: 16, height: 10 } })),
  );
  // The layout runs down the page. On the ground that is along x.
  const ground = (p: Point): [number, number] => [(p.y - place.height / 2) / GRID, (p.x - place.width / 2) / GRID];
  const routes = new Map(place.links.map((l) => [`${l.a}\n${l.b}`, sampleRoute(l).map(ground)]));
  const route = (a: string, b: string) => routes.get(`${a}\n${b}`) ?? [];
  return {
    placed: sel.nodes.map((node) => {
      const [x, z] = ground(place.nodes.get(node.id)!);
      return { node, x, z };
    }),
    streets: sel.links.map((link) => ({ link, route: route(link.a, link.b) })),
    gates: gateIds.map((id) => {
      const [x, z] = ground(place.nodes.get(id)!);
      return {
        id,
        label: id === START_ID ? 'Start' : 'End',
        x,
        z,
        route: sel.terminals
          .filter((t) => t.a === id || t.b === id)
          .map((t) => ({ id: t.a === id ? t.b : t.a, pts: route(t.a, t.b), n: t.n ?? 1 })),
      };
    }),
    half: { x: place.height / 2 / GRID + 0.25, z: place.width / 2 / GRID + 0.1 },
    busiestStreet: sel.links.reduce((m, l) => Math.max(m, l.n), 1),
  };
}

/** Light comes from a fixed direction in the world, so faces shade as the city turns. */
const LIGHT = { x: -0.55, z: -0.8 };
const NORMALS = [
  [0, -1],
  [1, 0],
  [0, 1],
  [-1, 0],
] as const;

type Screen = { sx: number; sy: number };

function insidePolygon(poly: Screen[], x: number, y: number): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const a = poly[i];
    const b = poly[j];
    if (a.sy > y !== b.sy > y && x < ((b.sx - a.sx) * (y - a.sy)) / (b.sy - a.sy) + a.sx) inside = !inside;
  }
  return inside;
}

const FLAG_LABEL: Record<Flag, string> = {
  crit: 'Critical bottleneck',
  med: 'Medium bottleneck',
  few: 'Few waits measured',
  low: 'Not flagged',
};

interface ProcessCityCanvasProps {
  nodes: ProcessNode[];
  edges: ProcessEdge[];
  /** Kept for callers that still pass it. The stage sizes itself now. */
  heightClass?: string;
  /** Defaults to the :eventLogId route param. */
  eventLogId?: string;
  /** Defaults to the active filter chips. */
  filters?: ProcessFilter;
  /** Toolbar and side column of the process page's view frame. */
  slots?: ViewSlots;
  /** The edges are every hand-off in the log, not a model's. */
  complete?: boolean;
}

export default function ProcessCityCanvas({
  nodes: allNodes,
  edges: allEdges,
  eventLogId: logIdProp,
  slots,
  complete = false,
}: ProcessCityCanvasProps) {
  const params = useParams<{ eventLogId: string }>();
  const eventLogId = logIdProp ?? params.eventLogId ?? '';
  const [, setSearchParams] = useSearchParams();
  const [metric, setMetric] = useState<Metric>('duration');
  const [show, setShow] = useState<Show>('main');
  const [selId, setSelId] = useState<string | null>(null);
  const [hoverId, setHoverId] = useState<string | null>(null);
  const [view, setView] = useState<View>(() => openingView());
  const stageRef = useRef<HTMLDivElement>(null);
  const [stageW, setStageW] = useState(800);
  const [stageH, setStageH] = useState(STAGE_H);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => {
      setStageW(Math.max(280, Math.round(e.contentRect.width)));
      setStageH(Math.max(STAGE_H, Math.round(e.contentRect.height)));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // Bottleneck flags colour the buildings. The same numbers as the
  // Performance tab, so "Critical" here means critical there.
  const { data: bottlenecks, error: ratingError } = useAnalysisData<BottleneckResponse>(
    eventLogId,
    'city_bottlenecks',
    mining.getBottlenecks,
    'Failed to load bottlenecks',
    { applyFilters: true },
  );

  const { nodes, trimmed } = useMemo(() => {
    if (allNodes.length <= MAX_BUILDINGS) return { nodes: allNodes, trimmed: 0 };
    const keep = [...allNodes].sort((a, b) => b.frequency - a.frequency).slice(0, MAX_BUILDINGS);
    return { nodes: keep, trimmed: allNodes.length - keep.length };
  }, [allNodes]);

  const edges = useMemo(() => {
    if (!trimmed) return allEdges;
    const ids = new Set(nodes.map((n) => n.id));
    return allEdges.filter((e) => ids.has(e.source) && ids.has(e.target));
  }, [allEdges, nodes, trimmed]);

  const info = useMemo(() => {
    const byLabel = new Map((bottlenecks?.bottlenecks ?? []).map((b) => [b.activity, b]));
    const m = new Map<string, { flag: Flag; wait: number | null; waits: number }>();
    for (const n of nodes) {
      const b = byLabel.get(n.label);
      let flag: Flag = 'low';
      if (b?.too_few_events) flag = 'few';
      else if (b?.severity === 'critical' || b?.severity === 'high') flag = 'crit';
      else if (b?.severity === 'medium') flag = 'med';
      // The first step of a case has no wait before it, so a step can run
      // far more often than it waits.
      m.set(n.id, { flag, wait: b?.avg_duration ?? n.avg_duration ?? null, waits: b?.frequency ?? n.frequency });
    }
    return m;
  }, [bottlenecks, nodes]);

  const flagged = useMemo(
    () => new Set(nodes.filter((n) => ['crit', 'med'].includes(info.get(n.id)?.flag ?? '')).map((n) => n.id)),
    [nodes, info],
  );
  const city = useMemo(
    () =>
      nodes.length === 0
        ? null
        : show === 'all'
          ? buildBlocks(nodes, edges)
          : buildCity(nodes, edges, flagged, complete && !trimmed),
    [nodes, edges, show, flagged, complete, trimmed],
  );

  // A different set of steps is a different city: look at it from its front.
  useEffect(() => {
    if (city) setView(openingView(city.half));
  }, [city]);

  const dur = metric === 'duration';
  const value = useCallback(
    (n: ProcessNode) => (dur ? info.get(n.id)?.wait ?? 0 : n.frequency),
    [dur, info],
  );

  // Heights are proportional. One extreme value would press every other
  // building flat, so a building far above the rest is cut and marked.
  const ceiling = useMemo(() => {
    const top = (city?.placed ?? []).map((p) => value(p.node)).sort((a, b) => b - a);
    if (top.length === 0 || top[0] <= 0) return 1;
    for (let i = 0; i < Math.min(2, top.length - 1); i++) if (top[i] <= top[i + 1] * 2.5) return top[i] * (i > 0 ? 1.35 : 1);
    return top.length > 2 ? Math.max(top[2] * 1.35, top[0] / 20) : top[0];
  }, [city, value]);

  const sel = selId && city?.placed.some((p) => p.node.id === selId) ? selId : null;
  const selNode = city?.placed.find((p) => p.node.id === sel)?.node ?? null;

  const neighbours = useMemo(() => {
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const rows = (pick: (e: ProcessEdge) => string | null) =>
      edges
        .map((e) => ({ id: pick(e), n: e.frequency }))
        .filter((r): r is { id: string; n: number } => r.id !== null && byId.has(r.id))
        .sort((a, b) => b.n - a.n)
        .slice(0, 5)
        .map((r) => ({ node: byId.get(r.id)!, n: r.n }));
    return {
      inN: rows((e) => (e.target === sel && e.source !== sel ? e.source : null)),
      outN: rows((e) => (e.source === sel && e.target !== sel ? e.target : null)),
    };
  }, [edges, sel, nodes]);

  /** Picks a building from a list. It may be one the short view leaves out. */
  const pick = useCallback(
    (id: string) => {
      if (!city?.placed.some((p) => p.node.id === id)) setShow('all');
      setSelId(id);
    },
    [city],
  );
  const toggle = useCallback((id: string) => setSelId((cur) => (cur === id ? null : id)), []);

  // ── Camera controls ────────────────────────────────────────────────────
  const nudge = useCallback(
    (d: { azimuth?: number; elevation?: number; zoom?: number; at?: { x: number; y: number }; panX?: number; panY?: number }) =>
      setView((v) => {
        const zoom = Math.max(0.5, Math.min(4, v.zoom * (d.zoom ?? 1)));
        const f = zoom / v.zoom;
        // Zoom keeps the point under the pointer in place.
        const at = d.at ?? { x: 0, y: 0 };
        return {
          azimuth: v.azimuth + (d.azimuth ?? 0),
          elevation: Math.max(MIN_ELEV, Math.min(MAX_ELEV, v.elevation + (d.elevation ?? 0))),
          zoom,
          panX: at.x - (at.x - v.panX) * f + (d.panX ?? 0),
          panY: at.y - (at.y - v.panY) * f + (d.panY ?? 0),
        };
      }),
    [],
  );

  const drag = useRef<{ x: number; y: number; moved: boolean; id: number } | null>(null);
  const suppressClick = useRef(false);
  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    suppressClick.current = false;
    drag.current = { x: e.clientX, y: e.clientY, moved: false, id: e.pointerId };
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x;
    const dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) < 4) return;
    if (!d.moved) {
      d.moved = true;
      e.currentTarget.setPointerCapture(d.id);
    }
    d.x = e.clientX;
    d.y = e.clientY;
    if (e.shiftKey) nudge({ panX: dx, panY: dy });
    else nudge({ azimuth: dx * 0.008, elevation: dy * 0.006 });
  };
  const onPointerUp = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    drag.current = null;
    if (!d?.moved) return;
    e.currentTarget.releasePointerCapture(d.id);
    // The click that ends a drag must not select anything.
    suppressClick.current = true;
  };
  const onWheel = (e: WheelEvent<HTMLDivElement>) => {
    if (!e.ctrlKey && Math.abs(e.deltaY) < 1) return;
    const r = e.currentTarget.getBoundingClientRect();
    nudge({ zoom: e.deltaY < 0 ? 1.1 : 1 / 1.1, at: { x: e.clientX - r.left - r.width / 2, y: e.clientY - r.top - r.height / 2 } });
  };
  // React attaches wheel listeners as passive; stop the page scrolling while
  // the pointer zooms the city.
  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const block = (ev: globalThis.WheelEvent) => ev.preventDefault();
    el.addEventListener('wheel', block, { passive: false });
    return () => el.removeEventListener('wheel', block);
  }, []);
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = { ArrowLeft: { azimuth: -0.15 }, ArrowRight: { azimuth: 0.15 }, ArrowUp: { elevation: 0.08 }, ArrowDown: { elevation: -0.08 } }[
      e.key
    ];
    if (step) {
      e.preventDefault();
      nudge(step);
    } else if (e.key === '+' || e.key === '=') nudge({ zoom: 1.15 });
    else if (e.key === '-') nudge({ zoom: 1 / 1.15 });
    else if (e.key === '0') setView(openingView(city?.half));
    else if (e.key === 'Escape') setSelId(null);
  };

  if (!city) {
    return <p className="py-16 text-center text-[13px] text-fg-muted">No activities to build a city from.</p>;
  }

  // ── Project the scene ─────────────────────────────────────────────────
  const { half } = city;
  const waitsOf = (n: ProcessNode) => info.get(n.id)?.waits ?? 0;
  const maxWaits = city.placed.reduce((m, p) => Math.max(m, waitsOf(p.node)), 1);
  const tower = (n: ProcessNode) => {
    const v = value(n);
    const cut = v > ceiling;
    return { h: 0.05 + (MAX_TOWER * Math.min(v, ceiling)) / ceiling, cut };
  };
  const side = (n: ProcessNode) => (dur ? Math.max(MIN_FOOT, FOOT * Math.sqrt(waitsOf(n) / maxWaits)) : 0.42);

  /** Orthographic camera: turn by the azimuth, then tilt by the elevation. */
  const turn = (v: View) => {
    const ca = Math.cos(v.azimuth);
    const sa = Math.sin(v.azimuth);
    const se = Math.sin(v.elevation);
    const ce = Math.cos(v.elevation);
    return (x: number, y: number, z: number) => {
      const rz = x * sa + z * ca;
      return { x: x * ca - z * sa, y: rz * se - y * ce, depth: rz };
    };
  };
  const extent = (v: View) => {
    const t = turn(v);
    const pts = [
      ...[-1, 1].flatMap((i) => [-1, 1].map((j) => t(i * half.x, 0, j * half.z))),
      ...city.placed.map((p) => t(p.x, tower(p.node).h, p.z)),
    ];
    const xs = pts.map((p) => p.x);
    const ys = pts.map((p) => p.y);
    return { x1: Math.min(...xs), x2: Math.max(...xs), y1: Math.min(...ys), y2: Math.max(...ys) };
  };
  // The size is set for the opening view, so the city doesn't breathe as it
  // turns. The top margin leaves room for the names.
  const open = extent(openingView(half));
  const scale = Math.max(8, Math.min((stageW - 70) / (open.x2 - open.x1), (stageH - 110) / (open.y2 - open.y1), 150)) * view.zoom;
  const now = extent(view);
  const cam = turn(view);
  const ox = stageW / 2 + view.panX - ((now.x1 + now.x2) / 2) * scale;
  const oy = stageH / 2 + 28 + view.panY - ((now.y1 + now.y2) / 2) * scale;
  const P = (x: number, y: number, z: number) => {
    const q = cam(x, y, z);
    return { sx: ox + q.x * scale, sy: oy + q.y * scale, depth: q.depth };
  };

  /** In the block view a building shows its busiest streets only. */
  const mainLinks = new Set(
    show === 'all' && sel
      ? city.streets
          .filter((s) => s.link.a === sel || s.link.b === sel)
          .sort((a, b) => b.link.n - a.link.n)
          .slice(0, 6)
          .map((s) => s.link)
      : [],
  );
  const isMain = (l: FlowLink) => mainLinks.has(l);
  const linked = new Set<string>();
  if (sel)
    for (const { link } of city.streets)
      if ((link.a === sel || link.b === sel) && (show === 'main' || isMain(link))) linked.add(link.a === sel ? link.b : link.a);

  const baseColour = (n: ProcessNode): string => {
    if (!dur) return mix(TOKEN.info, 70, TOKEN.surface2);
    const f = info.get(n.id)?.flag ?? 'low';
    if (f === 'crit') return TOKEN.accent;
    if (f === 'med') return mix(TOKEN.accent, 50, TOKEN.surface2);
    if (f === 'few') return mix(TOKEN.fg, 14, TOKEN.surface2);
    return mix(TOKEN.fg, 34, TOKEN.surface2);
  };

  const buildings = city.placed
    .map((p) => {
      const { h, cut } = tower(p.node);
      const s = side(p.node) / 2;
      const corners = [
        [p.x - s, p.z - s],
        [p.x + s, p.z - s],
        [p.x + s, p.z + s],
        [p.x - s, p.z + s],
      ];
      const ring = (y: number) => corners.map(([x, z]) => P(x, y, z));
      const base = ring(0);
      const top = ring(h);
      const colour = baseColour(p.node);
      // Side i runs from corner i to i+1 and is visible when its outward
      // normal points at the viewer.
      const ca = Math.cos(view.azimuth);
      const sa = Math.sin(view.azimuth);
      const faces = NORMALS.map(([nx, nz], i) => ({ i, nx, nz })).filter(({ nx, nz }) => nx * sa + nz * ca > 0.001);
      const wall = (lo: Screen[], hi: Screen[], fill: (lit: number) => string) =>
        faces.map(({ i, nx, nz }) => {
          const j = (i + 1) % 4;
          return { pts: [lo[i], lo[j], hi[j], hi[i]], fill: fill(Math.max(0, -(nx * LIGHT.x + nz * LIGHT.z))) };
        });
      const sides = wall(base, top, (lit) => mix(colour, 62 + lit * 38, 'black'));
      // The gap in a building that is drawn shorter than its number.
      const gap = cut ? wall(ring(h * 0.78), ring(h * 0.84), () => TOKEN.surface2) : [];
      return { p, h, cut, top, base, sides, gap, colour, depth: P(p.x, 0, p.z).depth, roof: P(p.x, h, p.z) };
    })
    .sort((a, b) => a.depth - b.depth || a.p.x - b.p.x);

  const covers = (b: (typeof buildings)[number], x: number, y: number) =>
    insidePolygon(b.top, x, y) || b.sides.some((f) => insidePolygon(f.pts, x, y));
  const boxOf = (b: (typeof buildings)[number]) => {
    const all = [...b.top, ...b.base];
    return {
      x1: Math.min(...all.map((q) => q.sx)),
      x2: Math.max(...all.map((q) => q.sx)),
      y1: Math.min(...all.map((q) => q.sy)),
      y2: Math.max(...all.map((q) => q.sy)),
    };
  };
  // Buildings in front of the selected one turn to glass.
  const chosen = buildings.find((b) => b.p.node.id === sel);
  const glass = new Set<string>();
  if (chosen) {
    const c = boxOf(chosen);
    for (const b of buildings) {
      if (b === chosen || b.depth <= chosen.depth) continue;
      const q = boxOf(b);
      if (q.x1 < c.x2 && q.x2 > c.x1 && q.y1 < c.y2 && q.y2 > c.y1) glass.add(b.p.node.id);
    }
  }

  /** The building at a point: the selected one shows through glass. */
  const hit = (x: number, y: number): string | null => {
    for (let i = buildings.length - 1; i >= 0; i--) {
      const b = buildings[i];
      if (covers(b, x, y) && !(glass.has(b.p.node.id) && chosen && covers(chosen, x, y))) return b.p.node.id;
    }
    return null;
  };
  const onStageClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (suppressClick.current) {
      suppressClick.current = false;
      return;
    }
    const r = e.currentTarget.getBoundingClientRect();
    const id = hit(e.clientX - r.left, e.clientY - r.top);
    // Empty ground clears the selection, a second click on a building too.
    if (id) toggle(id);
    else setSelId(null);
  };
  const onStageHover = (e: React.MouseEvent<HTMLDivElement>) => {
    if (drag.current?.moved) return;
    const r = e.currentTarget.getBoundingClientRect();
    setHoverId(hit(e.clientX - r.left, e.clientY - r.top));
  };

  const metricText = (n: ProcessNode) => {
    if (!dur) return `${formatNumber(n.frequency)} ${pluralWord(n.frequency, 'run')}`;
    const w = info.get(n.id)?.wait;
    return w == null ? 'No wait measured' : formatDuration(w);
  };

  // Every building has its name above the roof. Names that would cover one
  // another move up on a thin stem. When there is no room left, the least
  // important names wait until the pointer is on their building.
  const labels = (() => {
    // With every step shown there is no room for all names: the biggest
    // buildings get theirs first and may cover the roof of a small one.
    const big = new Set(
      show === 'all'
        ? [...buildings]
            .sort((a, b) => value(b.p.node) * waitsOf(b.p.node) - value(a.p.node) * waitsOf(a.p.node))
            .slice(0, 8)
            .map((b) => b.p.node.id)
        : [],
    );
    const weight = (id: string) =>
      id === hoverId ? 5 : id === sel ? 4 : linked.has(id) ? 3 : sel ? 0 : flagged.has(id) || big.has(id) ? 2 : 1;
    const order = [...buildings].sort(
      (a, b) => weight(b.p.node.id) - weight(a.p.node.id) || value(b.p.node) - value(a.p.node),
    );
    // Start and End keep their place on the ground.
    const boxes = city.gates.map((g) => {
      const c = P(g.x, 0, g.z);
      return { owner: g.id, x1: c.sx - 18, x2: c.sx + 18, y1: c.sy - 9, y2: c.sy + 9 };
    });
    // A name may not hide another building's roof, or it can't be clicked.
    for (const b of buildings) {
      const xs = b.top.map((q) => q.sx);
      const ys = b.top.map((q) => q.sy);
      const h = Math.min(8, b.h * scale * Math.cos(view.elevation));
      boxes.push({ owner: b.p.node.id, x1: Math.min(...xs), x2: Math.max(...xs), y1: Math.min(...ys), y2: Math.max(...ys) + h });
    }
    const out: { b: (typeof buildings)[number]; x: number; bottom: number; stem: number; rows: string[] }[] = [];
    for (const b of order) {
      const n = b.p.node;
      const rows = wrapName(n.label);
      const w = Math.max(...rows.map((l) => l.length * 6.2), metricText(n).length * 6.4) + 10;
      const h = 5 + rows.length * 13 + 13;
      const x = Math.max(w / 2 + 4, Math.min(stageW - w / 2 - 4, b.roof.sx));
      let bottom = b.roof.sy - 7;
      const must = n.id === sel || n.id === hoverId || linked.has(n.id);
      const front = must || big.has(n.id);
      if (show === 'all' && !front && value(n) < ceiling * 0.1) continue;
      let ok = false;
      for (let tries = 0; tries < 14; tries++) {
        const clash = boxes.find((r) => r.owner !== n.id && !(front && r.owner && !big.has(r.owner)) && x - w / 2 < r.x2 + 3 && x + w / 2 > r.x1 - 3 && bottom - h < r.y2 && bottom > r.y1);
        if (!clash) {
          ok = bottom - h > 2;
          break;
        }
        bottom = clash.y1 - 3;
      }
      if (!must && (!ok || (sel && !linked.has(n.id)) || b.roof.sy - bottom > (show === 'main' ? 240 : 110))) continue;
      if (!ok) bottom = Math.max(h + 4, b.roof.sy - 7);
      boxes.push({ owner: '', x1: x - w / 2, x2: x + w / 2, y1: bottom - h, y2: bottom });
      out.push({ b, x, bottom, stem: b.roof.sy - bottom, rows });
    }
    return out;
  })();

  const legend = dur && bottlenecks
    ? [
        { colour: TOKEN.accent, label: 'Critical bottleneck' },
        { colour: mix(TOKEN.accent, 50, TOKEN.surface2), label: 'Medium' },
        { colour: mix(TOKEN.fg, 34, TOKEN.surface2), label: 'Not flagged' },
      ]
    : [];

  const selInfo = sel ? info.get(sel) : undefined;
  const selFlag = selInfo?.flag ?? 'low';
  const openMap = () =>
    setSearchParams(
      (prev) => {
        const p = new URLSearchParams(prev);
        p.set('tab', 'map');
        if (selNode) p.set('activity', selNode.label);
        return p;
      },
      { replace: true },
    );
  const pts = (list: Screen[]) => list.map((q) => `${q.sx.toFixed(1)},${q.sy.toFixed(1)}`).join(' ');
  const degrees = Math.round((((view.azimuth * 180) / Math.PI) % 360 + 360) % 360);
  const px = Math.min(1.5, scale / 75);

  /** An arrowhead lying on the ground at the end of a route. */
  const head = (route: [number, number][], atEnd: boolean, width: number) => {
    const tip = atEnd ? route[route.length - 1] : route[0];
    const from = atEnd ? route[route.length - 2] : route[1];
    const len = Math.hypot(tip[0] - from[0], tip[1] - from[1]) || 1;
    const ux = (tip[0] - from[0]) / len;
    const uz = (tip[1] - from[1]) / len;
    const l = 0.1 + width * 0.012;
    const w = 0.05 + width * 0.009;
    const bx = tip[0] - ux * l;
    const bz = tip[1] - uz * l;
    return pts([P(tip[0], 0, tip[1]), P(bx - uz * w, 0, bz + ux * w), P(bx + uz * w, 0, bz - ux * w)]);
  };

  // Totals need the number of waits, which comes with the ratings.
  const ranking = (dur && !bottlenecks ? [] : [...city.placed])
    .map((p) => ({ node: p.node, n: value(p.node) * (dur ? waitsOf(p.node) : 1) }))
    .filter((r) => r.n > 0)
    .sort((a, b) => b.n - a.n)
    .slice(0, 6);
  const rankTop = ranking[0]?.n ?? 1;
  const anyCut = buildings.some((b) => b.cut);

  return (
    <>
      <InSlot slots={slots} name="toolbar">
        <SegmentedControl
          label="Height by"
          showLabel
          variant="muted"
          value={metric}
          onChange={setMetric}
          options={[
            { value: 'duration', label: 'Wait time' },
            { value: 'frequency', label: 'Frequency' },
          ]}
        />
        <SegmentedControl
          label="Steps"
          variant="muted"
          value={show}
          onChange={setShow}
          options={[
            { value: 'main', label: 'Main steps', title: 'The same steps the map shows at medium detail' },
            { value: 'all', label: `All ${formatNumber(nodes.length)}` },
          ]}
        />
        <div className="ml-auto flex items-center gap-1.5">
          <Button size="sm" iconOnly aria-label="Turn left" title="Turn left (left arrow)" icon={<RotateCcw size={15} />} onClick={() => nudge({ azimuth: -Math.PI / 8 })} />
          <Button size="sm" iconOnly aria-label="Turn right" title="Turn right (right arrow)" icon={<RotateCw size={15} />} onClick={() => nudge({ azimuth: Math.PI / 8 })} />
          <Button size="sm" iconOnly aria-label="Zoom out" icon={<Minus size={15} />} onClick={() => nudge({ zoom: 1 / 1.2 })} />
          <Button size="sm" iconOnly aria-label="Zoom in" icon={<Plus size={15} />} onClick={() => nudge({ zoom: 1.2 })} />
          <Button size="sm" onClick={() => setView(openingView(half))} className="px-2.5">
            Reset view
          </Button>
        </div>
      </InSlot>

      <section aria-label="Process city" className="flex min-h-0 flex-1 flex-col">
        <div
          ref={stageRef}
          role="application"
          aria-roledescription="3D city"
          aria-label={`Process city, turned ${degrees} degrees. Drag or use the arrow keys to turn and tilt, plus and minus to zoom, 0 to reset, Escape to clear the selection.`}
          tabIndex={0}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => (drag.current = null)}
          onClick={onStageClick}
          onMouseMove={onStageHover}
          onMouseLeave={() => setHoverId(null)}
          onWheel={onWheel}
          onKeyDown={onKeyDown}
          className={`relative flex-1 touch-none select-none overflow-hidden outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent ${
            hoverId ? 'cursor-pointer' : 'cursor-grab active:cursor-grabbing'
          }`}
          style={{ minHeight: STAGE_H }}
        >
          <svg width={stageW} height={stageH} viewBox={`0 0 ${stageW} ${stageH}`} className="absolute left-0 top-0">
            <polygon
              points={pts([P(-half.x, 0, -half.z), P(half.x, 0, -half.z), P(half.x, 0, half.z), P(-half.x, 0, half.z)])}
              style={{ fill: TOKEN.surface3, stroke: TOKEN.line }}
            />
            {/* Streets, the selected building's last. */}
            {city.gates.flatMap((g) =>
              g.route.map((r) => (
                <polyline
                  key={`${g.id}-${r.id}`}
                  points={pts(r.pts.map(([x, z]) => P(x, 0, z)))}
                  fill="none"
                  strokeWidth={lineWidth(Math.min(r.n, city.busiestStreet), city.busiestStreet) * px}
                  style={{ stroke: mix(TOKEN.fg, sel && sel !== r.id ? 5 : 10, 'transparent') }}
                />
              )),
            )}
            {city.streets
              .filter((s) => show === 'main' || (sel && (s.link.a === sel || s.link.b === sel) && isMain(s.link)))
              .map((s) => ({ s, on: s.link.a === sel || s.link.b === sel }))
              .sort((a, b) => Number(a.on) - Number(b.on) || a.s.link.n - b.s.link.n)
              .map(({ s, on }) => {
                const w = lineWidth(s.link.n, city.busiestStreet);
                const colour = on ? TOKEN.fg : mix(TOKEN.fg, sel ? 9 : 24, TOKEN.surface3);
                return (
                  <g key={`${s.link.a}->${s.link.b}`} style={{ stroke: colour, fill: colour }}>
                    <polyline points={pts(s.route.map(([x, z]) => P(x, 0, z)))} fill="none" strokeLinejoin="round" strokeWidth={w * px} style={{ fill: 'none' }} />
                    {s.link.down && <polygon points={head(s.route, true, w)} stroke="none" style={{ stroke: 'none' }} />}
                    {s.link.up && <polygon points={head(s.route, false, w)} stroke="none" style={{ stroke: 'none' }} />}
                  </g>
                );
              })}
            {city.gates.map((g) => {
              const c = P(g.x, 0, g.z);
              return (
                <g key={g.id}>
                  <ellipse
                    cx={c.sx}
                    cy={c.sy}
                    rx={0.26 * scale}
                    ry={0.26 * scale * Math.sin(view.elevation)}
                    style={{ fill: TOKEN.surface2, stroke: TOKEN.lineStrong }}
                  />
                  <text x={c.sx} y={c.sy + 4} textAnchor="middle" className="text-[11.5px] font-medium" style={{ fill: TOKEN.fg }}>
                    {g.label}
                  </text>
                </g>
              );
            })}
            {buildings.map((b) => {
              const n = b.p.node;
              const on = n.id === sel;
              const faded = glass.has(n.id) ? 0.16 : sel && !on && !linked.has(n.id) ? 0.4 : 1;
              return (
                <g
                  key={n.id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={on}
                  aria-label={`${n.label}, ${dur ? `average wait ${metricText(n)}, ` : ''}${formatNumber(n.frequency)} ${pluralWord(n.frequency, 'run')}`}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      e.stopPropagation();
                      toggle(n.id);
                    }
                  }}
                  opacity={faded}
                  className="outline-none [&:focus-visible>polygon:last-child]:stroke-accent"
                >
                  {b.sides.map((f, i) => (
                    <polygon key={i} points={pts(f.pts)} style={{ fill: f.fill }} />
                  ))}
                  {b.gap.map((f, i) => (
                    <polygon key={`gap${i}`} points={pts(f.pts)} style={{ fill: f.fill }} />
                  ))}
                  <polygon
                    points={pts(b.top)}
                    strokeWidth={2}
                    strokeLinejoin="round"
                    style={{ fill: mix(b.colour, 55, TOKEN.surface2), stroke: on || n.id === hoverId ? TOKEN.fg : 'none' }}
                  />
                </g>
              );
            })}
            {labels.map(({ b, x, bottom, stem }) =>
              stem > 12 ? (
                <line
                  key={`stem-${b.p.node.id}`}
                  x1={b.roof.sx}
                  y1={b.roof.sy}
                  x2={x}
                  y2={bottom}
                  style={{ stroke: TOKEN.lineStrong }}
                />
              ) : null,
            )}
          </svg>
          {labels.map(({ b, x, bottom, rows }) => {
            const n = b.p.node;
            const on = n.id === sel;
            return (
              <span
                key={`label-${n.id}`}
                aria-hidden
                onClick={(e) => {
                  e.stopPropagation();
                  if (!suppressClick.current) toggle(n.id);
                  suppressClick.current = false;
                }}
                className={`absolute flex -translate-x-1/2 -translate-y-full cursor-pointer flex-col items-center whitespace-nowrap rounded-[5px] px-[5px] pb-[2px] pt-[3px] text-center leading-[13px] ${
                  on ? 'z-[3] bg-ink text-ink-fg' : n.id === hoverId ? 'z-[2] bg-surface-2 text-fg shadow-md' : 'z-[1] bg-surface-2/80 text-fg'
                }`}
                style={{ left: x, top: bottom }}
              >
                {rows.map((l, i) => (
                  <span key={i} className="text-[11.5px] font-medium">
                    {l}
                  </span>
                ))}
                <span className={`font-mono text-[10.5px] leading-[13px] ${on ? '' : 'text-fg-secondary'}`}>{metricText(n)}</span>
              </span>
            );
          })}
          <span className="pointer-events-none absolute bottom-2.5 left-3 text-[11.5px] text-fg-muted">
            Drag to turn, Shift and drag to move, scroll to zoom.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-x-[18px] gap-y-2 border-t border-line-divider px-3.5 py-2.5 text-[12px] text-fg-secondary">
          {dur && !bottlenecks && (
            <span role="status">{ratingError ? 'The bottleneck ratings did not load.' : 'Rating the waits…'}</span>
          )}
          {legend.map((g) => (
            <span key={g.label} className="flex items-center gap-1.5">
              <span aria-hidden className="h-3 w-3 rounded-[3px]" style={{ background: g.colour }} />
              {g.label}
            </span>
          ))}
          <span className="text-fg-muted">
            {dur
              ? 'Height: average wait. Base: how many times work waited there. The bigger the building, the more time is lost.'
              : 'Height: how often the step runs.'}
            {show === 'all' && ' Rows run in process order from the back left. Pick a building to see its busiest paths.'}
            {anyCut && ' A gap marks a building that is really taller than drawn.'}
            {trimmed > 0 && ` Covers the ${MAX_BUILDINGS} busiest of ${formatNumber(allNodes.length)} activities.`}
          </span>
        </div>
      </section>

      <InSlot slots={slots} name="aside">
        {selNode ? (
          <aside
            aria-label="Selected building"
            className="flex flex-col gap-3.5 rounded-xl border border-line bg-surface-2 p-[18px] xl:min-h-full"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex min-w-0 flex-col gap-1.5">
                <span className="text-[12px] text-fg-muted">Selected</span>
                <h3 className="break-words text-[20px] font-semibold leading-snug tracking-[-0.02em] text-fg">{selNode.label}</h3>
                <Pill
                  shape="tag"
                  tone={selFlag === 'crit' ? 'critical' : selFlag === 'med' ? 'accent' : 'neutral'}
                  className="self-start"
                >
                  {bottlenecks ? FLAG_LABEL[selFlag] : ratingError ? 'Not rated' : 'Rating…'}
                </Pill>
              </div>
              <Button size="sm" iconOnly aria-label="Clear selection" title="Clear selection (Escape)" icon={<X size={15} />} onClick={() => setSelId(null)} />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <Figure label="Runs" value={formatNumber(selNode.frequency)} />
              <Figure label="Avg wait" value={selInfo?.wait == null ? 'n/a' : formatDuration(selInfo.wait)} />
            </div>
            <NeighbourList title="Comes from" rows={neighbours.inN} onPick={pick} />
            <NeighbourList title="Goes to" rows={neighbours.outN} onPick={pick} />
            <div className="mt-auto flex flex-col gap-2">
              <Button variant="primary" size="lg" onClick={openMap}>
                Open on the map
              </Button>
              {eventLogId && (
                <ButtonLink size="lg" to={`/bottlenecks/${eventLogId}?activity=${encodeURIComponent(selNode.label)}`}>
                  Why is it tall?
                </ButtonLink>
              )}
            </div>
          </aside>
        ) : (
          <aside
            aria-label="Biggest buildings"
            className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-[18px] xl:min-h-full"
          >
            <div className="flex flex-col gap-1">
              <h3 className="text-[15px] font-semibold text-fg">{dur ? 'Where work waits most' : 'Busiest steps'}</h3>
              <p className="text-[12.5px] leading-normal text-fg-muted">
                {dur ? 'All waits before a step, added up over the log.' : 'How often each step runs.'} Pick one, or click a building.
              </p>
            </div>
            {dur && !bottlenecks && (
              <p className="text-[13px] text-fg-muted">
                {ratingError ? 'The waits did not load. Reload the page to try again.' : 'Adding up the waits…'}
              </p>
            )}
            <ul className="flex flex-col gap-1">
              {ranking.map((r) => (
                <li key={r.node.id}>
                  <button
                    type="button"
                    onClick={() => pick(r.node.id)}
                    onMouseEnter={() => setHoverId(r.node.id)}
                    onMouseLeave={() => setHoverId(null)}
                    className="flex w-full flex-col gap-1 rounded-md px-1.5 py-1.5 text-left hover:bg-tint"
                  >
                    <span className="flex w-full items-baseline justify-between gap-2 text-[13px]">
                      <span className="min-w-0 truncate text-fg" title={r.node.label}>
                        {r.node.label}
                      </span>
                      <span className="shrink-0 font-mono text-[12px] text-fg-secondary">
                        {dur ? caseYears(r.n) : formatNumber(r.n)}
                      </span>
                    </span>
                    <span aria-hidden className="h-1 rounded-full" style={{ width: `${Math.max(2, (r.n / rankTop) * 100)}%`, background: baseColour(r.node) }} />
                  </button>
                </li>
              ))}
            </ul>
          </aside>
        )}
      </InSlot>
    </>
  );
}

/** Break a name into at most three rows of roughly 17 letters. */
function wrapName(name: string): string[] {
  const rows: string[] = [''];
  for (const word of name.split(/\s+/)) {
    const cur = rows[rows.length - 1];
    if (cur && cur.length + 1 + word.length > 17 && rows.length < 3) rows.push(word);
    else rows[rows.length - 1] = cur ? `${cur} ${word}` : word;
  }
  return rows.map((l) => (l.length > 24 ? `${l.slice(0, 23)}…` : l));
}

/** Total waiting time over many cases, which runs to years on a large log. */
function caseYears(seconds: number): string {
  const years = seconds / (365.25 * 86_400);
  return years >= 2 ? `${formatNumber(Math.round(years))} years` : formatDuration(seconds);
}

function Figure({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-0.5 rounded-lg bg-surface-0 p-2.5">
      <span className="text-[11px] text-fg-muted">{label}</span>
      <span className="font-mono text-[15px] font-medium text-fg">{value}</span>
    </div>
  );
}

function NeighbourList({ title, rows, onPick }: { title: string; rows: { node: ProcessNode; n: number }[]; onPick: (id: string) => void }) {
  if (rows.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <span className="text-[12px] text-fg-muted">{title}</span>
      <ul className="flex flex-col">
        {rows.map((r) => (
          <li key={r.node.id}>
            <button
              type="button"
              onClick={() => onPick(r.node.id)}
              className="flex w-full items-center justify-between gap-2 rounded-md px-1.5 py-1 text-left text-[13px] text-fg hover:bg-tint"
            >
              <span className="min-w-0 truncate" title={r.node.label}>
                {r.node.label}
              </span>
              <span className="font-mono text-[12px] text-fg-secondary">{formatNumber(r.n)}×</span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
