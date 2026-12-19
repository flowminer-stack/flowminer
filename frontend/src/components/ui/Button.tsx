import { forwardRef, useId, type ButtonHTMLAttributes, type MouseEvent, type ReactNode } from 'react';
import { Link, type LinkProps } from 'react-router-dom';
import clsx from 'clsx';
import { useUIStore } from '@/store/uiStore';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md' | 'lg';

// Heights from the redesign: 38px for page actions (primary, "New project"),
// 36px for log header actions, 32px for buttons inside cards and toolbars.
const SIZE: Record<ButtonSize, string> = {
  sm: 'h-8 px-3 text-[13px] gap-1.5 rounded-lg',
  md: 'h-9 px-3.5 text-[13px] gap-2 rounded-lg',
  lg: 'h-[38px] px-3.5 text-[14px] gap-2 rounded-[9px]',
};
const ICON_SIZE: Record<ButtonSize, string> = {
  sm: 'h-8 w-8 rounded-lg',
  md: 'h-9 w-9 rounded-lg',
  lg: 'h-[38px] w-[38px] rounded-[9px]',
};

const VARIANT: Record<ButtonVariant, string> = {
  primary: 'bg-ink text-ink-fg font-medium hover:bg-ink/85 disabled:hover:bg-ink aria-disabled:hover:bg-ink',
  secondary:
    'border border-line-strong bg-surface-2 text-fg hover:bg-surface-3 disabled:hover:bg-surface-2 aria-disabled:hover:bg-surface-2',
  ghost:
    'text-fg-secondary hover:bg-tint hover:text-fg disabled:hover:bg-transparent disabled:hover:text-fg-secondary aria-disabled:hover:bg-transparent aria-disabled:hover:text-fg-secondary',
  // Destructive confirm (Delete, Revoke). Soft fill so it doesn't compete
  // with the one ink primary on the page.
  danger: 'bg-danger/10 font-medium text-danger hover:bg-danger/15 disabled:hover:bg-danger/10 aria-disabled:hover:bg-danger/10',
};

/** Class names for a button look, for elements that are not a <button>. */
export function buttonClasses({
  variant = 'secondary',
  size = 'md',
  iconOnly = false,
  className,
}: {
  variant?: ButtonVariant;
  size?: ButtonSize;
  iconOnly?: boolean;
  className?: string;
} = {}) {
  return clsx(
    'inline-flex shrink-0 items-center justify-center whitespace-nowrap transition-colors duration-100',
    // A disabled or locked button keeps pointer events so its title shows on
    // hover and a tap can explain why it is off. A disabled link drops them
    // so a click can't navigate.
    'disabled:cursor-not-allowed disabled:opacity-40 aria-disabled:cursor-not-allowed aria-disabled:opacity-40',
    '[&[aria-disabled=true]:not(button)]:pointer-events-none',
    iconOnly ? ICON_SIZE[size] : SIZE[size],
    VARIANT[variant],
    className,
  );
}

interface CommonProps {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Leading icon, drawn at 15px. Hidden from screen readers. */
  icon?: ReactNode;
  /** Square button with only the icon. Needs an aria-label. */
  iconOnly?: boolean;
}

interface LockProps {
  /**
   * Why the action is off for this user, usually from useWriteLock(). The
   * button stays focusable (aria-disabled, not disabled), screen readers read
   * the reason as its description, a hover shows it as the title, and a
   * click or tap shows it as a notice instead of running onClick.
   */
  lockReason?: string | null;
}

export type ButtonProps = CommonProps & LockProps & ButtonHTMLAttributes<HTMLButtonElement>;

/**
 * The redesign's button. `primary` is near-black ink (one per view),
 * `secondary` is white with a border, `ghost` has no border, `danger` is the
 * soft red for destructive confirms.
 *
 *   <Button variant="primary" size="lg" icon={<Plus size={15} />}>New project</Button>
 */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = 'secondary',
    size = 'md',
    icon,
    iconOnly = false,
    className,
    children,
    type = 'button',
    lockReason,
    onClick,
    disabled,
    title,
    ...rest
  },
  ref,
) {
  if (import.meta.env.DEV && iconOnly && !rest['aria-label']) {
    console.warn('[Button] iconOnly buttons need an aria-label.');
  }
  const lockId = useId();
  const locked = !!lockReason;
  const addNotification = useUIStore((s) => s.addNotification);
  const onLockedClick = (e: MouseEvent<HTMLButtonElement>) => {
    // Also stops a submit button from sending its form.
    e.preventDefault();
    e.stopPropagation();
    addNotification({ type: 'info', title: lockReason as string });
  };
  const describedBy = locked ? clsx(rest['aria-describedby'], lockId) : rest['aria-describedby'];
  return (
    <button
      ref={ref}
      type={type}
      className={buttonClasses({ variant, size, iconOnly, className })}
      {...rest}
      disabled={locked ? undefined : disabled}
      aria-disabled={locked ? true : rest['aria-disabled']}
      aria-describedby={describedBy || undefined}
      title={locked ? (lockReason as string) : title}
      onClick={locked ? onLockedClick : onClick}
    >
      {icon && (
        <span aria-hidden className="flex shrink-0 items-center">
          {icon}
        </span>
      )}
      {!iconOnly && children}
      {locked && (
        // Hidden from view and from the button's name, but still read as its
        // description because aria-describedby points at it.
        <span id={lockId} hidden>
          {lockReason}
        </span>
      )}
    </button>
  );
});

export type ButtonLinkProps = CommonProps & LinkProps;

/** A router link that looks like a Button. */
export function ButtonLink({
  variant = 'secondary',
  size = 'md',
  icon,
  iconOnly = false,
  className,
  children,
  ...rest
}: ButtonLinkProps) {
  return (
    <Link className={buttonClasses({ variant, size, iconOnly, className })} {...rest}>
      {icon && (
        <span aria-hidden className="flex shrink-0 items-center">
          {icon}
        </span>
      )}
      {!iconOnly && children}
    </Link>
  );
}
