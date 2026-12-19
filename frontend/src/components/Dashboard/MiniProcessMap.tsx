// A small directly-follows graph for a dashboard widget. dagre computes the
// layout and the graph is drawn as SVG, so it follows the theme through CSS
// variables and exports cleanly to PNG and print. The graph is laid out top
// to bottom and left to right, and the one that fits the widget at the larger
// scale wins. Below a readable scale the widget scrolls instead of shrinking.

import { useId, useMemo, useState } from 'react';
import dagre from 'dagre';
import type { ProcessMapData } from '@/types/dashboardData';
import { formatDurationShort } from './format';
import { useElementSize } from './useElementSize';
import { plural } from '@/utils/format';

const MIN_SCALE = 0.85;
const MAX_SCALE = 1.35;

const NODE_H = 34;
const CHAR_W = 7;
const MIN_W = 64;
const MAX_W = 168;
const MAX_LABEL = 24;

function clip(label: string): string {
  return label.length > MAX_LABEL ? `${label.slice(0, MAX_LABEL - 1)}…` : label;
}

interface Laid {
  nodes: Array<ProcessMapData['nodes'][number] & { x: number; y: number; w: number }>;
  edges: Array<ProcessMapData['edges'][number] & { points: Array<{ x: number; y: number }> }>;
  width: number;
  height: number;
}

function layout(data: ProcessMapData, rankdir: 'TB' | 'LR'): Laid {
  const g = new dagre.graphlib.Graph({ multigraph: false });
  g.setGraph({
    rankdir,
    nodesep: rankdir === 'TB' ? 18 : 12,
    ranksep: rankdir === 'TB' ? 30 : 36,
    marginx: 10,
    marginy: 10,
  });
  g.setDefaultEdgeLabel(() => ({}));
  const ids = new Set(data.nodes.map((n) => n.id));
  for (const n of data.nodes) {
    const w = Math.min(MAX_W, Math.max(MIN_W, clip(n.label).length * CHAR_W + 22));
    g.setNode(n.id, { width: w, height: NODE_H });
  }
  for (const e of data.edges) {
    if (ids.has(e.source) && ids.has(e.target) && e.source !== e.target) {
      g.setEdge(e.source, e.target);
    }
  }
  dagre.layout(g);
  const nodes = data.nodes.map((n) => {
    const p = g.node(n.id);
    return { ...n, x: p?.x ?? 0, y: p?.y ?? 0, w: p?.width ?? MIN_W };
  });
  const edges = data.edges
    .filter((e) => ids.has(e.source) && ids.has(e.target) && e.source !== e.target)
    .map((e) => ({ ...e, points: g.edge(e.source, e.target)?.points ?? [] }));
  const graph = g.graph();
  return { nodes, edges, width: graph.width ?? 200, height: graph.height ?? 200 };
}

function pathFor(points: Array<{ x: number; y: number }>): string {
  if (points.length === 0) return '';
  if (points.length === 2) return `M${points[0].x},${points[0].y} L${points[1].x},${points[1].y}`;
  // Quadratic segments through the dagre control points.
  let d = `M${points[0].x},${points[0].y}`;
  for (let i = 1; i < points.length - 1; i++) {
    const p = points[i];
    const next = points[i + 1];
    const mx = (p.x + next.x) / 2;
    const my = (p.y + next.y) / 2;
    d += ` Q${p.x},${p.y} ${i === points.length - 2 ? next.x : mx},${i === points.length - 2 ? next.y : my}`;
  }
  return d;
}

