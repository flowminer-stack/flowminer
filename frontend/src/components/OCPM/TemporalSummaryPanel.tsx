import { useEffect, useState } from 'react';
import { ocel } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import type { OCELTemporalResponse } from '@/types';
import { vizColor } from '@/components/viz/vizKit';
import { Callout } from '@/components/patterns';
import { Table, num, mono } from '@/components/ui';
import OcpmChart from './OcpmChart';

// ─── OCEL-Native: Temporal Summary ───────────────────────────────────────────

export default function TemporalSummaryPanel({ ocelId }: { ocelId: string }) {
  const cached = getCached<OCELTemporalResponse>(ocelId, 'ocel_temporal');
  const [data, setData] = useState<OCELTemporalResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const existing = getCached<OCELTemporalResponse>(ocelId, 'ocel_temporal');
    if (existing) { setData(existing); setLoading(false); return; }
    setLoading(true);
    setError(null);
    ocel.getTemporalSummary(ocelId)
      .then((d) => { setCached(ocelId, 'ocel_temporal', d); setData(d); })
      .catch((e) => setError(e?.response?.data?.detail ?? e.message ?? 'Request failed'))
      .finally(() => setLoading(false));
  }, [ocelId]);

  if (loading) return <div className="flex justify-center py-8"><LoadingSpinner size="md" text="Counting events over time…" /></div>;
  if (error) return <Callout tone="warning">{error}</Callout>;
  if (!data) return null;

  const hasHourData = data.events_by_hour.some((h) => h.count > 0);
  const hasDayData = data.events_by_day.length > 0;

  return (
    <div className="flex flex-col gap-5">
      {hasHourData && (
        <div>
          <h3 className="m-0 mb-2 text-[13px] font-medium text-fg">Events by hour of day (UTC)</h3>
          <OcpmChart
            height={160}
            categories={data.events_by_hour.map((h) => String(h.hour))}
            series={[{ name: 'Events', values: data.events_by_hour.map((h) => h.count), color: vizColor.info }]}
            axisLabel={(c) => `${c}h`}
            label={(c) => `${c}:00`}
          />
        </div>
      )}

      {hasDayData && (
        <div>
          <h3 className="m-0 mb-2 text-[13px] font-medium text-fg">Events by day (UTC)</h3>
          <OcpmChart
            kind="line"
            height={160}
            categories={data.events_by_day.map((d) => d.date)}
            series={[{ name: 'Events', values: data.events_by_day.map((d) => d.count), color: vizColor.info }]}
            axisLabel={(c) => c.slice(5)}
          />
        </div>
      )}

      {data.activity_timeline.length > 0 && (
        <div>
          <h3 className="m-0 mb-2 text-[13px] font-medium text-fg">When each activity happens</h3>
          <Table minWidth={480}>
            <thead>
              <tr>
                <th scope="col">Activity</th>
                <th scope="col" className={num}>Events</th>
                <th scope="col">First seen</th>
                <th scope="col">Last seen</th>
              </tr>
            </thead>
            <tbody>
              {data.activity_timeline.map((row) => (
                <tr key={row.activity}>
                  <th scope="row">{row.activity}</th>
                  <td className={num}>{row.event_count.toLocaleString()}</td>
                  <td className={mono}>{row.first_seen.slice(0, 10)}</td>
                  <td className={mono}>{row.last_seen.slice(0, 10)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      )}

      {!hasHourData && !hasDayData && data.activity_timeline.length === 0 && (
        <p className="py-4 text-center text-[13px] text-fg-muted">This log has no timestamps to summarise.</p>
      )}
    </div>
  );
}
