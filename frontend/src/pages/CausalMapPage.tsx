import { useEffect, useRef, useState, useCallback } from 'react';
import CyMinimap from '@/components/common/CyMinimap';
import { useParams } from 'react-router-dom';
import cytoscape, { Core, EventObject, NodeSingular } from 'cytoscape';
import dagre from 'cytoscape-dagre';
import { Workflow, Maximize2 } from 'lucide-react';
import { PageLoading, PageError } from '@/components/common/PageStates';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { Button, Card, EmptyState, Page, Pill } from '@/components/ui';
import { VizPageHeader } from '@/components/viz/vizKit';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { HowItWorks } from '@/components/Benchmark/HowItWorks';
import { mining } from '@/api/client';
import type { CausalDagResponse } from '@/types';

try { cytoscape.use(dagre); } catch { /* already registered */ }

/* Causal influence map.
 *
 * What causes what, not what follows what (the directly-follows map).
 * DirectLiNGAM over per-case activity dwell times gives a DAG. An accent arrow
 * A to B means a slower A tends to slow B. A green tee means A speeds B up.
 * Edge thickness is the strength of the effect. Click an activity to see what
 * may be dragging it.
 *
 * Sign convention from the backend: weight > 0 means the source slows the
 * target, weight < 0 means it speeds the target up.
 */

// Theme tokens. Cytoscape can't read CSS variables, so they are resolved below.
const SLOW_CSS = 'rgb(var(--c-accent))';
const FAST_CSS = 'rgb(var(--c-success))';
const TOKENS = [SLOW_CSS, FAST_CSS, 'rgb(var(--c-s2))', 'rgb(var(--c-lines))', 'rgb(var(--c-fg))', 'rgb(var(--c-info))'];

interface Palette {
  slow: string;
  fast: string;
  nodeBg: string;
  nodeBorder: string;
  nodeText: string;
  selected: string;
}

function styles({ slow, fast, nodeBg, nodeBorder, nodeText, selected }: Palette): any[] {
  return [
    {
      selector: 'node',
      style: {
        label: 'data(label)',
        'text-wrap': 'wrap',
        'text-max-width': '120px',
        'font-size': '10px',
        'font-family': 'Geist, system-ui, sans-serif',
        'font-weight': 500,
        'background-color': nodeBg,
        'border-width': 1,
        'border-color': nodeBorder,
        shape: 'roundrectangle',
        width: 'label',
        height: 'label',
        padding: '10px',
        'text-valign': 'center',
        'text-halign': 'center',
        color: nodeText,
      },
    },
    {
      selector: 'node:selected',
      style: { 'border-color': selected, 'border-width': 2.5 },
    },
    {
      selector: 'edge',
      style: {
        'curve-style': 'bezier',
        width: 'data(width)',
        'line-style': 'dashed',
        'line-dash-pattern': [6, 3],
        'arrow-scale': 1,
        opacity: 0.9,
      },
    },
    {
      selector: 'edge.slows',
      style: {
        'line-color': slow,
        'target-arrow-color': slow,
        'target-arrow-shape': 'triangle',
      },
    },
    {
      selector: 'edge.speeds',
      style: {
        'line-color': fast,
        'target-arrow-color': fast,
        'target-arrow-shape': 'tee',
      },
    },
    { selector: '.dimmed', style: { opacity: 0.08 } },
    { selector: 'edge.highlight', style: { opacity: 1, width: 'data(hwidth)' } },
  ];
}

const METHOD_LABEL: Record<string, string> = {
  direct_lingam: 'DirectLiNGAM',
  correlation_fallback: 'Correlation, LiNGAM not installed',
  empty: 'No data',
  insufficient_variance: 'Too little variation',
};

