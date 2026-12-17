import { useEffect, useMemo, useRef, useState } from 'react';
import cytoscape from 'cytoscape';
import type { Core } from 'cytoscape';
import { ocel } from '@/api/client';
import { Callout } from '@/components/patterns';
import { SegmentedControl } from '@/components/ui';
import { infoTint } from '@/components/viz/vizKit';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { useGraphColors, useTypeColorResolver } from './shared';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import type { ObjectsGraphResponse } from '@/types';
import GraphCanvas, { CY_VIEWPORT, destroyCy } from './GraphCanvas';

// ─── OCEL-Native: Object Graph ────────────────────────────────────────────────

const GRAPH_TYPE_OPTIONS = [
  { value: 'object_relationship', label: 'Relationship', title: 'Links between objects recorded in the log itself' },
  { value: 'object_interaction', label: 'Interaction', title: 'Objects that share an event' },
  { value: 'object_descendants', label: 'Descendants', title: 'Objects created after another object, in its events' },
  { value: 'object_inheritance', label: 'Inheritance', title: 'Objects that carry on where another one stopped' },
  { value: 'object_cobirth', label: 'Co-birth', title: 'Objects that start in the same event' },
  { value: 'object_codeath', label: 'Co-death', title: 'Objects that end in the same event' },
];

// Relationship, descendant and inheritance edges point from one object to
// the other. The other graph types are symmetric.
const DIRECTED_GRAPH_TYPES = new Set(['object_relationship', 'object_descendants', 'object_inheritance']);

function ObjectGraphVisual({ data, objectTypes }: { data: ObjectsGraphResponse; objectTypes: string[] }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const [cyEpoch, setCyEpoch] = useState(0);
  const colors = useGraphColors();
  const [stage] = useResolvedColors(['rgb(var(--c-s1))']);
  const typeColor = useTypeColorResolver(objectTypes);
  const directed = DIRECTED_GRAPH_TYPES.has(data.graph_type);

  const styles = useMemo(
    () => [
      {
        selector: 'node',
        style: {
          'label': 'data(label)',
          'text-wrap': 'wrap',
          'text-max-width': '140px',
          'font-size': '12px',
          'font-family': 'Geist, system-ui, sans-serif',
          'font-weight': 500,
          'background-color': colors.nodeBg,
          'border-width': 2.5,
          'border-color': 'data(color)',
          'shape': 'roundrectangle',
          'width': 'label',
          'height': 'label',
          'padding': '10px',
          'text-valign': 'center',
          'text-halign': 'center',
          'color': colors.nodeText,
        },
      },
      {
        selector: 'edge',
        style: {
          'curve-style': 'bezier',
          'control-point-step-size': 40,
          'width': 'data(width)',
          'line-color': colors.edge,
          'target-arrow-color': colors.edge,
          'target-arrow-shape': directed ? 'triangle' : 'none',
          'arrow-scale': 0.8,
          'opacity': 1,
          'label': 'data(label)',
          'min-zoomed-font-size': 8,
          'font-size': '11px',
          'font-family': 'Geist Mono, monospace',
          'color': colors.edgeText,
          'text-outline-color': stage,
          'text-outline-width': 3,
          'text-outline-opacity': 1,
        },
      },
      { selector: 'edge:loop', style: { 'control-point-step-size': 56, 'loop-direction': '-40deg', 'loop-sweep': '-50deg' } },
    ] as cytoscape.StylesheetJson,
    [colors, stage, directed],
  );
  const stylesRef = useRef(styles);
  stylesRef.current = styles;
  const typeColorRef = useRef(typeColor);
  typeColorRef.current = typeColor;

  useEffect(() => {
    const container = containerRef.current;
    if (!container || data.edges.length === 0) return;

    const typeCounts: Record<string, number> = {};
    data.edges.forEach((e) => {
      typeCounts[e.source_obj] = (typeCounts[e.source_obj] || 0) + e.count;
      typeCounts[e.target_obj] = (typeCounts[e.target_obj] || 0) + e.count;
    });
    const maxEdgeCount = Math.max(...data.edges.map((e) => e.count), 1);

    const elements: cytoscape.ElementDefinition[] = Object.entries(typeCounts).map(([type, count]) => ({
      data: { id: type, label: `${type}\n${count.toLocaleString()} links`, type, color: typeColorRef.current(type) },
    }));
    data.edges.forEach((e, i) => {
      elements.push({
        data: {
          id: `e${i}`,
          source: e.source_obj,
          target: e.target_obj,
          label: e.count.toLocaleString(),
          width: 1.5 + 4.5 * (Math.log1p(e.count) / Math.log1p(maxEdgeCount)),
        },
      });
    });

    const vertical = container.clientWidth > 0 && container.clientWidth < container.clientHeight;
    const cy = cytoscape({
      container,
      elements,
      style: stylesRef.current,
      layout: directed
        ? ({ name: 'dagre', rankDir: vertical ? 'TB' : 'LR', nodeSep: 50, rankSep: 110, animate: false, fit: false } as cytoscape.LayoutOptions)
        : { name: 'circle', animate: false, fit: false, spacingFactor: 0.8, avoidOverlap: true },
      ...CY_VIEWPORT,
      autoungrabify: true,
    });
    cyRef.current = cy;
    setCyEpoch((n) => n + 1);
    return () => {
      destroyCy(cy);
      if (cyRef.current === cy) cyRef.current = null;
    };
  }, [data, directed]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.style().fromJson(styles).update();
      cy.nodes().forEach((n) => { n.data('color', typeColor(n.data('type'))); });
    });
  }, [styles, typeColor, cyEpoch]);

  if (data.edges.length === 0) {
    return (
      <p className="m-0 py-4 text-center text-[13px] text-fg-muted">
        {data.graph_type === 'object_relationship'
          ? 'This log records no links between objects. Try Interaction, which links objects that share an event.'
          : 'No objects are related this way.'}
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <p className="m-0 text-[13px] text-fg-secondary">
        <span className="font-mono text-fg">{data.total_edges.toLocaleString()}</span> links between objects, grouped
        by object type.
      </p>
      <GraphCanvas
        cyRef={cyRef}
        cyEpoch={cyEpoch}
        containerRef={containerRef}
        label="Object graph by object type"
        className="h-[420px] rounded-[10px] border border-line bg-surface-1 max-sm:h-[380px]"
      />
    </div>
  );
}

export default function ObjectGraphPanel({ ocelId, objectTypes }: { ocelId: string; objectTypes: string[] }) {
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
      <div className="flex max-w-full flex-wrap items-center gap-2 overflow-x-auto">
        <span className="text-[12px] font-medium text-fg-secondary">Link objects by</span>
        <SegmentedControl
          label="Link objects by"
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
          <ObjectGraphVisual data={data} objectTypes={objectTypes} />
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
