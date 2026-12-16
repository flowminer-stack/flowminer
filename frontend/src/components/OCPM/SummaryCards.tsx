import { StatCard } from '@/components/ui';
import type { OCELSummary } from '@/types';
import { formatNumber } from './shared';

// ─── Summary Cards ────────────────────────────────────────────────────────────

export default function SummaryCards({ summary }: { summary: OCELSummary }) {
  return (
    <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-3.5">
      <StatCard label="Events" value={formatNumber(summary.event_count)} />
      <StatCard label="Objects" value={formatNumber(summary.object_count)} />
      <StatCard label="Object types" value={summary.object_types.length} />
      <StatCard label="Activities" value={summary.activities.length} />
    </div>
  );
}
