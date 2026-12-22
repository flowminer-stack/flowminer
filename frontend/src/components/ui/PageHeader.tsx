import { type ReactNode } from 'react';
import clsx from 'clsx';
import { Breadcrumb, type Crumb } from './Breadcrumb';
import { usePageHeader } from './usePageHeader';
import { useDocumentTitle } from './documentTitle';

export interface PageHeaderProps {
  title: ReactNode;
  /** 14px line under the title. Put numbers in <span className="font-mono">. */
  subtitle?: ReactNode;
  /** Buttons on the right. At most one primary. */
  actions?: ReactNode;
  /** Parents of this page. */
  breadcrumb?: Crumb[];
  /**
   * `page` is a top-level page (28px title: Overview, Projects).
   * `sub` is a page inside a project or log, such as one analysis (24px title).
   */
  level?: 'page' | 'sub';
  /**
   * The browser tab title for this page. Defaults to `title` when it is
   * plain text, followed by the nearest breadcrumb (the project, say).
   */
  documentTitle?: string;
  className?: string;
}

/**
 * The h1 row at the top of a page: optional breadcrumb, title, subtitle,
 * and actions aligned to the bottom on the right.
 *
 *   <PageHeader title="Projects" subtitle="5 projects" actions={<Button variant="primary" size="lg">New project</Button>} />
 */
export function PageHeader({ title, subtitle, actions, breadcrumb, level = 'page', documentTitle, className }: PageHeaderProps) {
  usePageHeader();
  const parent = breadcrumb?.length ? breadcrumb[breadcrumb.length - 1].label : null;
  useDocumentTitle([documentTitle ?? (typeof title === 'string' ? title : null), parent]);
  return (
    <header className={clsx('flex flex-wrap items-end justify-between gap-4', className)}>
      <div className="flex min-w-0 flex-col gap-1.5">
        {breadcrumb && <Breadcrumb items={breadcrumb} />}
        <h1
          className={clsx(
            'm-0 font-semibold text-fg',
            level === 'page' ? 'text-[28px] leading-[1.15] tracking-[-0.025em]' : 'text-[24px] leading-tight tracking-[-0.02em]',
          )}
        >
          {title}
        </h1>
        {subtitle && <p className="m-0 text-[14px] text-fg-secondary">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </header>
  );
}
