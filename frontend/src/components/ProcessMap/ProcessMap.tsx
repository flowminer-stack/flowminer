import React, { useRef, useEffect, useCallback, useMemo, useState } from 'react';
import cytoscape, { Core, EventObject, NodeSingular, EdgeSingular } from 'cytoscape';
import dagre from 'cytoscape-dagre';
import navigator from 'cytoscape-navigator';
import 'cytoscape-navigator/cytoscape.js-navigator.css';
import {
  ZoomIn,
  ZoomOut,
  Maximize2,
  MessageSquare,
  Map as MapIcon,
} from 'lucide-react';
import { formatNumber, formatDuration, pluralWord } from '../../utils/format';
import type { ProcessNode, ProcessEdge, Annotation } from '../../types';
import { useUIStore } from '../../store';
import { useMediaQuery, XL_QUERY } from '../../hooks/useMediaQuery';
import ExportMenu from './ExportMenu';
import { isSlow, mapPalette, waitColour, type MapMetric, type StepSeverity } from './mapTheme';
import { detailLevels } from './mapControlsConfig';
import {
  END_ID,
  START_ID,
  lineWidth,
  pickFlow,
  placeFlow,
  sampleRoute,
  waitHeat,
  type FlowPlacement,
  type FlowSelection,
  type Size,
} from './flowLayout';

// Register cytoscape extensions once. Guard against double-registration
// (Vite HMR re-runs this module), which otherwise throws.
try { cytoscape.use(dagre); } catch { /* already registered */ }
try { cytoscape.use(navigator); } catch { /* already registered */ }

export type LayoutName = 'dagre' | 'breadthfirst' | 'circle' | 'concentric' | 'grid';

interface ProcessMapProps {
  nodes: ProcessNode[];
  edges: ProcessEdge[];
  complexity: number;
  onNodeClick?: (node: ProcessNode) => void;
  onEdgeClick?: (edge: ProcessEdge) => void;
  // Tap on empty canvas — parent clears the current selection so the
  // neighbourhood dimming clears (standard "click away to deselect").
  onBackgroundTap?: () => void;
  selectedNode?: string;
  annotations?: Annotation[];
  layoutName?: LayoutName;
  colorBy?: 'frequency' | 'duration' | 'performance';
  cyRef?: React.MutableRefObject<Core | null>;
  // ── Competitive parity props ─────────────────────────────────────
  // Abs vs relative label rendering (Disco): '847 cases' vs '34%'.
  labelMode?: 'absolute' | 'relative';
  // Highlight-slow mode (Disco): grey everything below the median dwell,
  // paint above-median activities with a warm accent so bottlenecks
  // jump out at a glance.
  highlightSlow?: boolean;
  // Hide list (Celonis): activity ids the user has toggled off via the
  // hide-events panel. These nodes are removed from the visible graph.
  hiddenActivities?: Set<string>;
  // Click-to-filter (UiPath / Celonis / ARIS): adds a filter chip for
  // the clicked activity. Invoked alongside onNodeClick so both hooks
  // can coexist.
  onAddActivityFilter?: (activity: string) => void;
  // Right-click context menu (Signavio): native browser menu is
  // suppressed; the parent renders its own React menu at the given
  // pixel position.
  onContextMenu?: (
    node: ProcessNode,
    pos: { x: number; y: number },
  ) => void;
  // Hover tooltip data (Disco): disable by passing false if the
  // parent wants a simpler renderer.
  showHoverTooltip?: boolean;
  // Activity-frequency threshold (Apromore triple slider): hide nodes
  // whose frequency falls below this percentile (0-100, default 0 = show all).
  activityThreshold?: number;
  // What the map encodes. Line width is always the number of hand-offs.
  // 'frequency': labels are counts, a bar under each step shows how often it
  // runs. 'time': colour and labels are the average wait.
  metric?: MapMetric;
  // Bottleneck rating per activity label, for the time mode node colours.
  severities?: Record<string, StepSeverity>;
  // The page draws its own zoom buttons; keep only fit, minimap and export.
  hideZoomControls?: boolean;
  // Bring this node (and its neighbours) into view. Change `n` to repeat a
  // request for the same node. For selections made outside the canvas.
  focusRequest?: { id: string; n: number } | null;
  // Detail level (index into detailLevels). When set it replaces
  // `complexity`: rare activities drop out and only the busiest paths stay.
  detail?: number;
  // The edges are every hand-off in the log (the directly-follows graph), so
  // the number of cases that start or end at a step can be worked out.
  complete?: boolean;
}

/* ── Theme-aware cytoscape styles ─────────────────────────────────────── */

