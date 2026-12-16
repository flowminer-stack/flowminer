import { ChevronDown } from 'lucide-react';
import clsx from 'clsx';

/**
 * The small dropdown chip of the map-view toolbars ("Inductive miner ▾",
 * "3 ▾"): a native select, so keyboard and screen readers work as usual,
 * drawn as a 30px bordered chip with a chevron.
 */
export default function ChipSelect<T extends string>({
  value,
  onChange,
  options,
  label,
  className,
  title,
}: {
  value: T;
  onChange: (v: T) => void;
  options: { value: T; label: string }[];
  /** Accessible name. */
  label: string;
  className?: string;
  title?: string;
}) {
  return (
    <span className={clsx('relative inline-flex shrink-0', className)}>
      <select
        aria-label={label}
        title={title}
        value={value}
        onChange={(e) => onChange(e.target.value as T)}
        className="h-[30px] cursor-pointer appearance-none rounded-[7px] border border-line-strong bg-surface-2 pl-2.5 pr-7 text-[13px] font-medium text-fg hover:bg-surface-3 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <ChevronDown size={13} aria-hidden className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-fg-muted" />
    </span>
  );
}
