import { mining as miningApi } from '@/api/client';
import type { PerformanceSpectrumResponse } from '@/types';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { EmptyState } from '@/components/ui';
import { AnalysisCard, Note, RequestError, RequestProgress } from './analysisKit';
import { plural } from '@/utils/format';

interface Props { eventLogId: string; }

// Activity colours from the theme tokens, so they follow light and dark.
const PALETTE = [
  'rgb(var(--c-info))',
  'rgb(var(--c-accent))',
  'rgb(var(--c-success))',
  'rgb(var(--c-warning))',
  'rgb(var(--c-fg2))',
  'rgb(var(--c-info) / 0.45)',
  'rgb(var(--c-accent) / 0.45)',
  'rgb(var(--c-success) / 0.45)',
  'rgb(var(--c-warning) / 0.45)',
  'rgb(var(--c-fg2) / 0.4)',
];

export default function PerformanceSpectrum({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<PerformanceSpectrumResponse>(
    eventLogId, 'performance_spectrum', miningApi.getPerformanceSpectrum, 'Failed to load performance spectrum',
    { applyFilters: true },
  );

  if (loading) return <RequestProgress label="Placing every event on the timeline" elapsedSec={0} />;
  if (error) return <RequestError message={error} onRetry={retry} />;
  if (!data || data.cases.length === 0) {
    return <EmptyState title="No timeline to show" description="No case in scope has events to place." />;
  }

  // At most 50 rows, still spread over the whole period (the cases arrive in
  // start order), so the chart doesn't show only the first weeks (A-209).
  const step = Math.ceil(data.cases.length / 50);
  const displayCases = data.cases.filter((_, i) => i % step === 0);
  const totalCases = data.total_cases ?? data.cases.length;

  // Build activity color map from all events
  const allActivities: string[] = [];
  for (const c of displayCases) {
    for (const e of c.events) {
      if (!allActivities.includes(e.activity)) allActivities.push(e.activity);
    }
  }
  const actColor = new Map(allActivities.map((a, i) => [a, PALETTE[i % PALETTE.length]]));

  // Compute global time range
  let globalMin = Infinity, globalMax = -Infinity;
  for (const c of displayCases) {
    for (const e of c.events) {
      const t = new Date(e.timestamp).getTime();
      if (t < globalMin) globalMin = t;
      if (t > globalMax) globalMax = t;
    }
  }
  const span = globalMax - globalMin || 1;

  return (
    <div className="flex flex-col gap-3.5">
      <Note>
        Each row is a case and each mark an event, placed by its timestamp. Gaps show where time goes, and marks that
        line up across rows show steps done at the same moment.
        {displayCases.length < totalCases &&
          ` Showing ${displayCases.length.toLocaleString()} of ${plural(totalCases, 'case')}, spread evenly over the log's start times.`}
      </Note>
      <AnalysisCard
        title="Case timelines"
        subtitle={
          <span className="flex flex-wrap gap-x-3.5 gap-y-1 pt-1">
            {allActivities.slice(0, 10).map((a) => (
              <span key={a} className="flex items-center gap-1.5 text-[12px] text-fg-secondary">
                <span aria-hidden className="h-2 w-2 rounded-[2px]" style={{ backgroundColor: actColor.get(a) }} />
                {a}
              </span>
            ))}
            {allActivities.length > 10 && <span className="text-[12px] text-fg-muted">and {allActivities.length - 10} more</span>}
          </span>
        }
        padded={false}
      >
        <div className="max-h-[520px] overflow-y-auto">
          {displayCases.map((c) => (
            <div key={c.case_id} className="group flex items-center border-b border-line-divider last:border-b-0">
              <div
                className="w-24 shrink-0 truncate px-4 py-1.5 font-mono text-[12px] text-fg-muted group-hover:text-fg"
                title={c.case_id}
              >
                {c.case_id}
              </div>
              <div className="relative mr-4 h-7 flex-1 group-hover:bg-row-hover">
                {c.events.map((e, ei) => {
                  const t = new Date(e.timestamp).getTime();
                  const left = ((t - globalMin) / span) * 100;
                  return (
                    <div
                      key={ei}
                      title={`${e.activity}\n${new Date(e.timestamp).toLocaleString()}`}
                      className="absolute top-1.5 h-4 w-1.5 rounded-[2px]"
                      style={{ left: `${left}%`, backgroundColor: actColor.get(e.activity) ?? 'rgb(var(--c-fgm))' }}
                    />
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </AnalysisCard>
    </div>
  );
}
