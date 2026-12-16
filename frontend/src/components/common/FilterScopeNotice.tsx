import { Link } from 'react-router-dom';
import { Filter } from 'lucide-react';
import clsx from 'clsx';
import { useFilterStore } from '@/store/filterStore';

interface Props {
  /** The log this view shows. The notice only fires for that log's filters. */
  eventLogId?: string;
  /** True when this view sends the chips to its endpoints. */
  applied?: boolean;
  /** What doesn't apply them, when only part of the page ignores filters. */
  subject?: string;
  className?: string;
}

/**
 * Says whether the filter chips scope what this view shows. Every view that
 * has a log either applies the chips (``applied``: a slim "Filtered" line
 * with the chips) or says it shows the full log (a warning). A chip never
 * changes nothing in silence (A-007, U-018).
 */
export default function FilterScopeNotice({ eventLogId, applied = false, subject, className }: Props) {
  const chips = useFilterStore((s) => s.chips);
  const disabled = useFilterStore((s) => s.disabled);
  const filterLogId = useFilterStore((s) => s.eventLogId);
  const clearChips = useFilterStore((s) => s.clearChips);

  const active = chips.filter((c) => !disabled[c.id]);
  if (active.length === 0) return null;
  if (eventLogId && filterLogId && filterLogId !== eventLogId) return null;

  const shown = active.slice(0, 3).map((c) => c.label).join(' · ');
  const more = active.length - 3;
  const count = `${active.length} filter${active.length === 1 ? '' : 's'}`;

  if (applied) {
    return (
      <div
        className={clsx(
          'mt-4 flex flex-wrap items-center gap-2 rounded-lg border border-accent/30 bg-accent/5 px-3 py-1.5',
          className,
        )}
        data-filter-scope="applied"
      >
        <Filter size={12} className="shrink-0 text-accent" />
        <p className="min-w-0 text-[12px] text-fg-secondary">
          <strong className="font-semibold">Filtered by {count}</strong> ({shown}
          {more > 0 ? ` +${more} more` : ''}). The numbers below cover the matching cases only.
        </p>
        <button
          onClick={clearChips}
          className="ml-auto shrink-0 text-[12px] font-medium text-fg-muted hover:text-fg hover:underline"
        >
          Clear filters
        </button>
      </div>
    );
  }

  return (
    <div
      className={clsx(
        'mt-4 flex flex-wrap items-center gap-2 rounded-lg border border-warning-line bg-warning-soft px-3 py-2',
        className,
      )}
      data-filter-scope="ignored"
    >
      <Filter size={13} className="shrink-0 text-warning" />
      <p className="min-w-0 text-[12px] text-fg-secondary">
        <strong className="font-semibold">{count} active</strong> ({shown}
        {more > 0 ? ` +${more} more` : ''}). {subject ?? 'This page'} doesn't apply filters, so it
        shows the <strong className="font-semibold">full log</strong>.
      </p>
      <span className="ml-auto flex shrink-0 items-center gap-3">
        {eventLogId && (
          <Link
            to={`/process/${eventLogId}?tab=map`}
            className="text-[12px] font-medium text-accent hover:underline"
          >
            View filtered map
          </Link>
        )}
        <button
          onClick={clearChips}
          className="text-[12px] font-medium text-fg-muted hover:text-fg hover:underline"
        >
          Clear filters
        </button>
      </span>
    </div>
  );
}
