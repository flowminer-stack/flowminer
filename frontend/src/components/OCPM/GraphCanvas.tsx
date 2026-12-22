import { useCallback, useEffect, useRef, useState } from 'react';
import type React from 'react';
import { Map as MapIcon, Maximize2, ZoomIn, ZoomOut } from 'lucide-react';
import clsx from 'clsx';
import cytoscape from 'cytoscape';
import type { Core } from 'cytoscape';
import dagre from 'cytoscape-dagre';
import CyMinimap from '@/components/common/CyMinimap';

try { cytoscape.use(dagre); } catch { /* already registered */ }

// ─── Shared canvas for the OCPM Cytoscape graphs ─────────────────────────────
//
// The graph owner creates the Cytoscape core inside `containerRef` and bumps
// `cyEpoch` after each build. This component frames the graph when the canvas
// gets or changes its size, and draws the zoom, fit and minimap controls in
// the process map's style.

const FIT_PADDING = 32;
// A small graph framed at the canvas size would blow its labels up.
const FIT_MAX_ZOOM = 1.4;

/**
 * Below this zoom, 11 to 12px labels render at 6 to 8px on screen, which reads
 * as blurry however the canvas draws it. A graph that only fits below it
 * opens at this zoom instead, from where the process starts.
 */
export const READABLE_ZOOM = 0.85;

/**
 * Frame every visible element. Returns false while the canvas has no size yet.
 * With `readable`, a graph too big to fit at READABLE_ZOOM opens at that zoom,
 * aligned to its start (left for a left-to-right graph, top for a top-down one)
 * and centred on the other axis. The Fit button passes false to see it all.
 */
export function frameGraph(cy: Core, animate = false, readable = false): boolean {
  cy.resize();
  if (cy.width() === 0 || cy.height() === 0) return false;
  const eles = cy.elements(':visible');
  if (eles.empty()) return true;
  const bb = eles.boundingBox();
  const fitZoom = Math.min(
    FIT_MAX_ZOOM,
    (cy.width() - FIT_PADDING * 2) / Math.max(bb.w, 1),
    (cy.height() - FIT_PADDING * 2) / Math.max(bb.h, 1),
  );
  let zoom = Math.max(cy.minZoom(), fitZoom);
  let pan = {
    x: cy.width() / 2 - ((bb.x1 + bb.x2) / 2) * zoom,
    y: cy.height() / 2 - ((bb.y1 + bb.y2) / 2) * zoom,
  };
  if (readable && fitZoom < READABLE_ZOOM) {
    zoom = Math.min(READABLE_ZOOM, cy.maxZoom());
    const wide = bb.w / Math.max(cy.width(), 1) >= bb.h / Math.max(cy.height(), 1);
    pan = wide
      ? {
          x: FIT_PADDING - bb.x1 * zoom,
          y: bb.h * zoom <= cy.height() - FIT_PADDING * 2
            ? cy.height() / 2 - ((bb.y1 + bb.y2) / 2) * zoom
            : FIT_PADDING - bb.y1 * zoom,
        }
      : {
          x: bb.w * zoom <= cy.width() - FIT_PADDING * 2
            ? cy.width() / 2 - ((bb.x1 + bb.x2) / 2) * zoom
            : FIT_PADDING - bb.x1 * zoom,
          y: FIT_PADDING - bb.y1 * zoom,
        };
  }
  cy.stop();
  if (animate) cy.animate({ zoom, pan }, { duration: 300, easing: 'ease-in-out-cubic' });
  else cy.viewport({ zoom, pan });
  return true;
}

/** True when every visible element is inside the viewport. */
function graphInView(cy: Core): boolean {
  const bb = cy.elements(':visible').boundingBox();
  const ext = cy.extent();
  return bb.x1 >= ext.x1 && bb.x2 <= ext.x2 && bb.y1 >= ext.y1 && bb.y2 <= ext.y2;
}

/**
 * Destroy a core. The minimap's listeners go first: the owner's cleanup runs
 * before the minimap's, and destroying a core under live listeners makes the
 * minimap measure a dead graph.
 */
