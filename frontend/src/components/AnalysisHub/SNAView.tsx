import { useEffect, useState } from 'react';
import { describeApiError } from '@/utils/apiError';
import { mining as miningApi } from '@/api/client';
import type { SNAResponse } from '@/types';
import { getCached, setCached } from '@/store/analysisCache';
import { useActiveProcessFilter, filterKey } from '@/store/filterStore';
import { EmptyState, SegmentedControl } from '@/components/ui';
import { AnalysisHeaderActions } from './analysisHeader';
import { AnalysisCard, Note, RequestError, RequestProgress } from './analysisKit';
import { plural } from '@/utils/format';

interface Props { eventLogId: string; }

type SNAType = 'handover' | 'working_together' | 'subcontracting';

const SNA_TYPES: { value: SNAType; label: string }[] = [
  { value: 'handover', label: 'Handover' },
  { value: 'working_together', label: 'Working together' },
  { value: 'subcontracting', label: 'Subcontracting' },
];

// What one cell holds, per network type. The handover cells are pm4py's
// shares, with the diagonal cleared by the backend so they agree with the
// Social Network page on which pairs are handovers.
const CELL_MEANING: Record<SNAType, string> = {
  handover: 'Each cell is the share of all consecutive steps in a case where work passed from the row resource to the column resource. A step that stays with one person is not a handover.',
  working_together: 'Each cell is the share of cases in which both resources worked (0.25 = one case in four).',
  subcontracting: 'Each cell counts A, B, A runs per case. That is how often the row resource handed work to the column resource and got it straight back.',
};

export default function SNAView({ eventLogId }: Props) {
  const [snaType, setSnaType] = useState<SNAType>('handover');
  const cacheKey = `sna:${snaType}`;
  const cached = getCached<SNAResponse>(eventLogId, cacheKey);
  const [data, setData] = useState<SNAResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);

  // The filter chips scope the network (A-007).
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);

  useEffect(() => {
    const key = fKey ? `sna:${snaType}::${fKey}` : `sna:${snaType}`;
    const existing = getCached<SNAResponse>(eventLogId, key);
    if (existing) {
      setData(existing);
      setLoading(false);
      setError(null);
      return;
    }
    setLoading(true);
    setError(null);
    setData(null);
    miningApi.getSNA(eventLogId, snaType, filters)
      .then((d) => {
        setCached(eventLogId, key, d);
        setData(d);
      })
      .catch((e) => setError(describeApiError(e, 'Failed to load SNA data').message))
      .finally(() => setLoading(false));
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, snaType, fKey]);

  return (
    <div className="flex flex-col gap-3.5">
      <Note>
        How resources interact with each other. Handover shows work passing between people. Working together shows
        who shares cases.
      </Note>
      <AnalysisHeaderActions>
        <SegmentedControl label="Network type" variant="muted" value={snaType} onChange={setSnaType} options={SNA_TYPES} />
      </AnalysisHeaderActions>

      {loading ? (
        <RequestProgress label="Building the network" elapsedSec={0} />
      ) : error ? (
        <RequestError message={error} />
      ) : !data || data.resources.length === 0 ? (
        <EmptyState title="No network to show" description="This needs a resource column, so the log says who did each step." />
      ) : (
        <AnalysisCard
          title={`${plural(data.resources.length, 'resource')}`}
          subtitle={`${CELL_MEANING[snaType]} Darker means a stronger link.`}
          padded={false}
        >
          <div className="overflow-auto">
            <table className="min-w-full border-separate border-spacing-0 text-[12px]">
              <thead>
                <tr>
                  <th scope="col" className="sticky left-0 z-10 border-b border-line-divider bg-surface-2 px-4 py-2.5 text-left font-medium text-fg-muted">
                    Resource
                  </th>
                  {data.resources.map((r) => (
                    <th key={r} scope="col" className="whitespace-nowrap border-b border-line-divider px-2 py-2.5 text-center font-medium text-fg-muted" title={r}>
                      {r.length > 10 ? r.slice(0, 10) + '…' : r}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.resources.map((src, ri) => {
                  const row = data.matrix[ri] ?? [];
                  const rowMax = Math.max(...row.filter((v) => v > 0), 0.001);
                  return (
                    <tr key={src}>
                      <th
                        scope="row"
                        className="sticky left-0 z-10 whitespace-nowrap border-b border-r border-line-divider bg-surface-2 px-4 py-1.5 text-left font-medium text-fg"
                        title={src}
                      >
                        {src.length > 14 ? src.slice(0, 14) + '…' : src}
                      </th>
                      {row.map((val, ci) => {
                        const alpha = val > 0 ? ((val / rowMax) * 0.6 + 0.06).toFixed(2) : null;
                        return (
                          <td
                            key={ci}
                            className="border-b border-line-divider px-2 py-1.5 text-center"
                            style={alpha ? { backgroundColor: `rgb(var(--c-accent) / ${alpha})` } : undefined}
                          >
                            {val > 0 ? (
                              <span className="font-mono text-[11.5px] font-medium text-fg">
                                {val % 1 === 0 ? val.toLocaleString() : val.toFixed(2)}
                              </span>
                            ) : (
                              <span className="text-fg-faint">·</span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </AnalysisCard>
      )}
    </div>
  );
}
