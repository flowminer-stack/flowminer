import { type HTMLAttributes, type ReactNode } from 'react';
import clsx from 'clsx';

export type PillTone = 'neutral' | 'accent' | 'critical' | 'success' | 'info' | 'warning';

const TONE: Record<PillTone, string> = {
  neutral: 'bg-tint text-fg-secondary',
  accent: 'bg-accent-soft text-accent-strong',
  // Solid. The design draws white on #D9480F; the strong shade keeps small
  // white text at 4.5:1 or better.
  critical: 'bg-accent-strong text-white dark:bg-accent dark:text-surface-0',
  success: 'bg-success/10 text-success dark:bg-success/15',
  info: 'bg-info/10 text-info dark:bg-info/15',
  warning: 'bg-warning/10 text-warning dark:bg-warning/15',
};

export interface PillProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: PillTone;
  /**
   * `pill` is the round status label ("Poor", "No trend yet").
   * `tag` is the small square-cornered severity label ("Critical", "SLA").
   * `count` is the tiny number badge on a tab.
   */
  shape?: 'pill' | 'tag' | 'count';
  /** Leading dot in the current text colour. */
  dot?: boolean;
  children: ReactNode;
}

const SHAPE = {
  pill: 'rounded-full px-2 py-0.5 text-[12px] font-medium',
  tag: 'rounded-[5px] px-1.5 py-px text-[11px] font-semibold',
  count: 'rounded-full px-1.5 text-[11px] font-semibold leading-[18px] font-mono',
};

/**
 * Status label. Use `neutral` for facts, `accent` for something worth a
 * look, `critical` (solid) for the one thing that needs action now.
 *
 *   <Pill tone="accent">Poor</Pill>  <Pill tone="critical" shape="tag">Critical</Pill>
 */
export function Pill({ tone = 'neutral', shape = 'pill', dot = false, className, children, ...rest }: PillProps) {
  return (
    <span
      className={clsx('inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap', SHAPE[shape], TONE[tone], className)}
      {...rest}
    >
      {dot && <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-current" />}
      {children}
    </span>
  );
}

/** Pill is also exported as Badge, the name older code uses. */
export const Badge = Pill;

export type DotTone = 'accent' | 'neutral' | 'success' | 'info' | 'warning' | 'ink';
const DOT: Record<DotTone, string> = {
  accent: 'bg-accent',
  neutral: 'bg-fg-faint',
  success: 'bg-success',
  info: 'bg-info',
  warning: 'bg-warning',
  ink: 'bg-ink',
};

/** The 7px status dot used in log lists and health cells. Decorative. */
export function Dot({ tone = 'accent', className }: { tone?: DotTone; className?: string }) {
  return <span aria-hidden className={clsx('inline-block h-[7px] w-[7px] shrink-0 rounded-full', DOT[tone], className)} />;
}
