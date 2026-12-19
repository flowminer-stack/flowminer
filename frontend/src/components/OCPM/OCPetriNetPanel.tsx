import { useEffect, useMemo, useRef, useState } from 'react';
import cytoscape from 'cytoscape';
import type { Core } from 'cytoscape';
import clsx from 'clsx';
import { ocel } from '@/api/client';
import { Callout } from '@/components/patterns';
import { getTypeColor, useGraphColors, useTypeColorResolver } from './shared';
import { useResolvedColors } from '@/components/viz/echartsViz';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import type { OCPetriNetResponse } from '@/types';
import GraphCanvas, { CY_VIEWPORT, destroyCy } from './GraphCanvas';
import { plural } from '@/utils/format';

// ─── OCEL-Native: activity coverage ──────────────────────────────────────────
//
// A two-column graph: object types on the left, activities on the right, an
// edge where objects of the type take part in the activity.

const ROW = 46;
const COL_GAP = 360;

export default function OCPetriNetPanel({ ocelId, objectTypes }: { ocelId: string; objectTypes: string[] }) {
  const cached = getCached<OCPetriNetResponse>(ocelId, 'oc_petri_net');
  const [data, setData] = useState<OCPetriNetResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);
  const [focusType, setFocusType] = useState<string | null>(null);

  useEffect(() => {
    const existing = getCached<OCPetriNetResponse>(ocelId, 'oc_petri_net');
    if (existing) { setData(existing); setLoading(false); return; }
    setLoading(true);
    setError(null);
    ocel.getOCPetriNet(ocelId)
      .then((d) => { setCached(ocelId, 'oc_petri_net', d); setData(d); })
      .catch((e) => setError(e?.response?.data?.detail ?? e.message ?? 'Request failed'))
      .finally(() => setLoading(false));
  }, [ocelId]);

  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const [cyEpoch, setCyEpoch] = useState(0);
  const colors = useGraphColors();
  const [stage] = useResolvedColors(['rgb(var(--c-s1))']);
  const allTypes = useMemo(
    () => (objectTypes.length ? objectTypes : (data?.object_types.map((t) => t.object_type) ?? [])),
    [objectTypes, data],
  );
  const typeColor = useTypeColorResolver(allTypes);

  const styles = useMemo(
    () => [
      {
        selector: 'node',
        style: {
          'label': 'data(label)',
          'text-wrap': 'wrap',
          'text-max-width': '150px',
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
      { selector: 'node.objtype', style: { 'border-color': 'data(color)', 'border-width': 2.5, 'font-weight': 600 } },
      {
        selector: 'edge',
        style: {
          // Straight lines read best between two columns; elbows all turn
          // at the same place and pile up.
          'curve-style': 'straight',
          'line-color': 'data(color)',
          'width': 1.75,
          'opacity': 1,
          'target-arrow-shape': 'none',
        },
      },
      { selector: '.faded', style: { 'opacity': 0.15 } },
      { selector: 'edge.focus', style: { 'width': 3, 'z-index': 2 } },
      { selector: 'node.focus', style: { 'border-width': 2.5, 'border-color': 'data(color)' } },
      { selector: 'node.objtype.focus', style: { 'background-color': stage } },
    ] as cytoscape.StylesheetJson,
    [colors, stage],
  );
  const stylesRef = useRef(styles);
  stylesRef.current = styles;
  const typeColorRef = useRef(typeColor);
  typeColorRef.current = typeColor;

  useEffect(() => {
    const container = containerRef.current;
    if (!data || !container || data.object_types.length === 0) return;

    // Activities sit at the mean row of the types that use them, which keeps
    // the edges short and few of them cross.
    const types = data.object_types;
    const typeRow = new Map(types.map((t, i) => [t.object_type, i]));
    const acts = new Map<string, number[]>();
    for (const t of types) for (const a of t.activities) {
      if (!acts.has(a)) acts.set(a, []);
      acts.get(a)!.push(typeRow.get(t.object_type)!);
    }
    const ordered = [...acts.entries()]
      .map(([a, rows]) => ({ a, key: rows.reduce((s, r) => s + r, 0) / rows.length }))
      .sort((x, y) => x.key - y.key || x.a.localeCompare(y.a));
    const height = Math.max(ordered.length, types.length) * ROW;
    const typeStep = height / types.length;
    const actStep = height / ordered.length;

    const elements: cytoscape.ElementDefinition[] = [];
    types.forEach((t, i) => {
      elements.push({
        data: {
          id: `ot_${t.object_type}`,
          label: `${t.object_type}\n${plural(t.activity_count, 'activity', 'activities')}`,
          type: t.object_type,
          color: typeColorRef.current(t.object_type),
        },
        classes: 'objtype',
        position: { x: 0, y: (i + 0.5) * typeStep },
      });
    });
    ordered.forEach(({ a }, i) => {
      elements.push({ data: { id: `act_${a}`, label: a }, classes: 'activity', position: { x: COL_GAP, y: (i + 0.5) * actStep } });
    });
    for (const t of types) for (const a of t.activities) {
      elements.push({
        data: {
          id: `e_${t.object_type}_${a}`,
          source: `ot_${t.object_type}`,
          target: `act_${a}`,
          type: t.object_type,
          color: typeColorRef.current(t.object_type),
        },
      });
    }

    const cy = cytoscape({
      container,
      elements,
      style: stylesRef.current,
      layout: { name: 'preset', fit: false },
      ...CY_VIEWPORT,
      autoungrabify: true,
    });
    cy.on('tap', 'node.objtype', (e) => {
      const t = e.target.data('type') as string;
      setFocusType((cur) => (cur === t ? null : t));
    });
    cy.on('tap', (e) => { if (e.target === cy) setFocusType(null); });
    cyRef.current = cy;
    setCyEpoch((n) => n + 1);
    return () => {
      destroyCy(cy);
      if (cyRef.current === cy) cyRef.current = null;
    };
  }, [data]);

  // Theme change: restyle in place.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.style().fromJson(styles).update();
      cy.elements('[type]').forEach((el) => { el.data('color', typeColor(el.data('type'))); });
    });
  }, [styles, typeColor, cyEpoch]);

  // A chosen type keeps its edges and activities and fades the rest.
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.elements().removeClass('faded focus');
      if (!focusType) return;
      const typeNode = cy.getElementById(`ot_${focusType}`);
      const keep = typeNode.closedNeighborhood();
      keep.nodes('.activity').forEach((n) => { n.data('color', typeColor(focusType)); });
      cy.elements().not(keep).addClass('faded');
      keep.addClass('focus');
    });
  }, [focusType, cyEpoch, typeColor]);

  if (loading) return <div className="flex justify-center py-8"><LoadingSpinner size="md" text="Finding which types touch which activities…" /></div>;
  if (error) return <Callout tone="warning">{error}</Callout>;
  if (!data || data.object_types.length === 0) return <p className="m-0 py-4 text-center text-[13px] text-fg-muted">No object type has any activities.</p>;

  return (
    <div className="flex flex-col gap-3">
      <p className="m-0 text-[13px] text-fg-secondary">
        Each object type links to the activities its objects take part in. Pick a type to see only
        its activities.
      </p>
      <div role="group" aria-label="Object types" className="flex flex-wrap gap-2">
        {data.object_types.map((ot) => {
          const active = focusType === ot.object_type;
          return (
            <button
              key={ot.object_type}
              type="button"
              aria-pressed={active}
              onClick={() => setFocusType(active ? null : ot.object_type)}
              className={clsx(
                'rounded-[10px] border px-3 py-2 text-left transition-colors',
                active ? 'border-fg-muted bg-tint' : 'border-line bg-surface-1 hover:bg-surface-3',
                focusType && !active && 'opacity-60',
              )}
            >
              <span className="flex items-center gap-1.5 text-[13px] font-medium text-fg">
                <span aria-hidden className="h-2 w-2 rounded-full" style={{ backgroundColor: getTypeColor(allTypes, ot.object_type) }} />
                {ot.object_type}
              </span>
              <span className="block font-mono text-[11px] text-fg-muted">
                {plural(ot.activity_count, 'activity', 'activities')} · {plural(ot.place_count, 'place')} · {plural(ot.arc_count, 'arc')}
              </span>
            </button>
          );
        })}
      </div>
      <GraphCanvas
        cyRef={cyRef}
        cyEpoch={cyEpoch}
        containerRef={containerRef}
        label="Activity coverage by object type"
        className="h-[460px] rounded-[10px] border border-line bg-surface-1 max-sm:h-[400px]"
      />
    </div>
  );
}
