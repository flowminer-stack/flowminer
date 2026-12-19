import { useCallback, useEffect, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type WheelEvent } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { Minus, Plus, RotateCcw, RotateCw } from 'lucide-react';
import type { ProcessNode, ProcessEdge } from '@/types/mining';
import type { BottleneckResponse, ProcessFilter } from '@/types';
import { mining } from '@/api/client';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { simplifyGraph } from '@/utils/simplifyGraph';
import { formatDuration, formatNumber, pluralWord } from '@/utils/format';
import { Button, ButtonLink, Pill, SegmentedControl } from '@/components/ui';
import { TOKEN, mix } from '@/components/MapViz/vizColor';
import { InSlot, type ViewSlots } from '@/components/MapViz/ViewSlots';

/* ── Process city ──────────────────────────────────────────────────────────
 *
 * Every activity is a building on a grid. Height is the average wait before
 * the activity (log scale) or how often it runs. Streets are the busiest
 * paths between activities.
 *
 * The city is a small 3D model drawn in SVG with its own projection: drag to
 * turn it around the vertical axis and tilt it, scroll or use the buttons to
 * zoom, arrow keys do the same from the keyboard. Each frame projects about
 * 8 corners per building and sorts the buildings back to front, which is
 * cheap enough for the size guard below (120 buildings), so there is no GPU
 * context and no render loop running while nothing moves.
 */

type Metric = 'duration' | 'frequency';
type Flag = 'crit' | 'med' | 'few' | 'low';

/** Size guard. Past this many activities the city shows the busiest ones. */
const MAX_BUILDINGS = 120;
/** Footprint side of a building, in grid units. */
const FOOT = 0.46;
/** Tallest building, in grid units. */
const MAX_TOWER = 3.4;
const STAGE_H = 560;

const DEFAULT_VIEW = { azimuth: Math.PI / 4, elevation: 0.62, zoom: 1 };
const MIN_ELEV = 0.25;
const MAX_ELEV = 1.35;

interface Placed {
  node: ProcessNode;
  /** World position of the footprint centre. */
  x: number;
  z: number;
}

/** BFS rank from the start activities. Cycle safe; unreachable go last. */
function ranks(nodes: ProcessNode[], edges: ProcessEdge[]): Map<string, number> {
  const succ = new Map<string, string[]>();
  nodes.forEach((n) => succ.set(n.id, []));
  for (const e of edges) succ.get(e.source)?.push(e.target);
  let starts = nodes.filter((n) => n.is_start).map((n) => n.id);
  if (starts.length === 0) {
    const top = [...nodes].sort((a, b) => b.frequency - a.frequency)[0];
    starts = top ? [top.id] : [];
  }
  const rank = new Map<string, number>();
  const queue: string[] = [];
  for (const s of starts) {
    if (!rank.has(s)) {
      rank.set(s, 0);
      queue.push(s);
    }
  }
  for (let i = 0; i < queue.length; i++) {
    const cur = queue[i];
    const r = rank.get(cur)!;
    for (const t of succ.get(cur) ?? []) {
      if (!rank.has(t)) {
        rank.set(t, r + 1);
        queue.push(t);
      }
    }
  }
  const maxReached = Math.max(0, ...rank.values());
  nodes.forEach((n) => {
    if (!rank.has(n.id)) rank.set(n.id, maxReached + 1);
  });
  return rank;
}

/**
 * Columns follow process progress (BFS rank), rows hold the activities of one
 * rank, busiest in the middle. A rank with more activities than the row
 * budget wraps into extra columns so the city stays roughly square. World
 * coordinates are centred on the origin, one grid step per unit.
 */
