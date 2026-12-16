import { useEffect, useState } from 'react';
import { ScatterChart } from 'lucide-react';
import advancedAnalyses, { type DensityClusterResponse } from '@/api/advancedAnalyses';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { Note, RequestError, RequestProgress, pct, useRequest } from './analysisKit';
import { Button, SegmentedControl } from '@/components/ui';
import { VizCard, VizStat, fmtInt, vizColor } from '@/components/viz/vizKit';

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

      <div className="flex flex-wrap items-end gap-4">
        <div className="flex flex-col gap-1.5">
          <span aria-hidden className="text-[13px] text-fg-secondary">Cases group when they are</span>
          <SegmentedControl
            label="Cases group when they are"
            variant="muted"
            value={String(eps)}
            onChange={(v) => setEps(parseFloat(v))}
            options={REACH.map((r) => ({ value: String(r.value), label: r.label }))}
          />
        </div>
        <label className="flex flex-col gap-1.5 text-[13px] text-fg-secondary">
          Smallest group
          <input
            type="number"
            min={2}
            max={500}
            value={minSamples}
            onChange={(e) => setMinSamples(Math.max(2, Math.min(500, parseInt(e.target.value, 10) || 2)))}
            className="input h-[30px] w-20 text-[13px]"
          />
        </label>
        <Button variant="primary" onClick={() => setAsked({ eps, minSamples })} disabled={req.loading} icon={<ScatterChart size={14} />}>
          Group cases
        </Button>
      </div>

      {req.loading && <RequestProgress label="Comparing case profiles" elapsedSec={req.elapsedSec} />}
      {req.error && <RequestError message={req.error} onRetry={call} />}
      {data && !req.loading && (
        <div className="space-y-3">
          <div className="grid grid-cols-[repeat(auto-fit,minmax(160px,1fr))] gap-3">
            <VizStat label="Groups" value={clusters.length} />
            <VizStat label="Outlier cases" value={fmtInt(data.noise_cases)} unit={`· ${pct(total ? data.noise_cases / total : 0)}`} />
            <VizStat label="Distinct profiles" value={data.distinct_profiles != null ? fmtInt(data.distinct_profiles) : '-'} />
            <VizStat label="Cases grouped" value={fmtInt(total)} />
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
          <VizCard label="Groups" className="overflow-hidden">
            <ul className="m-0 list-none p-0">
              {clusters.map((c, i) => (
                <li key={c.cluster_id} className="flex flex-col gap-1 border-t border-line-divider px-5 py-3 first:border-t-0">
                  <div className="grid grid-cols-[80px_minmax(0,1fr)_150px] items-center gap-3 text-[13px]">
                    <span className="font-medium text-fg">Group {i + 1}</span>
                    <span aria-hidden className="h-1.5 rounded-full bg-tint">
                      <span
                        className="block h-1.5 rounded-full"
                        style={{ width: `${Math.max(2, (c.case_count / largest) * 100)}%`, background: vizColor.info }}
                      />
                    </span>
                    <span className="text-right font-mono text-[12px] text-fg-secondary">
                      {fmtInt(c.case_count)} · {pct(total ? c.case_count / total : 0)}
                    </span>
                  </div>
                  <p className="m-0 truncate font-mono text-[11.5px] text-fg-muted" title={c.sample_cases.join(', ')}>
                    {c.sample_cases.slice(0, 10).join(', ')}
                  </p>
                </li>
              ))}
            </ul>
          </VizCard>
        </div>
      )}
    </div>
  );
}
