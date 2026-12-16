import { useEffect, useId, useRef, useState, type ReactNode } from 'react';
import clsx from 'clsx';
import { Button, type ButtonSize, type ButtonVariant } from '@/components/ui';

export interface MenuItem {
  key: string;
  label: ReactNode;
  /** Small muted line under the label. */
  hint?: ReactNode;
  icon?: ReactNode;
  onSelect: () => void;
  disabled?: boolean;
  danger?: boolean;
}

export interface MenuButtonProps {
  /** Button content. Leave out with `iconOnly`. */
  label?: ReactNode;
  /** Needed for an icon-only trigger. */
  ariaLabel?: string;
  icon?: ReactNode;
  iconOnly?: boolean;
  variant?: ButtonVariant;
  size?: ButtonSize;
  items: MenuItem[];
  /** A heading inside the menu, above the items. */
  heading?: ReactNode;
  align?: 'left' | 'right';
  className?: string;
}

/**
 * A button that opens a short list of actions. Closes on Escape, on a click
 * outside and after a choice.
 */
export function MenuButton({
  label,
  ariaLabel,
  icon,
  iconOnly = false,
  variant = 'secondary',
  size = 'lg',
  items,
  heading,
  align = 'right',
  className,
}: MenuButtonProps) {
  const [open, setOpen] = useState(false);
  // The menu is fixed to the viewport so a card's overflow or a table's
  // scroller can't clip it.
  const [pos, setPos] = useState<{ top: number; left?: number; right?: number } | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        trigger.current?.focus();
      }
    };
    const close = () => setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    window.addEventListener('resize', close);
    window.addEventListener('scroll', close, true);
    // Move focus to the first item so the keyboard can pick straight away.
    root.current?.querySelector<HTMLButtonElement>('[role="menuitem"]:not([disabled])')?.focus();
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('resize', close);
      window.removeEventListener('scroll', close, true);
    };
  }, [open]);

  const onMenuKey = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    const els = Array.from(root.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not([disabled])') ?? []);
    const i = els.indexOf(document.activeElement as HTMLButtonElement);
    const next = e.key === 'ArrowDown' ? (i + 1) % els.length : (i - 1 + els.length) % els.length;
    els[next]?.focus();
  };

  return (
    <div ref={root} className={clsx('relative', className)}>
      <Button
        ref={trigger}
        variant={variant}
        size={size}
        icon={icon}
        iconOnly={iconOnly}
        aria-label={ariaLabel}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={(e) => {
          e.stopPropagation();
          const r = trigger.current?.getBoundingClientRect();
          if (r) {
            setPos(
              align === 'right'
                ? { top: r.bottom + 6, right: Math.max(8, window.innerWidth - r.right) }
                : { top: r.bottom + 6, left: Math.max(8, r.left) },
            );
          }
          setOpen((o) => !o);
        }}
      >
        {label}
      </Button>
      {open && pos && (
        <div
          id={menuId}
          role="menu"
          onKeyDown={onMenuKey}
          style={pos}
          className="fixed z-50 min-w-[220px] max-w-[min(320px,calc(100vw-16px))] overflow-hidden rounded-[10px] border border-line bg-surface-2 py-1 shadow-popover"
        >
          {heading && <div className="px-3 pb-1 pt-2 text-[12px] font-medium text-fg-muted">{heading}</div>}
          {items.map((it) => (
            <button
              key={it.key}
              type="button"
              role="menuitem"
              disabled={it.disabled}
              onClick={(e) => {
                e.stopPropagation();
                setOpen(false);
                it.onSelect();
              }}
              className={clsx(
                'flex w-full items-start gap-2.5 px-3 py-2 text-left text-[13px] transition-colors focus:bg-surface-3 focus:outline-none disabled:opacity-40',
                it.danger ? 'text-accent-strong hover:bg-accent-soft' : 'text-fg hover:bg-surface-3',
              )}
            >
              {it.icon && (
                <span aria-hidden className="mt-0.5 flex shrink-0 text-fg-muted">
                  {it.icon}
                </span>
              )}
              <span className="flex min-w-0 flex-col gap-0.5">
                <span className="truncate">{it.label}</span>
                {it.hint && <span className="text-[12px] text-fg-muted">{it.hint}</span>}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
