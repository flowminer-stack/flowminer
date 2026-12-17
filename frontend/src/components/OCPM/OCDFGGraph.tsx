import { useEffect, useMemo, useRef, useState, useCallback } from 'react';
import type React from 'react';
import { Boxes, Map as MapIcon, Maximize2, ZoomIn, ZoomOut } from 'lucide-react';
import cytoscape from 'cytoscape';
import dagre from 'cytoscape-dagre';
import clsx from 'clsx';

try { cytoscape.use(dagre); } catch { /* already registered */ }
import type { Core } from 'cytoscape';
import type { OCELSummary, OCDFGResponse, OCDFGEdge } from '@/types';
import { getTypeColor, formatNumber, useGraphColors, useTypeColorResolver } from './shared';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { SegmentedControl } from '@/components/ui/SegmentedControl';
import CyMinimap from '@/components/common/CyMinimap';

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

const FIT_PADDING = 32;
// A small graph framed at the canvas size would blow its labels up.
const FIT_MAX_ZOOM = 1.4;

const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 });

function filterEdges(edges: OCDFGEdge[], detail: Detail): OCDFGEdge[] {
  const share = DETAIL_SHARE[detail];
  if (share === 0) return edges;
  const maxByType = new Map<string, number>();
  for (const e of edges) maxByType.set(e.object_type, Math.max(maxByType.get(e.object_type) ?? 0, e.frequency));
  return edges.filter((e) => e.frequency >= share * (maxByType.get(e.object_type) ?? 0));
}

/** Frame every visible element. Returns false while the canvas has no size yet. */
function frameGraph(cy: Core, animate = false): boolean {
  cy.resize();
  if (cy.width() === 0 || cy.height() === 0) return false;
  const eles = cy.elements(':visible');
  if (eles.empty()) return true;
  const bb = eles.boundingBox();
  const zoom = Math.max(
    cy.minZoom(),
    Math.min(
      FIT_MAX_ZOOM,
      (cy.width() - FIT_PADDING * 2) / Math.max(bb.w, 1),
      (cy.height() - FIT_PADDING * 2) / Math.max(bb.h, 1),
    ),
  );
  const pan = {
    x: cy.width() / 2 - ((bb.x1 + bb.x2) / 2) * zoom,
    y: cy.height() / 2 - ((bb.y1 + bb.y2) / 2) * zoom,
  };
  cy.stop();
  if (animate) cy.animate({ zoom, pan }, { duration: 300, easing: 'ease-in-out-cubic' });
  else cy.viewport({ zoom, pan });
  return true;
}

