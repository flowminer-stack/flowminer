import { useEffect, useRef, useState, useCallback } from 'react';
import CyMinimap from '@/components/common/CyMinimap';
import { useParams } from 'react-router-dom';
import { Users, ArrowRight, Maximize2 } from 'lucide-react';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { Button, Card, CardHeader, EmptyState, Page } from '@/components/ui';
import { VizPageHeader } from '@/components/viz/vizKit';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { useActiveProcessFilter, filterKey } from '@/store/filterStore';
import cytoscape from 'cytoscape';
import type { Core } from 'cytoscape';
import { FLUID_CY_OPTS } from '@/utils/cyFluid';
import { mining } from '@/api/client';
import { PageLoading, PageError } from '@/components/common/PageStates';
import type { SocialNetworkResponse, SocialNetworkNode } from '@/types';
import { getCached, setCached } from '@/store/analysisCache';

function scaleLinear(value: number, min: number, max: number, outMin: number, outMax: number): number {
  if (max === min) return (outMin + outMax) / 2;
  return outMin + ((value - min) / (max - min)) * (outMax - outMin);
}

interface SelectedResource {
  node: SocialNetworkNode;
  outgoing: Array<{ target: string; frequency: number }>;
  incoming: Array<{ source: string; frequency: number }>;
  totalHandovers: number;
}

