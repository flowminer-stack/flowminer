import { type ReactNode } from 'react';
import clsx from 'clsx';

export interface SegmentOption<T extends string> {
  value: T;
  label: ReactNode;
  /** Tooltip, and the accessible name when the label is an icon. */
  title?: string;
  disabled?: boolean;
}

export interface SegmentedControlProps<T extends string> {
  options: SegmentOption<T>[];
  value: T;
  onChange: (value: T) => void;
  /** Accessible name of the group, e.g. "SLA target". */
  label: string;
  /** Show the label as text inside the group, before the segments. */
  showLabel?: boolean;
  /**
   * `solid`: white group with a border, the active segment is ink (Overview).
   * `muted`: tinted group, the active segment is white (map toolbar, viz pages).
   */
  variant?: 'solid' | 'muted';
  size?: 'sm' | 'md';
  className?: string;
}

/**
 * A small set of mutually exclusive options. Each segment is a button with
 * aria-pressed, inside a labelled group.
 *
 *   <SegmentedControl label="SLA target" showLabel value={sla} onChange={setSla}
 *     options={[{ value: '7d', label: '7d' }, { value: '14d', label: '14d' }]} />
 */
export function SegmentedControl<T extends string>({
  options,
  value,
  onChange,
  label,
  showLabel = false,
  variant = 'solid',
  size = 'md',
  className,
}: SegmentedControlProps<T>) {
  return (
    <div
      role="group"
      aria-label={label}
      className={clsx(
        'inline-flex max-w-full items-center gap-0.5 overflow-x-auto rounded-[9px] p-[3px]',
        variant === 'solid' ? 'border border-line bg-surface-2' : 'bg-surface-4',
        className,
      )}
    >
      {showLabel && <span className="shrink-0 px-2 text-[12px] text-fg-muted">{label}</span>}
      {options.map((opt) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            aria-pressed={active}
            title={opt.title}
            aria-label={typeof opt.label === 'string' ? undefined : opt.title}
            disabled={opt.disabled}
            onClick={() => onChange(opt.value)}
            className={clsx(
              'inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-[7px] transition-colors duration-100 disabled:opacity-40',
              size === 'md' ? 'h-[30px] px-2.5 text-[13px]' : 'h-[26px] px-2 text-[12.5px]',
              active
                ? variant === 'solid'
                  ? 'bg-ink font-medium text-ink-fg'
                  : 'bg-surface-2 font-medium text-fg shadow-card'
                : 'text-fg-secondary hover:text-fg',
            )}
          >
            {opt.label}
          </button>
        );
      })}
    </div>
  );
}
