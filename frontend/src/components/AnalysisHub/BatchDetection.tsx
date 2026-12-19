import { useMemo, useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { BatchInfo, BatchResponse } from '@/types';
import { Layers } from 'lucide-react';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { EmptyState, Pill, Table, num } from '@/components/ui';
import {
  RankedListDetail,
  RankedListCard,
  RowSelectButton,
  rankedRowClass,
  RankBar,
  SummaryStrip,
  DetailHeader,
  DetailFacts,
  DetailInset,
} from '@/components/patterns';
import { RequestError, RequestProgress } from './analysisKit';
import { plural } from '@/utils/format';

interface Props { eventLogId: string; }

const batchTypeLabel: Record<string, string> = {
  sequential: 'Sequential',
  concurrent: 'Concurrent',
  parallel: 'Parallel',
  simultaneous: 'Simultaneous',
  batching: 'Batching',
};

const batchTypeHelp: Record<string, string> = {
  sequential: 'One case is picked up right after the previous one ends.',
  concurrent: 'Cases overlap in time, started one after another.',
  parallel: 'Cases run side by side for part of their time.',
  simultaneous: 'Cases start and end at the same moment.',
  batching: 'Cases wait and are then handled together.',
};

interface ActivityBatches {
  activity: string;
  rows: BatchInfo[];
  cases: number;
}

export default function BatchDetection({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<BatchResponse>(
    eventLogId, 'batches', miningApi.getBatches, 'Failed to load batch detection',
    { applyFilters: true },
  );
  const [selected, setSelected] = useState(0);

  // One row per activity, most batched cases first.
  const ranked = useMemo<ActivityBatches[]>(() => {
    const by = new Map<string, ActivityBatches>();
    for (const b of data?.batches ?? []) {
      const e = by.get(b.activity) ?? { activity: b.activity, rows: [], cases: 0 };
      e.rows.push(b);
      e.cases += b.num_cases;
      by.set(b.activity, e);
    }
    return [...by.values()].sort((a, b) => b.cases - a.cases);
  }, [data]);

  if (loading) return <RequestProgress label="Looking for work handled in batches" elapsedSec={0} />;
  if (error) return <RequestError message={error} onRetry={retry} />;
  if (!data) return null;

  if (data.batches.length === 0) {
    return (
      <EmptyState
        icon={Layers}
        title="No batches found"
        description="No step in this log is handled in batches. Each case is picked up on its own."
      />
    );
  }

  const max = ranked[0]?.cases || 1;
  const sel = ranked[Math.min(selected, ranked.length - 1)];

  return (
    <RankedListDetail
      summary={
        <SummaryStrip
          ariaLabel="Batching summary"
          emphasis={false}
          value={ranked.length.toLocaleString()}
          label={ranked.length === 1 ? 'step handled in batches' : 'steps handled in batches'}
          sub={`${data.batches.length.toLocaleString()} batch pattern${data.batches.length === 1 ? '' : 's'}`}
        >
          Work that piles up and is then handled together. Batching can save effort, but the cases that arrive
          first wait for the rest.
        </SummaryStrip>
      }
      list={
        <RankedListCard id="batch-h" title="Steps handled in batches" subtitle="Cases in batches per step. Select a row to see who batches it and how.">
          <Table minWidth={480}>
            <thead>
              <tr>
                <th scope="col" className="w-[34%]">Activity</th>
                <th scope="col">Cases in batches</th>
                <th scope="col" className="!text-right">Patterns</th>
              </tr>
            </thead>
            <tbody>
              {ranked.map((r, i) => {
                const on = r === sel;
                return (
                  <tr key={r.activity} className={rankedRowClass(on)}>
                    <td className="!py-1.5">
                      <RowSelectButton selected={on} onSelect={() => setSelected(i)}>{r.activity}</RowSelectButton>
                    </td>
                    <td>
                      <div className="flex items-center gap-2.5">
                        <RankBar share={r.cases / max} tone="ink" />
                        <span className="min-w-[48px] text-right font-mono text-fg-secondary">{r.cases.toLocaleString()}</span>
                      </div>
                    </td>
                    <td className={num + ' text-fg-secondary'}>{r.rows.length}</td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </RankedListCard>
      }
      detailLabel="Selected step"
      detail={
        sel && (
          <>
            <DetailHeader eyebrow="Activity" title={sel.activity}>
              {plural(sel.cases, 'case')} {sel.cases === 1 ? 'was' : 'were'} handled in batches here, across {sel.rows.length} pattern
              {sel.rows.length === 1 ? '' : 's'}.
            </DetailHeader>
            <DetailFacts
              facts={[
                { label: 'Cases in batches', value: sel.cases.toLocaleString() },
                { label: 'Resources', value: new Set(sel.rows.map((r) => r.resource || '-')).size },
              ]}
            />
            <DetailInset title="Who batches it">
              <ul className="m-0 flex list-none flex-col gap-2 p-0">
                {sel.rows
                  .slice()
                  .sort((a, b) => b.num_cases - a.num_cases)
                  .map((r, i) => (
                    <li key={i} className="flex flex-wrap items-center gap-2 text-[13px]">
                      <span className="min-w-0 flex-1 truncate text-fg">{r.resource || 'Unknown resource'}</span>
                      <Pill tone="neutral" shape="tag" title={batchTypeHelp[r.batch_type]}>
                        {batchTypeLabel[r.batch_type] ?? r.batch_type}
                      </Pill>
                      <span className="font-mono text-fg-secondary">{r.num_cases.toLocaleString()}</span>
                    </li>
                  ))}
              </ul>
            </DetailInset>
          </>
        )
      }
    />
  );
}