function layout(nodes: ProcessNode[], edges: ProcessEdge[]) {
  const rank = ranks(nodes, edges);
  const byRank = new Map<number, ProcessNode[]>();
  for (const n of nodes) {
    const r = rank.get(n.id)!;
    if (!byRank.has(r)) byRank.set(r, []);
    byRank.get(r)!.push(n);
  }
  const maxRows = Math.max(3, Math.round(Math.sqrt(nodes.length * 0.9)));
  const placed: Placed[] = [];
  let col = 0;
  for (const r of [...byRank.keys()].sort((a, b) => a - b)) {
    const arr = byRank.get(r)!.sort((a, b) => b.frequency - a.frequency);
    const cols = Math.ceil(arr.length / maxRows);
    for (let c = 0; c < cols; c++) {
      const chunk = arr.slice(c * maxRows, (c + 1) * maxRows);
      const order: ProcessNode[] = [];
      chunk.forEach((n, i) => (i % 2 === 0 ? order.push(n) : order.unshift(n)));
      const offset = (maxRows - order.length) / 2;
      order.forEach((n, i) => placed.push({ node: n, x: col + c, z: offset + i }));
    }
    col += cols;
  }
  const cx = (col - 1) / 2;
  const cz = (maxRows - 1) / 2;
  for (const p of placed) {
    p.x -= cx;
    p.z -= cz;
  }
  const half = { x: (col - 1) / 2 + 0.7, z: (maxRows - 1) / 2 + 0.7 };
  return { placed, half };
}

interface View {
  azimuth: number;
  elevation: number;
  zoom: number;
}

/**
 * Orthographic camera. The ground turns by the azimuth, then tilts by the
 * elevation: at 90 degrees you look straight down, near 0 from the side.
 * Returns screen x, y and a depth (larger is nearer the viewer).
 */
function makeProjector(view: View, scale: number, ox: number, oy: number) {
  const ca = Math.cos(view.azimuth);
  const sa = Math.sin(view.azimuth);
  const se = Math.sin(view.elevation);
  const ce = Math.cos(view.elevation);
  const s = scale * view.zoom;
  return (x: number, y: number, z: number) => {
    const rx = x * ca - z * sa;
    const rz = x * sa + z * ca;
    return { sx: ox + rx * s, sy: oy + rz * se * s - y * ce * s, depth: rz };
  };
}

/** Light comes from a fixed direction in the world, so faces shade as the city turns. */
const LIGHT = { x: -0.55, z: -0.8 };

const FLAG_LABEL: Record<Flag, string> = {
  crit: 'Critical bottleneck',
  med: 'Medium bottleneck',
  few: 'Few waits measured',
  low: 'Not flagged',
};

interface ProcessCityCanvasProps {
  nodes: ProcessNode[];
  edges: ProcessEdge[];
  /** Cap on streets drawn, keeping the city readable (default 60). */
  maxStreets?: number;
  /** Kept for callers that still pass it. The stage sizes itself now. */
  heightClass?: string;
  /** Defaults to the :eventLogId route param. */
  eventLogId?: string;
  /** Defaults to the active filter chips. */
  filters?: ProcessFilter;
  /** Toolbar and side column of the process page's view frame. */
  slots?: ViewSlots;
}

