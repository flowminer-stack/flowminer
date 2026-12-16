import { useEffect, useRef, useState, useCallback } from 'react';
import { Boxes, Maximize2 } from 'lucide-react';
import cytoscape from 'cytoscape';
import dagre from 'cytoscape-dagre';

try { cytoscape.use(dagre); } catch { /* already registered */ }
import type { Core } from 'cytoscape';
import type { OCELSummary, OCDFGResponse } from '@/types';
import { getTypeColor, formatNumber, useGraphColors, useTypeColorResolver } from './shared';
import { Button } from '@/components/ui';
import CyMinimap from '@/components/common/CyMinimap';

// ─── OC-DFG Cytoscape graph ───────────────────────────────────────────────────

export default function OCDFGGraph({
  data,
  summary,
}: {
  data: OCDFGResponse;
  summary: OCELSummary;
}) {
  const colors = useGraphColors();
  const typeColor = useTypeColorResolver(summary.object_types);
  const cyContainerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  // Bumped after each (re)build so the minimap rebinds to the new core.
  const [cyEpoch, setCyEpoch] = useState(0);

  const buildGraph = useCallback(() => {
    if (!cyContainerRef.current) return;
    if (data.nodes.length === 0) return;

    // Preserve the user's zoom/pan across a rebuild (e.g. a theme toggle)
    // so the camera doesn't snap back to the whole graph.
    const prevView = cyRef.current
      ? { zoom: cyRef.current.zoom(), pan: { ...cyRef.current.pan() } }
      : null;
    if (cyRef.current) {
      cyRef.current.destroy();
      cyRef.current = null;
    }

    const { nodeBg, nodeBorder, nodeText, edgeTextBg, edgeText: edgeTextColor } = colors;

    const uniqueNodeIds = new Set<string>();
    const nodeElements: cytoscape.ElementDefinition[] = [];
    for (const node of data.nodes) {
      if (!uniqueNodeIds.has(node.id)) {
        uniqueNodeIds.add(node.id);
        nodeElements.push({
          data: {
            id: node.id,
            label: node.label,
            frequency: node.frequency,
          },
        });
      }
    }

    const edgeElements: cytoscape.ElementDefinition[] = data.edges.map((edge, i) => ({
      data: {
        id: `e-${i}`,
        source: edge.source,
        target: edge.target,
        frequency: edge.frequency,
        label: String(edge.frequency),
        edgeColor: typeColor(edge.object_type),
        object_type: edge.object_type,
      },
    }));

    const cy = cytoscape({
      container: cyContainerRef.current,
      elements: [...nodeElements, ...edgeElements],
      style: [
        {
          selector: 'node',
          style: {
            'label': 'data(label)',
            'text-wrap': 'wrap',
            'text-max-width': '90px',
            'font-size': '11px',
            'font-family': 'Geist, system-ui, sans-serif',
            'font-weight': 500,
            'background-color': nodeBg,
            'border-width': 1.5,
            'border-color': nodeBorder,
            'shape': 'roundrectangle',
            'width': 'label',
            'height': 'label',
            'padding': '10px',
            'text-valign': 'center',
            'text-halign': 'center',
            'color': nodeText,
          } as any,
        },
        {
          selector: 'edge',
          style: {
            'curve-style': 'bezier',
            'target-arrow-shape': 'vee',
            'arrow-scale': 0.8,
            'line-color': 'data(edgeColor)',
            'target-arrow-color': 'data(edgeColor)',
            'width': 2,
            // Opaque edges-with-arrows render >2x faster than
            // semi-transparent ones; the colour already reads as light.
            'opacity': 1,
            'label': 'data(label)',
            'min-zoomed-font-size': 9,
            'font-size': '9px',
            'font-family': 'Geist Mono, monospace',
            'text-rotation': 'autorotate',
            'text-background-color': edgeTextBg,
            'text-background-opacity': 0.85,
            'text-background-padding': '3px',
            'text-background-shape': 'roundrectangle',
            'color': edgeTextColor,
            'text-margin-y': -8,
          } as any,
        },
      ],
      layout: {
        name: 'dagre',
        rankDir: 'LR',
        nodeSep: 60,
        rankSep: 120,
        edgeSep: 30,
        animate: false,
        fit: !prevView,
        padding: 50,
      } as any,
      userZoomingEnabled: true,
      userPanningEnabled: true,
      minZoom: 0.15,
      maxZoom: 5,
      // 1.0 is cytoscape's calibrated default; 0.3 made wheel zoom ~3x
      // slower than every other app. hideEdgesOnViewport keeps pan/zoom
      // cheap without blanking the canvas (see ProcessMap for why not
      // textureOnViewport).
      wheelSensitivity: 1.0,
      pixelRatio: 'auto',
      textureOnViewport: false,
      hideEdgesOnViewport: false,
    });

    if (prevView) cy.viewport({ zoom: prevView.zoom, pan: prevView.pan });
    // Readable label floor: 11px labels at 0.85 render at about 9px.
    else if (cy.zoom() < 0.85) { cy.zoom(0.85); cy.center(); }
    cyRef.current = cy;
    setCyEpoch((e) => e + 1);
  }, [data, colors, typeColor]);

  useEffect(() => {
    buildGraph();
    return () => {
      cyRef.current?.destroy();
      cyRef.current = null;
    };
  }, [buildGraph]);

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

  return (
    <div className="relative h-full">
      <div ref={cyContainerRef} className="h-full w-full" />
      {/* A small graph fits the canvas, and an open minimap would hide part of it. */}
      <CyMinimap
        cyRef={cyRef}
        cyEpoch={cyEpoch}
        corner="bottom-right"
        defaultOpen={data.nodes.length > 15}
      />
      <Button
        variant="secondary"
        size="sm"
        icon={<Maximize2 size={13} />}
        onClick={() => cyRef.current?.fit(undefined, 50)}
        className="absolute right-3 top-3"
      >
        Fit
      </Button>

      {/* Legend */}
      <div className="absolute bottom-3 left-3 max-w-[calc(100%-24px)] rounded-[10px] border border-line bg-surface-2/95 px-3 py-2 max-sm:hidden">
        <p className="mb-1.5 text-[12px] font-medium text-fg-muted">Object types</p>
        <div className="space-y-1">
          {summary.object_types.map((type) => (
            <div key={type} className="flex items-center gap-2">
              <div
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: getTypeColor(summary.object_types, type) }}
              />
              <span className="text-[11px] text-fg-secondary">{type}</span>
              <span className="ml-1 font-mono text-[11px] text-fg-muted">
                {formatNumber(summary.objects_per_type?.[type] ?? 0)}
              </span>
            </div>
          ))}
        </div>
        <p className="mt-1.5 max-w-[220px] text-[11px] leading-snug text-fg-muted">
          Edge numbers count how often an object of that type went directly from one activity to
          the next, as on the flattened map.
        </p>
      </div>
    </div>
  );
}
