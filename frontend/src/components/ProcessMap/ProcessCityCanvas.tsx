import { useMemo, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import type { ProcessNode, ProcessEdge } from '@/types/mining';
import type { BottleneckResponse, ProcessFilter } from '@/types';
import { mining } from '@/api/client';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { simplifyGraph } from '@/utils/simplifyGraph';
import { formatDuration, formatNumber } from '@/utils/format';
import { Button, ButtonLink, Pill, SegmentedControl } from '@/components/ui';
import { VizHeader } from '@/components/MapViz/VizHeader';
import { TOKEN, mix } from '@/components/MapViz/vizColor';

/* ── Process city ──────────────────────────────────────────────────────────
 *
 * Every activity is a building on an isometric grid. Height is the average
 * wait before the activity (log scale) or how often it runs. Streets are the
 * busiest paths between activities.
 *
 * This used to be a three.js scene. It is now plain SVG and HTML: a few
 * dozen small elements, no GPU context and no animation loop, so a large log
 * such as BPIC 2019 can't freeze the tab. Logs with more than MAX_BUILDINGS
 * activities show the busiest ones and say so.
 */

type Metric = 'duration' | 'frequency';
type Flag = 'crit' | 'med' | 'few' | 'low';

/** Size guard. Past this many activities the city shows the busiest ones. */
const MAX_BUILDINGS = 120;

// Isometric grid: one step along a column or a row moves W across and H down.
const W = 48;
const H = 28;
// Half-width and half-depth of a building's footprint diamond.
const A = 18;
const B = 10.5;
const MAX_TOWER = 144;
const PAD_X = 40;
const PAD_TOP = 70;
const PAD_BOTTOM = 40;

interface Placed {
  node: ProcessNode;
  col: number;
  row: number;
  /** Footprint centre in stage pixels. */
  x: number;
  y: number;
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
 * rank, busiest in the middle. A rank with more activities than fit in the
 * row budget wraps into extra columns so the city stays roughly square.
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
      // Busiest in the middle row, the rest alternating outwards.
      const order: ProcessNode[] = [];
      chunk.forEach((n, i) => (i % 2 === 0 ? order.push(n) : order.unshift(n)));
      const offset = (maxRows - order.length) / 2;
      order.forEach((n, i) => placed.push({ node: n, col: col + c, row: offset + i, x: 0, y: 0 }));
    }
    col += cols;
  }
  const maxCol = Math.max(0, col - 1);
  const maxRow = maxRows - 1;
  // Project to the stage. x0 puts the left-most corner (col 0, last row) at PAD_X.
  const x0 = PAD_X + A + (maxRow + 0.7) * W;
  const y0 = PAD_TOP + MAX_TOWER + B + 0.7 * 2 * H;
  const project = (c: number, r: number) => ({ x: x0 + (c - r) * W, y: y0 + (c + r) * H });
  for (const p of placed) Object.assign(p, project(p.col, p.row));
  const g = 0.7;
  const corners = [project(-g, -g), project(maxCol + g, -g), project(maxCol + g, maxRow + g), project(-g, maxRow + g)];
  const width = Math.round(project(maxCol + g, -g).x + A + PAD_X);
  const height = Math.round(project(maxCol + g, maxRow + g).y + PAD_BOTTOM);
  return { placed, corners, width, height };
}

interface Faces {
  top: string;
  left: string;
  right: string;
}

function faces(base: string, topPct = 45): Faces {
  return { top: mix(base, topPct, TOKEN.surface2), left: base, right: mix(base, 78, 'black') };
}

const FLAT: Faces = { top: TOKEN.surface2, left: TOKEN.lineStrong, right: mix(TOKEN.fgFaint, 45, TOKEN.surface2) };
const FEW: Faces = { top: TOKEN.surface0, left: mix(TOKEN.lineStrong, 85, TOKEN.surface2), right: mix(TOKEN.fgFaint, 30, TOKEN.surface2) };

const FLAG_LABEL: Record<Flag, string> = {
  crit: 'Critical bottleneck',
  med: 'Medium bottleneck',
  few: 'Few runs',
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
}

