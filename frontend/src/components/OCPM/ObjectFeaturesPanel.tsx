import { useEffect, useState } from 'react';
import { Download } from 'lucide-react';
import { Button, Table, num } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { MiniStats } from './MiniStats';
import { ocel } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import type { OCELFeaturesResponse } from '@/types';
import { csvCell } from '@/utils/csv';
import { formatDuration } from '@/utils/format';

// ─── OCEL-Native: Object Features ────────────────────────────────────────────

function cleanColumnName(name: string): string {
  return name
    .replace(/^@@/, '')
    .replace(/^ocel[_:]?/i, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase())
    .trim() || name;
}

// Identify the most useful feature columns to show prominently
const KEY_FEATURE_PATTERNS = [
  'lifecycle_length', 'lifecycle_duration', 'degree_centrality',
  'unique_activities', 'start_timestamp', 'end_timestamp',
  'num_', 'count', 'duration', 'wip',
];

export default function ObjectFeaturesPanel({ ocelId, objectTypes }: { ocelId: string; objectTypes: string[] }) {
  const [selectedType, setSelectedType] = useState(objectTypes[0] ?? '');
  const featureKey = `ocel_features:${selectedType}`;
  const cached = getCached<OCELFeaturesResponse>(ocelId, featureKey);
  const [data, setData] = useState<OCELFeaturesResponse | null>(cached);
  const [loading, setLoading] = useState(!cached && !!selectedType);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedType) return;
    const key = `ocel_features:${selectedType}`;
    const existing = getCached<OCELFeaturesResponse>(ocelId, key);
    if (existing) { setData(existing); setLoading(false); setError(null); return; }
    setLoading(true);
    setError(null);
    setData(null);
    ocel.getOCELFeatures(ocelId, selectedType)
      .then((d) => { setCached(ocelId, key, d); setData(d); })
      .catch((e) => setError(e?.response?.data?.detail ?? e.message ?? 'Request failed'))
      .finally(() => setLoading(false));
  }, [ocelId, selectedType]);

  const handleDownload = () => {
    if (!data) return;
    const header = data.columns.map(csvCell).join(',');
    const csvRows = data.rows.map((row) =>
      data.columns.map((c) => csvCell(row[c])).join(',')
    );
    const blob = new Blob([header + '\n' + csvRows.join('\n')], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `features_${selectedType}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // Durations read as time, timestamps (epoch seconds) as dates, the rest
  // as plain numbers. Treating every big number as a duration turned the
  // lifecycle start into "19536.1d".
  const fmt = (col: string, v: number | null) => {
    if (v === null) return '-';
    const lower = col.toLowerCase();
    if (lower.includes('timestamp')) return new Date(v * 1000).toISOString().slice(0, 10);
    if (lower.includes('duration')) return formatDuration(v);
    if (Number.isInteger(v)) return v.toLocaleString();
    return v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  };

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1">
          <span className="text-[12px] font-medium text-fg-secondary">Object type</span>
          <select value={selectedType} onChange={(e) => setSelectedType(e.target.value)} className="input min-w-[180px]">
            {objectTypes.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        </label>
        {data && data.rows.length > 0 && (
          <Button variant="secondary" size="sm" onClick={handleDownload} icon={<Download size={13} />} className="ml-auto">
            Download CSV
          </Button>
        )}
      </div>

      {loading && <div className="flex justify-center py-6"><LoadingSpinner size="sm" text="Working out features…" /></div>}
      {error && <Callout tone="warning">{error}</Callout>}

      {data && (
        <>
          <MiniStats
            items={[
              { label: 'Objects', value: data.total_objects.toLocaleString() },
              { label: 'Features', value: data.columns.length.toLocaleString() },
            ]}
          />

          {data.columns.length > 0 && data.rows.length > 0 ? (
            <>
              <div className="grid grid-cols-[repeat(auto-fill,minmax(200px,1fr))] gap-2">
                {data.columns
                  .filter((col) => {
                    const lower = col.toLowerCase();
                    return KEY_FEATURE_PATTERNS.some((p) => lower.includes(p)) ||
                      (data.rows[0]?.[col] !== null && typeof data.rows[0]?.[col] === 'number');
                  })
                  .slice(0, 9)
                  .map((col) => {
                    const vals = data.rows.map((r) => r[col]).filter((v): v is number => typeof v === 'number' && !isNaN(v));
                    const avg = vals.length > 0 ? vals.reduce((a, b) => a + b, 0) / vals.length : null;
                    const min = vals.length > 0 ? Math.min(...vals) : null;
                    const max = vals.length > 0 ? Math.max(...vals) : null;
                    return (
                      <div key={col} className="rounded-[10px] border border-line bg-surface-1 px-3 py-2.5">
                        <p className="m-0 truncate text-[12px] text-fg-muted" title={col}>{cleanColumnName(col)}</p>
                        <p className="m-0 mt-0.5 font-mono text-[16px] font-medium tabular-nums text-fg">{fmt(col, avg)}</p>
                        {min !== null && max !== null && (
                          <p className="m-0 mt-0.5 font-mono text-[11px] text-fg-muted">min {fmt(col, min)} · max {fmt(col, max)}</p>
                        )}
                      </div>
                    );
                  })}
              </div>
              <p className="m-0 text-[12px] text-fg-muted">Big numbers are averages over every object of the type.</p>

              <details className="mt-1">
                <summary className="cursor-pointer select-none text-[13px] font-medium text-fg-secondary hover:text-fg">
                  First 10 rows of all {data.columns.length} features
                </summary>
                <div className="mt-2">
                  <Table minWidth={Math.max(480, data.columns.length * 120)}>
                    <thead>
                      <tr>
                        {data.columns.map((col) => (
                          <th key={col} scope="col" className="whitespace-nowrap">{cleanColumnName(col)}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {data.rows.slice(0, 10).map((row, i) => (
                        <tr key={i}>
                          {data.columns.map((col) => {
                            const v = row[col];
                            const display = v === null || v === undefined ? '-' : typeof v === 'number' ? (Number.isInteger(v) ? v.toLocaleString() : v.toFixed(2)) : String(v).slice(0, 40);
                            return (
                              <td key={col} className={typeof v === 'number' ? num : 'whitespace-nowrap'}>{display}</td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </Table>
                </div>
              </details>
            </>
          ) : (
            <p className="m-0 py-2 text-center text-[13px] text-fg-muted">This object type has no features.</p>
          )}
        </>
      )}
    </div>
  );
}
