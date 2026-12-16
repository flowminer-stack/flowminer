import { type ReactNode } from 'react';
import { Filter } from 'lucide-react';
import clsx from 'clsx';

export interface FilterBarStat {
  label: string;
  value: ReactNode;
}

export interface FilterBarProps {
  /** The scope: a summary pill, the filter chips, "+ Add filter". */
  children: ReactNode;
  /** Key numbers for the current scope, shown in mono on the right. */
  stats?: FilterBarStat[];
  /** Trailing button, e.g. "Save view". */
  actions?: ReactNode;
  className?: string;
}

/**
 * The scope bar under the log tabs: funnel icon, "Scope", the filters, then
 * the scope's key numbers and an action.
 *
 *   <FilterBar stats={[{ label: 'Median', value: '5d 8h' }]} actions={<Button size="sm">Save view</Button>}>
 *     <Pill>All 1,050 cases</Pill>
 *   </FilterBar>
 */
export function FilterBar({ children, stats, actions, className }: FilterBarProps) {
  return (
    <div
      className={clsx(
        'flex flex-wrap items-center gap-x-[18px] gap-y-2.5 rounded-[10px] border border-line bg-surface-2 py-2 pl-3 pr-2',
        className,
      )}
    >
      <div className="flex min-w-0 flex-[1_1_320px] flex-wrap items-center gap-2">
        <Filter size={15} aria-hidden className="shrink-0 text-fg-secondary" />
        <span className="text-[13px] text-fg-secondary">Scope</span>
        {children}
      </div>
      {stats && stats.length > 0 && (
        <dl className="m-0 flex flex-wrap gap-x-5 gap-y-1 text-[13px]">
          {stats.map((s) => (
            <div key={s.label} className="flex gap-1.5">
              <dt className="text-fg-muted">{s.label}</dt>
              <dd className="m-0 font-mono font-medium tabular-nums">{s.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {actions}
    </div>
  );
}

/** The dashed "+ Add filter" chip. */
export function AddFilterButton({ onClick, children = '+ Add filter' }: { onClick?: () => void; children?: ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="h-[30px] rounded-full border border-dashed border-line-strong px-2.5 text-[13px] text-fg-secondary transition-colors hover:border-fg-faint hover:text-fg"
    >
      {children}
    </button>
  );
}
