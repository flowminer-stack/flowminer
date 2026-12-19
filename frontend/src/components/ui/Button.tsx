import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { Link, type LinkProps } from 'react-router-dom';
import clsx from 'clsx';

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
  primary: 'bg-ink text-ink-fg font-medium hover:bg-ink/85 disabled:hover:bg-ink',
  secondary: 'border border-line-strong bg-surface-2 text-fg hover:bg-surface-3 disabled:hover:bg-surface-2',
  ghost: 'text-fg-secondary hover:bg-tint hover:text-fg disabled:hover:bg-transparent disabled:hover:text-fg-secondary',
  // Destructive confirm (Delete, Revoke). Soft fill so it doesn't compete
  // with the one ink primary on the page.
  danger: 'bg-danger/10 font-medium text-danger hover:bg-danger/15 disabled:hover:bg-danger/10',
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
    // A disabled button keeps pointer events so its title (the reason it is
    // off, see useWriteLock) shows on hover. A disabled link drops them so a
    // click can't navigate.
    'disabled:cursor-not-allowed disabled:opacity-40 aria-disabled:pointer-events-none aria-disabled:opacity-40',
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

export type ButtonProps = CommonProps & ButtonHTMLAttributes<HTMLButtonElement>;

/**
 * The redesign's button. `primary` is near-black ink (one per view),
 * `secondary` is white with a border, `ghost` has no border, `danger` is the
 * soft red for destructive confirms.
 *
 *   <Button variant="primary" size="lg" icon={<Plus size={15} />}>New project</Button>
 */
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'secondary', size = 'md', icon, iconOnly = false, className, children, type = 'button', ...rest },
  ref,
) {
  if (import.meta.env.DEV && iconOnly && !rest['aria-label']) {
    console.warn('[Button] iconOnly buttons need an aria-label.');
  }
  return (
    <button ref={ref} type={type} className={buttonClasses({ variant, size, iconOnly, className })} {...rest}>
      {icon && (
        <span aria-hidden className="flex shrink-0 items-center">
          {icon}
        </span>
      )}
      {!iconOnly && children}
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
