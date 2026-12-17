import clsx from 'clsx';
import { Select } from '@/components/ui';

/**
 * The small dropdown chip of the map-view toolbars ("Inductive miner ▾",
 * "3 ▾"): the ui Select at chip height (30px), so keyboard and screen
 * readers work as usual.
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
    <Select
      aria-label={label}
      title={title}
      value={value}
      onChange={(e) => onChange(e.target.value as T)}
      options={options}
      size="sm"
      className={clsx('shrink-0', className)}
      controlClassName="h-[30px] rounded-[7px] pl-2.5 font-medium hover:bg-surface-3"
    />
  );
}