const ctrlBtn = 'rounded-md p-2 text-fg-secondary transition-colors hover:bg-tint hover:text-fg';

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
  const canvasRef = useRef<HTMLDivElement>(null);
  const cyContainerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  // Once the user zooms or pans, a resize keeps their camera.
  const userMovedRef = useRef(false);
  // Bumped after each (re)build so the minimap rebinds to the new core.
  const [cyEpoch, setCyEpoch] = useState(0);
  const [detail, setDetail] = useState<Detail>(data.edges.length > 30 ? 'medium' : 'full');
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(() => new Set());
  const [showMinimap, setShowMinimap] = useState(data.nodes.length > 15);
  const [canvasWidth, setCanvasWidth] = useState(0);

  const visibleEdges = useMemo(() => filterEdges(data.edges, detail), [data.edges, detail]);

  const styles = useMemo(
    () => [
      {
        selector: 'node',
        style: {
          'label': 'data(label)',
          'text-wrap': 'wrap',
          'text-max-width': '84px',
          'font-size': '11px',
          'font-family': 'Geist, system-ui, sans-serif',
          'font-weight': 500,
          'background-color': colors.nodeBg,
          'border-width': 1.5,
          'border-color': colors.nodeBorder,
          'shape': 'roundrectangle',
          'width': 'label',
          'height': 'label',
          'padding': '8px',
          'text-valign': 'center',
          'text-halign': 'center',
          'color': colors.nodeText,
        },
      },
      {
        selector: 'edge',
        style: {
          // Rounded elbows that flow left to right and turn just before the target,
          // so a long edge runs along its source row instead of through nodes. Parallel edges (one per
          // object type) and loops switch to bezier below so they fan apart.
          'curve-style': 'taxi',
          'taxi-direction': 'horizontal',
          'taxi-turn': -22,
          'taxi-turn-min-distance': 10,
          'taxi-radius': 14,
          'source-endpoint': 'outside-to-node',
          'target-arrow-shape': 'triangle',
          'arrow-scale': 0.7,
          'line-color': 'data(edgeColor)',
          'target-arrow-color': 'data(edgeColor)',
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
      { selector: 'edge.tb', style: { 'taxi-direction': 'vertical' } },
      {
        selector: 'edge.multi',
        style: { 'curve-style': 'bezier', 'control-point-step-size': 44 },
      },
      {
        selector: 'edge:loop',
        style: { 'curve-style': 'bezier', 'control-point-step-size': 48, 'loop-direction': '-40deg', 'loop-sweep': '-50deg' },
      },
      { selector: 'edge.type-hidden', style: { display: 'none' } },
      { selector: 'node.type-hidden', style: { opacity: 0.35 } },
    ] as cytoscape.StylesheetJson,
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
      nodeElements.push({ data: { id: node.id, label: node.label, frequency: node.frequency } });
    }

    // A portrait canvas (a phone) reads better top to bottom.
    const vertical = container.clientWidth > 0 && container.clientWidth < container.clientHeight;
    const maxFreq = Math.max(1, ...visibleEdges.map((e) => e.frequency));
    // Node pairs joined by more than one edge, in either direction.
    const pairKey = (e: OCDFGEdge) => [e.source, e.target].sort().join('\u0000');
    const pairCount = new Map<string, number>();
    for (const e of visibleEdges) pairCount.set(pairKey(e), (pairCount.get(pairKey(e)) ?? 0) + 1);
    const edgeElements: cytoscape.ElementDefinition[] = visibleEdges.map((edge, i) => ({
      data: {
        id: `e-${i}`,
        source: edge.source,
        target: edge.target,
        frequency: edge.frequency,
        label: compact.format(edge.frequency),
        edgeColor: typeColorRef.current(edge.object_type),
        width: 1.25 + 2.75 * (Math.log1p(edge.frequency) / Math.log1p(maxFreq)),
        object_type: edge.object_type,
      },
      classes: clsx((pairCount.get(pairKey(edge)) ?? 0) > 1 && 'multi', vertical && 'tb'),
    }));

    const cy = cytoscape({
      container,
      elements: [...nodeElements, ...edgeElements],
      style: stylesRef.current,
      layout: {
        name: 'dagre',
        rankDir: vertical ? 'TB' : 'LR',
        nodeSep: 28,
        rankSep: 52,
        edgeSep: 18,
        ranker: 'network-simplex',
        animate: false,
        fit: false,
      } as cytoscape.LayoutOptions,
      minZoom: 0.1,
      maxZoom: 3,
      // 1.0 is cytoscape's calibrated default; lower made wheel zoom crawl.
      wheelSensitivity: 1.0,
      boxSelectionEnabled: false,
      autoungrabify: true,
      pixelRatio: 'auto',
      textureOnViewport: false,
      hideEdgesOnViewport: false,
      userZoomingEnabled: true,
      userPanningEnabled: true,
    });
    cyRef.current = cy;
    userMovedRef.current = false;
    // The canvas may have no size yet (the card is still laying out). The
    // size watcher below frames it once it does.
    frameGraph(cy);
    setCyEpoch((e) => e + 1);

    const markMoved = () => { userMovedRef.current = true; cy.stop(); };
    container.addEventListener('wheel', markMoved, { passive: true });
    container.addEventListener('pointerdown', markMoved);
    container.addEventListener('touchstart', markMoved, { passive: true });

    return () => {
      container.removeEventListener('wheel', markMoved);
      container.removeEventListener('pointerdown', markMoved);
      container.removeEventListener('touchstart', markMoved);
      cy.destroy();
      if (cyRef.current === cy) cyRef.current = null;
    };
  }, [data, visibleEdges, detail]);

  // Frame the graph whenever the canvas changes size (first paint, a tab
  // that becomes visible, a window resize) until the user moves the camera.
  useEffect(() => {
    const el = canvasRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const ro = new ResizeObserver((entries) => {
      setCanvasWidth(entries[0]?.contentRect.width ?? 0);
      clearTimeout(timer);
      timer = setTimeout(() => {
        const cy = cyRef.current;
        if (!cy) return;
        if (userMovedRef.current) cy.resize();
        else frameGraph(cy);
      }, 80);
    });
    ro.observe(el);
    return () => { clearTimeout(timer); ro.disconnect(); };
  }, []);

  // Theme change: restyle in place so the camera stays put.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.style().fromJson(styles).update();
      cy.edges().forEach((e) => { e.data('edgeColor', typeColor(e.data('object_type'))); });
    });
  }, [styles, typeColor, cyEpoch]);

  // Object type toggles hide that type's edges and fade activities left with none.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.edges().forEach((e) => { e.toggleClass('type-hidden', hiddenTypes.has(e.data('object_type'))); });
      cy.nodes().forEach((n) => {
        const edges = n.connectedEdges();
        n.toggleClass('type-hidden', edges.nonempty() && edges.filter('.type-hidden').length === edges.length);
      });
    });
  }, [hiddenTypes, cyEpoch]);

  const zoomBy = useCallback((factor: number) => {
    const cy = cyRef.current;
    if (!cy) return;
    userMovedRef.current = true;
    cy.stop();
    const level = Math.max(cy.minZoom(), Math.min(cy.maxZoom(), cy.zoom() * factor));
    cy.animate({ zoom: { level, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } } }, { duration: 150, easing: 'ease-out' });
  }, []);

  const handleFit = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    userMovedRef.current = false;
    frameGraph(cy, true);
  }, []);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      const cy = cyRef.current;
      if (!cy || e.altKey || e.ctrlKey || e.metaKey) return;
      const step = e.shiftKey ? 240 : 80;
      const moves: Record<string, [number, number]> = {
        ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step],
      };
      if (moves[e.key]) {
        userMovedRef.current = true;
        cy.panBy({ x: moves[e.key][0], y: moves[e.key][1] });
      } else if (e.key === '+' || e.key === '=') zoomBy(1.3);
      else if (e.key === '-' || e.key === '_') zoomBy(1 / 1.3);
      else if (e.key === '0') handleFit();
      else return;
      e.preventDefault();
    },
    [zoomBy, handleFit],
  );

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
  const wideEnoughForMinimap = canvasWidth >= 560;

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
              {visibleEdges.length} of {data.edges.length} paths
            </span>
          )}
        </div>
      </div>

      <div ref={canvasRef} className="relative min-h-0 flex-1 overflow-hidden">
        <div
          ref={cyContainerRef}
          className="absolute inset-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
          tabIndex={0}
          role="application"
          aria-label="Object-centric directly-follows graph. Drag to pan, scroll to zoom, arrow keys pan, plus and minus zoom, 0 fits."
          onKeyDown={handleKeyDown}
        />

        <CyMinimap
          cyRef={cyRef}
          cyEpoch={cyEpoch}
          corner="top-right"
          open={showMinimap && wideEnoughForMinimap}
        />

        {/* Canvas controls, bottom-right, as on the process map. */}
        <div className="absolute bottom-3 right-3 z-10 flex items-center gap-px rounded-lg border border-line bg-surface-2 p-0.5 shadow-sm">
          <button type="button" onClick={() => zoomBy(1.3)} className={ctrlBtn} title="Zoom in" aria-label="Zoom in">
            <ZoomIn size={14} aria-hidden />
          </button>
          <button type="button" onClick={() => zoomBy(1 / 1.3)} className={ctrlBtn} title="Zoom out" aria-label="Zoom out">
            <ZoomOut size={14} aria-hidden />
          </button>
          <div className="mx-0.5 h-5 w-px bg-line" />
          <button type="button" onClick={handleFit} className={ctrlBtn} title="Fit to screen" aria-label="Fit to screen">
            <Maximize2 size={14} aria-hidden />
          </button>
          {wideEnoughForMinimap && (
            <button
              type="button"
              onClick={() => setShowMinimap((v) => !v)}
              className={clsx(
                'rounded-md p-2 transition-colors',
                showMinimap ? 'bg-tint text-fg' : 'text-fg-secondary hover:bg-tint hover:text-fg',
              )}
              title={showMinimap ? 'Hide minimap' : 'Show minimap'}
              aria-label="Minimap"
              aria-pressed={showMinimap}
            >
              <MapIcon size={14} aria-hidden />
            </button>
          )}
        </div>

        <p className="pointer-events-none absolute bottom-3 left-3 max-w-[50%] text-[11px] leading-snug text-fg-muted max-sm:hidden">
          Numbers count how often an object of that type went directly from one activity to the next.
        </p>
      </div>
    </div>
  );
}
