import { useEffect, useState } from 'react';
import { ocel } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import type { ConnectedComponentsResponse } from '@/types';
import { vizColor } from '@/components/viz/vizKit';
import { Callout } from '@/components/patterns';
import OcpmChart from './OcpmChart';
import { MiniStats } from './MiniStats';

// ─── OCEL-Native: Connected Components ───────────────────────────────────────

export default function ConnectedComponentsPanel({ ocelId }: { ocelId: string }) {
  const cached = getCached<ConnectedComponentsResponse>(ocelId, 'ocel_components');
  const [data, setData] = useState<ConnectedComponentsResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const existing = getCached<ConnectedComponentsResponse>(ocelId, 'ocel_components');
    if (existing) { setData(existing); setLoading(false); return; }
    setLoading(true);
    setError(null);
    ocel.getConnectedComponents(ocelId)
      .then((d) => { setCached(ocelId, 'ocel_components', d); setData(d); })
      .catch((e) => setError(e?.response?.data?.detail ?? e.message ?? 'Request failed'))
      .finally(() => setLoading(false));
  }, [ocelId]);

  if (loading) return <div className="flex justify-center py-8"><LoadingSpinner size="md" text="Finding connected groups of objects…" /></div>;
  if (error) return <Callout tone="warning">{error}</Callout>;
  if (!data) return null;

  const buckets = data.size_distribution.slice(0, 40);

  return (
    <div className="flex flex-col gap-4">
      <MiniStats
        items={[
          { label: 'Components', value: data.total_components.toLocaleString() },
          { label: 'Largest', value: data.largest_component_size.toLocaleString() },
          { label: 'Average size', value: data.avg_component_size.toLocaleString(undefined, { maximumFractionDigits: 1 }) },
          { label: 'Size buckets', value: data.size_distribution.length.toLocaleString() },
        ]}
      />

      {buckets.length > 0 && (
        <div>
          <h3 className="m-0 mb-1 text-[13px] font-medium text-fg">How big the components are</h3>
          <p className="m-0 mb-2 text-[12px] text-fg-muted">Number of components (y) for each size in objects (x).</p>
          <OcpmChart
            categories={buckets.map((b) => String(b.size))}
            series={[{ name: 'Components', values: buckets.map((b) => b.count), color: vizColor.info }]}
            label={(c) => `Size ${c}`}
          />
          {data.size_distribution.length > 40 && (
            <p className="mt-1 text-[12px] text-fg-muted">
              Showing the first 40 of {data.size_distribution.length} sizes.
            </p>
          )}
        </div>
      )}
    </div>
  );
}
