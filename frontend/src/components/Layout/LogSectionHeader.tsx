import { type ReactNode } from 'react';
import clsx from 'clsx';
import { useDocumentTitle } from '@/components/ui/documentTitle';
import { useActiveContextStore } from './useActiveContext';

export interface LogSectionHeaderProps {
  eventLogId: string;
  title: string;
  /** Technical name, shown small under the title ("Also known as ..."). */
  term?: string;
  subtitle?: ReactNode;
  /** Controls on the right. */
  actions?: ReactNode;
  className?: string;
}

/**
 * The title row of a page inside the log frame. The frame above it already
 * shows the breadcrumb, the log name (the h1) and the tabs, so this is an h2
 * with no breadcrumb of its own. It also names the browser tab, as
 * "title · log · FlowMiner".
 */
export function LogSectionHeader({ eventLogId, title, term, subtitle, actions, className }: LogSectionHeaderProps) {
  const logName = useActiveContextStore((s) => (s.log?.id === eventLogId ? s.log.name : null));
  useDocumentTitle([title, logName], 2);
  return (
    <header className={clsx('flex flex-wrap items-end justify-between gap-x-4 gap-y-3', className)}>
      <div className="flex min-w-0 flex-[1_1_320px] flex-col gap-1.5">
        <h2 className="m-0 text-[24px] font-semibold leading-tight tracking-[-0.02em] text-fg">{title}</h2>
        {term && <p className="m-0 text-[12px] text-fg-muted">Also known as {term}</p>}
        {subtitle && <p className="m-0 text-[14px] text-fg-secondary">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2.5">{actions}</div>}
    </header>
  );
}
