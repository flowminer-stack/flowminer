import { type ReactNode } from 'react';
import clsx from 'clsx';

const clamp = (v: number) => Math.max(0, Math.min(1, v));
const pct = (v: number) => `${(clamp(v) * 100).toFixed(1)}%`;

export interface StatBarProps {
  /** Filled share, 0 to 1. */
  value: number;
  /** Optional target, 0 to 1, drawn as a thin tick. */
  target?: number;
  /** Fill colour. Accent by default; ink for a neutral measure. */
  tone?: 'accent' | 'ink';
}

/** 6px meter: tinted track, accent fill, optional target tick. Decorative. */
export function StatBar({ value, target, tone = 'accent' }: StatBarProps) {
  return (
    <div aria-hidden className="relative h-1.5 rounded-full bg-tint">
      <div
        className={clsx('h-1.5 rounded-full', tone === 'accent' ? 'bg-accent' : 'bg-ink')}
        style={{ width: pct(value) }}
      />
      {target !== undefined && (
        <div className="absolute -top-[3px] h-3 w-0.5 bg-fg-faint" style={{ left: pct(target) }} />
      )}
    </div>
  );
}

export interface StatRangeProps {
  /** Where the marker sits on the range, 0 to 1. */
  position: number;
  /** Where the range line starts and ends, 0 to 1. Defaults to the full width. */
  from?: number;
  to?: number;
}

/** A thin range line with a round marker, e.g. "this log vs fastest and slowest". */
export function StatRange({ position, from = 0, to = 1 }: StatRangeProps) {
  return (
    <div aria-hidden className="relative h-1.5 rounded-full bg-tint">
      <div className="absolute top-0.5 h-0.5 bg-line-strong" style={{ left: pct(from), right: pct(1 - to) }} />
      <div
        className="absolute -top-[3px] -ml-1.5 h-3 w-3 rounded-full border-2 border-surface-2 bg-ink"
        style={{ left: pct(position) }}
      />
    </div>
  );
}

export interface StatCardProps {
  label: ReactNode;
  value: ReactNode;
  /** Small text after the value: "/ 100", "cases". */
  unit?: ReactNode;
  /** Pill on the right of the label row. */
  pill?: ReactNode;
  /** Colour the value with the accent (a figure that is bad). */
  emphasis?: boolean;
  /** Meter under the value: <StatBar /> or <StatRange />. */
  meter?: ReactNode;
  /** 12px muted line at the bottom. */
  footnote?: ReactNode;
  className?: string;
}

/**
 * Headline number card from the Overview.
 *
 *   <StatCard label="Health score" value="41" unit="/ 100" pill={<Pill tone="accent">Poor</Pill>}
 *     meter={<StatBar value={0.41} target={0.75} />} footnote="Target 75+." />
 */
export function StatCard({ label, value, unit, pill, emphasis = false, meter, footnote, className }: StatCardProps) {
  return (
    <div className={clsx('flex min-w-0 flex-col gap-2.5 rounded-xl border border-line bg-surface-2 px-5 py-[18px]', className)}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] text-fg-secondary">{label}</span>
        {pill}
      </div>
      <div className="flex items-baseline gap-1.5">
        <span
          className={clsx(
            'text-[34px] font-semibold leading-none tracking-[-0.03em] tabular-nums',
            emphasis ? 'text-accent-strong' : 'text-fg',
          )}
        >
          {value}
        </span>
        {unit && <span className="text-[14px] text-fg-muted">{unit}</span>}
      </div>
      {meter}
      {footnote && <div className="text-[12px] leading-[1.45] text-fg-muted">{footnote}</div>}
    </div>
  );
}
