import { type ReactNode } from 'react';
import clsx from 'clsx';

/**
 * Title row of a visualisation view (Process city, Happy path, BPMN model,
 * Replay, Performance map). Most of them sit under the log header, so the
 * title is an h2 by default; a standalone page passes as="h1". Description
 * on the left, controls on the right; they wrap on narrow screens.
 */
export function VizHeader({
  title,
  description,
  actions,
  className,
  as: Heading = 'h2',
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
  as?: 'h1' | 'h2';
}) {
  return (
    <header className={clsx('flex flex-wrap items-end justify-between gap-3', className)}>
      <div className="flex min-w-0 flex-col gap-1">
        <Heading
          className={clsx(
            'font-semibold leading-tight tracking-[-0.02em] text-fg',
            Heading === 'h1' ? 'text-[24px]' : 'text-[20px]',
          )}
        >
          {title}
        </Heading>
        {description && <p className="text-[14px] text-fg-secondary">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </header>
  );
}

/** The map stage background: inset fill with a 20px dot grid. */
export const DOT_GRID_STYLE = {
  backgroundImage: 'radial-gradient(rgb(var(--c-s5)) 1px, transparent 1px)',
  backgroundSize: '20px 20px',
} as const;
