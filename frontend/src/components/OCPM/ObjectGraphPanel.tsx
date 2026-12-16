import { useEffect, useRef, useState } from 'react';
import cytoscape from 'cytoscape';
import { ocel } from '@/api/client';
import { Callout } from '@/components/patterns';
import { SegmentedControl } from '@/components/ui';
import { infoTint } from '@/components/viz/vizKit';
import { useGraphColors } from './shared';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import type { ObjectsGraphResponse } from '@/types';

// ─── OCEL-Native: Object Graph ────────────────────────────────────────────────

const GRAPH_TYPE_OPTIONS = [
  { value: 'object_interaction', label: 'Interaction', title: 'Objects that share an event' },
  { value: 'object_descendants', label: 'Descendants', title: 'Objects created after another object, in its events' },
  { value: 'object_inheritance', label: 'Inheritance', title: 'Objects that carry on where another one stopped' },
  { value: 'object_cobirth', label: 'Co-birth', title: 'Objects that start in the same event' },
  { value: 'object_codeath', label: 'Co-death', title: 'Objects that end in the same event' },
];

// Descendant and inheritance edges point from the earlier object to the later
// one. The other graph types are symmetric.
const DIRECTED_GRAPH_TYPES = new Set(['object_descendants', 'object_inheritance']);

function ObjectGraphVisual({ data }: { data: ObjectsGraphResponse }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const colors = useGraphColors();

  useEffect(() => {
    if (!containerRef.current || data.edges.length === 0) return;

    const { nodeBg, nodeBorder, nodeText, info, edgeText, edgeTextBg } = colors;
    const directed = DIRECTED_GRAPH_TYPES.has(data.graph_type);

    // Collect unique types and their total interaction counts
    const typeCounts: Record<string, number> = {};
    data.edges.forEach((e) => {
      typeCounts[e.source_obj] = (typeCounts[e.source_obj] || 0) + e.count;
      typeCounts[e.target_obj] = (typeCounts[e.target_obj] || 0) + e.count;
    });

    const maxCount = Math.max(...Object.values(typeCounts), 1);
    const maxEdgeCount = Math.max(...data.edges.map((e) => e.count), 1);

    const elements: cytoscape.ElementDefinition[] = [];

    // Nodes = object types
    Object.entries(typeCounts).forEach(([type, count]) => {
      const size = 50 + (count / maxCount) * 60;
      elements.push({
        data: { id: type, label: `${type}\n${count.toLocaleString()}`, size },
      });
    });

    // Edges = type-to-type with width by count
    data.edges.forEach((e, i) => {
      const w = 1 + (e.count / maxEdgeCount) * 8;
      elements.push({
        data: {
          id: `e${i}`,
          source: e.source_obj,
          target: e.target_obj,
          label: e.count.toLocaleString(),
          width: w,
        },
      });
    });

    const cy = cytoscape({
      container: containerRef.current,
      elements,
      style: [
        {
          selector: 'node',
          style: {
            'label': 'data(label)', 'text-wrap': 'wrap', 'text-max-width': '100px',
            'font-size': '11px', 'font-family': 'Geist, sans-serif', 'font-weight': 600,
            'background-color': nodeBg, 'border-width': 1.5, 'border-color': nodeBorder,
            'shape': 'ellipse', 'width': 'data(size)', 'height': 'data(size)',
            'text-valign': 'center', 'text-halign': 'center', 'color': nodeText,
          } as any,
        },
        {
          selector: 'edge',
          style: {
            'width': 'data(width)', 'line-color': info, 'target-arrow-color': info,
            'target-arrow-shape': directed ? 'triangle' : 'none', 'curve-style': 'bezier', 'opacity': 0.5,
            'label': 'data(label)', 'min-zoomed-font-size': 9, 'font-size': '9px', 'font-family': 'Geist Mono, monospace',
            'text-rotation': 'autorotate', 'color': edgeText,
            'text-background-color': edgeTextBg,
            'text-background-opacity': 0.85, 'text-background-padding': '3px',
            'text-background-shape': 'roundrectangle', 'text-margin-y': -8,
          } as any,
        },
      ],
      layout: { name: 'circle', padding: 60, animate: false } as any,
      userZoomingEnabled: true, userPanningEnabled: true, minZoom: 0.15, maxZoom: 5, wheelSensitivity: 1.0, pixelRatio: 'auto', textureOnViewport: false, hideEdgesOnViewport: false,
    });

    return () => { cy.destroy(); };
  }, [data, colors]);

  if (data.edges.length === 0) {
    return <p className="m-0 py-4 text-center text-[13px] text-fg-muted">No objects are related this way.</p>;
  }

  return (
    <div className="flex flex-col gap-3">
      <p className="m-0 text-[13px] text-fg-secondary">
        <span className="font-mono text-fg">{data.total_edges.toLocaleString()}</span> relationships between objects.
      </p>
      <div ref={containerRef} className="h-[350px] w-full rounded-[10px] border border-line bg-surface-1" />
    </div>
  );
}

export default function ObjectGraphPanel({ ocelId }: { ocelId: string }) {
  const [graphType, setGraphType] = useState('object_interaction');
  const cacheKey = `objects_graph:${graphType}`;
  const cached = getCached<ObjectsGraphResponse>(ocelId, cacheKey);
  const [data, setData] = useState<ObjectsGraphResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const key = `objects_graph:${graphType}`;
    const existing = getCached<ObjectsGraphResponse>(ocelId, key);
    if (existing) { setData(existing); setLoading(false); setError(null); return; }
    setLoading(true);
    setError(null);
    setData(null);
    ocel.getObjectsGraph(ocelId, graphType)
      .then((d) => { setCached(ocelId, key, d); setData(d); })
      .catch((e) => setError(e?.response?.data?.detail ?? e.message ?? 'Request failed'))
      .finally(() => setLoading(false));
  }, [ocelId, graphType]);

  return (
    <div className="flex flex-col gap-3">
      <div className="max-w-full overflow-x-auto">
        <SegmentedControl
          label="Relationship"
          showLabel
          variant="muted"
          size="sm"
          value={graphType}
          onChange={setGraphType}
          options={GRAPH_TYPE_OPTIONS}
        />
      </div>

      {loading && <div className="flex justify-center py-6"><LoadingSpinner size="sm" text="Linking objects…" /></div>}
      {error && <Callout tone="warning">{error}</Callout>}

      {data && (
        <>
          <ObjectGraphVisual data={data} />
          {/* Type-to-type interaction cards */}
          {data.edges.length > 0 && (
            <div className="mt-1 grid gap-2 sm:grid-cols-2">
              {data.edges.map((e, i) => {
                const maxCount = data.edges[0]?.count ?? 1;
                const intensity = Math.max(0.15, (e.count / maxCount));
                return (
                  <div key={i} className="flex items-center gap-3 rounded-[10px] border border-line bg-surface-1 px-3.5 py-2.5">
                    <div className="flex items-center gap-2 min-w-0 flex-1">
                      <span className="text-[12px] font-medium text-fg truncate">{e.source_obj}</span>
                      <span className="shrink-0 text-[12px] text-fg-muted" aria-hidden>
                        {DIRECTED_GRAPH_TYPES.has(data.graph_type) ? <>&rarr;</> : <>&harr;</>}
                      </span>
                      <span className="text-[12px] font-medium text-fg truncate">{e.target_obj}</span>
                    </div>
                    <div
                      className="shrink-0 rounded-[5px] px-2 py-0.5 font-mono text-[12px] tabular-nums text-fg"
                      style={{ backgroundColor: infoTint(intensity * 45) }}
                    >
                      {e.count.toLocaleString()}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