export default function MiniProcessMap({
  data,
  onSelectActivity,
}: {
  data: ProcessMapData;
  onSelectActivity?: (activity: string) => void;
}) {
  const { ref, width, height } = useElementSize<HTMLDivElement>();
  const layouts = useMemo(() => ({ TB: layout(data, 'TB'), LR: layout(data, 'LR') }), [data]);
  const fit = (l: Laid) => (width && height ? Math.min(width / l.width, height / l.height) : 1);
  const laid = fit(layouts.LR) > fit(layouts.TB) ? layouts.LR : layouts.TB;
  const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, fit(laid)));
  const [hover, setHover] = useState<string | null>(null);
  const maxNode = Math.max(...data.nodes.map((n) => n.count), 1);
  const maxEdge = Math.max(...data.edges.map((e) => e.count), 1);
  const markerId = `fm-dfg-arrow-${useId().replace(/:/g, '')}`;

  return (
    <div
      ref={ref}
      className="flex h-full w-full overflow-auto focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
      data-scroll-area
      tabIndex={0}
      role="region"
      aria-label="Process map. Scroll to see the whole map."
    >
      <svg
        viewBox={`0 0 ${laid.width} ${laid.height}`}
        width={laid.width * scale}
        height={laid.height * scale}
        className="m-auto block shrink-0"
        role="group"
        aria-label={`Process map with ${plural(data.nodes.length, 'activity', 'activities')}`}
      >
        <defs>
          <marker
            id={markerId}
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="8"
            markerHeight="8"
            markerUnits="userSpaceOnUse"
            orient="auto-start-reverse"
          >
            <path d="M0,0 L10,5 L0,10 z" fill="var(--chart-tick)" />
          </marker>
        </defs>
        {laid.edges.map((e) => {
          const active = hover != null && (e.source === hover || e.target === hover);
          const dim = hover != null && !active;
          const width = 1 + (e.count / maxEdge) * 2.5;
          const mid = e.points[Math.floor(e.points.length / 2)];
          return (
            <g key={`${e.source}->${e.target}`} opacity={dim ? 0.25 : 1}>
              <path
                d={pathFor(e.points)}
                fill="none"
                stroke={active ? 'rgb(var(--c-accent))' : 'var(--chart-tick)'}
                strokeOpacity={active ? 0.9 : 0.55}
                strokeWidth={width}
                markerEnd={`url(#${markerId})`}
              >
                <title>
                  {`${e.source} → ${e.target}: ${plural(e.count, 'case')}`}
                  {e.avg_duration != null ? `, avg ${formatDurationShort(e.avg_duration)} between` : ''}
                </title>
              </path>
              {mid && (active || laid.edges.length <= 14) && (
                <text
                  x={mid.x + 4}
                  y={mid.y - 3}
                  fontSize={9}
                  fill="var(--chart-tick)"
                  style={{ pointerEvents: 'none' }}
                >
                  {e.count.toLocaleString('en-US')}
                </text>
              )}
            </g>
          );
        })}
        {laid.nodes.map((n) => {
          const strength = n.count / maxNode;
          const dim = hover != null && hover !== n.id;
          const clickable = !!onSelectActivity;
          return (
            <g
              key={n.id}
              transform={`translate(${n.x - n.w / 2}, ${n.y - NODE_H / 2})`}
              opacity={dim ? 0.55 : 1}
              onMouseEnter={() => setHover(n.id)}
              onMouseLeave={() => setHover(null)}
              onClick={clickable ? () => onSelectActivity?.(n.id) : undefined}
              onKeyDown={
                clickable
                  ? (ev) => {
                      if (ev.key === 'Enter' || ev.key === ' ') {
                        ev.preventDefault();
                        onSelectActivity?.(n.id);
                      }
                    }
                  : undefined
              }
              role={clickable ? 'button' : undefined}
              tabIndex={clickable ? 0 : undefined}
              style={{ cursor: clickable ? 'pointer' : 'default', outline: 'none' }}
            >
              <title>
                {`${n.label}: ${plural(n.count, 'event')}`}
                {n.is_start ? ' (start)' : ''}
                {n.is_end ? ' (end)' : ''}
                {clickable ? '\nClick to open the process view filtered to this activity' : ''}
              </title>
              <rect
                width={n.w}
                height={NODE_H}
                rx={7}
                fill="rgb(var(--c-accent))"
                fillOpacity={0.08 + strength * 0.22}
                stroke={hover === n.id ? 'rgb(var(--c-accent))' : 'rgb(var(--c-lines))'}
                strokeWidth={hover === n.id ? 1.5 : 1}
              />
              {(n.is_start || n.is_end) && (
                <circle
                  cx={9}
                  cy={NODE_H / 2}
                  r={3}
                  fill={n.is_start ? 'rgb(var(--c-success))' : 'rgb(var(--c-danger))'}
                />
              )}
              <text
                x={n.w / 2 + (n.is_start || n.is_end ? 4 : 0)}
                y={12}
                textAnchor="middle"
                dominantBaseline="middle"
                fontSize={10.5}
                fontWeight={500}
                fill="rgb(var(--c-fg2))"
              >
                {clip(n.label)}
              </text>
              <text
                x={n.w / 2 + (n.is_start || n.is_end ? 4 : 0)}
                y={NODE_H - 6}
                textAnchor="middle"
                fontSize={8}
                fill="var(--chart-tick)"
              >
                {n.count.toLocaleString('en-US')}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
