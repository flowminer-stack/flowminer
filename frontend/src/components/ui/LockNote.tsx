import { useId, type MouseEvent, type ReactNode } from 'react';
import { Lock } from 'lucide-react';
import clsx from 'clsx';
import { useUIStore } from '@/store/uiStore';

/**
 * What Button's `lockReason` does, for a control that isn't a Button (a raw
 * <button>, a menu item, a card). Spread `props` on the control and render
 * `description` inside it. While `reason` is set the control stays
 * focusable, is announced as dimmed with the reason as its description, and
 * a click shows the reason instead of running the control's onClick.
 *
 *   const locked = useLockProps(lock);
 *   <button {...locked.props} onClick={save}>Save{locked.description}</button>
 */
export function useLockProps(reason: string | null | undefined): {
  props: {
    'aria-disabled'?: true;
    'aria-describedby'?: string;
    title?: string;
    onClickCapture?: (e: MouseEvent) => void;
  };
  description: ReactNode;
} {
  const id = useId();
  const addNotification = useUIStore((s) => s.addNotification);
  if (!reason) return { props: {}, description: null };
  return {
    props: {
      'aria-disabled': true,
      'aria-describedby': id,
      title: reason,
      onClickCapture: (e) => {
        e.preventDefault();
        e.stopPropagation();
        addNotification({ type: 'info', title: reason });
      },
    },
    description: (
      <span id={id} hidden>
        {reason}
      </span>
    ),
  };
}

/**
 * The reason a group of actions is off, as visible text next to them, so
 * touch and keyboard users see it without hovering. Pair it with
 * `lockReason` on the Buttons it explains. Renders nothing when `reason` is
 * empty.
 *
 *   const lock = useWriteLock();
 *   <Button lockReason={lock}>Track as initiative</Button>
 *   <LockNote reason={lock} />
 */
export function LockNote({
  reason,
  className,
  id,
}: {
  reason: string | null | undefined;
  className?: string;
  id?: string;
}) {
  if (!reason) return null;
  return (
    <p id={id} className={clsx('m-0 flex items-start gap-1.5 text-[12px] leading-snug text-fg-muted', className)}>
      <Lock size={12} aria-hidden className="mt-[2px] shrink-0" />
      <span>{reason}</span>
    </p>
  );
}