export default function ProcessCityCanvas({ nodes: allNodes, edges: allEdges, maxStreets = 60, eventLogId: logIdProp }: ProcessCityCanvasProps) {
  const params = useParams<{ eventLogId: string }>();
  const eventLogId = logIdProp ?? params.eventLogId ?? '';
  const [, setSearchParams] = useSearchParams();
  const [metric, setMetric] = useState<Metric>('duration');
  const [selId, setSelId] = useState<string | null>(null);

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
      ? 6 + (MAX_TOWER * Math.log10(1 + value(n))) / Math.log10(1 + maxWait)
      : 6 + (MAX_TOWER * n.frequency) / maxFreq;

  const freqHi = Math.round(maxFreq * 0.6);
  const freqLo = Math.round(maxFreq * 0.2);
  const colours = (n: ProcessNode): Faces => {
    if (dur) {
      const f = info.get(n.id)?.flag ?? 'low';
      if (f === 'crit') return faces(TOKEN.accent, 55);
      if (f === 'med') return faces(mix(TOKEN.accent, 50, TOKEN.surface2), 40);
      if (f === 'few') return FEW;
      return FLAT;
    }
    if (n.frequency > freqHi) return faces(TOKEN.info, 45);
    if (n.frequency > freqLo) return faces(mix(TOKEN.info, 60, TOKEN.surface2), 45);
    return faces(mix(TOKEN.info, 30, TOKEN.surface2), 40);
  };

  // Activities with too few measured waits rank last when picking the
  // default selection and the labels, so a rare outlier doesn't lead.
  const rankValue = (n: ProcessNode) => (dur && info.get(n.id)?.flag === 'few' ? -1 : value(n));

  // Default selection: the tallest building.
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

  if (!city) {
    return <p className="py-16 text-center text-[13px] text-fg-muted">No activities to build a city from.</p>;
  }

  const byId = new Map(city.placed.map((p) => [p.node.id, p]));
  const maxStreetFreq = Math.max(1, ...streets.map((e) => e.frequency));
  // Painter's order: back to front.
  const towers = [...city.placed].sort((p, q) => p.col + p.row - (q.col + q.row) || p.col - p.row - (q.col - q.row));
  const labelled = new Set(
    [...nodes]
      .sort((a, b) => rankValue(b) - rankValue(a))
      .slice(0, nodes.length > 30 ? 3 : 4)
      .map((n) => n.id),
  );
  if (sel) labelled.add(sel);

  const metricText = (n: ProcessNode) => {
    if (!dur) return `${formatNumber(n.frequency)} runs`;
    const w = info.get(n.id)?.wait;
    return w == null ? 'No wait measured' : formatDuration(w);
  };

  const legend = dur
    ? [
        { colour: TOKEN.accent, label: 'Critical' },
        { colour: mix(TOKEN.accent, 50, TOKEN.surface2), label: 'Medium' },
        { colour: TOKEN.lineStrong, label: 'Not flagged' },
      ]
    : [
        { colour: TOKEN.info, label: `Over ${formatNumber(freqHi)} runs` },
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

  return (
    <div className="flex flex-col gap-4">
      <VizHeader
        title="Process city"
        description={
          dur
            ? 'Every activity is a building. Taller means cases wait longer before it; streets are the busiest paths.'
            : 'Every activity is a building. Taller means it runs more often; streets are the busiest paths.'
        }
        actions={
          <>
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
            <Button size="sm" onClick={openMap}>
              Flat map
            </Button>
          </>
        }
      />

      <div className="flex flex-wrap items-stretch gap-3.5">
        <section
          aria-label="Process city"
          className="flex min-w-0 flex-[1_1_560px] flex-col overflow-hidden rounded-xl border border-line bg-surface-2"
        >
          <div className="flex-1 overflow-auto">
            <div className="relative mx-auto" style={{ width: city.width, height: city.height }}>
              <svg
                width={city.width}
                height={city.height}
                viewBox={`0 0 ${city.width} ${city.height}`}
                aria-hidden
                className="absolute inset-0"
              >
                <polygon
                  points={city.corners.map((c) => `${c.x},${c.y}`).join(' ')}
                  style={{ fill: TOKEN.surface3, stroke: TOKEN.line }}
                />
                {streets.map((e) => {
                  const a = byId.get(e.source);
                  const b = byId.get(e.target);
                  if (!a || !b || a === b) return null;
                  const on = e.source === sel || e.target === sel;
                  return (
                    <line
                      key={`${e.source}->${e.target}`}
                      x1={a.x}
                      y1={a.y}
                      x2={b.x}
                      y2={b.y}
                      strokeLinecap="round"
                      strokeWidth={Math.max(1.5, Math.min(7, 1.5 + (e.frequency / maxStreetFreq) * 5.5))}
                      style={{ stroke: on ? mix(TOKEN.accent, 55, 'transparent') : mix(TOKEN.fg, 14, 'transparent') }}
                    />
                  );
                })}
              </svg>

              {towers.map((p) => {
                const n = p.node;
                const h = towerHeight(n);
                const c = colours(n);
                const on = n.id === sel;
                const boxH = Math.round(2 * B + h);
                return (
                  <button
                    key={n.id}
                    type="button"
                    onClick={() => setSelId(n.id)}
                    aria-pressed={on}
                    aria-label={`${n.label}, ${dur ? `average wait ${metricText(n)}` : `${formatNumber(n.frequency)} runs`}`}
                    title={n.label}
                    className="absolute p-0 leading-[0] transition-[filter] duration-150 hover:brightness-105"
                    style={{ left: p.x - A, top: Math.round(p.y - B - h) }}
                  >
                    <svg width={2 * A} height={boxH} viewBox={`0 0 ${2 * A} ${boxH}`} aria-hidden className="block overflow-visible">
                      <polygon points={`0,${B} ${A},${2 * B} ${A},${2 * B + h} 0,${B + h}`} style={{ fill: c.left }} />
                      <polygon points={`${A},${2 * B} ${2 * A},${B} ${2 * A},${B + h} ${A},${2 * B + h}`} style={{ fill: c.right }} />
                      <polygon
                        points={`${A},0 ${2 * A},${B} ${A},${2 * B} 0,${B}`}
                        strokeWidth={2}
                        style={{ fill: c.top, stroke: on ? TOKEN.fg : 'none' }}
                      />
                    </svg>
                  </button>
                );
              })}

              {towers
                .filter((p) => labelled.has(p.node.id))
                .map((p) => (
                  <span
                    key={`label-${p.node.id}`}
                    className={`pointer-events-none absolute flex -translate-x-1/2 -translate-y-full flex-col items-center gap-px whitespace-nowrap rounded-[7px] bg-surface-2/95 px-2 py-1 shadow-sm ${
                      p.node.id === sel ? 'outline outline-[1.5px] outline-fg' : ''
                    }`}
                    style={{ left: p.x, top: Math.round(p.y - B - towerHeight(p.node) - 8) }}
                  >
                    <span className="text-[12px] font-semibold text-fg">{p.node.label}</span>
                    <span className="font-mono text-[11px] text-fg-secondary">{metricText(p.node)}</span>
                  </span>
                ))}
            </div>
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
              {trimmed > 0 && ` Showing the ${MAX_BUILDINGS} busiest of ${formatNumber(allNodes.length)} activities.`}
            </span>
          </div>
        </section>

        {selNode && (
          <aside
            aria-label="Selected building"
            className="flex min-w-[260px] flex-[0_1_300px] flex-col gap-3.5 rounded-xl border border-line bg-surface-2 p-[18px]"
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
        )}
      </div>
    </div>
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
            title={`${n.label}, ${formatNumber(n.frequency)} runs`}
            className="max-w-full truncate rounded-md border border-line-strong bg-surface-2 px-2 py-1 text-[12px] text-fg-secondary transition-colors hover:bg-surface-3 hover:text-fg"
          >
            {n.label}
          </button>
        ))}
      </div>
    </div>
  );
}