export function destroyCy(cy: Core) {
  cy.removeAllListeners();
  cy.destroy();
}

/** Viewport options every OCPM graph shares. */
export const CY_VIEWPORT = {
  minZoom: 0.1,
  maxZoom: 3,
  // 1.0 is cytoscape's calibrated default; lower made wheel zoom crawl.
  wheelSensitivity: 1.0,
  boxSelectionEnabled: false,
  pixelRatio: 'auto' as const,
  textureOnViewport: false,
  hideEdgesOnViewport: false,
  userZoomingEnabled: true,
  userPanningEnabled: true,
};

const ctrlBtn = 'rounded-md p-2 text-fg-secondary transition-colors hover:bg-tint hover:text-fg';

export default function GraphCanvas({
  cyRef,
  cyEpoch,
  containerRef,
  label,
  minimapDefault = false,
  footnote,
  className,
}: {
  cyRef: React.MutableRefObject<Core | null>;
  cyEpoch: number;
  containerRef: React.RefObject<HTMLDivElement>;
  /** Accessible name of the graph. Keyboard help is appended. */
  label: string;
  minimapDefault?: boolean;
  /** Small note in the bottom-left corner, hidden on phones. */
  footnote?: React.ReactNode;
  className?: string;
}) {
  const canvasRef = useRef<HTMLDivElement>(null);
  // Once the user zooms or pans, a resize keeps their camera.
  const userMovedRef = useRef(false);
  const [showMinimap, setShowMinimap] = useState(minimapDefault);
  const [canvasWidth, setCanvasWidth] = useState(0);

  // A new core starts framed, and the user's camera moves are tracked on it.
  useEffect(() => {
    const cy = cyRef.current;
    const el = containerRef.current;
    if (!cy || !el || cyEpoch === 0) return;
    userMovedRef.current = false;
    frameGraph(cy, false, true);
    if (!graphInView(cy)) setShowMinimap(true);
    const markMoved = () => { userMovedRef.current = true; cy.stop(); };
    el.addEventListener('wheel', markMoved, { passive: true });
    el.addEventListener('pointerdown', markMoved);
    el.addEventListener('touchstart', markMoved, { passive: true });
    return () => {
      el.removeEventListener('wheel', markMoved);
      el.removeEventListener('pointerdown', markMoved);
      el.removeEventListener('touchstart', markMoved);
    };
  }, [cyEpoch, cyRef, containerRef]);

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
        if (!cy || cy.destroyed()) return;
        if (userMovedRef.current) cy.resize();
        else frameGraph(cy, false, true);
      }, 80);
    });
    ro.observe(el);
    return () => { clearTimeout(timer); ro.disconnect(); };
  }, [cyRef]);

  const zoomBy = useCallback((factor: number) => {
    const cy = cyRef.current;
    if (!cy) return;
    userMovedRef.current = true;
    cy.stop();
    const level = Math.max(cy.minZoom(), Math.min(cy.maxZoom(), cy.zoom() * factor));
    cy.animate({ zoom: { level, renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } } }, { duration: 150, easing: 'ease-out' });
  }, [cyRef]);

  const handleFit = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    userMovedRef.current = false;
    frameGraph(cy, true);
  }, [cyRef]);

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
    [cyRef, zoomBy, handleFit],
  );

  const wideEnoughForMinimap = canvasWidth >= 560;

  return (
    <div ref={canvasRef} className={clsx('relative min-h-0 overflow-hidden', className)}>
      <div
        ref={containerRef}
        className="absolute inset-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
        tabIndex={0}
        role="application"
        aria-label={`${label}. Drag to pan, scroll to zoom, arrow keys pan, plus and minus zoom, 0 fits.`}
        onKeyDown={handleKeyDown}
      />

      <CyMinimap cyRef={cyRef} cyEpoch={cyEpoch} corner="top-right" open={showMinimap && wideEnoughForMinimap} />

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

      {footnote && (
        <p className="pointer-events-none absolute bottom-3 left-3 max-w-[260px] text-[11px] leading-snug text-fg-muted max-sm:hidden">
          {footnote}
        </p>
      )}
    </div>
  );
}
