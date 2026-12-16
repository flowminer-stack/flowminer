import { type HTMLAttributes, type ReactNode } from 'react';
import clsx from 'clsx';

export interface CardProps extends HTMLAttributes<HTMLElement> {
  /** Render as a <section> (default) or a plain <div>. */
  as?: 'section' | 'div' | 'article';
  /** Inner padding. `none` is for cards that hold a CardHeader and a table. */
  padding?: 'none' | 'sm' | 'md';
}

const PADDING = { none: '', sm: 'px-4 py-3', md: 'px-5 py-4' };

/**
 * White card with a 1px border and 12px radius. No shadow.
 *
 *   <Card padding="none"><CardHeader title="Event logs" /> ...</Card>
 */
export function Card({ as: Tag = 'section', padding = 'none', className, children, ...rest }: CardProps) {
  return (
    <Tag className={clsx('min-w-0 overflow-hidden rounded-xl border border-line bg-surface-2', PADDING[padding], className)} {...rest}>
      {children}
    </Tag>
  );
}

export interface CardHeaderProps {
  title: ReactNode;
  subtitle?: ReactNode;
  /** Right side: a link, a button or a count. */
  action?: ReactNode;
  /** id for the <h2>, so the card can use aria-labelledby. */
  id?: string;
  /** Draw the divider under the header. On by default. */
  divider?: boolean;
  className?: string;
}

/**
 * Card title row: 16px semibold h2, optional 12px subtitle, action on the
 * right, and a divider underneath.
 *
 *   <CardHeader title="Needs attention" subtitle="Worst first" action={<Link to="/inbox">All</Link>} />
 */
export function CardHeader({ title, subtitle, action, id, divider = true, className }: CardHeaderProps) {
  return (
    <div
      className={clsx(
        'flex flex-wrap items-center justify-between gap-2 px-5 py-4',
        divider && 'border-b border-line-divider',
        className,
      )}
    >
      <div className="flex min-w-0 flex-col gap-0.5">
        <h2 id={id} className="text-[16px] font-semibold leading-snug text-fg">
          {title}
        </h2>
        {subtitle && <span className="text-[12px] text-fg-muted">{subtitle}</span>}
      </div>
      {action && <div className="flex shrink-0 items-center gap-2 text-[13px] font-medium">{action}</div>}
    </div>
  );
}

/** Body padding that matches CardHeader. */
export function CardBody({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={clsx('px-5 py-4', className)}>{children}</div>;
}
