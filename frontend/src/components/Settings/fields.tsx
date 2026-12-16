import { cloneElement, isValidElement, type ReactElement, type ReactNode } from 'react';
import { useAuthStore } from '@/store';

/**
 * Lock text for changes to your own account (profile, password, two-step
 * sign-in, API keys). Viewers may make these, so useWriteLock doesn't fit.
 * The public demo refuses them because every visitor shares one account.
 */
export const useSelfServiceLock = (): string | null =>
  useAuthStore((s) => (s.demoMode ? 'Off in the demo. Self-host FlowMiner to try this with your own data.' : null));

/**
 * A form row: label, the control, then help text or an error. The control
 * gets the id, aria-describedby and aria-invalid.
 */
export function Field({
  id,
  label,
  help,
  error,
  children,
  className,
}: {
  id: string;
  label: ReactNode;
  help?: ReactNode;
  error?: string | null;
  children: ReactElement<Record<string, unknown>>;
  className?: string;
}) {
  const describedBy = error ? `${id}-error` : help ? `${id}-help` : undefined;
  const control = isValidElement(children)
    ? cloneElement(children, {
        id,
        'aria-describedby': describedBy,
        'aria-invalid': error ? true : undefined,
      })
    : children;
  return (
    <div className={className}>
      <label htmlFor={id} className="block text-[13px] font-medium text-fg-secondary">
        {label}
      </label>
      <div className="mt-1.5">{control}</div>
      {error ? (
        <p id={`${id}-error`} className="mt-1.5 text-[12px] text-danger">
          {error}
        </p>
      ) : help ? (
        <p id={`${id}-help`} className="mt-1.5 text-[12px] text-fg-muted">
          {help}
        </p>
      ) : null}
    </div>
  );
}

/** The row of buttons at the foot of a settings card. */
export function CardActions({ children, note }: { children: ReactNode; note?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-end gap-3 border-t border-line-divider bg-surface-1 px-5 py-3">
      {note && <p className="mr-auto text-[12px] text-fg-muted">{note}</p>}
      {children}
    </div>
  );
}

/** Label and value row for read-only facts. */
export function FactRow({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 py-2.5">
      <dt className="text-[13px] text-fg-muted">{label}</dt>
      <dd className="m-0 text-[13px] text-fg">{children}</dd>
    </div>
  );
}