export default function ProcessCityCanvas({
  nodes: allNodes,
  edges: allEdges,
  maxStreets = 60,
  eventLogId: logIdProp,
  slots,
}: ProcessCityCanvasProps) {
  const params = useParams<{ eventLogId: string }>();
  const eventLogId = logIdProp ?? params.eventLogId ?? '';
  const [, setSearchParams] = useSearchParams();
  const [metric, setMetric] = useState<Metric>('duration');
  const [selId, setSelId] = useState<string | null>(null);
  const [view, setView] = useState<View>(DEFAULT_VIEW);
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
  const { data: bottlenecks } = useAnalysisData<BottleneckResponse>(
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

  const city = useMemo(() => (nodes.length ? layout(nodes, edges) : null), [nodes, edges]);
  const streets = useMemo(
    () => simplifyGraph(nodes, edges, { maxEdges: maxStreets, keepAllNodes: true }).edges,
    [nodes, edges, maxStreets],
  );

  const info = useMemo(() => {
    const byLabel = new Map((bottlenecks?.bottlenecks ?? []).map((b) => [b.activity, b]));
    const m = new Map<string, { flag: Flag; wait: number | null }>();
    for (const n of nodes) {
      const b = byLabel.get(n.label);
      let flag: Flag = 'low';
      if (b?.too_few_events) flag = 'few';
      else if (b?.severity === 'critical' || b?.severity === 'high') flag = 'crit';
      else if (b?.severity === 'medium') flag = 'med';
      m.set(n.id, { flag, wait: b?.avg_duration ?? n.avg_duration ?? null });
    }
    return m;
  }, [bottlenecks, nodes]);

  const dur = metric === 'duration';
  const maxWait = Math.max(1, ...nodes.map((n) => info.get(n.id)?.wait ?? 0));
  const maxFreq = Math.max(1, ...nodes.map((n) => n.frequency));
  const value = (n: ProcessNode) => (dur ? info.get(n.id)?.wait ?? 0 : n.frequency);
  const towerHeight = (n: ProcessNode) =>
    dur
      ? 0.12 + (MAX_TOWER * Math.log10(1 + value(n))) / Math.log10(1 + maxWait)
      : 0.12 + (MAX_TOWER * n.frequency) / maxFreq;

  const freqHi = Math.round(maxFreq * 0.6);
  const freqLo = Math.round(maxFreq * 0.2);
  const baseColour = (n: ProcessNode): string => {
    if (dur) {
      const f = info.get(n.id)?.flag ?? 'low';
      if (f === 'crit') return TOKEN.accent;
      if (f === 'med') return mix(TOKEN.accent, 50, TOKEN.surface2);
      if (f === 'few') return mix(TOKEN.lineStrong, 70, TOKEN.surface2);
      return TOKEN.lineStrong;
    }
    if (n.frequency > freqHi) return TOKEN.info;
    if (n.frequency > freqLo) return mix(TOKEN.info, 60, TOKEN.surface2);
    return mix(TOKEN.info, 30, TOKEN.surface2);
  };

  // Activities with too few measured waits rank last when picking the
  // default selection and the labels, so a rare outlier doesn't lead.
  const rankValue = (n: ProcessNode) => (dur && info.get(n.id)?.flag === 'few' ? -1 : value(n));

  const defaultSel = useMemo(() => {
    let best: ProcessNode | null = null;
    for (const n of nodes) if (!best || rankValue(n) > rankValue(best)) best = n;
    return best?.id ?? null;
    // value depends on metric and info.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nodes, info, metric]);
  const sel = selId && nodes.some((n) => n.id === selId) ? selId : defaultSel;
  const selNode = nodes.find((n) => n.id === sel) ?? null;

  const neighbours = useMemo(() => {
    const inN = new Set<string>();
    const outN = new Set<string>();
    for (const e of streets) {
      if (e.source === sel && e.target !== sel) outN.add(e.target);
      if (e.target === sel && e.source !== sel) inN.add(e.source);
    }
    const byId = new Map(nodes.map((n) => [n.id, n]));
    const list = (s: Set<string>) =>
      [...s].map((id) => byId.get(id)!).filter(Boolean).sort((a, b) => b.frequency - a.frequency);
    return { inN: list(inN), outN: list(outN) };
  }, [streets, sel, nodes]);

  // ── Camera controls ────────────────────────────────────────────────────
  const clampView = useCallback(
    (v: View): View => ({
      azimuth: v.azimuth,
      elevation: Math.max(MIN_ELEV, Math.min(MAX_ELEV, v.elevation)),
      zoom: Math.max(0.5, Math.min(3, v.zoom)),
    }),
    [],
  );
  const nudge = useCallback(
    (d: Partial<View>) =>
      setView((v) =>
        clampView({
          azimuth: v.azimuth + (d.azimuth ?? 0),
          elevation: v.elevation + (d.elevation ?? 0),
          zoom: v.zoom * (d.zoom ?? 1),
        }),
      ),
    [clampView],
  );

  const drag = useRef<{ x: number; y: number; moved: boolean; id: number } | null>(null);
  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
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
      (e.currentTarget as HTMLDivElement).setPointerCapture(d.id);
    }
    d.x = e.clientX;
    d.y = e.clientY;
    nudge({ azimuth: dx * 0.008, elevation: dy * 0.006 });
  };
  const onPointerUp = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    drag.current = null;
    if (d?.moved) {
      (e.currentTarget as HTMLDivElement).releasePointerCapture(d.id);
      // Swallow the click that ends a drag, so it doesn't select a building.
      const stop = (ev: Event) => {
        ev.stopPropagation();
        window.removeEventListener('click', stop, true);
      };
      window.addEventListener('click', stop, true);
      setTimeout(() => window.removeEventListener('click', stop, true), 0);
    }
  };
  const onWheel = (e: WheelEvent<HTMLDivElement>) => {
    if (!e.ctrlKey && Math.abs(e.deltaY) < 1) return;
    nudge({ zoom: e.deltaY < 0 ? 1.1 : 1 / 1.1 });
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
    else if (e.key === '0') setView(DEFAULT_VIEW);
  };

  if (!city) {
    return <p className="py-16 text-center text-[13px] text-fg-muted">No activities to build a city from.</p>;
  }

  // ── Project the scene ─────────────────────────────────────────────────
  // Fit the city's footprint and tallest tower into the stage at zoom 1, for
  // any angle: the ground diagonal bounds the turned footprint.
  const diag = Math.hypot(city.half.x, city.half.z);
  const fitW = (stageW - 40) / (1.7 * diag);
  const fitH = (stageH - 60) / (1.7 * diag * Math.sin(view.elevation) + MAX_TOWER * Math.cos(view.elevation) + 0.4);
  const scale = Math.max(8, Math.min(fitW, fitH, 110));
  const oy = stageH / 2 + (MAX_TOWER * Math.cos(view.elevation) * scale * view.zoom) / 2 + 10;
  const P = makeProjector(view, scale, stageW / 2, oy);

  const ground = [
    P(-city.half.x, 0, -city.half.z),
    P(city.half.x, 0, -city.half.z),
    P(city.half.x, 0, city.half.z),
    P(-city.half.x, 0, city.half.z),
  ];
  const byId = new Map(city.placed.map((p) => [p.node.id, p]));
  const maxStreetFreq = Math.max(1, ...streets.map((e) => e.frequency));

  const h2 = FOOT / 2;
  const buildings = city.placed
    .map((p) => {
      const h = towerHeight(p.node);
      const corners = [
        [p.x - h2, p.z - h2],
        [p.x + h2, p.z - h2],
        [p.x + h2, p.z + h2],
        [p.x - h2, p.z + h2],
      ];
      const base = corners.map(([x, z]) => P(x, 0, z));
      const top = corners.map(([x, z]) => P(x, h, z));
      const colour = baseColour(p.node);
      // Side faces: edge i runs from corner i to i+1; its outward normal in
      // world space. A face is visible when the normal points at the viewer
      // (positive depth after turning).
      const normals = [
        [0, -1],
        [1, 0],
        [0, 1],
        [-1, 0],
      ];
      const ca = Math.cos(view.azimuth);
      const sa = Math.sin(view.azimuth);
      const sides = normals
        .map(([nx, nz], i) => {
          const facing = nx * sa + nz * ca; // depth component of the turned normal
          if (facing <= 0.001) return null;
          const j = (i + 1) % 4;
          const lit = Math.max(0, -(nx * LIGHT.x + nz * LIGHT.z));
          const fill = mix(colour, 62 + lit * 38, 'black');
          return { pts: [base[i], base[j], top[j], top[i]], fill };
        })
        .filter((f): f is { pts: typeof base; fill: string } => f !== null);
      const centre = P(p.x, 0, p.z);
      const roof = P(p.x, h, p.z);
      return { p, h, top, sides, colour, depth: centre.depth, roof };
    })
    .sort((a, b) => a.depth - b.depth || a.p.x - b.p.x);

  const labelled = new Set(
    [...nodes]
      .sort((a, b) => rankValue(b) - rankValue(a))
      .slice(0, nodes.length > 30 ? 3 : 4)
      .map((n) => n.id),
  );
  if (sel) labelled.add(sel);

  const metricText = (n: ProcessNode) => {
    if (!dur) return `${formatNumber(n.frequency)} ${pluralWord(n.frequency, 'run')}`;
    const w = info.get(n.id)?.wait;
    return w == null ? 'No wait measured' : formatDuration(w);
  };

  // Labels sit above their roofs. Two tall buildings close together put
  // their labels on top of each other ("Record Invoice R" under "Cancel
  // Invoice Receipt"), so each label after the first moves up until it
  // clears the ones already placed. The selected one and the highest
  // ranked go first and stay closest to their buildings.
  const labelTops = (() => {
    const order = buildings
      .filter((b) => labelled.has(b.p.node.id))
      .sort(
        (a, b) =>
          Number(b.p.node.id === sel) - Number(a.p.node.id === sel) || rankValue(b.p.node) - rankValue(a.p.node),
      );
    const placed: { x1: number; x2: number; y1: number; y2: number }[] = [];
    const tops = new Map<string, number>();
    const H = 40;
    for (const b of order) {
      const w = Math.max(b.p.node.label.length * 6.8, metricText(b.p.node).length * 6.6) + 18;
      const x1 = b.roof.sx - w / 2;
      const x2 = b.roof.sx + w / 2;
      let bottom = b.roof.sy - 10;
      for (let guard = 0; guard < placed.length + 1; guard++) {
        const hit = placed.find((r) => x1 < r.x2 && x2 > r.x1 && bottom - H < r.y2 && bottom > r.y1);
        if (!hit) break;
        bottom = hit.y1 - 4;
      }
      placed.push({ x1, x2, y1: bottom - H, y2: bottom });
      tops.set(b.p.node.id, bottom);
    }
    return tops;
  })();


  const legend = dur
    ? [
        { colour: TOKEN.accent, label: 'Critical' },
        { colour: mix(TOKEN.accent, 50, TOKEN.surface2), label: 'Medium' },
        { colour: TOKEN.lineStrong, label: 'Not flagged' },
      ]
    : [
        { colour: TOKEN.info, label: `Over ${formatNumber(freqHi)} ${pluralWord(freqHi, 'run')}` },
        { colour: mix(TOKEN.info, 60, TOKEN.surface2), label: `${formatNumber(freqLo)} to ${formatNumber(freqHi)}` },
        { colour: mix(TOKEN.info, 30, TOKEN.surface2), label: `Under ${formatNumber(freqLo)}` },
      ];

  const selInfo = sel ? info.get(sel) : undefined;
  const selFlag = selInfo?.flag ?? 'low';
  const openMap = () =>
    setSearchParams(
      (prev) => {
        const p = new URLSearchParams(prev);
        p.set('tab', 'map');
        return p;
      },
      { replace: true },
    );
  const pts = (list: { sx: number; sy: number }[]) => list.map((q) => `${q.sx.toFixed(1)},${q.sy.toFixed(1)}`).join(' ');
  const degrees = Math.round((((view.azimuth * 180) / Math.PI) % 360 + 360) % 360);

  return (
    <>
      <InSlot slots={slots} name="toolbar">
        <span className="text-[13px] text-fg-secondary">Height by</span>
        <SegmentedControl
          label="Height by"
          variant="muted"
          value={metric}
          onChange={setMetric}
          options={[
            { value: 'duration', label: 'Wait time' },
            { value: 'frequency', label: 'Frequency' },
          ]}
        />
        <div className="ml-auto flex items-center gap-1.5">
          <Button size="sm" iconOnly aria-label="Turn left" title="Turn left (left arrow)" icon={<RotateCcw size={15} />} onClick={() => nudge({ azimuth: -Math.PI / 8 })} />
          <Button size="sm" iconOnly aria-label="Turn right" title="Turn right (right arrow)" icon={<RotateCw size={15} />} onClick={() => nudge({ azimuth: Math.PI / 8 })} />
          <Button size="sm" iconOnly aria-label="Zoom out" icon={<Minus size={15} />} onClick={() => nudge({ zoom: 1 / 1.2 })} />
          <Button size="sm" iconOnly aria-label="Zoom in" icon={<Plus size={15} />} onClick={() => nudge({ zoom: 1.2 })} />
          <Button size="sm" onClick={() => setView(DEFAULT_VIEW)} className="px-2.5">
            Reset view
          </Button>
          <Button size="sm" onClick={openMap} className="px-2.5">
            Flat map
          </Button>
        </div>
      </InSlot>

      <section aria-label="Process city" className="flex min-h-0 flex-1 flex-col">
        <div
          ref={stageRef}
          role="application"
          aria-roledescription="3D city"
          aria-label={`Process city, turned ${degrees} degrees. Drag or use the arrow keys to turn and tilt, plus and minus to zoom, 0 to reset.`}
          tabIndex={0}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={() => (drag.current = null)}
          onWheel={onWheel}
          onKeyDown={onKeyDown}
          className="relative flex-1 cursor-grab touch-none select-none overflow-hidden outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent active:cursor-grabbing"
          style={{ minHeight: STAGE_H }}
        >
          <svg width={stageW} height={stageH} viewBox={`0 0 ${stageW} ${stageH}`} className="absolute left-0 top-0">
            <polygon points={pts(ground)} style={{ fill: TOKEN.surface3, stroke: TOKEN.line }} />
            {streets.map((e) => {
              const a = byId.get(e.source);
              const b = byId.get(e.target);
              if (!a || !b || a === b) return null;
              const on = e.source === sel || e.target === sel;
              const pa = P(a.x, 0, a.z);
              const pb = P(b.x, 0, b.z);
              return (
                <line
                  key={`${e.source}->${e.target}`}
                  x1={pa.sx}
                  y1={pa.sy}
                  x2={pb.sx}
                  y2={pb.sy}
                  strokeLinecap="round"
                  strokeWidth={Math.max(1.5, Math.min(7, 1.5 + (e.frequency / maxStreetFreq) * 5.5))}
                  style={{ stroke: on ? mix(TOKEN.accent, 55, 'transparent') : mix(TOKEN.fg, 14, 'transparent') }}
                />
              );
            })}
            {buildings.map((b) => {
              const n = b.p.node;
              const on = n.id === sel;
              return (
                <g
                  key={n.id}
                  role="button"
                  tabIndex={0}
                  aria-pressed={on}
                  aria-label={`${n.label}, ${dur ? `average wait ${metricText(n)}` : `${formatNumber(n.frequency)} ${pluralWord(n.frequency, 'run')}`}`}
                  onClick={() => setSelId(n.id)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      e.stopPropagation();
                      setSelId(n.id);
                    }
                  }}
                  className="cursor-pointer outline-none [&:focus-visible>polygon:last-child]:stroke-accent"
                >
                  <title>{n.label}</title>
                  {b.sides.map((f, i) => (
                    <polygon key={i} points={pts(f.pts)} style={{ fill: f.fill }} />
                  ))}
                  <polygon
                    points={pts(b.top)}
                    strokeWidth={2}
                    strokeLinejoin="round"
                    style={{ fill: mix(b.colour, 55, TOKEN.surface2), stroke: on ? TOKEN.fg : 'none' }}
                  />
                </g>
              );
            })}
          </svg>
          {buildings
            .filter((b) => labelled.has(b.p.node.id))
            .map((b) => (
              <span
                key={`label-${b.p.node.id}`}
                className={`pointer-events-none absolute flex -translate-x-1/2 -translate-y-full flex-col items-center gap-px whitespace-nowrap rounded-[7px] bg-surface-2/95 px-2 py-1 shadow-sm ${
                  b.p.node.id === sel ? 'z-[2] outline outline-[1.5px] outline-fg' : 'z-[1]'
                }`}
                style={{ left: b.roof.sx, top: labelTops.get(b.p.node.id) ?? b.roof.sy - 10 }}
              >
                <span className="text-[12px] font-semibold text-fg">{b.p.node.label}</span>
                <span className="font-mono text-[11px] text-fg-secondary">{metricText(b.p.node)}</span>
              </span>
            ))}
          <span className="pointer-events-none absolute bottom-2.5 left-3 text-[11.5px] text-fg-muted">
            Drag to turn, scroll to zoom. Arrow keys work too.
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-x-[18px] gap-y-2 border-t border-line-divider px-3.5 py-2.5 text-[12px] text-fg-secondary">
          {legend.map((g) => (
            <span key={g.label} className="flex items-center gap-1.5">
              <span aria-hidden className="h-3 w-3 rounded-[3px]" style={{ background: g.colour }} />
              {g.label}
            </span>
          ))}
          <span className="ml-auto text-fg-muted">
            {dur ? 'Height uses a log scale, so minutes and months both fit.' : 'Height is proportional to runs.'}
            {trimmed > 0 && ` Showing the ${MAX_BUILDINGS} busiest of ${formatNumber(allNodes.length)} ${pluralWord(allNodes.length, 'activity', 'activities')}.`}
          </span>
        </div>
      </section>

      {selNode && (
        <InSlot slots={slots} name="aside">
          <aside
            aria-label="Selected building"
            className="flex flex-col gap-3.5 rounded-xl border border-line bg-surface-2 p-[18px] xl:min-h-full"
          >
            <div className="flex flex-col gap-1.5">
              <span className="text-[12px] text-fg-muted">Selected</span>
              <h3 className="break-words text-[20px] font-semibold leading-snug tracking-[-0.02em] text-fg">{selNode.label}</h3>
              <Pill
                shape="tag"
                tone={selFlag === 'crit' ? 'critical' : selFlag === 'med' ? 'accent' : 'neutral'}
                className="self-start"
              >
                {FLAG_LABEL[selFlag]}
              </Pill>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div className="flex flex-col gap-0.5 rounded-lg bg-surface-0 p-2.5">
                <span className="text-[11px] text-fg-muted">Runs</span>
                <span className="font-mono text-[15px] font-medium text-fg">{formatNumber(selNode.frequency)}</span>
              </div>
              <div className="flex flex-col gap-0.5 rounded-lg bg-surface-0 p-2.5">
                <span className="text-[11px] text-fg-muted">Avg wait</span>
                <span className="font-mono text-[15px] font-medium text-fg">
                  {selInfo?.wait == null ? 'n/a' : formatDuration(selInfo.wait)}
                </span>
              </div>
            </div>
            <p className="text-[13px] leading-normal text-fg-secondary">
              Click any building to compare. Streets that touch it are the paths in and out on the flat map.
            </p>
            <NeighbourList title="Comes from" nodes={neighbours.inN} onPick={setSelId} />
            <NeighbourList title="Goes to" nodes={neighbours.outN} onPick={setSelId} />
            <div className="mt-auto flex flex-col gap-2">
              <Button variant="primary" size="lg" onClick={openMap}>
                Open on the map
              </Button>
              {eventLogId && (
                <ButtonLink size="lg" to={`/bottlenecks/${eventLogId}`}>
                  Why is it tall?
                </ButtonLink>
              )}
            </div>
          </aside>
        </InSlot>
      )}
    </>
  );
}

function NeighbourList({ title, nodes, onPick }: { title: string; nodes: ProcessNode[]; onPick: (id: string) => void }) {
  if (nodes.length === 0) return null;
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[12px] text-fg-muted">
        {title} <span className="font-mono">({nodes.length})</span>
      </span>
      <div className="flex flex-wrap gap-1.5">
        {nodes.slice(0, 8).map((n) => (
          <button
            key={n.id}
            type="button"
            onClick={() => onPick(n.id)}
            title={`${n.label}, ${formatNumber(n.frequency)} ${pluralWord(n.frequency, 'run')}`}
            className="max-w-full truncate rounded-md border border-line-strong bg-surface-2 px-2 py-1 text-[12px] text-fg-secondary transition-colors hover:bg-surface-3 hover:text-fg"
          >
            {n.label}
          </button>
        ))}
      </div>
    </div>
  );
}
