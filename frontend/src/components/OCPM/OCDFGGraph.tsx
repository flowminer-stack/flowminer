import { useEffect, useMemo, useRef, useState, useCallback } from 'react';
import { Boxes } from 'lucide-react';
import cytoscape from 'cytoscape';
import clsx from 'clsx';

import type { Core } from 'cytoscape';
import type { OCELSummary, OCDFGResponse, OCDFGEdge } from '@/types';
import { getTypeColor, formatNumber, useGraphColors, useTypeColorResolver } from './shared';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import GraphCanvas, { CY_VIEWPORT, destroyCy } from './GraphCanvas';
import { flowOrder, layoutFlow, routeSegments } from '@/components/ProcessMap/flowLayout';
import type { ProcessEdge, ProcessNode } from '@/types';
import { plural } from '@/utils/format';

// ─── OC-DFG Cytoscape graph ───────────────────────────────────────────────────

type Detail = 'simple' | 'medium' | 'full';

/**
 * Detail levels. An edge stays when it carries at least this share of the
 * busiest edge of its own object type, so a small type (a few trucks) keeps
 * its main path next to a busy one (thousands of handling units).
 */
const DETAIL_SHARE: Record<Detail, number> = { simple: 0.2, medium: 0.05, full: 0 };
const DETAIL_OPTIONS: { value: Detail; label: string; title: string }[] = [
  { value: 'simple', label: 'Simple', title: 'Main paths of each object type' },
  { value: 'medium', label: 'Medium', title: 'Hide paths under 5% of the busiest path of their type' },
  { value: 'full', label: 'All', title: 'Every path' },
];

const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });

function filterEdges(edges: OCDFGEdge[], detail: Detail): OCDFGEdge[] {
  const share = DETAIL_SHARE[detail];
  if (share === 0) return edges;
  const maxByType = new Map<string, number>();
  for (const e of edges) maxByType.set(e.object_type, Math.max(maxByType.get(e.object_type) ?? 0, e.frequency));
  return edges.filter((e) => e.frequency >= share * (maxByType.get(e.object_type) ?? 0));
}

const BOX_W = 136;
const LABEL_FONT = '500 12px Geist, system-ui, sans-serif';
let ruler: CanvasRenderingContext2D | null = null;

/** Box height for a label that wraps at BOX_W. */
function boxHeight(label: string): number {
  ruler ??= document.createElement('canvas').getContext('2d');
  if (!ruler) return 34;
  ruler.font = LABEL_FONT;
  let lines = 1;
  let line = '';
  for (const word of label.split(/\s+/)) {
    const next = line ? `${line} ${word}` : word;
    if (line && ruler.measureText(next).width > BOX_W - 18) {
      lines++;
      line = word;
    } else line = next;
  }
  return 20 + lines * 15;
}

/** Typical order of the activities, over all object types together. */
function typicalOrder(data: OCDFGResponse): Map<string, number> {
  const runs = new Map<string, number>();
  for (const n of data.nodes) runs.set(n.id, Math.max(runs.get(n.id) ?? 0, n.frequency));
  const nodes = [...runs].map(([id, frequency]) => ({ id, label: id, frequency }) as ProcessNode);
  return flowOrder(nodes, data.edges.filter((e) => e.source !== e.target) as unknown as ProcessEdge[]);
}

