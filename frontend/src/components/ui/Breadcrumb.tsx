import { Fragment } from 'react';
import { Link } from 'react-router-dom';
import clsx from 'clsx';

export interface Crumb {
  label: string;
  /** Leave out for the current page. */
  to?: string;
  /** Draw in mono (file names). */
  mono?: boolean;
}

/**
 * 13px muted trail with "/" separators. The current page is usually the h1
 * under it, so the trail normally holds only the parents.
 *
 *   <Breadcrumb items={[{ label: 'Projects', to: '/projects' }, { label: project.name, to: `/projects/${id}` }]} />
 */
export function Breadcrumb({ items, className }: { items: Crumb[]; className?: string }) {
  if (items.length === 0) return null;
  return (
    <nav aria-label="Breadcrumb" className={clsx('min-w-0 text-[13px] text-fg-muted', className)}>
      <ol className="flex min-w-0 flex-wrap items-center gap-x-1.5">
        {items.map((c, i) => (
          <Fragment key={`${c.label}-${i}`}>
            {i > 0 && (
              <li aria-hidden className="select-none">
                /
              </li>
            )}
            <li className={clsx('min-w-0 truncate', c.mono && 'font-mono')}>
              {c.to ? (
                <Link to={c.to} className="py-1 text-fg-muted transition-colors hover:text-accent-strong touch:py-2.5">
                  {c.label}
                </Link>
              ) : (
                <span aria-current="page">{c.label}</span>
              )}
            </li>
          </Fragment>
        ))}
      </ol>
    </nav>
  );
}
