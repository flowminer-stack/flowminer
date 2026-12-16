import { useEffect, useState } from 'react';
import { ScatterChart } from 'lucide-react';
import advancedAnalyses, { type DensityClusterResponse } from '@/api/advancedAnalyses';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { Fact, Note, RequestError, RequestProgress, pct, useRequest } from './analysisKit';

interface Props { eventLogId: string; }

// DBSCAN's eps on the PCA-reduced activity profiles. The API default (0.5)
// puts most logs into one group, so the view starts at 0.1.
const REACH = [
  { value: 0.05, label: 'Very similar only' },
  { value: 0.1, label: 'Similar' },
  { value: 0.2, label: 'Loosely similar' },
  { value: 0.5, label: 'Broad' },
];

export default function DensityClusters({ eventLogId }: Props) {
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const [eps, setEps] = useState(0.1);
  const [minSamples, setMinSamples] = useState(5);
  const [asked, setAsked] = useState<{ eps: number; minSamples: number } | null>(null);

  const key = asked ? `r006_dbscan::${asked.eps}::${asked.minSamples}::${fKey}` : 'r006_dbscan::none';
  const req = useRequest<DensityClusterResponse>(eventLogId, key);
  const call = () => asked && req.run(
    () => advancedAnalyses.densityClusters(eventLogId, asked.eps, asked.minSamples, filters),
    'Could not group the cases.',
  );
  useEffect(() => {
    if (asked && !req.data && !req.loading && !req.error) call();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const data = req.data;
  const total = data?.clustered_cases ?? data?.total_cases ?? 0;
  const clusters = [...(data?.clusters ?? [])].sort((a, b) => b.case_count - a.case_count);
  const largest = clusters[0]?.case_count ?? 1;

  return (
    <div className="space-y-4">
      <Note>
        Groups cases that contain the same activities in similar proportions, and sets apart the cases that are
        like too few others: the outliers. Order and timing are ignored, so two cases with the same steps in a
        different order land in the same group. Unlike Case Clusters you don&apos;t choose the number of groups;
        it follows from how close cases must be.
      </Note>

      <div className="flex flex-wrap items-end gap-3 text-[11px]">
        <div>
          <label htmlFor="r006-db-eps" className="mb-1 block font-medium text-fg-secondary">Cases group when they are</label>
          <select
            id="r006-db-eps"
            value={eps}
            onChange={(e) => setEps(parseFloat(e.target.value))}
            className="rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
          >
            {REACH.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="r006-db-min" className="mb-1 block font-medium text-fg-secondary">Smallest group</label>
          <input
            id="r006-db-min"
            type="number"
            min={2}
            max={500}
            value={minSamples}
            onChange={(e) => setMinSamples(Math.max(2, Math.min(500, parseInt(e.target.value, 10) || 2)))}
            className="w-20 rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
          />
        </div>
        <button onClick={() => setAsked({ eps, minSamples })} disabled={req.loading} className="btn-primary text-[11px]">
          <ScatterChart size={12} /> Group cases
        </button>
      </div>

      {req.loading && <RequestProgress label="Comparing case profiles" elapsedSec={req.elapsedSec} />}
      {req.error && <RequestError message={req.error} onRetry={call} />}
      {data && !req.loading && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Fact label="Groups" value={clusters.length} />
            <Fact label="Outlier cases" value={`${data.noise_cases.toLocaleString()} (${pct(total ? data.noise_cases / total : 0)})`} />
            <Fact label="Distinct profiles" value={data.distinct_profiles?.toLocaleString() ?? '-'} />
            <Fact label="Cases grouped" value={total.toLocaleString()} />
          </div>
          {data.sampled && (
            <Note>
              This log has too many distinct profiles to compare them all, so a random sample of{' '}
              {total.toLocaleString()} of its {data.total_cases?.toLocaleString()} cases was grouped.
            </Note>
          )}
          {clusters.length === 1 && data.noise_cases === 0 && (
            <Note>Every case landed in one group. Choose a stricter setting to split them.</Note>
          )}
          <div className="space-y-2">
            {clusters.map((c, i) => (
              <div key={c.cluster_id} className="rounded-lg border border-line bg-surface-2 px-3 py-2">
                <div className="mb-1 flex items-center gap-2 text-[11px]">
                  <span className="w-16 shrink-0 font-semibold text-fg">Group {i + 1}</span>
                  <div className="h-1.5 flex-1 rounded-full bg-surface-1">
                    <div className="h-1.5 rounded-full bg-accent" style={{ width: `${Math.max(2, (c.case_count / largest) * 100)}%` }} />
                  </div>
                  <span className="w-28 shrink-0 text-right tabular-nums text-fg-muted">
                    {c.case_count.toLocaleString()} cases ({pct(total ? c.case_count / total : 0)})
                  </span>
                </div>
                <p className="truncate text-[10px] text-fg-faint" title={c.sample_cases.join(', ')}>
                  Example cases: {c.sample_cases.slice(0, 10).join(', ')}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
