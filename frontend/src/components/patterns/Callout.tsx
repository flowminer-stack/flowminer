import { type ReactNode } from 'react';
import clsx from 'clsx';

/**
 * The one-line banner the artboards use for a caveat or a locked state
 * ("This is a sanity check, not compliance", "7 analyses are locked").
 * Text on the left, one small button on the right.
 */
export function Callout({
  tone = 'info',
  icon,
  action,
  children,
  className,
}: {
  tone?: 'info' | 'warning';
  icon?: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div
      role="note"
      className={clsx(
        'flex flex-wrap items-center gap-x-4 gap-y-2.5 rounded-[10px] border px-4 py-3',
        tone === 'info' ? 'border-info/30 bg-info/5 text-info' : 'border-warning-line bg-warning-soft text-warning-strong',
        className,
      )}
    >
      {icon && (
        <span aria-hidden className="flex shrink-0">
          {icon}
        </span>
      )}
      <div className="flex-[1_1_420px] text-[13px] leading-normal">{children}</div>
      {action}
    </div>
  );
}

/** The small white button that sits inside a Callout. */
export function calloutButtonClass(tone: 'info' | 'warning' = 'info'): string {
  return clsx(
    'inline-flex h-[30px] shrink-0 items-center rounded-[7px] border bg-surface-2 px-3 text-[12px] font-medium transition-colors hover:bg-surface-3',
    tone === 'info' ? 'border-info/30 text-info' : 'border-warning-line text-warning-strong',
  );
}
