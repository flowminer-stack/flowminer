import { useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { LogSkeletonResponse } from '@/types';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { EmptyState, Table, num } from '@/components/ui';
import {
  RankedListDetail,
  RankedListCard,
  RowSelectButton,
  rankedRowClass,
  RankBar,
  SummaryStrip,
  DetailHeader,
  DetailInset,
} from '@/components/patterns';
import { RequestError, RequestProgress } from './analysisKit';

interface Props { eventLogId: string; }

// Maps constraint key to a readable sentence. Pairs follow pm4py's log
// skeleton: always_after [a, b] means b occurs later whenever a occurs, and
// always_before [a, b] means b occurred earlier whenever a occurs.
const CONSTRAINT_LABELS: Record<string, { label: string; template: (a: string, b: string) => string; help: string }> = {
  always_after: { label: 'Always after', template: (a, b) => `"${a}" is always followed later by "${b}"`, help: 'Whenever the first step happens, the second one happens later in the same case.' },
  always_before: { label: 'Always before', template: (a, b) => `"${a}" is always preceded by "${b}"`, help: 'Whenever the first step happens, the second one already happened earlier.' },
  directly_follows: { label: 'Directly follows', template: (a, b) => `"${a}" is always directly followed by "${b}"`, help: 'The second step comes straight after the first, with nothing in between.' },
  never_together: { label: 'Never together', template: (a, b) => `"${a}" never occurs in the same case as "${b}"`, help: 'The two steps never appear in the same case.' },
  equivalence: { label: 'Equivalence', template: (a, b) => `When "${a}" occurs, "${b}" occurs the same number of times`, help: 'The two steps happen the same number of times in every case.' },
};

// Relations where [a, b] and [b, a] say the same thing: show each pair once.
const SYMMETRIC = new Set(['never_together']);

function formatCounts(counts: number[]): string {
  const sorted = [...counts].sort((x, y) => x - y);
  if (sorted.length === 1) return `${sorted[0]}`;
  return `${sorted.slice(0, -1).join(', ')} or ${sorted[sorted.length - 1]}`;
}

function parseConstraints(constraints: Record<string, unknown>) {
  const groups: Array<{ key: string; label: string; help: string; rows: string[] }> = [];

  for (const [key, val] of Object.entries(constraints)) {
    const meta = CONSTRAINT_LABELS[key];
    const rows: string[] = [];

    if (key === 'activ_freq' && typeof val === 'object' && val !== null && !Array.isArray(val)) {
      for (const [act, counts] of Object.entries(val as Record<string, unknown>)) {
        if (!Array.isArray(counts) || counts.length === 0) continue;
        rows.push(`"${act}" occurs ${formatCounts(counts.map(Number))} times per case`);
      }
      if (rows.length > 0) {
        groups.push({ key, label: 'Occurrences per case', help: 'How many times each step happens in a case, across every case.', rows });
      }
      continue;
    }

    if (Array.isArray(val)) {
      for (const item of val) {
        if (!Array.isArray(item) || item.length < 2) continue;
        const [a, b] = item.map(String);
        if (SYMMETRIC.has(key) && a > b) continue;
        rows.push(meta ? meta.template(a, b) : `${a}, ${b}`);
      }
    }

    if (rows.length > 0) {
      groups.push({
        key,
        label: meta?.label ?? key.replace(/_/g, ' '),
        help: meta?.help ?? '',
        rows,
      });
    }
  }

  return groups;
}

export default function LogSkeleton({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<LogSkeletonResponse>(
    eventLogId, 'log_skeleton', miningApi.getLogSkeleton, 'Failed to load log skeleton',
    { applyFilters: true },
  );
  const [selected, setSelected] = useState(0);

  if (loading) return <RequestProgress label="Finding steps that always or never go together" elapsedSec={0} />;
  if (error) return <RequestError message={error} onRetry={retry} />;
  if (!data) return null;

  const groups = parseConstraints(data.constraints ?? {}).sort((a, b) => b.rows.length - a.rows.length);

  if (groups.length === 0) {
    return (
      <EmptyState
        title="No constraints found"
        description="No ordering or co-occurrence rule holds in every case of this log."
      />
    );
  }

  const total = groups.reduce((s, g) => s + g.rows.length, 0);
  const max = groups[0].rows.length || 1;
  const sel = groups[Math.min(selected, groups.length - 1)];

  return (
    <RankedListDetail
      summary={
        <SummaryStrip
          ariaLabel="Log skeleton summary"
          emphasis={false}
          value={total.toLocaleString()}
          label="rules that hold in every case"
          sub={`${groups.length} relation type${groups.length === 1 ? '' : 's'}`}
        >
          Steps that always or never go together, such as &quot;A is always followed later by B&quot; or &quot;C never
          happens in the same case as D&quot;.
        </SummaryStrip>
      }
      list={
        <RankedListCard id="skeleton-h" title="Relation types" subtitle="Rules found per type. Select a row to read them.">
          <Table minWidth={420}>
            <thead>
              <tr>
                <th scope="col" className="w-[42%]">Relation</th>
                <th scope="col">Rules</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((g, i) => {
                const on = g === sel;
                return (
                  <tr key={g.key} className={rankedRowClass(on)}>
                    <td className="!py-1.5">
                      <RowSelectButton selected={on} onSelect={() => setSelected(i)}>{g.label}</RowSelectButton>
                    </td>
                    <td>
                      <div className="flex items-center gap-2.5">
                        <RankBar share={g.rows.length / max} tone="ink" />
                        <span className={num + ' min-w-[40px] text-fg-secondary'}>{g.rows.length.toLocaleString()}</span>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </RankedListCard>
      }
      detailLabel="Selected relation"
      detail={
        <>
          <DetailHeader eyebrow="Relation" title={sel.label}>
            {sel.help}
          </DetailHeader>
          <DetailInset title={`${sel.rows.length.toLocaleString()} rule${sel.rows.length === 1 ? '' : 's'}`}>
            <ul className="m-0 flex max-h-[420px] list-none flex-col gap-2 overflow-y-auto p-0 pr-1">
              {sel.rows.map((row, i) => (
                <li key={i} className="text-[13px] leading-snug text-fg-secondary">{row}</li>
              ))}
            </ul>
          </DetailInset>
        </>
      }
    />
  );
}
