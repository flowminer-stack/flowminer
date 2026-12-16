import { type ReactNode } from 'react';
import { type LucideIcon } from 'lucide-react';
import clsx from 'clsx';

export interface EmptyStateProps {
  title: ReactNode;
  description?: ReactNode;
  icon?: LucideIcon;
  /** One or two buttons. */
  action?: ReactNode;
  /** `card` draws its own bordered box; `inline` sits inside an existing card. */
  variant?: 'card' | 'inline';
  className?: string;
}

/**
 * What a section shows when it has nothing yet. Say what is missing and
 * what to do about it.
 *
 *   <EmptyState title="No sources yet" description="Connect a system or upload a file."
 *     action={<Button variant="primary">Add data</Button>} />
 */
export function EmptyState({ title, description, icon: Icon, action, variant = 'card', className }: EmptyStateProps) {
  return (
    <div
      className={clsx(
        'flex flex-col items-center px-6 text-center',
        variant === 'card' ? 'rounded-xl border border-dashed border-line-strong bg-surface-2 py-12' : 'py-8',
        className,
      )}
    >
      {Icon && (
        <div className="mb-3 flex h-10 w-10 items-center justify-center rounded-[10px] bg-tint text-fg-secondary">
          <Icon size={18} aria-hidden />
        </div>
      )}
      <p className="text-[15px] font-semibold text-fg">{title}</p>
      {description && <div className="mt-1 max-w-md text-[13px] leading-relaxed text-fg-secondary">{description}</div>}
      {action && <div className="mt-4 flex flex-wrap justify-center gap-2">{action}</div>}
    </div>
  );
}
