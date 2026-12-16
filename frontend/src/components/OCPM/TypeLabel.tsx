import clsx from 'clsx';
import { getTypeColor } from './shared';

/** An object type name with its colour dot. The text stays in the text colour. */
export function TypeLabel({
  types,
  type,
  className,
  maxWidth = 120,
}: {
  types: string[];
  type: string;
  className?: string;
  maxWidth?: number;
}) {
  return (
    <span className={clsx('inline-flex min-w-0 items-center gap-1.5', className)} title={type}>
      <span aria-hidden className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: getTypeColor(types, type) }} />
      <span className="truncate" style={{ maxWidth }}>
        {type}
      </span>
    </span>
  );
}