export default function CausalMapPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const [slow, fast, nodeBg, nodeBorder, nodeText, selected] = useResolvedColors(TOKENS);

  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  // Bumped after each (re)build so the minimap rebinds to the new core.
  const [cyEpoch, setCyEpoch] = useState(0);

  const [data, setData] = useState<CausalDagResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [topK, setTopK] = useState(20);
  const [threshold, setThreshold] = useState(0.1);
  const [retryTick, setRetryTick] = useState(0);

  // Debounced fetch. DirectLiNGAM is expensive, so don't refire mid-drag.
  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    const t = setTimeout(() => {
      mining
        .getCausalDag(eventLogId, topK, threshold)
        .then((res) => {
          if (!cancelled) setData(res);
        })
        .catch((e) => {
          if (!cancelled) setError(e?.response?.data?.detail ?? e?.message ?? 'Causal discovery failed');
        })
        .finally(() => {
          if (!cancelled) setLoading(false);
        });
    }, 350);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [eventLogId, topK, threshold, retryTick]);

  // Build / rebuild the cytoscape graph when data or theme changes.
  useEffect(() => {
    if (!containerRef.current || !data) return;
    const nodeSet = new Set(data.nodes);
    const validEdges = data.edges.filter((e) => nodeSet.has(e.source) && nodeSet.has(e.target));
    if (validEdges.length === 0) return;
    const linked = new Set(validEdges.flatMap((e) => [e.source, e.target]));
    const absMax = Math.max(...validEdges.map((e) => Math.abs(e.weight)), 0.001);

    const elements = [
      // Steps without a link are listed under the map.
      ...data.nodes.filter((n) => linked.has(n)).map((n) => ({ data: { id: n, label: n } })),
      ...validEdges.map((e, i) => {
        const a = Math.abs(e.weight) / absMax;
        const width = 1.5 + a * 5;
        return {
          data: {
            id: `c${i}`,
            source: e.source,
            target: e.target,
            width,
            hwidth: width + 2,
            weight: e.weight,
          },
          classes: e.weight >= 0 ? 'slows' : 'speeds',
        };
      }),
    ];

    // Preserve zoom/pan across a rebuild (slider nudge / theme toggle) so
    // the camera doesn't snap back to the whole graph every time.
    const prevView = cyRef.current
      ? { zoom: cyRef.current.zoom(), pan: { ...cyRef.current.pan() } }
      : null;
    if (cyRef.current) {
      cyRef.current.destroy();
      cyRef.current = null;
    }
    const cy = cytoscape({
      container: containerRef.current,
      elements: elements as any,
      style: styles({ slow, fast, nodeBg, nodeBorder, nodeText, selected }),
      layout: { name: 'dagre', rankDir: 'LR', nodeSep: 50, rankSep: 90, edgeSep: 20, fit: !prevView, padding: 40, animate: false } as any,
      minZoom: 0.15,
      maxZoom: 5,
      wheelSensitivity: 1.0,
      pixelRatio: 'auto',
      // Hide edges (not the whole canvas) during a gesture so panning never
      // blanks the area you move into. See ProcessMap for the full rationale.
      textureOnViewport: false,
      hideEdgesOnViewport: false,
      boxSelectionEnabled: false,
    });
    if (prevView) cy.viewport({ zoom: prevView.zoom, pan: prevView.pan });
    else if (cy.zoom() < 0.6) { cy.zoom(0.6); cy.center(); } // readable label floor
    cyRef.current = cy;
    setCyEpoch((e) => e + 1);

    // Click an activity to light up what causes it and what it causes.
    cy.on('tap', 'node', (evt: EventObject) => {
      const node = evt.target as NodeSingular;
      const edges = node.connectedEdges();
      const nb = edges.add(node).add(edges.connectedNodes());
      cy.batch(() => {
        cy.elements().addClass('dimmed').removeClass('highlight');
        nb.removeClass('dimmed');
        edges.addClass('highlight');
        node.select();
      });
    });
    cy.on('tap', (evt: EventObject) => {
      if (evt.target === cy) {
        cy.batch(() => {
          cy.elements().removeClass('dimmed').removeClass('highlight');
          cy.nodes().unselect();
        });
      }
    });

    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [data, slow, fast, nodeBg, nodeBorder, nodeText, selected]);

  const handleFit = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.animate({ fit: { eles: cy.elements(), padding: 40 } } as any, { duration: 300 });
  }, []);

  if (loading && !data) {
    return (
      <PageLoading
        title="Causal influence map"
        icon={Workflow}
        backTo={eventLogId ? `/process/${eventLogId}` : -1}
        what="causal links (fitting on up to 5,000 cases)"
      />
    );
  }
  if (error) {
    return (
      <PageError
        title="Causal influence map"
        icon={Workflow}
        backTo={eventLogId ? `/process/${eventLogId}` : -1}
        message={error}
        onRetry={() => setRetryTick((t) => t + 1)}
      />
    );
  }

  const validEdgeCount = data
    ? data.edges.filter((e) => data.nodes.includes(e.source) && data.nodes.includes(e.target)).length
    : 0;
  const empty = !data || validEdgeCount === 0;
  const linkedNames = new Set((data?.edges ?? []).flatMap((e) => [e.source, e.target]));
  const unlinked = empty ? [] : (data?.nodes ?? []).filter((n) => !linkedNames.has(n));

  return (
    <Page width="wide" gap="md">
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Causal influence map"
        subtitle="Which steps' time tends to drive the time of others. An orange arrow means more time at the source goes with more time at the target, a green tee means less. Click a step to see what may be dragging it."
      />
      <FilterScopeNotice eventLogId={eventLogId} className="mt-0" />

      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
          Activities
          <input
            type="range"
            min={5}
            max={40}
            step={1}
            value={topK}
            onChange={(e) => setTopK(Number(e.target.value))}
            className="w-28 accent-ink"
            aria-label="Activities"
          />
          <span className="w-6 font-mono tabular-nums text-fg">{topK}</span>
        </label>
        <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
          Min strength
          <input
            type="range"
            min={0}
            max={50}
            step={1}
            value={Math.round(threshold * 100)}
            onChange={(e) => setThreshold(Number(e.target.value) / 100)}
            className="w-28 accent-ink"
            aria-label="Min strength"
          />
          <span className="w-9 font-mono tabular-nums text-fg">{threshold.toFixed(2)}</span>
        </label>
        <div className="flex items-center gap-4 text-[12px] text-fg-secondary">
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-0.5 w-5" style={{ backgroundColor: SLOW_CSS }} />
            Slows down
          </span>
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="inline-block h-0.5 w-5" style={{ backgroundColor: FAST_CSS }} />
            Speeds up
          </span>
        </div>
        {data && (
          <Pill className="sm:ml-auto">
            {METHOD_LABEL[data.method] ?? data.method}
            {data.sample_size != null && (
              <>
                {' · '}
                <span className="font-mono">{data.sample_size.toLocaleString('en-US')}</span> cases
                {data.sampled && data.total_cases ? (
                  <>
                    {', sampled from '}
                    <span className="font-mono">{data.total_cases.toLocaleString('en-US')}</span>
                  </>
                ) : null}
              </>
            )}
          </Pill>
        )}
      </div>

      <Card className="relative h-[480px] bg-surface-1 sm:h-[600px]">
        {empty ? (
          <EmptyState
            variant="inline"
            icon={Workflow}
            className="h-full justify-center"
            title="No causal links found"
            description={
              data?.method === 'insufficient_variance'
                ? 'Step durations are too even to tell what drives what. A log with more variation in timing works better.'
                : 'No link passed the strength threshold. Lower Min strength to show weaker links.'
            }
          />
        ) : (
          <>
            <div ref={containerRef} className="h-full w-full" style={{ touchAction: 'none' }} />
            <CyMinimap cyRef={cyRef} cyEpoch={cyEpoch} corner="top-right" />
            <Button
              size="sm"
              iconOnly
              aria-label="Fit to screen"
              title="Fit to screen"
              onClick={handleFit}
              icon={<Maximize2 size={14} />}
              className="absolute bottom-3 right-3 z-10"
            />
            {loading && (
              <div className="absolute left-3 top-3 z-10 rounded-md bg-surface-2 px-2 py-1 text-[12px] text-fg-muted">
                Recomputing…
              </div>
            )}
          </>
        )}
      </Card>

      {unlinked.length > 0 && (
        <p className="text-[13px] text-fg-secondary">
          No link this strong for {unlinked.length === 1 ? 'one step' : `${unlinked.length} steps`}: {unlinked.join(', ')}.
        </p>
      )}

      <HowItWorks
        lead="Other views show what goes with slow cases. This one uses causal discovery (DirectLiNGAM) to estimate which steps' time drives the time of others. The estimate holds only if the effects are linear, the noise is not bell-shaped and no hidden factor drives two steps at once."
        steps={[
          'Read the arrows from cause to effect. Orange slows the target down, green speeds it up. Thicker means stronger.',
          'Use the two sliders to show fewer steps or to hide weak links.',
          'Treat each link as a lead to check, not a proven cause.',
        ]}
      />
    </Page>
  );
}
