import { useEffect, useMemo, useState } from 'react';
import { Columns } from 'lucide-react';
import ProcessMap from '@/components/ProcessMap/ProcessMap';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Card, Pill } from '@/components/ui';
import { mining as miningApi } from '@/api/client';
import type { DiscoveryResponse, ProcessNode, ReferenceModelInfo } from '@/types';

// ARIS-style side-by-side conformance view. Two process maps render
// simultaneously: left = the model, right = the map mined from the log.
// Clicking a node in either map selects the same-labelled node in the
// other so users can eyeball deviations visually.
//
// With a stored reference model (an uploaded BPMN or PNML file, or a
// recipe's model) the left map is that model: the steps it allows after
// each other, with how often the log takes each. Without one, the left map
// is an Inductive Miner model of the log's main behaviour, and says so.

/** The stored model's graph in the shape ProcessMap draws. */
function referenceMap(info: ReferenceModelInfo): DiscoveryResponse | null {
  const g = info.graph;
  if (!g) return null;
  return {
    nodes: g.nodes.map((n) => ({
      id: n.activity,
      label: n.activity,
      frequency: n.log_count,
      avg_duration: null,
      median_duration: null,
      is_start: n.is_start,
      is_end: n.is_end,
    })),
    edges: g.edges.map((e) => ({
      source: e.source,
      target: e.target,
      frequency: e.log_count,
      avg_duration: null,
      median_duration: null,
      performance_color: null,
    })),
  } as unknown as DiscoveryResponse;
}

export default function SideBySideConformance({
  eventLogId,
  reference: stored = null,
}: {
  eventLogId: string;
  /** The stored reference model, when the page checks against it. */
  reference?: ReferenceModelInfo | null;
}) {
  const [reference, setReference] = useState<DiscoveryResponse | null>(null);
  const [mined, setMined] = useState<DiscoveryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [syncedNode, setSyncedNode] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    // Reference = clean inductive-miner run at high filter threshold.
    // Mined = heuristic miner run (includes noise paths the model
    // doesn't sanction). The two make a meaningful diff the user can
    // inspect side by side without a BPMN upload step.
    const storedMap = stored ? referenceMap(stored) : null;
    Promise.all([
      storedMap
        ? Promise.resolve(storedMap)
        : miningApi.discover({ event_log_id: eventLogId, algorithm: 'inductive', parameters: { threshold: 0.3 } }),
      miningApi.discover({ event_log_id: eventLogId, algorithm: 'heuristic' }),
    ])
      .then(([ref, act]) => {
        if (!cancelled) {
          setReference(ref);
          setMined(act);
        }
      })
      .catch((e) => {
        if (!cancelled)
          setError(e?.response?.data?.detail ?? 'Failed to load side-by-side view');
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [eventLogId, stored]);

  // Activities present in both models: used to paint conforming nodes.
  // Activities only in one side become "deviation" highlights.
  const { refOnly, minedOnly } = useMemo(() => {
    if (!reference || !mined) return { refOnly: new Set<string>(), minedOnly: new Set<string>() };
    const refSet = new Set(reference.nodes.map((n) => n.label));
    const minedSet = new Set(mined.nodes.map((n) => n.label));
    return {
      refOnly: new Set([...refSet].filter((x) => !minedSet.has(x))),
      minedOnly: new Set([...minedSet].filter((x) => !refSet.has(x))),
    };
  }, [reference, mined]);

  if (loading) {
    return (
      <Card padding="md">
        <LoadingSpinner size="md" text="Running reference and mined discovery…" />
      </Card>
    );
  }
  if (error || !reference || !mined) {
    return (
      <Card padding="md">
        <p className="text-[12px] text-danger">{error}</p>
      </Card>
    );
  }

  const onSelect = (node: ProcessNode) => {
    setSyncedNode(node.label);
  };

  return (
    <Card padding="md">
      <div className="mb-2 flex items-center gap-2">
        <Columns size={14} className="text-fg-muted" aria-hidden />
        <h3 className="text-[14px] font-semibold text-fg">
          Side-by-side conformance
        </h3>
      </div>
      <p className="text-[12px] text-fg-muted">
        {stored
          ? `Left: the reference model "${stored.name ?? ''}", with how often the log takes each step it allows (0 means never).`
          : 'Left: a model the Inductive Miner discovered from this log, keeping its main behaviour. No reference model is stored with this log.'}{' '}
        Right: the map mined from the log. Both show the main paths, and every step only one side has. Click a step to highlight it on the other side.
        {stored?.graph?.truncated ? ' The model has too many states to draw in full, so some steps may be missing.' : ''}
      </p>
      <div className="mt-3 flex flex-wrap items-center gap-3 text-[12px]">
        <Legend color="bg-danger/20 border-danger/40" label={`${stored ? "Reference" : "Model"}-only (${refOnly.size})`} />
        <Legend color="bg-warning/20 border-warning/40" label={`Mined-only (${minedOnly.size})`} />
        {syncedNode && (
          <Pill tone="accent" shape="tag">
            Synced to {syncedNode}
          </Pill>
        )}
      </div>
      <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2" style={{ height: 560 }}>
        <div className="flex min-h-0 flex-col">
          <div className="mb-1 text-[12px] font-medium text-fg-secondary">
            {stored ? 'Reference model' : 'Discovered model'}
          </div>
          <div className="flex-1">
            <ProcessMap
              nodes={reference.nodes}
              edges={reference.edges}
              complexity={100}
              detail={2}
              keepSteps={refOnly}
              layoutName="dagre"
              showHoverTooltip
              onNodeClick={onSelect}
              selectedNode={
                syncedNode
                  ? reference.nodes.find((n) => n.label === syncedNode)?.id
                  : undefined
              }
            />
          </div>
        </div>
        <div className="flex min-h-0 flex-col">
          <div className="mb-1 text-[12px] font-medium text-fg-secondary">
            Mined log
          </div>
          <div className="flex-1">
            <ProcessMap
              nodes={mined.nodes}
              edges={mined.edges}
              complexity={100}
              detail={2}
              keepSteps={minedOnly}
              layoutName="dagre"
              showHoverTooltip
              onNodeClick={onSelect}
              selectedNode={
                syncedNode ? mined.nodes.find((n) => n.label === syncedNode)?.id : undefined
              }
            />
          </div>
        </div>
      </div>
    </Card>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <span className={`h-2 w-2 rounded-sm border ${color}`} />
      <span className="text-fg-muted">{label}</span>
    </span>
  );
}