export default function SocialNetworkPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  // Theme tokens, resolved for the canvas. Info marks the selection; the
  // accent stays for findings.
  const [accent, nodeBg, nodeBorder, nodeText, edgeColor, edgeTextBg, edgeTextColor, highlightBg] = useResolvedColors([
    'rgb(var(--c-info))',
    'rgb(var(--c-s2))',
    'rgb(var(--c-lines))',
    'rgb(var(--c-fg))',
    'rgb(var(--c-fgf))',
    'rgb(var(--c-s1))',
    'rgb(var(--c-fgm))',
    'color-mix(in srgb, rgb(var(--c-info)) 12%, rgb(var(--c-s2)))',
  ]);
  // The filter chips scope this page (A-007); the cache key includes them.
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const cacheKey = fKey ? `social_network::${fKey}` : 'social_network';

  const cached = eventLogId ? getCached<SocialNetworkResponse>(eventLogId, cacheKey) : null;
  const [data, setData] = useState<SocialNetworkResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);
  const [retryCount, setRetryCount] = useState(0);
  const [selected, setSelected] = useState<SelectedResource | null>(null);

  const cyContainerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  // Bumped after each (re)build so the minimap rebinds to the new core.
  const [cyEpoch, setCyEpoch] = useState(0);

  const retry = useCallback(() => {
    setError(null);
    setLoading(true);
    setRetryCount((c) => c + 1);
  }, []);

  useEffect(() => {
    if (!eventLogId) return;
    if (retryCount === 0) {
      const existing = getCached<SocialNetworkResponse>(eventLogId, cacheKey);
      if (existing) { setData(existing); setLoading(false); return; }
    }
    setLoading(true);
    setError(null);
    mining
      .getSocialNetwork(eventLogId, filters)
      .then((d) => { setCached(eventLogId, cacheKey, d); setData(d); })
      .catch((e) => setError(e?.response?.data?.detail ?? (e instanceof Error ? e.message : 'Failed to load social network')))
      .finally(() => setLoading(false));
  }, [eventLogId, retryCount, cacheKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleNodeSelect = useCallback((nodeId: string) => {
    if (!data) return;
    const node = data.nodes.find((n) => n.id === nodeId);
    if (!node) return;

    const outgoing = data.edges
      .filter((e) => e.source === nodeId)
      .map((e) => ({ target: e.target, frequency: e.frequency }))
      .sort((a, b) => b.frequency - a.frequency);

    const incoming = data.edges
      .filter((e) => e.target === nodeId)
      .map((e) => ({ source: e.source, frequency: e.frequency }))
      .sort((a, b) => b.frequency - a.frequency);

    setSelected({
      node,
      outgoing,
      incoming,
      totalHandovers: outgoing.reduce((s, e) => s + e.frequency, 0) + incoming.reduce((s, e) => s + e.frequency, 0),
    });

    // Highlight in cytoscape
    const cy = cyRef.current;
    if (!cy) return;
    cy.nodes().removeClass('highlighted dimmed');
    cy.edges().removeClass('highlighted dimmed');

    const cyNode = cy.getElementById(nodeId);
    if (cyNode.length > 0) {
      const neighborhood = cyNode.neighborhood().add(cyNode);
      neighborhood.addClass('highlighted');
      cy.elements().not(neighborhood).addClass('dimmed');
    }
  }, [data]);

  const handleDeselect = useCallback(() => {
    setSelected(null);
    const cy = cyRef.current;
    if (cy) {
      cy.nodes().removeClass('highlighted dimmed');
      cy.edges().removeClass('highlighted dimmed');
    }
  }, []);

  const handleNodeSelectRef = useRef(handleNodeSelect);
  handleNodeSelectRef.current = handleNodeSelect;

  const handleDeselectRef = useRef(handleDeselect);
  handleDeselectRef.current = handleDeselect;

  // Build cytoscape graph
  useEffect(() => {
    if (!data || !cyContainerRef.current) return;
    if (data.nodes.length === 0) return;

    if (cyRef.current) {
      cyRef.current.destroy();
      cyRef.current = null;
    }

    const freqs = data.nodes.map((n) => n.frequency);
    const minFreq = Math.min(...freqs);
    const maxFreq = Math.max(...freqs);

    const edgeFreqs = data.edges.map((e) => e.frequency);
    const minEdgeFreq = edgeFreqs.length > 0 ? Math.min(...edgeFreqs) : 1;
    const maxEdgeFreq = edgeFreqs.length > 0 ? Math.max(...edgeFreqs) : 1;

    const elements: cytoscape.ElementDefinition[] = [
      ...data.nodes.map((node) => ({
        data: {
          id: node.id,
          label: `${node.label}\n${node.frequency}`,
          frequency: node.frequency,
          size: scaleLinear(node.frequency, minFreq, maxFreq, 50, 100),
        },
      })),
      ...data.edges.map((edge) => ({
        data: {
          id: `${edge.source}->${edge.target}`,
          source: edge.source,
          target: edge.target,
          frequency: edge.frequency,
          label: String(edge.frequency),
          width: scaleLinear(edge.frequency, minEdgeFreq, maxEdgeFreq, 1, 5),
        },
      })),
    ];

    const cy = cytoscape({
      container: cyContainerRef.current,
      elements,
      style: [
        {
          selector: 'node',
          style: {
            'label': 'data(label)',
            'text-wrap': 'wrap',
            'text-max-width': '100px',
            'font-size': '11px',
            'font-family': 'Geist, system-ui, sans-serif',
            'font-weight': 600,
            'background-color': nodeBg,
            'border-width': 1.5,
            'border-color': nodeBorder,
            'shape': 'ellipse',
            'width': 'data(size)',
            'height': 'data(size)',
            'text-valign': 'center',
            'text-halign': 'center',
            'color': nodeText,
            'transition-property': 'border-color border-width opacity background-color',
            'transition-duration': '0.15s',
          } as any,
        },
        {
          selector: 'node.highlighted',
          style: {
            'border-color': accent,
            'border-width': 3,
            'background-color': highlightBg,
            'z-index': 999,
          } as any,
        },
        {
          selector: 'node.dimmed',
          style: {
            'opacity': 0.15,
          } as any,
        },
        {
          selector: 'edge',
          style: {
            'curve-style': 'bezier',
            'target-arrow-shape': 'vee',
            'arrow-scale': 0.7,
            'line-color': edgeColor,
            'target-arrow-color': edgeColor,
            'width': 'data(width)',
            'opacity': 0.5,
            'label': 'data(label)',
            'min-zoomed-font-size': 9,
            'font-size': '9px',
            'font-family': 'Geist Mono, ui-monospace, monospace',
            'text-rotation': 'autorotate',
            'text-background-color': edgeTextBg,
            'text-background-opacity': 0.85,
            'text-background-padding': '3px',
            'text-background-shape': 'roundrectangle',
            'color': edgeTextColor,
            'text-margin-y': -8,
            'transition-property': 'line-color opacity width',
            'transition-duration': '0.15s',
          } as any,
        },
        {
          selector: 'edge.highlighted',
          style: {
            'line-color': accent,
            'target-arrow-color': accent,
            'opacity': 0.9,
            'width': 3,
            'z-index': 999,
          } as any,
        },
        {
          selector: 'edge.dimmed',
          style: {
            'opacity': 0.06,
          } as any,
        },
      ],
      layout: {
        name: 'circle',
        padding: 40,
        animate: false,
        ready: () => {
          // Fit after layout so the network fills the canvas.
          setTimeout(() => cyRef.current?.fit(undefined, 40), 0);
        },
      } as any,
      userZoomingEnabled: true,
      userPanningEnabled: true,
      ...FLUID_CY_OPTS,
    });

    cyRef.current = cy;
    setCyEpoch((e) => e + 1);

    // Node click handler
    cy.on('tap', 'node', (evt) => {
      const nodeId = evt.target.id();
      handleNodeSelectRef.current(nodeId);
    });

    // Background click to deselect
    cy.on('tap', (evt) => {
      if (evt.target === cy) {
        handleDeselectRef.current();
      }
    });

    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [data, accent, nodeBg, nodeBorder, nodeText, edgeColor, edgeTextBg, edgeTextColor, highlightBg]);

  if (loading) {
    return <PageLoading title="Resource handover network" icon={Users} what="the resource network" />;
  }

  if (error) {
    return <PageError title="Resource handover network" icon={Users} message={error} onRetry={retry} />;
  }

  const hasNoResources = !loading && !error && data && data.nodes.length === 0;

  const listRow =
    'flex w-full items-center gap-2 border-b border-line-divider px-5 py-2.5 text-left transition-colors last:border-b-0 hover:bg-row-hover';

  return (
    <Page width="wide" gap="md">
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Resource handover network"
        subtitle={
          data ? (
            <>
              How work passes between people.{' '}
              <span className="font-mono">{data.total_resources.toLocaleString('en-US')}</span> resources,{' '}
              <span className="font-mono">{data.total_handovers.toLocaleString('en-US')}</span> handovers. Bigger
              circles handle more events, thicker lines carry more handovers.
            </>
          ) : (
            'How work passes between people.'
          )
        }
        actions={
          data && data.nodes.length > 0 ? (
            <Button
              icon={<Maximize2 size={14} />}
              onClick={() => {
                handleDeselect();
                cyRef.current?.fit(undefined, 50);
              }}
            >
              Fit view
            </Button>
          ) : undefined
        }
      />
      <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />

      {hasNoResources ? (
        <EmptyState
          icon={Users}
          title="No resource data in this log"
          description="The network needs a resource column, such as who did each step. Map one when you upload the log."
        />
      ) : (
        <div className="flex flex-wrap items-start gap-3.5">
          <Card className="relative h-[420px] min-w-0 flex-[2_1_560px] bg-surface-1 sm:h-[600px]">
            <div ref={cyContainerRef} className="h-full w-full" />
            {data && data.nodes.length > 0 && <CyMinimap cyRef={cyRef} cyEpoch={cyEpoch} corner="top-right" />}
          </Card>

          <Card
            aria-label="Resource details"
            className="flex max-h-[600px] min-w-[260px] flex-[1_1_280px] flex-col"
          >
            <CardHeader
              title={selected ? selected.node.label : 'Resources'}
              subtitle={selected ? undefined : 'Busiest first. Click one to see who they work with.'}
              action={
                selected ? (
                  <Button variant="ghost" size="sm" onClick={handleDeselect}>
                    Clear
                  </Button>
                ) : undefined
              }
            />
            <div className="min-h-0 flex-1 overflow-y-auto">
              {selected ? (
                <>
                  <dl className="m-0 grid grid-cols-2 gap-x-4 gap-y-2 px-5 py-4 text-[12px]">
                    <dt className="text-fg-muted">Events handled</dt>
                    <dd className="m-0 text-right font-mono text-fg">{selected.node.frequency.toLocaleString('en-US')}</dd>
                    <dt className="text-fg-muted">Handovers</dt>
                    <dd className="m-0 text-right font-mono text-fg">{selected.totalHandovers.toLocaleString('en-US')}</dd>
                    <dt className="text-fg-muted">Hands off to</dt>
                    <dd className="m-0 text-right text-fg">
                      <span className="font-mono">{selected.outgoing.length}</span> people
                    </dd>
                    <dt className="text-fg-muted">Receives from</dt>
                    <dd className="m-0 text-right text-fg">
                      <span className="font-mono">{selected.incoming.length}</span> people
                    </dd>
                  </dl>
                  {selected.outgoing.length > 0 && (
                    <section aria-label="Hands off to" className="border-t border-line-divider">
                      <h3 className="m-0 px-5 pb-1 pt-3 text-[12px] font-medium text-fg-muted">Hands off to</h3>
                      {selected.outgoing.map((e) => (
                        <button key={e.target} type="button" className={listRow} onClick={() => handleNodeSelect(e.target)}>
                          <ArrowRight size={12} aria-hidden className="shrink-0 text-info" />
                          <span className="flex-1 truncate text-[13px] text-fg">{e.target}</span>
                          <span className="font-mono text-[12px] text-fg-muted">{e.frequency.toLocaleString('en-US')}×</span>
                        </button>
                      ))}
                    </section>
                  )}
                  {selected.incoming.length > 0 && (
                    <section aria-label="Receives from" className="border-t border-line-divider">
                      <h3 className="m-0 px-5 pb-1 pt-3 text-[12px] font-medium text-fg-muted">Receives from</h3>
                      {selected.incoming.map((e) => (
                        <button key={e.source} type="button" className={listRow} onClick={() => handleNodeSelect(e.source)}>
                          <ArrowRight size={12} aria-hidden className="shrink-0 rotate-180 text-success" />
                          <span className="flex-1 truncate text-[13px] text-fg">{e.source}</span>
                          <span className="font-mono text-[12px] text-fg-muted">{e.frequency.toLocaleString('en-US')}×</span>
                        </button>
                      ))}
                    </section>
                  )}
                </>
              ) : (
                <>
                  {data &&
                    [...data.nodes]
                      .sort((a, b) => b.frequency - a.frequency)
                      .map((node) => (
                        <button key={node.id} type="button" className={listRow} onClick={() => handleNodeSelect(node.id)}>
                          <span className="flex-1 truncate text-[13px] text-fg">{node.label}</span>
                          <span className="font-mono text-[12px] text-fg-muted">{node.frequency.toLocaleString('en-US')}</span>
                        </button>
                      ))}
                  {data && data.edges.length > 0 && (
                    <section aria-label="Top handovers" className="border-t border-line-divider px-5 py-3">
                      <h3 className="m-0 mb-2 text-[12px] font-medium text-fg-muted">Top handovers</h3>
                      <ul className="m-0 list-none space-y-1.5 p-0">
                        {[...data.edges]
                          .sort((a, b) => b.frequency - a.frequency)
                          .slice(0, 8)
                          .map((edge, i) => (
                            <li key={i} className="flex items-center gap-1.5 text-[12px] text-fg-secondary">
                              <span className="max-w-[40%] truncate">{edge.source}</span>
                              <span aria-hidden className="text-fg-muted">→</span>
                              <span className="max-w-[40%] truncate">{edge.target}</span>
                              <span className="ml-auto shrink-0 font-mono text-fg">{edge.frequency.toLocaleString('en-US')}</span>
                            </li>
                          ))}
                      </ul>
                    </section>
                  )}
                </>
              )}
            </div>
          </Card>
        </div>
      )}
    </Page>
  );
}
