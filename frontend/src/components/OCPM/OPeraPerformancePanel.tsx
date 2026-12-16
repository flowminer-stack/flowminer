import { useEffect, useState } from 'react';
import { PackageOpen } from 'lucide-react';
import { ocel } from '@/api/client';
import { vizColor, CATEGORY_COLORS } from '@/components/viz/vizKit';
import { Callout } from '@/components/patterns';
import { EmptyState, Table, num } from '@/components/ui';
import OcpmChart from './OcpmChart';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import { formatDuration } from '@/utils/format';
import type { OPeraPerformanceResponse } from '@/types';

// ─── OPerA Performance Panel ──────────────────────────────────────────────────

// Friendly metadata for the four OPerA timing metrics. Each metric is a column
// in the table and gets its own colour for the bar chart.
const OPERA_METRICS = [
  { key: 'flow_time', label: 'Flow', color: vizColor.info, help: 'Time from the first to the last object arriving at the activity' },
  { key: 'synchronization_time', label: 'Sync', color: CATEGORY_COLORS[1], help: 'Time the activity waits for the last object it needs' },
  { key: 'pooling_time', label: 'Pooling', color: CATEGORY_COLORS[4], help: 'Time spent collecting objects of one type before the activity runs' },
  { key: 'lagging_time', label: 'Lagging', color: vizColor.accent, help: 'Time an object waits because objects of other types are behind' },
] as const;

export default function OPeraPerformancePanel({ ocelId }: { ocelId: string }) {
  const cached = getCached<OPeraPerformanceResponse>(ocelId, 'opera_performance');
  const [data, setData] = useState<OPeraPerformanceResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);

  useEffect(() => {
    const existing = getCached<OPeraPerformanceResponse>(ocelId, 'opera_performance');
    if (existing) { setData(existing); setLoading(false); return; }
    setLoading(true);
    setError(null);
    setUnavailable(null);
    ocel.getOPeraPerformance(ocelId)
      .then((d) => { setCached(ocelId, 'opera_performance', d); setData(d); })
      .catch((e) => {
        const status = e?.response?.status;
        const detail = e?.response?.data?.detail;
        // 501: this build ships without ocpa (it would downgrade pm4py and
        // break OCEL 2.0 reading). Show the server's explanation as an empty
        // state, never an install hint.
        if (status === 501) {
          setUnavailable(detail ?? 'OPerA metrics are not available in this build of FlowMiner.');
        } else {
          setError(detail ?? e.message ?? 'Request failed');
        }
      })
      .finally(() => setLoading(false));
  }, [ocelId]);

  if (loading) return <div className="flex justify-center py-8"><LoadingSpinner size="md" text="Splitting activity time…" /></div>;

  if (unavailable) {
    return <EmptyState icon={PackageOpen} title="Not available in this build" description={unavailable} />;
  }

  if (error) return <Callout tone="warning">{error}</Callout>;
  if (!data) return null;

  const hasMetrics = data.activities.some((a) =>
    OPERA_METRICS.some(({ key }) => a[key] !== null && a[key] !== undefined),
  );

  if (data.activities.length === 0 || !hasMetrics) {
    return (
      <EmptyState
        variant="inline"
        title="No timing split for this log"
        description={data.note ?? 'OPerA produced no per-activity timings for this OCEL log.'}
      />
    );
  }

  // Chart data: top activities by flow time (the headline metric).
  const top = [...data.activities].sort((a, b) => (b.flow_time ?? 0) - (a.flow_time ?? 0)).slice(0, 12);

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-[13px] text-fg-secondary">
        OPerA splits the time at each activity into flow, sync, pooling and lagging time. It is the
        object-centric version of the waiting and working split in a flat log.
      </p>

      <div>
        <h3 className="m-0 mb-2 text-[13px] font-medium text-fg">Time per activity, top {top.length} by flow time</h3>
        <OcpmChart
          horizontal
          height={Math.max(200, top.length * 34)}
          categories={top.map((a) => a.activity)}
          series={OPERA_METRICS.map((m) => ({ name: m.label, color: m.color, values: top.map((a) => a[m.key] ?? 0) }))}
          format={(v) => formatDuration(v)}
          axisLabel={(c) => (c.length > 18 ? `${c.slice(0, 17)}…` : c)}
        />
        <div className="mt-2 flex flex-wrap gap-3">
          {OPERA_METRICS.map((m) => (
            <span key={m.key} className="flex items-center gap-1.5 text-[12px] text-fg-secondary" title={m.help}>
              <span aria-hidden className="h-2 w-2 rounded-full" style={{ backgroundColor: m.color }} />
              {m.label}
            </span>
          ))}
        </div>
      </div>

      <Table minWidth={560}>
        <thead>
          <tr>
            <th scope="col">Activity</th>
            {OPERA_METRICS.map((m) => (
              <th key={m.key} scope="col" className={num} title={m.help}>
                {m.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.activities.map((row) => (
            <tr key={row.activity}>
              <th scope="row" className="whitespace-nowrap">{row.activity}</th>
              {OPERA_METRICS.map((m) => {
                const v = row[m.key];
                return (
                  <td key={m.key} className={num}>
                    {v == null ? <span className="text-fg-muted">-</span> : formatDuration(v)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </Table>
      {data.note && <p className="m-0 text-[12px] text-fg-muted">{data.note}</p>}
    </div>
  );
}