export default function OCDFGGraph({
  data,
  summary,
}: {
  data: OCDFGResponse;
  summary: OCELSummary;
}) {
  const colors = useGraphColors();
  const [stage] = useResolvedColors(['rgb(var(--c-s1))']);
  const typeColor = useTypeColorResolver(summary.object_types);
  const cyContainerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  // Bumped after each (re)build so the minimap rebinds to the new core.
  const [cyEpoch, setCyEpoch] = useState(0);
  const [detail, setDetail] = useState<Detail>(() =>
    // The most detail that still reads at a glance.
    data.edges.length <= 18 ? 'full' : filterEdges(data.edges, 'medium').length <= 18 ? 'medium' : 'simple',
  );
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(() => new Set());

  const visibleEdges = useMemo(() => filterEdges(data.edges, detail), [data.edges, detail]);

  const styles = useMemo(
    () => [
      {
        selector: 'node',
        style: {
          'label': 'data(label)',
          'text-wrap': 'wrap',
          'text-max-width': `${BOX_W - 18}px`,
          'font-size': '12px',
          'font-family': 'Geist, system-ui, sans-serif',
          'font-weight': 500,
          'background-color': colors.nodeBg,
          'border-width': 1.5,
          'border-color': colors.nodeBorder,
          'shape': 'roundrectangle',
          'width': BOX_W,
          'height': 'data(h)',
          'text-valign': 'center',
          'text-halign': 'center',
          'color': colors.nodeText,
        },
      },
      {
        selector: 'edge',
        style: {
          // Every edge carries its own route (flowLayout.ts), around the boxes.
          'curve-style': 'segments',
          'edge-distances': 'node-position',
          'segment-weights': 'data(weights)',
          'segment-distances': 'data(distances)',
          'source-endpoint': 'data(from)',
          'target-endpoint': 'data(to)',
          'line-join': 'round',
          'target-arrow-shape': 'triangle',
          'arrow-scale': 0.7,
          'line-color': 'data(edgeColor)',
          'target-arrow-color': 'data(edgeColor)',
          'source-arrow-color': 'data(edgeColor)',
          'width': 'data(width)',
          'opacity': 1,
          'label': 'data(label)',
          'min-zoomed-font-size': 8,
          'font-size': '10px',
          'font-family': 'Geist Mono, monospace',
          'color': colors.edgeText,
          // A halo in the canvas colour keeps the number off the lines.
          'text-outline-color': stage,
          'text-outline-width': 3,
          'text-outline-opacity': 1,
        },
      },
      // Runs against the typical order. Its route is stored earlier step first.
      { selector: 'edge.back', style: { 'target-arrow-shape': 'none', 'source-arrow-shape': 'triangle' } },
      // An object that repeats a step: a count in the box, in its type's colour.
      { selector: 'node.repeats', style: { 'text-margin-y': -8 } },
      {
        selector: 'node.again',
        style: {
          'width': 'data(w)',
          'height': 13,
          'padding': '0px',
          'border-width': 0,
          'background-opacity': 0,
          'font-size': '10px',
          'font-family': 'Geist Mono, monospace',
          'text-wrap': 'none',
          'color': 'data(edgeColor)',
          'events': 'no',
          'z-index': 5,
        },
      },
      { selector: 'edge.type-hidden', style: { display: 'none' } },
      { selector: 'node.type-hidden', style: { opacity: 0.35 } },
      { selector: 'node.again.type-hidden', style: { display: 'none' } },
    ] as unknown as cytoscape.StylesheetJson,
    [colors, stage],
  );
  const stylesRef = useRef(styles);
  stylesRef.current = styles;
  const typeColorRef = useRef(typeColor);
  typeColorRef.current = typeColor;

  // Build the graph when the data or the detail level changes. Theme and
  // type toggles restyle the live graph below and keep the layout.
  useEffect(() => {
    const container = cyContainerRef.current;
    if (!container || data.nodes.length === 0) return;

    const used = new Set<string>();
    for (const e of visibleEdges) { used.add(e.source); used.add(e.target); }
    const seen = new Set<string>();
    const nodeElements: cytoscape.ElementDefinition[] = [];
    for (const node of data.nodes) {
      if (seen.has(node.id)) continue;
      seen.add(node.id);
      // Keep every activity at full detail; at lower detail drop those left without a path.
      if (detail !== 'full' && used.size > 0 && !used.has(node.id)) continue;
      nodeElements.push({ data: { id: node.id, label: node.label, frequency: node.frequency, h: boxHeight(node.label) } });
    }

    const maxFreq = Math.max(1, ...visibleEdges.map((e) => e.frequency));
    const order = typicalOrder(data);
    // Earlier step first, so an edge against the order is routed like the others.
    const back = (e: OCDFGEdge) => (order.get(e.source) ?? 0) > (order.get(e.target) ?? 0);
    const routed = visibleEdges.filter((e) => e.source !== e.target);
    const repeats = new Map<string, OCDFGEdge[]>();
    for (const e of visibleEdges) if (e.source === e.target) repeats.set(e.source, [...(repeats.get(e.source) ?? []), e]);
    for (const n of nodeElements) {
      if (!repeats.has(n.data.id as string)) continue;
      n.data.h += 15;
      n.classes = 'repeats';
    }
    const boxes = nodeElements.map((n) => ({ id: n.data.id as string, width: BOX_W, height: n.data.h as number }));
    const links = routed.map((e) => ({
      a: back(e) ? e.target : e.source,
      b: back(e) ? e.source : e.target,
      n: e.frequency,
      label: { width: 10 + compact.format(e.frequency).length * 6.5, height: 16 },
    }));
    // Lay it out both ways and keep the one that comes out larger on this canvas.
    const w = Math.max(1, container.clientWidth);
    const h = Math.max(1, container.clientHeight);
    const scale = (p: { width: number; height: number }) => Math.min(w / Math.max(1, p.width), h / Math.max(1, p.height));
    const across = layoutFlow(boxes, links, true);
    const down = layoutFlow(boxes, links, false);
    const place = scale(down) > scale(across) ? down : across;
    const edgeData = (edge: OCDFGEdge, id: string) => ({
      id,
      frequency: edge.frequency,
      label: compact.format(edge.frequency),
      edgeColor: typeColorRef.current(edge.object_type),
      width: 1.25 + 4 * Math.sqrt(edge.frequency / maxFreq),
      object_type: edge.object_type,
    });
    const edgeElements: cytoscape.ElementDefinition[] = [
      ...place.routes.map((r) => ({
        data: {
          ...edgeData(routed[r.i], `e-${r.i}`),
          source: r.a,
          target: r.b,
          ...routeSegments(place.nodes.get(r.a)!, place.nodes.get(r.b)!, r.points),
        },
        classes: back(routed[r.i]) ? 'back' : '',
      })),
    ];
    for (const n of nodeElements) {
      const p = place.nodes.get(n.data.id as string)!;
      n.position = { x: p.x, y: p.y };
    }
    const badges: cytoscape.ElementDefinition[] = [...repeats].flatMap(([id, list]) => {
      const p = place.nodes.get(id);
      if (!p) return [];
      const top = [...list].sort((x, y) => y.frequency - x.frequency).slice(0, 3);
      const w = BOX_W / Math.max(2, top.length);
      return top.map((e, i) => ({
        data: {
          id: `again-${id}-${e.object_type}`,
          label: `↻ ${compact.format(e.frequency)}`,
          w,
          object_type: e.object_type,
          edgeColor: typeColorRef.current(e.object_type),
        },
        position: { x: p.x + (i - (top.length - 1) / 2) * w, y: p.y + p.height / 2 - 12 },
        classes: 'again',
      }));
    });

    const cy = cytoscape({
      container,
      elements: [...nodeElements, ...edgeElements, ...badges],
      style: stylesRef.current,
      layout: { name: 'preset', fit: false },
      ...CY_VIEWPORT,
      autoungrabify: true,
    });
    cyRef.current = cy;
    setCyEpoch((e) => e + 1);

    return () => {
      destroyCy(cy);
      if (cyRef.current === cy) cyRef.current = null;
    };
  }, [data, visibleEdges, detail]);

  // Theme change: restyle in place so the camera stays put.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.style().fromJson(styles).update();
      cy.elements('[object_type]').forEach((e) => { e.data('edgeColor', typeColor(e.data('object_type'))); });
    });
  }, [styles, typeColor, cyEpoch]);

  // Object type toggles hide that type's edges and fade activities left with none.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.elements('[object_type]').forEach((e) => { e.toggleClass('type-hidden', hiddenTypes.has(e.data('object_type'))); });
      cy.nodes().not('.again').forEach((n) => {
        const edges = n.connectedEdges();
        n.toggleClass('type-hidden', edges.nonempty() && edges.filter('.type-hidden').length === edges.length);
      });
    });
  }, [hiddenTypes, cyEpoch]);

  const toggleType = useCallback((type: string) => {
    setHiddenTypes((prev) => {
      const next = new Set(prev);
      if (next.has(type)) next.delete(type);
      else next.add(type);
      return next;
    });
  }, []);

  if (data.nodes.length === 0) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="text-center">
          <Boxes size={32} className="mx-auto mb-3 text-fg-muted" aria-hidden />
          <p className="text-[13px] text-fg-muted">This OCEL log has no activities.</p>
        </div>
      </div>
    );
  }

  const typesInGraph = new Set(data.edges.map((e) => e.object_type));

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* Legend and detail, above the canvas so nothing covers the graph. */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-3 py-2">
        <div
          role="group"
          aria-label="Object types, click to show or hide"
          className="-mx-1 flex min-w-0 basis-full gap-1 overflow-x-auto px-1 sm:basis-0 sm:flex-1 sm:flex-wrap"
        >
          {summary.object_types.map((type) => {
            const hidden = hiddenTypes.has(type);
            const present = typesInGraph.has(type);
            const color = getTypeColor(summary.object_types, type);
            return (
              <button
                key={type}
                type="button"
                onClick={() => toggleType(type)}
                disabled={!present}
                aria-pressed={!hidden}
                title={hidden ? `Show ${type} paths` : `Hide ${type} paths`}
                className={clsx(
                  'flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1 text-[12px] transition-colors',
                  hidden || !present
                    ? 'border-dashed border-line text-fg-muted'
                    : 'border-line bg-surface-2 text-fg-secondary hover:text-fg',
                  !present && 'cursor-default opacity-60',
                )}
              >
                <span
                  aria-hidden
                  className="h-2 w-2 rounded-full"
                  style={{
                    backgroundColor: hidden ? 'transparent' : color,
                    boxShadow: hidden ? `inset 0 0 0 1.5px ${color}` : undefined,
                  }}
                />
                <span className={clsx(hidden && 'line-through')}>{type}</span>
                <span className="font-mono text-[11px] text-fg-muted">
                  {formatNumber(summary.objects_per_type?.[type] ?? 0)}
                </span>
              </button>
            );
          })}
        </div>
        <div className="flex items-center gap-2">
          <SegmentedControl
            label="Detail"
            showLabel
            size="sm"
            variant="muted"
            value={detail}
            onChange={setDetail}
            options={DETAIL_OPTIONS}
          />
          {visibleEdges.length < data.edges.length && (
            <span className="whitespace-nowrap text-[11px] text-fg-muted">
              {visibleEdges.length} of {plural(data.edges.length, 'path')}
            </span>
          )}
        </div>
      </div>

      <GraphCanvas
        cyRef={cyRef}
        cyEpoch={cyEpoch}
        containerRef={cyContainerRef}
        label="Object-centric directly-follows graph"
        minimapDefault={data.nodes.length > 15}
        className="flex-1"
        footnote="Numbers count how often an object of that type went directly from one activity to the next, ↻ how often it repeated the same one."
      />
    </div>
  );
}