// A 4x4 solid square, stretched into the 3px bar under a step in frequency
// mode. Cytoscape draws node backgrounds from images, so a data URI is the
// cheapest way to get a partial-width bar without a DOM overlay per node.
function barImage(color: string): string {
  return `data:image/svg+xml;utf8,${encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"><rect width="4" height="4" fill="${color}"/></svg>`,
  )}`;
}

const NODE_WIDTH = 172;
const SANS = 'Geist, ui-sans-serif, system-ui, sans-serif';
const MONO = '"Geist Mono", ui-monospace, monospace';

export function getCyStyles(isDark: boolean): any[] {
  const p = mapPalette(isDark);

  return [
    {
      selector: 'core',
      style: { 'active-bg-opacity': 0 } as any,
    },
    {
      selector: 'node',
      style: {
        'label': 'data(label)',
        'text-wrap': 'wrap',
        'text-max-width': `${NODE_WIDTH - 20}px`,
        'font-size': '12.5px',
        'font-family': SANS,
        'font-weight': 500,
        'line-height': 1.25,
        'background-color': p.nodeBg,
        'border-width': 1,
        'border-color': p.nodeBorder,
        'shape': 'round-rectangle',
        'corner-radius': 9,
        'width': 'data(width)',
        'height': 'data(height)',
        'text-valign': 'center',
        'text-halign': 'center',
        'color': p.nodeText,
        // Activity labels always render (no min-zoomed-font-size). At a
        // default fit the graph can sit at a low zoom and the names must
        // still be visible without clicking. Edge labels keep the LOD.
        'transition-property': 'border-color border-width opacity background-color',
        'transition-duration': '0.15s',
      } as any,
    },
    {
      // Frequency mode: an ink bar along the bottom, as wide as the step is
      // busy relative to the busiest step. Its width comes per node.
      selector: 'node.freq',
      style: {
        'background-image': barImage(p.bar),
        'background-fit': 'none',
        'background-height': 3,
        'background-position-x': 0,
        'background-position-y': '100%',
        'background-clip': 'node',
        'background-image-containment': 'inside',
        'background-width': 'data(barW)',
      } as any,
    },
    {
      selector: 'node.sev-low',
      style: { 'color': p.nodeTextMuted, 'border-color': p.nodeBorderMuted },
    },
    {
      selector: 'node.sev-medium',
      style: { 'background-color': p.medBg, 'border-color': p.medBorder, 'color': p.medText },
    },
    {
      selector: 'node.sev-critical',
      style: { 'background-color': p.critBg, 'border-color': p.critBorder, 'color': p.critText },
    },
    {
      selector: 'node.has-annotation',
      style: { 'border-style': 'dashed' },
    },
    {
      selector: 'node:selected',
      style: {
        'border-color': p.select,
        'border-width': 2,
        'underlay-color': p.select,
        'underlay-opacity': 0.08,
        'underlay-padding': 6,
        'underlay-shape': 'round-rectangle',
      } as any,
    },
    {
      selector: 'node.dimmed',
      style: { 'opacity': 0.18 },
    },
    {
      selector: 'edge',
      style: {
        // Plain curves for the layouts that don't route. The flow layout's
        // edges carry their own route, see edge.routed.
        'curve-style': 'bezier',
        'target-arrow-shape': 'triangle',
        'arrow-scale': 0.75,
        'line-color': p.edgeLow,
        'target-arrow-color': p.edgeLow,
        'source-arrow-color': p.edgeLow,
        'width': 2,
        // Opaque base edges render >2x faster than semi-transparent ones
        // (the canvas must read back existing pixels to composite alpha).
        'opacity': 1,
        'label': 'data(label)',
        'text-wrap': 'wrap',
        'line-height': 1.3,
        'min-zoomed-font-size': 7,
        'font-size': '11px',
        'font-family': MONO,
        'font-weight': 400,
        'color': p.edgeLabel,
        // A patch in the stage colour keeps the numbers off the lines.
        'text-background-color': p.stage,
        'text-background-opacity': 1,
        'text-background-shape': 'round-rectangle',
        'text-background-padding': '2px',
        'transition-property': 'line-color opacity width',
        'transition-duration': '0.15s',
      } as any,
    },
    {
      // The route the layout worked out around the other steps, as offsets
      // from the line between the two step centres.
      selector: 'edge.routed',
      style: {
        'curve-style': 'segments',
        'edge-distances': 'node-position',
        'segment-weights': (e: EdgeSingular) => e.data('weights'),
        'segment-distances': (e: EdgeSingular) => e.data('distances'),
        'source-endpoint': (e: EdgeSingular) => e.data('from'),
        'target-endpoint': (e: EdgeSingular) => e.data('to'),
        'line-join': 'round',
      } as any,
    },
    {
      selector: 'edge.up',
      style: { 'source-arrow-shape': 'triangle' },
    },
    {
      selector: 'edge.up-only',
      style: { 'target-arrow-shape': 'none' },
    },
    {
      // Start and End of the process.
      selector: 'node.terminal',
      style: {
        'shape': 'round-rectangle',
        'corner-radius': 14,
        'background-color': p.stage,
        'border-color': p.nodeBorder,
        'color': p.nodeTextMuted,
        'font-size': '12px',
        'events': 'no',
      } as any,
    },
    {
      selector: 'edge[color]',
      style: { 'line-color': 'data(color)', 'target-arrow-color': 'data(color)' },
    },
    {
      selector: 'edge[width]',
      style: { 'width': 'data(width)' },
    },
    {
      selector: 'edge.tier-strong',
      style: { 'line-color': p.edgeStrong, 'target-arrow-color': p.edgeStrong, 'source-arrow-color': p.edgeStrong },
    },
    {
      // Time mode: the warmer, the longer the wait.
      selector: 'edge[heat]',
      style: {
        'line-color': (e: EdgeSingular) => waitColour(p, e.data('heat')),
        'target-arrow-color': (e: EdgeSingular) => waitColour(p, e.data('heat')),
        'source-arrow-color': (e: EdgeSingular) => waitColour(p, e.data('heat')),
      } as any,
    },
    {
      selector: 'edge.slow',
      style: { 'color': p.slowLabel, 'font-weight': 600 } as any,
    },
    {
      selector: 'edge.io',
      style: { 'line-color': p.edgeQuiet, 'target-arrow-color': p.edgeQuiet },
    },
    {
      // Activities the model runs in parallel: the edge is a real hand-off
      // in the log, but the model sets no order between the two.
      selector: 'edge.parallel',
      style: { 'line-style': 'dashed' },
    },
    {
      selector: 'edge.label-only',
      style: {
        'line-opacity': 0,
        'source-arrow-shape': 'none',
        'target-arrow-shape': 'none',
        'events': 'no',
      } as any,
    },
    {
      selector: 'edge:selected',
      style: {
        'line-color': p.select,
        'target-arrow-color': p.select,
        'source-arrow-color': p.select,
        'opacity': 1,
      },
    },
    {
      selector: 'edge.dimmed',
      style: { 'opacity': 0.08 },
    },
    {
      // Semantic zoom: at overview scale every edge gets this class, which
      // drops the labels (beyond what min-zoomed-font-size does), cutting
      // render cost and clutter where the most elements are on screen.
      selector: 'edge.lod-far',
      style: { 'text-opacity': 0, 'text-background-opacity': 0 },
    },
  ];
}

/* ── Helpers ──────────────────────────────────────────────────────────── */

// Rough line count for a wrapped label at 12.5px in the node's text width,
// so long activity names get a taller box instead of spilling out.
function labelLines(name: string): number {
  const perLine = Math.floor((NODE_WIDTH - 20) / 6.9);
  let lines = 1;
  let used = 0;
  for (const word of name.split(/\s+/)) {
    if (used > 0 && used + 1 + word.length > perLine) {
      lines++;
      used = word.length;
    } else used += (used > 0 ? 1 : 0) + word.length;
  }
  return Math.min(4, lines);
}

/** Past this many lines the twins cost more than they help. */
const MAX_LABEL_EDGES = 160;
const LABEL_EDGE = 'label:';

const TERMINAL_SIZE: Size = { width: 92, height: 28 };
const nodeSize = (label: string): Size => ({ width: NODE_WIDTH, height: 12 + (labelLines(label) + 1) * 15 });

/** The numbers on a line, one row per direction. */
function linkRows(link: { down: ProcessEdge | null; up: ProcessEdge | null }, text: (e: ProcessEdge) => string): string[] {
  const { down, up } = link;
  if (down && up) return [`↓ ${text(down)}`, `↑ ${text(up)}`];
  if (up) return [`↑ ${text(up)}`];
  return down ? [text(down)] : [];
}

const countText = (e: ProcessEdge) => formatNumber(e.frequency);
const waitText = (e: ProcessEdge) => (e.avg_duration == null ? 'n/a' : formatDuration(e.avg_duration));

/**
 * Place a selection. Labels get room for the longer of the count and the
 * wait, so switching between Frequency and Time doesn't move the map.
 */
function layoutFlow(sel: FlowSelection): FlowPlacement {
  const nodes = sel.nodes.map((n) => ({ id: n.id, ...nodeSize(n.label) }));
  const has = (id: string) => sel.terminals.some((t) => t.a === id || t.b === id);
  if (has(START_ID)) nodes.push({ id: START_ID, ...TERMINAL_SIZE });
  if (has(END_ID)) nodes.push({ id: END_ID, ...TERMINAL_SIZE });
  const box = (rows: string[]): Size => ({
    width: Math.max(0, ...rows.map((r) => r.length)) * 6.9 + 10,
    height: rows.length * 15 + 4,
  });
  const typical = sel.links.length ? sel.links[Math.floor(sel.links.length / 2)].n : 1;
  return placeFlow(nodes, [
    ...sel.links.map((l) => {
      const a = box(linkRows(l, countText));
      const b = box(linkRows(l, waitText));
      return { a: l.a, b: l.b, n: l.n, label: { width: Math.max(a.width, b.width), height: a.height } };
    }),
    ...sel.terminals.map((t) => ({ a: t.a, b: t.b, n: t.n ?? typical, label: box([formatNumber(t.n ?? 0)]) })),
  ]);
}

/** A placed route as Cytoscape's segment weights, distances and endpoints. */
function routeData(place: FlowPlacement, link: FlowPlacement['links'][number]) {
  const a = place.nodes.get(link.a)!;
  const b = place.nodes.get(link.b)!;
  const pts = sampleRoute(link);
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

interface ElementOptions {
  annotations?: Annotation[];
  metric: MapMetric;
  labelMode: 'absolute' | 'relative';
  severities?: Record<string, StepSeverity>;
}

function buildElements(
  sel: FlowSelection,
  place: FlowPlacement | null,
  allNodes: ProcessNode[],
  allEdges: ProcessEdge[],
  { annotations, metric, labelMode, severities }: ElementOptions,
) {
  const annotatedNodeIds = new Set((annotations || []).filter((a) => a.activity_name).map((a) => a.activity_name));
  const freqMode = metric === 'frequency';
  const relative = labelMode === 'relative';
  const maxFreq = sel.nodes.reduce((m, n) => Math.max(m, n.frequency), 1);
  const totalRuns = allNodes.reduce((s, n) => s + n.frequency, 0) || 1;
  const totalMoves = allEdges.reduce((s, e) => s + e.frequency, 0) || 1;
  const loops = new Map(allEdges.filter((e) => e.source === e.target).map((e) => [e.source, e]));

  const cyNodes = sel.nodes.map((node) => {
    const classes: string[] = [];
    if (node.is_start) classes.push('start');
    if (node.is_end) classes.push('end');
    if (annotatedNodeIds.has(node.id)) classes.push('has-annotation');

    let metricLabel: string;
    let barW = 0;
    if (freqMode) {
      classes.push('freq');
      const runs = relative ? `${((node.frequency / totalRuns) * 100).toFixed(1)}%` : formatNumber(node.frequency);
      metricLabel = relative ? `${runs} of runs` : `${runs} ${pluralWord(node.frequency, 'run')}`;
      // Straight repeats are a number in the box instead of a loop beside it.
      const again = loops.get(node.id)?.frequency ?? 0;
      if (again > 0 && !relative) metricLabel += `  ↻ ${formatNumber(again)}`;
      barW = Math.max(2, Math.round((node.frequency / maxFreq) * NODE_WIDTH));
    } else {
      classes.push(`sev-${severities?.[node.label] ?? 'low'}`);
      metricLabel = node.avg_duration == null ? 'no wait measured' : `${formatDuration(node.avg_duration)} wait`;
    }
    const at = place?.nodes.get(node.id);
    return {
      data: {
        id: node.id,
        label: `${node.label}\n${metricLabel}`,
        ...nodeSize(node.label),
        barW,
        nodeData: node,
      },
      ...(at ? { position: { x: at.x, y: at.y } } : {}),
      classes: classes.join(' '),
    };
  });

  const top = sel.links.reduce((m, l) => Math.max(m, l.n), 1);
  const text = (e: ProcessEdge) =>
    !freqMode ? waitText(e) : relative ? `${((e.frequency / totalMoves) * 100).toFixed(1)}%` : countText(e);
  const routes = new Map((place?.links ?? []).map((l) => [`${l.a}\n${l.b}`, l]));
  const route = (a: string, b: string) => {
    const l = routes.get(`${a}\n${b}`);
    return place && l ? routeData(place, l) : null;
  };

  const cyEdges = sel.links.map((link) => {
    // The busier direction names the line and opens in the inspector first.
    const main = !link.up || (link.down && link.down.frequency >= link.up.frequency) ? link.down! : link.up;
    const r = route(link.a, link.b);
    const classes: string[] = [];
    if (r) classes.push('routed');
    if (link.up) classes.push('up');
    if (!link.down) classes.push('up-only');
    const waits = [link.down?.avg_duration, link.up?.avg_duration].filter((v): v is number => v != null);
    const slowest = waits.length ? Math.max(...waits) : null;
    if (freqMode) {
      if (link.n >= top * 0.25) classes.push('tier-strong');
    } else if (isSlow(slowest)) classes.push('slow');
    if (main.relation === 'parallel') classes.push('parallel');
    return {
      data: {
        id: `${main.source}->${main.target}`,
        source: link.a,
        target: link.b,
        label: linkRows(link, text).join('\n'),
        width: lineWidth(link.n, top),
        volume: link.n,
        ...(freqMode ? {} : { heat: waitHeat(slowest) }),
        ...(r ?? {}),
        edgeData: main,
        otherWay: main === link.down ? link.up : link.down,
      },
      classes: classes.join(' '),
    };
  });

  // Start and End only make sense where the layout reads top to bottom.
  if (place) {
    for (const [id, label] of [
      [START_ID, 'Start'],
      [END_ID, 'End'],
    ]) {
      const at = place.nodes.get(id);
      if (!at) continue;
      cyNodes.push({
        data: { id, label, ...TERMINAL_SIZE, barW: 0 },
        position: { x: at.x, y: at.y },
        classes: 'terminal',
      } as unknown as (typeof cyNodes)[number]);
    }
    for (const t of sel.terminals) {
      cyEdges.push({
        data: {
          id: `${t.a}->${t.b}`,
          source: t.a,
          target: t.b,
          label: t.n == null || !freqMode ? '' : relative ? '' : formatNumber(t.n),
          width: t.n == null ? 2 : lineWidth(Math.min(t.n, top), top),
          volume: t.n ?? 0,
          ...(route(t.a, t.b) ?? {}),
        },
        classes: 'routed io',
      } as unknown as (typeof cyEdges)[number]);
    }
  }
  // Busy lines last, so they are drawn on top.
  cyEdges.sort((x, y) => x.data.volume - y.data.volume);
  if (!place || cyEdges.length > MAX_LABEL_EDGES) return { cyNodes, cyEdges };
  // Cytoscape draws a label with its own line, so a later line can cross it.
  // Each label gets an invisible twin of its line, drawn after all lines.
  const labels = cyEdges
    .filter((e) => e.data.label)
    .map((e) => ({
      data: { ...e.data, id: `${LABEL_EDGE}${e.data.id}`, edgeData: undefined },
      classes: `${e.classes} label-only`,
    }));
  const lines = cyEdges.map((e) => ({ ...e, data: { ...e.data, label: '' } }));
  return { cyNodes, cyEdges: [...lines, ...labels] };
}

/** Labels of the steps rated a bottleneck. */
export function flaggedSteps(severities?: Record<string, StepSeverity>): Set<string> {
  return new Set(Object.entries(severities ?? {}).filter(([, s]) => s !== 'low').map(([label]) => label));
}

/* ── Selection + focus helpers ────────────────────────────────────────── */

// Apply the selection highlight + neighbourhood dimming for `selectedNode`.
// Batched so N class mutations collapse into a single redraw. Called when
// the selection changes AND after the element set is rebuilt — a
// filter/slider/theme change wipes selection state off the new elements,
// so without re-applying here the highlight would silently vanish.
function applySelectionHighlight(cy: Core, selectedNode?: string) {
  cy.batch(() => {
    cy.nodes().unselect().removeClass('dimmed');
    cy.edges().unselect().removeClass('dimmed');
    if (selectedNode) {
      const node = cy.getElementById(selectedNode);
      if (node.length > 0) {
        node.select();
        const nb = node.neighborhood().add(node);
        cy.elements().not(nb).addClass('dimmed');
      }
    }
  });
}

// Zoom-to-selection: frame a node + its neighbours on an EXPLICIT user tap.
// Skips the move when the node is already comfortably in view, and caps the
// zoom to a readable ceiling so an isolated node doesn't blow up to fill the
// canvas (cy.fit would otherwise clamp to the global maxZoom).
function focusOnNode(cy: Core, node: NodeSingular) {
  const nb = node.neighborhood().add(node);
  const bb = nb.boundingBox();
  const ext = cy.extent();
  const inView =
    bb.x1 >= ext.x1 && bb.x2 <= ext.x2 && bb.y1 >= ext.y1 && bb.y2 <= ext.y2;
  if (inView) return;
  const W = Math.max(cy.width() - 160, 50);
  const H = Math.max(cy.height() - 160, 50);
  const fitZoom = Math.min(W / Math.max(bb.w, 1), H / Math.max(bb.h, 1));
  const zoom = Math.max(cy.minZoom(), Math.min(fitZoom, 1.5));
  cy.stop();
  cy.animate(
    { zoom, center: { eles: nb } },
    { duration: 300, easing: 'ease-in-out-cubic' },
  );
}

/* ── Component ────────────────────────────────────────────────────────── */

// Fit the whole graph in the viewport. A wide or dense map fits at a zoom where
// labels are hard to read. Then the map fills the width instead, between these
// two zooms, and starts at the top (pan to see the rest).
const FIT_FLOOR = 0.62;
const FIT_READABLE = 0.9;
// A small map (a handful of steps) would fit at the global maxZoom and fill
// the canvas with giant boxes. Above this it stays at this zoom, centred.
const FIT_CEILING = 1.25;
function frameGraph(cy: Core) {
  // A container that is collapsing or still opening (a side panel sliding
  // in) has no useful size: fitting into it gives a nonsense zoom. The
  // resize watcher calls again once it has settled.
  if (cy.width() < 120 || cy.height() < 120) return;
  cy.fit(undefined, 40);
  if (cy.zoom() > FIT_CEILING) {
    // Centre it across but start at the top, where the process starts. The
    // map can run below the fold on a short screen, and a small graph
    // centred in the middle of the canvas then sits half out of sight.
    cy.zoom(FIT_CEILING);
    const bb = cy.elements().boundingBox();
    cy.pan({
      x: cy.width() / 2 - ((bb.x1 + bb.x2) / 2) * FIT_CEILING,
      y: 40 - bb.y1 * FIT_CEILING,
    });
    return;
  }
  if (cy.zoom() < FIT_READABLE) {
    const bb = cy.elements().boundingBox();
    const zoom = Math.max(FIT_FLOOR, Math.min(FIT_READABLE, (cy.width() - 48) / Math.max(1, bb.w)));
    cy.zoom(zoom);
    cy.pan({ x: cy.width() / 2 - ((bb.x1 + bb.x2) / 2) * zoom, y: 24 - bb.y1 * zoom });
  }
}

const ProcessMap: React.FC<ProcessMapProps> = ({
  nodes,
  edges,
  complexity,
  onNodeClick,
  onEdgeClick,
  onBackgroundTap,
  selectedNode,
  annotations,
  layoutName = 'dagre',
  colorBy: _colorBy = 'performance',
  cyRef: externalCyRef,
  labelMode = 'absolute',
  highlightSlow = false,
  hiddenActivities,
  onAddActivityFilter,
  onContextMenu,
  showHoverTooltip = true,
  activityThreshold = 0,
  metric = 'frequency',
  severities,
  hideZoomControls = false,
  focusRequest,
  detail,
  complete = false,
}) => {
  // The old "highlight slow" toggle is the time mode now.
  const effectiveMetric: MapMetric = highlightSlow ? 'time' : metric;
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const [isReady, setIsReady] = useState(false);
  const theme = useUIStore((s) => s.theme);
  const isDark = theme === 'dark';

  // Preserve-viewport: only auto-fit on the first real (non-empty) layout
  // and when the layout TYPE changes — never on a filter/slider/theme
  // change, so the camera stops teleporting to the whole graph.
  const hasInitialFitRef = useRef(false);
  const prevLayoutKeyRef = useRef('');
  // Last cursor position over the canvas (rendered px) so the zoom buttons
  // can anchor to where the user is looking instead of viewport center.
  const lastMouseRef = useRef<{ x: number; y: number } | null>(null);
  // True once the user pans or zooms. Until then a change in the container's
  // size (the bars above the map finishing their layout, a window resize)
  // frames the whole graph again.
  const userMovedRef = useRef(false);
  // Current level-of-detail state, to avoid redundant class toggles.
  const lodFarRef = useRef(false);
  // Minimap (cytoscape-navigator): a bird's-eye overlay so users jump
  // across a large graph by clicking the thumbnail instead of the slow
  // zoom-out / zoom-in loop. Off by default (clutter on small maps).
  const minimapRef = useRef<HTMLDivElement>(null);
  const navInstanceRef = useRef<{ destroy(): void } | null>(null);
  const navInitedRef = useRef(false);
  // Default the minimap open so the bird's-eye view is there without the user
  // having to discover the toggle (consistent across all graphs).
  const [showMinimap, setShowMinimap] = useState(false);
  // Below xl the map is short and the thumbnail would cover a large part of
  // it, so the minimap only shows on wide screens.
  const wideEnoughForMinimap = useMediaQuery(XL_QUERY);

  // Latest selection, readable from the element-update effect (which must
  // NOT depend on selectedNode, or it would re-run the layout on every
  // selection). Lets us re-apply the highlight after an element rebuild.
  const selectedNodeRef = useRef<string | undefined>(selectedNode);
  selectedNodeRef.current = selectedNode;

  // Rich hover tooltip state (Disco): floating overlay positioned
  // relative to the cytoscape container with the node's full stats.
  const [hover, setHover] = useState<
    { node: ProcessNode; x: number; y: number } | null
  >(null);

  // A focus request waits here until the node exists and its layout is done.
  const pendingFocusRef = useRef<string | null>(null);
  const layoutRunningRef = useRef(false);
  // The layout that is running now. A new element pass stops it first: two
  // animated layouts on the same nodes froze the graph half-way, all steps
  // piled near one point (N1, the first map after a build).
  const layoutRef = useRef<cytoscape.Layouts | null>(null);
  // A fit was asked for but its layout was cut short by a newer pass, so the
  // next layout must fit instead.
  const fitPendingRef = useRef(false);
  // The canvas stays hidden until the first layout is done and framed, so a
  // cold load never shows unplaced, overlapping steps (N6).
  const [framed, setFramed] = useState(false);
  const framedRef = useRef(false);
  const centerPending = useCallback((cy: Core) => {
    const id = pendingFocusRef.current;
    if (!id) return;
    const node = cy.getElementById(id);
    if (node.length === 0) return;
    pendingFocusRef.current = null;
    userMovedRef.current = true;
    cy.stop();
    cy.animate({ center: { eles: node } }, { duration: 300, easing: 'ease-in-out-cubic' });
  }, []);

  const runLayout = useCallback(
    (cy: Core, fitAsked: boolean) => {
      // Stop the layout still running from the previous pass before the new
      // one starts, and carry its fit over if it never got to frame.
      if (layoutRef.current) {
        const prev = layoutRef.current;
        layoutRef.current = null;
        prev.stop();
      }
      // Until the user moves the camera, every new layout frames the whole graph.
      const fit = fitAsked || fitPendingRef.current || !userMovedRef.current;
      fitPendingRef.current = fit;
      const baseOpts = {
        // The first layout runs while the canvas is hidden: no animation, so
        // it is placed and framed in one go.
        animate: framedRef.current,
        animationDuration: 250,
        animationEasing: 'ease-out',
        // Caller decides whether to re-fit. Filter/slider changes pass
        // false so the user's zoom/pan survives; only first load and a
        // layout-type switch pass true.
        fit,
        padding: 50,
      };
      let opts: any;
      switch (layoutName) {
        case 'breadthfirst':
          opts = { ...baseOpts, name: 'breadthfirst', directed: true, spacingFactor: 1.2 };
          break;
        case 'circle':
          opts = { ...baseOpts, name: 'circle' };
          break;
        case 'concentric':
          opts = { ...baseOpts, name: 'concentric', concentric: (node: any) => node.degree(), levelWidth: () => 2 };
          break;
        case 'grid':
          opts = { ...baseOpts, name: 'grid', rows: Math.ceil(Math.sqrt(cy.nodes().length)) };
          break;
        default: // the flow layout
          // Positions and routes come from flowLayout; Cytoscape only moves
          // the steps there.
          opts = { ...baseOpts, name: 'preset', positions: (n: NodeSingular) => n.data('at') };
          break;
      }
      const layout = cy.layout(opts);
      layout.one('layoutstop', () => {
        // A newer pass stopped this layout; that pass frames the graph.
        if (layoutRef.current !== layout) return;
        layoutRef.current = null;
        layoutRunningRef.current = false;
        // Steps without any path pile up at one point under the tree layout, so
        // spread them in a grid beneath the connected ones. The flow layout
        // and the others place every step themselves.
        if (layoutName === 'breadthfirst') {
          const isolated = cy.nodes().filter((n: any) => n.degree(false) === 0);
          if (isolated.length > 1) {
            const connected = cy.nodes().filter((n: any) => n.degree(false) > 0);
            const bb = (connected.length ? connected : cy.nodes()).boundingBox();
            const cols = Math.max(1, Math.ceil(Math.sqrt(isolated.length)));
            const colW = 170;
            const rowH = 80;
            const startX = bb.x1;
            const startY = bb.y2 + 90;
            isolated.forEach((n: any, i: number) => {
              n.position({
                x: startX + (i % cols) * colW,
                y: startY + Math.floor(i / cols) * rowH,
              });
            });
          }
        }
        // Fit when the caller asked (first load / layout-type switch) OR when
        // the freshly-laid-out graph is poorly framed by the current viewport.
        // The latter catches an ALGORITHM switch: it re-lays-out with fit=false
        // to preserve the user's pan/zoom, but a much smaller model (e.g. DFG's
        // 42 nodes → Heuristic's 9) left at the previous zoom renders as a tiny
        // cramped cluster that reads as "all nodes on top of each other". A
        // small filter/slider tweak keeps a similar-sized graph, so it stays
        // put as intended.
        let shouldFit = fit;
        if (!shouldFit && cy.nodes().nonempty()) {
          const bb = cy.elements().boundingBox();
          const z = cy.zoom();
          const rw = bb.w * z;
          const rh = bb.h * z;
          const vw = cy.width();
          const vh = cy.height();
          const tooSmall = rw < vw * 0.3 && rh < vh * 0.3;
          // A graph wider than the view at the readable floor is framed
          // as well as it can be already, so only a zoomed-in view counts.
          const tooBig = (rw > vw * 1.6 || rh > vh * 1.6) && z > FIT_READABLE * 1.05;
          if (tooSmall || tooBig) shouldFit = true;
        }
        if (shouldFit) {
          // After the auto-fit (now including any re-arranged isolated nodes),
          // don't leave the graph at an unreadable zoom — a wide/dense map fits
          // at ~0.25-0.4 where labels are too small. Raise to a floor so
          // activity names are legible by default; the graph may overflow the
          // viewport (pan to see it all) but you no longer have to zoom in.
          frameGraph(cy);
          // A fresh layout is framed again, and the user has not moved it yet.
          userMovedRef.current = false;
        }
        fitPendingRef.current = false;
        if (!framedRef.current && cy.nodes().nonempty()) {
          framedRef.current = true;
          setFramed(true);
        }
        centerPending(cy);
      });
      layoutRef.current = layout;
      layoutRunningRef.current = true;
      layout.run();
    },
    [layoutName, centerPending],
  );

  useEffect(() => {
    const cy = cyRef.current;
    if (!focusRequest) return;
    pendingFocusRef.current = focusRequest.id;
    if (cy && isReady && cy.nodes().nonempty()) centerPending(cy);
  }, [focusRequest, isReady, centerPending]);

  // Initialize cytoscape
  useEffect(() => {
    if (!containerRef.current) return;

    const cy = cytoscape({
      container: containerRef.current,
      style: getCyStyles(isDark),
      // Wider range so dense graphs zoom out further and detail reads in
      // closer; combined with wheelSensitivity:1 the trip from the fit
      // floor to a legible close-up is short.
      minZoom: 0.15,
      maxZoom: 5,
      // 1.0 is cytoscape's calibrated default. 0.3 delivered only 30% of
      // the expected zoom per wheel tick — the "takes forever to zoom in".
      wheelSensitivity: 1.0,
      boxSelectionEnabled: false,
      // pixelRatio:'auto' keeps text crisp on HiDPI. We hide edges (not the
      // whole canvas) during a gesture: textureOnViewport blanks any region
      // you pan *into* until release, whereas hideEdgesOnViewport keeps nodes
      // live and only drops the expensive edges, snapping them back on stop.
      pixelRatio: 'auto',
      textureOnViewport: false,
      hideEdgesOnViewport: false,
      // Touch / mobile parity: allow pinch-to-zoom and one-finger pan
      // on touch devices so the map is usable on tablets and phones.
      // Cytoscape enables these by default, but we set them explicitly
      // so a future default change can't silently disable touch.
      userZoomingEnabled: true,
      userPanningEnabled: true,
    });

    cyRef.current = cy;
    if (externalCyRef) externalCyRef.current = cy;
    setIsReady(true);

    // Resize: re-sync the canvas bounding box but DO NOT re-fit — a
    // sidebar toggle / DevTools / window snap must not blow away the
    // user's zoom and pan.
    const handleResize = () => {
      cy.resize();
    };
    window.addEventListener('resize', handleResize);

    // The map's height changes after the first layout while the bars above it
    // settle. Until the user moves the camera, keep the whole graph framed.
    let reframeTimer: ReturnType<typeof setTimeout> | undefined;
    const sizeWatcher =
      typeof ResizeObserver !== 'undefined' && containerRef.current
        ? new ResizeObserver(() => {
            clearTimeout(reframeTimer);
            reframeTimer = setTimeout(() => {
              cy.resize();
              // Not mid-layout: the steps are still moving and would frame wrong.
              if (!userMovedRef.current && !layoutRunningRef.current && cy.nodes().nonempty()) frameGraph(cy);
            }, 150);
          })
        : null;
    if (sizeWatcher && containerRef.current) sizeWatcher.observe(containerRef.current);

    const container = containerRef.current;

    // Camera-yields-to-user: if the user grabs the graph mid-animation
    // (a programmatic fit/zoom-to-selection is running), stop it so their
    // input takes precedence instead of the camera "fighting back".
    const stopAnim = () => {
      cy.stop();
      userMovedRef.current = true;
    };
    // Track the cursor over the canvas so the zoom buttons can anchor to
    // it rather than the geometric viewport center.
    const trackMouse = (e: MouseEvent) => {
      const rect = container.getBoundingClientRect();
      lastMouseRef.current = { x: e.clientX - rect.left, y: e.clientY - rect.top };
    };
    const clearMouse = () => { lastMouseRef.current = null; };
    container.addEventListener('wheel', stopAnim, { passive: true });
    container.addEventListener('mousedown', stopAnim);
    container.addEventListener('touchstart', stopAnim, { passive: true });
    container.addEventListener('mousemove', trackMouse);
    container.addEventListener('mouseleave', clearMouse);

    // Semantic zoom: hide edge frequency labels entirely at overview
    // scale. rAF-throttled and gated on a state ref so we only touch the
    // graph when crossing the threshold, not on every zoom frame.
    let lodRaf = 0;
    const onZoom = () => {
      if (lodRaf) return;
      lodRaf = requestAnimationFrame(() => {
        lodRaf = 0;
        const far = cy.zoom() < 0.55;
        if (far === lodFarRef.current) return;
        lodFarRef.current = far;
        cy.batch(() => { cy.edges().toggleClass('lod-far', far); });
      });
    };
    cy.on('zoom', onZoom);

    return () => {
      try { layoutRef.current?.stop(); } catch { /* noop */ }
      layoutRef.current = null;
      window.removeEventListener('resize', handleResize);
      clearTimeout(reframeTimer);
      sizeWatcher?.disconnect();
      container.removeEventListener('wheel', stopAnim);
      container.removeEventListener('mousedown', stopAnim);
      container.removeEventListener('touchstart', stopAnim);
      container.removeEventListener('mousemove', trackMouse);
      container.removeEventListener('mouseleave', clearMouse);
      cy.off('zoom', onZoom);
      if (lodRaf) cancelAnimationFrame(lodRaf);
      // Tear down the minimap before the core (its listeners go with cy).
      try { navInstanceRef.current?.destroy(); } catch { /* noop */ }
      navInstanceRef.current = null;
      navInitedRef.current = false;
      cy.destroy();
      cyRef.current = null;
      if (externalCyRef) externalCyRef.current = null;
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Update styles when theme changes
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !isReady) return;
    cy.style(getCyStyles(isDark) as any);
  }, [isDark, isReady]);

  // What to show. Bottlenecks stay on the map at every level.
  const selection = useMemo(() => {
    let shown = nodes;
    let paths = edges;
    // Activity-frequency threshold: hide activities under this percentile.
    if (activityThreshold > 0) {
      const sorted = nodes.map((n) => n.frequency).sort((a, b) => a - b);
      const cutoff = sorted[Math.floor((activityThreshold / 100) * sorted.length)] ?? 0;
      shown = nodes.filter((n) => n.is_start || n.is_end || n.frequency >= cutoff);
      const kept = new Set(shown.map((n) => n.id));
      paths = edges.filter((e) => kept.has(e.source) && kept.has(e.target));
    }
    const nearest = detailLevels.reduce(
      (best, l, i) => (Math.abs(l.value - complexity) < Math.abs(detailLevels[best].value - complexity) ? i : best),
      0,
    );
    return pickFlow(shown, paths, detail ?? nearest, {
      hidden: hiddenActivities,
      keep: flaggedSteps(severities),
      complete: complete && activityThreshold === 0,
    });
  }, [nodes, edges, complexity, detail, hiddenActivities, activityThreshold, severities, complete]);

  // Placing is the slow part, so it only depends on what is shown.
  const placement = useMemo(
    () => (layoutName === 'dagre' && selection.nodes.length > 0 ? layoutFlow(selection) : null),
    [selection, layoutName],
  );

  const { cyNodes, cyEdges } = useMemo(
    () =>
      buildElements(selection, placement, nodes, edges, {
        annotations,
        metric: effectiveMetric,
        labelMode,
        severities,
      }),
    [selection, placement, nodes, edges, annotations, effectiveMetric, labelMode, severities],
  );
  const visibleNodeCount = selection.nodes.length;
  const visibleEdgeCount = selection.links.length;

  // Update elements
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !isReady) return;

    // Stop the running layout before its nodes are swapped out, so its
    // animations don't keep moving elements that no longer exist.
    if (layoutRef.current) {
      const running = layoutRef.current;
      layoutRef.current = null;
      running.stop();
    }
    // Re-added steps start where they were, so a mode or detail change
    // eases into the new layout instead of flying out from one point.
    const prev = new Map<string, { x: number; y: number }>();
    cy.nodes().forEach((n) => {
      prev.set(n.id(), { ...n.position() });
    });
    cy.elements().remove();
    cy.add(
      [
        ...cyNodes.map((n: any) => {
          const pos = prev.get(n.data.id);
          const el = { ...n, data: { ...n.data, at: n.position } };
          return pos ? { ...el, position: { ...pos } } : el;
        }),
        ...cyEdges,
      ] as any,
    );

    // Decide whether to re-fit. Fit ONLY on (a) the first non-empty
    // layout, or (b) a change of layout type (positions change
    // wholesale). A filter/slider/theme change re-runs layout with
    // fit:false so the viewport stays exactly where the user left it.
    const layoutKey = layoutName;
    const layoutChanged =
      prevLayoutKeyRef.current !== '' && prevLayoutKeyRef.current !== layoutKey;
    const doFit = (!hasInitialFitRef.current || layoutChanged) && cyNodes.length > 0;

    runLayout(cy, doFit);
    if (doFit) hasInitialFitRef.current = true;
    // Only record the layout key for passes that actually laid out a
    // non-empty graph, so an empty/loading pass can't mis-gate the first
    // real fit.
    if (cyNodes.length > 0) prevLayoutKeyRef.current = layoutKey;
    // Re-apply LOD state to freshly-added edges at the current zoom.
    if (lodFarRef.current) cy.edges().addClass('lod-far');
    // The re-added elements carry no selection state — re-apply the
    // highlight/dimming so it survives a filter/slider/theme change.
    applySelectionHighlight(cy, selectedNodeRef.current);
  }, [cyNodes, cyEdges, isReady, runLayout, layoutName]);

  // Click / hover / context-menu events
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !isReady) return;

    const handleNodeTap = (evt: EventObject) => {
      const node = evt.target as NodeSingular;
      const nodeData = node.data('nodeData') as ProcessNode;
      setHover(null);
      if (nodeData && onNodeClick) onNodeClick(nodeData);
      if (nodeData && onAddActivityFilter) onAddActivityFilter(nodeData.label);
      // Zoom-to-selection is driven from the explicit user tap — NOT the
      // selectedNode prop — so programmatic/external selection (AI "show
      // details", side-by-side sync) never yanks the camera, and it can't
      // race the first-load fit.
      if (nodeData) focusOnNode(cy, node);
    };

    const handleEdgeTap = (evt: EventObject) => {
      const edge = evt.target as EdgeSingular;
      const edgeData = edge.data('edgeData') as ProcessEdge | undefined;
      if (edgeData && onEdgeClick) onEdgeClick(edgeData);
    };

    // Tap on empty canvas → let the parent clear the selection (un-dim).
    // cytoscape fires this generic 'tap' for every tap; we act only when the
    // target is the core (i.e. background), so node/edge taps are unaffected.
    const handleBackgroundTap = (evt: EventObject) => {
      if (evt.target === cy && onBackgroundTap) onBackgroundTap();
    };

    // Hover tooltip — mouseover/mouseout on nodes. We compute a
    // container-relative pixel position from the cy rendered position.
    const containerEl = cy.container();
    const handleNodeHoverIn = (evt: EventObject) => {
      if (!showHoverTooltip) return;
      const node = evt.target as NodeSingular;
      const nodeData = node.data('nodeData') as ProcessNode;
      if (!nodeData) return;
      const pos = node.renderedPosition();
      setHover({ node: nodeData, x: pos.x, y: pos.y });
    };
    const handleNodeHoverOut = () => setHover(null);

    // Right-click context menu (Signavio). cytoscape emits `cxttap`
    // for right-click on elements. We translate the renderedPosition
    // to container-relative pixel coordinates for the overlay.
    const handleNodeCxt = (evt: EventObject) => {
      if (!onContextMenu) return;
      const node = evt.target as NodeSingular;
      const nodeData = node.data('nodeData') as ProcessNode;
      if (!nodeData) return;
      const rect = containerEl?.getBoundingClientRect();
      const pos = node.renderedPosition();
      onContextMenu(nodeData, {
        x: (rect?.left ?? 0) + pos.x,
        y: (rect?.top ?? 0) + pos.y,
      });
    };

    cy.on('tap', 'node', handleNodeTap);
    cy.on('tap', 'edge', handleEdgeTap);
    cy.on('tap', handleBackgroundTap);
    cy.on('mouseover', 'node', handleNodeHoverIn);
    cy.on('mouseout', 'node', handleNodeHoverOut);
    // The card sits at a fixed spot, so it goes when the camera moves.
    cy.on('viewport', handleNodeHoverOut);
    cy.on('cxttap', 'node', handleNodeCxt);

    return () => {
      cy.off('tap', 'node', handleNodeTap);
      cy.off('tap', 'edge', handleEdgeTap);
      cy.off('tap', handleBackgroundTap);
      cy.off('mouseover', 'node', handleNodeHoverIn);
      cy.off('mouseout', 'node', handleNodeHoverOut);
      cy.off('viewport', handleNodeHoverOut);
      cy.off('cxttap', 'node', handleNodeCxt);
    };
  }, [onNodeClick, onEdgeClick, onBackgroundTap, onAddActivityFilter, onContextMenu, showHoverTooltip, isReady]);

  // Selection highlight (dimming only). Zoom-to-selection is handled in
  // the node-tap handler so only an explicit user click moves the camera,
  // never a programmatic/external selection change.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !isReady) return;
    applySelectionHighlight(cy, selectedNode);
  }, [selectedNode, isReady]);

  // Minimap lifecycle — init the cytoscape-navigator into its container
  // when toggled on (and the graph is ready); tear it down when toggled
  // off or on unmount. Best-effort: never let it break the map.
  // Create the navigator ONCE, the first time the user enables it (and the
  // graph is ready); thereafter we just show/hide the container with CSS.
  // cytoscape-navigator's destroy() does NOT unbind the zoom/pan/render
  // listeners it puts on the core, so re-creating it on every toggle would
  // leak a growing set of handlers. Creating it once sidesteps that; it's
  // torn down with the cy instance on unmount (see the init effect cleanup).
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy || !isReady || !showMinimap || navInitedRef.current) return;
    // Mark inited up-front so a throw can't trigger a retry storm that
    // partially re-binds listeners; cy.destroy() on unmount cleans up.
    navInitedRef.current = true;
    try {
      // cytoscape-navigator augments the core with .navigator() but ships
      // no types; cast narrowly to the surface we use. NB: in 2.0.2 the
      // `container` option ONLY accepts a string selector — passing the DOM
      // node makes the lib append an unstyled 400x400 panel to <body>.
      const withNav = cy as unknown as {
        navigator(o: Record<string, unknown>): { destroy(): void };
      };
      navInstanceRef.current = withNav.navigator({
        container: '#processmap-minimap',
        viewLiveFramerate: 0,        // redraw the viewport box on demand, not every frame
        thumbnailEventFramerate: 30, // cap thumbnail refreshes
        dblClickDelay: 200,
        removeCustomContainer: false, // keep our React-owned div on destroy
      });
    } catch (err) {
      console.warn('ProcessMap minimap init failed', err);
    }
  }, [showMinimap, isReady]);

  // Anchor button zoom to the cursor's last position over the canvas (so
  // the region you're looking at stays put), falling back to the viewport
  // center when the pointer isn't over the graph.
  const zoomAnchor = useCallback((cy: Core) => {
    const m = lastMouseRef.current;
    if (m && m.x >= 0 && m.y >= 0 && m.x <= cy.width() && m.y <= cy.height()) {
      return m;
    }
    return { x: cy.width() / 2, y: cy.height() / 2 };
  }, []);

  const handleZoomIn = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.stop();
    cy.animate(
      { zoom: { level: Math.min(cy.zoom() * 1.3, cy.maxZoom()), renderedPosition: zoomAnchor(cy) } },
      { duration: 150, easing: 'ease-out' },
    );
  }, [zoomAnchor]);

  const handleZoomOut = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.stop();
    cy.animate(
      { zoom: { level: Math.max(cy.zoom() / 1.3, cy.minZoom()), renderedPosition: zoomAnchor(cy) } },
      { duration: 150, easing: 'ease-out' },
    );
  }, [zoomAnchor]);

  const handleFit = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.stop();
    // Deliberate "show me everything" — read it as a smooth camera move,
    // not a teleport.
    cy.animate(
      { fit: { eles: cy.elements(), padding: 50 } },
      { duration: 400, easing: 'ease-in-out-cubic' },
    );
  }, []);

  // Keyboard control of the canvas: arrow keys pan, + and - zoom, 0 fits the
  // whole graph. The on-screen buttons stay for the pointer.
  const handleMapKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      const cy = cyRef.current;
      if (!cy || e.altKey || e.ctrlKey || e.metaKey) return;
      const step = e.shiftKey ? 240 : 80;
      switch (e.key) {
        case 'ArrowLeft':
          cy.panBy({ x: step, y: 0 });
          break;
        case 'ArrowRight':
          cy.panBy({ x: -step, y: 0 });
          break;
        case 'ArrowUp':
          cy.panBy({ x: 0, y: step });
          break;
        case 'ArrowDown':
          cy.panBy({ x: 0, y: -step });
          break;
        case '+':
        case '=':
          handleZoomIn();
          break;
        case '-':
        case '_':
          handleZoomOut();
          break;
        case '0':
          handleFit();
          break;
        default:
          return;
      }
      userMovedRef.current = true;
      e.preventDefault();
    },
    [handleZoomIn, handleZoomOut, handleFit],
  );

  const placing = nodes.length > 0 && !framed;
  return (
    <div
      className="relative h-full min-h-0 w-full overflow-hidden"
      aria-busy={placing}
      data-map-ready={placing ? 'false' : 'true'}
    >
      {/* Until the first layout is placed and framed the canvas is hidden,
          and this stands in for it. */}
      {placing && (
        <div className="absolute inset-0 z-[5] flex items-center justify-center" role="status">
          <div className="flex items-center gap-2 text-[13px] text-fg-muted">
            <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-line border-t-fg-muted" aria-hidden />
            Laying out the map…
          </div>
        </div>
      )}
      {/* Floating controls, bottom-right */}
      <div className="absolute bottom-3 right-3 z-10 flex items-center gap-px rounded-lg border border-line bg-surface-2 p-0.5 shadow-sm">
        {!hideZoomControls && (
          <>
            <button
              type="button"
              onClick={handleZoomIn}
              className="rounded-md p-2 text-fg-secondary transition-colors hover:bg-tint hover:text-fg"
              title="Zoom in"
              aria-label="Zoom in"
            >
              <ZoomIn size={14} aria-hidden />
            </button>
            <button
              type="button"
              onClick={handleZoomOut}
              className="rounded-md p-2 text-fg-secondary transition-colors hover:bg-tint hover:text-fg"
              title="Zoom out"
              aria-label="Zoom out"
            >
              <ZoomOut size={14} aria-hidden />
            </button>
            <div className="mx-0.5 h-5 w-px bg-line" />
          </>
        )}
        <button
          type="button"
          onClick={handleFit}
          className="rounded-md p-2 text-fg-secondary transition-colors hover:bg-tint hover:text-fg"
          title="Fit to screen"
          aria-label="Fit to screen"
        >
          <Maximize2 size={14} aria-hidden />
        </button>
        <button
          type="button"
          onClick={() => setShowMinimap((v) => !v)}
          className={`rounded-md p-2 transition-colors ${
            showMinimap ? 'bg-tint text-fg' : 'text-fg-secondary hover:bg-tint hover:text-fg'
          }`}
          title={showMinimap ? 'Hide minimap' : 'Show minimap'}
          aria-label="Minimap"
          aria-pressed={showMinimap}
        >
          <MapIcon size={14} aria-hidden />
        </button>
        <ExportMenu cyRef={cyRef} nodes={nodes} edges={edges} isDark={isDark} />
      </div>

      {/* Minimap (cytoscape-navigator). Always in the DOM (the navigator
          resolves it by id) but hidden until toggled. The library class is
          needed for its inner canvas CSS; the inline styles override its
          default position:fixed 400x400 so it sits as a 180x120 box. */}
      <div
        id="processmap-minimap"
        ref={minimapRef}
        className="cytoscape-navigator overflow-hidden rounded-lg border border-line shadow-md"
        aria-hidden="true"
        style={{
          position: 'absolute',
          top: 12,
          right: 12,
          bottom: 'auto',
          left: 'auto',
          width: 180,
          height: 120,
          zIndex: 10,
          background: mapPalette(isDark).stage,
          display: showMinimap && wideEnoughForMinimap ? 'block' : 'none',
        }}
      />

      {/* Annotation count */}
      {annotations && annotations.length > 0 && (
        <div className="absolute bottom-3 left-3 z-10 flex items-center gap-1.5 rounded-md border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] text-fg-muted">
          <MessageSquare size={11} className="text-accent-strong" aria-hidden />
          <span>
            {annotations.length} {pluralWord(annotations.length, 'annotation')}
          </span>
        </div>
      )}

      {nodes.length === 0 && (
        <div className="absolute inset-0 flex items-center justify-center">
          <div className="text-center">
            <p className="text-[13px] font-medium text-fg">No process data</p>
            <p className="mt-0.5 text-[12px] text-fg-muted">Upload an event log to discover the process map.</p>
          </div>
        </div>
      )}

      {/* Cytoscape canvas. The canvas is opaque to screen readers, so the
          container is labelled and paired with a hidden text summary.
          touch-action: none hands touch gestures to cytoscape so pinch and
          pan work on phones without the page scrolling. */}
      <div
        ref={containerRef}
        role="group"
        aria-roledescription="process map"
        tabIndex={0}
        onKeyDown={handleMapKeyDown}
        aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown + - 0"
        aria-label={`Process map graph showing ${visibleNodeCount} ${
          visibleNodeCount === 1 ? 'activity' : 'activities'
        } and ${visibleEdgeCount} ${
          visibleEdgeCount === 1 ? 'connection' : 'connections'
        }. Arrow keys pan, plus and minus zoom, 0 fits the whole map. On touch devices, pinch to zoom and drag to pan.`}
        className="h-full w-full transition-opacity duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent motion-reduce:transition-none"
        style={{ touchAction: 'none', opacity: placing ? 0 : 1 }}
      />

      <p className="sr-only" aria-live="polite">
        Discovered process map with {visibleNodeCount} {visibleNodeCount === 1 ? 'activity' : 'activities'} and{' '}
        {visibleEdgeCount} {visibleEdgeCount === 1 ? 'connection' : 'connections'} currently visible.
      </p>

      {/* Hover tooltip with the step's numbers, so a glance needs no click. */}
      {hover && showHoverTooltip && (
        <div
          className="pointer-events-none absolute z-20 -translate-x-1/2 -translate-y-full rounded-lg border border-line bg-surface-2 px-3 py-2 text-[12px] shadow-md"
          style={{ left: hover.x, top: hover.y - 30 }}
        >
          <div className="font-medium text-fg">{hover.node.label}</div>
          <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[11.5px]">
            <dt className="text-fg-muted">Runs</dt>
            <dd className="m-0 text-right font-mono tabular-nums text-fg">{formatNumber(hover.node.frequency)}</dd>
            {hover.node.avg_duration != null && (
              <>
                <dt
                  className="text-fg-muted"
                  title="Average time from the previous event in the same case to this step: the wait plus the work"
                >
                  Avg wait
                </dt>
                <dd className="m-0 text-right font-mono tabular-nums text-fg">{formatDuration(hover.node.avg_duration)}</dd>
              </>
            )}
            {hover.node.median_duration != null && (
              <>
                <dt className="text-fg-muted">Median</dt>
                <dd className="m-0 text-right font-mono tabular-nums text-fg">
                  {formatDuration(hover.node.median_duration)}
                </dd>
              </>
            )}
            {(hover.node.is_start || hover.node.is_end) && (
              <>
                <dt className="text-fg-muted">Role</dt>
                <dd className="m-0 text-right text-fg">
                  {hover.node.is_start && hover.node.is_end ? 'start and end' : hover.node.is_start ? 'start' : 'end'}
                </dd>
              </>
            )}
          </dl>
        </div>
      )}
    </div>
  );
};

export default ProcessMap;
