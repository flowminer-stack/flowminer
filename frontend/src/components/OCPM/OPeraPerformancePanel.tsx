import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronUp } from 'lucide-react';
import clsx from 'clsx';
import { ocel } from '@/api/client';
import { vizColor } from '@/components/viz/vizKit';
import { Callout } from '@/components/patterns';
import { EmptyState, Table, num } from '@/components/ui';
import OcpmChart from './OcpmChart';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import { formatDuration, plural } from '@/utils/format';
import type { OPeraActivityMetrics, OPeraPerformanceResponse } from '@/types';

// ─── OPerA Performance Panel ──────────────────────────────────────────────────

type MetricKey =
  | 'waiting_time'
  | 'service_time'
  | 'sojourn_time'
  | 'synchronization_time'
  | 'pooling_time'
  | 'lagging_time'
  | 'flow_time';
type SortKey = 'activity' | 'events' | MetricKey;

const METRICS: { key: MetricKey; label: string; help: string }[] = [
  { key: 'waiting_time', label: 'Waiting', help: 'From the last object arriving to the activity starting' },
  { key: 'service_time', label: 'Service', help: 'From start to completion. Needs a start timestamp on the events' },
  { key: 'sojourn_time', label: 'Sojourn', help: 'From the last object arriving to completion (waiting plus service)' },
  { key: 'synchronization_time', label: 'Sync', help: 'From the first object arriving to the last one' },
  { key: 'pooling_time', label: 'Pooling', help: 'From the first to the last arrival of objects of one type, the largest over the types' },
  { key: 'lagging_time', label: 'Lagging', help: 'How long one type arrives after the first object of the other types, the largest over the types' },
  { key: 'flow_time', label: 'Flow', help: 'From the first object arriving to completion (sync plus sojourn)' },
];

const fmt = (v: number | null) => (v == null ? null : v === 0 ? '0s' : formatDuration(v));

export default function OPeraPerformancePanel({ ocelId }: { ocelId: string }) {
  const cached = getCached<OPeraPerformanceResponse>(ocelId, 'opera_performance');
  const [data, setData] = useState<OPeraPerformanceResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState<{ key: SortKey; dir: 'asc' | 'desc' }>({ key: 'flow_time', dir: 'desc' });

  useEffect(() => {
    const existing = getCached<OPeraPerformanceResponse>(ocelId, 'opera_performance');
    if (existing) { setData(existing); setLoading(false); return; }
    setLoading(true);
    setError(null);
    ocel.getOPeraPerformance(ocelId)
      .then((d) => { setCached(ocelId, 'opera_performance', d); setData(d); })
      .catch((e) => setError(e?.response?.data?.detail ?? e.message ?? 'Request failed'))
      .finally(() => setLoading(false));
  }, [ocelId]);

  const columns = useMemo(
    () => METRICS.filter((m) => m.key !== 'service_time' || data?.has_service_time),
    [data?.has_service_time],
  );

  const rows = useMemo(() => {
    if (!data) return [];
    const val = (a: OPeraActivityMetrics) => (sort.key === 'activity' ? a.activity : a[sort.key]);
    return [...data.activities].sort((a, b) => {
      const x = val(a);
      const y = val(b);
      // Unmeasured activities go last whichever way the column sorts.
      if (x == null || y == null) return x == null ? (y == null ? 0 : 1) : -1;
      const c = typeof x === 'string' ? x.localeCompare(String(y)) : x - (y as number);
      return sort.dir === 'asc' ? c : -c;
    });
  }, [data, sort]);

  if (loading) return <div className="flex justify-center py-8"><LoadingSpinner size="md" text="Splitting activity time…" /></div>;
  if (error) return <Callout tone="warning">{error}</Callout>;
  if (!data) return null;

  const measured = data.activities.filter((a) => a.flow_time != null);
  if (measured.length === 0) {
    return (
      <EmptyState
        variant="inline"
        title="No timing split for this log"
        description={data.note ?? 'No event has an object that arrived from an earlier event.'}
      />
    );
  }

  // The slowest activities by flow time, split into its two parts.
  const top = [...measured].sort((a, b) => (b.flow_time ?? 0) - (a.flow_time ?? 0)).slice(0, 10);

  const toggleSort = (key: SortKey) =>
    setSort((s) => (s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: key === 'activity' ? 'asc' : 'desc' }));

  const header = (key: SortKey, label: string, help?: string, right = true) => {
    const active = sort.key === key;
    const Icon = active && sort.dir === 'asc' ? ChevronUp : ChevronDown;
    return (
      <th
        key={key}
        scope="col"
        className={right ? num : undefined}
        aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
        title={help}
      >
        <button
          type="button"
          onClick={() => toggleSort(key)}
          className={clsx(
            'inline-flex items-center gap-0.5 whitespace-nowrap rounded font-medium transition-colors hover:text-fg focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40',
            right && 'flex-row-reverse',
          )}
        >
          {label}
          <Icon size={11} aria-hidden className={active ? 'opacity-100' : 'opacity-0'} />
        </button>
      </th>
    );
  };

  return (
    <div className="flex flex-col gap-4">
      <p className="m-0 text-[13px] text-fg-secondary">
        An object arrives at an activity when its previous event ends. Flow time runs from the first
        object arriving to the activity finishing. Sync is the part spent waiting for the other
        objects to arrive, sojourn is the rest.
      </p>

      <div>
        <h3 className="m-0 mb-2 text-[13px] font-medium text-fg">Slowest {plural(top.length, 'activity', 'activities')} by flow time</h3>
        <OcpmChart
          horizontal
          height={Math.max(180, top.length * 30)}
          categories={top.map((a) => a.activity)}
          series={[
            { name: 'Sync', color: vizColor.accent, values: top.map((a) => a.synchronization_time ?? 0) },
            { name: 'Sojourn', color: vizColor.info, values: top.map((a) => a.sojourn_time ?? 0) },
          ]}
          format={(v) => fmt(v) ?? ''}
          axisLabel={(c) => (c.length > 20 ? `${c.slice(0, 19)}…` : c)}
        />
        <div className="mt-2 flex flex-wrap gap-3">
          {[
            { label: 'Sync', color: vizColor.accent },
            { label: 'Sojourn', color: vizColor.info },
          ].map((m) => (
            <span key={m.label} className="flex items-center gap-1.5 text-[12px] text-fg-secondary">
              <span aria-hidden className="h-2 w-2 rounded-full" style={{ backgroundColor: m.color }} />
              {m.label}
            </span>
          ))}
        </div>
      </div>

      <Table minWidth={720}>
        <caption className="sr-only">Mean time per event of each activity. Click a column to sort.</caption>
        <thead>
          <tr>
            {header('activity', 'Activity', undefined, false)}
            {header('events', 'Events', 'Events of this activity')}
            {columns.map((m) => header(m.key, m.label, m.help))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.activity}>
              <th scope="row" className="whitespace-nowrap">{row.activity}</th>
              <td className={num}>{row.events.toLocaleString()}</td>
              {columns.map((m) => {
                const v = fmt(row[m.key]);
                return (
                  <td key={m.key} className={clsx(num, m.key === 'flow_time' && 'font-medium')}>
                    {v ?? <span className="text-fg-muted" title="No object arrives here from an earlier event">-</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </Table>
      <p className="m-0 text-[12px] text-fg-muted">
        Means per event. A dash means every object starts its life at that activity, so nothing
        arrives there.{data.note ? ` ${data.note}` : ''}
      </p>
    </div>
  );
}
