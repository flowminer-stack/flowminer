import { useEffect, useId, useRef, type ReactNode, type RefObject } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import clsx from 'clsx';
import { Button } from './Button';

// Open overlays, newest last. Escape and the focus trap act only on the top
// one, so a confirm dialog over a modal closes alone.
const stack: symbol[] = [];

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Shared behaviour for Dialog and Drawer: Escape closes, Tab stays inside,
 * the first field (or [autofocus]) gets focus on open, the page behind
 * doesn't scroll, and focus goes back to the trigger on close.
 */
function useOverlay(open: boolean, onClose: () => void, panelRef: RefObject<HTMLElement>, bodyRef: RefObject<HTMLElement>) {
  // Latest onClose in a ref, so a parent re-render (every keystroke in a
  // controlled input) doesn't re-run the effect and steal focus.
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (!open) return;
    const token = Symbol('overlay');
    stack.push(token);
    const previous = document.activeElement as HTMLElement | null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';

    const onKey = (e: KeyboardEvent) => {
      if (stack[stack.length - 1] !== token) return;
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        onCloseRef.current();
        return;
      }
      const root = panelRef.current;
      if (e.key !== 'Tab' || !root) return;
      const items = Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => el.offsetParent !== null);
      if (items.length === 0) {
        e.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || !root.contains(active))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (active === last || !root.contains(active))) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKey, true);

    // Focus the first field, else the first control in the body.
    // preventScroll stops tall dialogs opening partway down.
    const raf = requestAnimationFrame(() => {
      const root = panelRef.current;
      if (!root || root.contains(document.activeElement)) return;
      const target =
        root.querySelector<HTMLElement>('[autofocus]') ??
        root.querySelector<HTMLElement>('input:not([disabled]):not([type="hidden"]), textarea:not([disabled]), select:not([disabled])') ??
        bodyRef.current?.querySelector<HTMLElement>(FOCUSABLE) ??
        // Nothing to act on yet (still loading): focus the panel, not Close,
        // so no focus ring sits on the Close button.
        root;
      target.focus({ preventScroll: true });
      if (bodyRef.current) bodyRef.current.scrollTop = 0;
    });

    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener('keydown', onKey, true);
      const i = stack.indexOf(token);
      if (i >= 0) stack.splice(i, 1);
      if (stack.length === 0) document.body.style.overflow = prevOverflow;
      if (previous && document.body.contains(previous)) previous.focus({ preventScroll: true });
    };
  }, [open, panelRef, bodyRef]);
}

interface OverlayProps {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  /** 13px line under the title. */
  description?: ReactNode;
  children: ReactNode;
  /** Buttons, right-aligned in a bar under the body. One primary at most. */
  footer?: ReactNode;
  /**
   * Keep the dialog open on a backdrop click. Use it for forms where a stray
   * click would throw away what was typed. Escape and Close still work.
   */
  disableBackdropClose?: boolean;
  /** Label for a dialog without a visible title. */
  'aria-label'?: string;
  className?: string;
  /** Class for the body. */
  bodyClassName?: string;
}

const DIALOG_SIZE = {
  sm: 'max-w-[400px]',
  md: 'max-w-[520px]',
  lg: 'max-w-[680px]',
  xl: 'max-w-[900px]',
};

export interface DialogProps extends OverlayProps {
  size?: keyof typeof DIALOG_SIZE;
}

function OverlayHeader({ titleId, descId, title, description, onClose }: {
  titleId: string;
  descId: string;
  title?: ReactNode;
  description?: ReactNode;
  onClose: () => void;
}) {
  return (
    <div className={clsx('flex shrink-0 items-start gap-3 px-5 pt-4', title || description ? 'pb-3' : 'pb-0')}>
      <div className="min-w-0 flex-1">
        {title && (
          <h2 id={titleId} className="m-0 text-[16px] font-semibold leading-snug tracking-[-0.01em] text-fg">
            {title}
          </h2>
        )}
        {description && (
          <p id={descId} className="m-0 mt-1 text-[13px] leading-relaxed text-fg-secondary">
            {description}
          </p>
        )}
      </div>
      <Button variant="ghost" size="sm" iconOnly aria-label="Close" onClick={onClose} className="-mr-1.5 -mt-1" icon={<X size={16} />} />
    </div>
  );
}

/**
 * Modal dialog. Escape and the Close button close it, Tab stays inside, and
 * focus returns to the trigger. Renders into document.body.
 *
 *   <Dialog open={open} onClose={close} title="Rename log"
 *     footer={<><Button onClick={close}>Cancel</Button><Button variant="primary">Save</Button></>}>
 *     <Input label="Name" ... />
 *   </Dialog>
 */
export function Dialog({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  size = 'md',
  disableBackdropClose = false,
  className,
  bodyClassName,
  'aria-label': ariaLabel,
}: DialogProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  useOverlay(open, onClose, panelRef, bodyRef);
  if (!open) return null;

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-end justify-center p-0 sm:items-center sm:p-4">
      <div
        className="absolute inset-0 animate-fade-in bg-black/40 dark:bg-black/60"
        onClick={disableBackdropClose ? undefined : onClose}
        aria-hidden="true"
      />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        aria-describedby={description ? descId : undefined}
        aria-label={title ? undefined : ariaLabel}
        tabIndex={-1}
        className={clsx(
          'relative flex max-h-[92vh] w-full animate-slide-up flex-col rounded-t-xl border border-line bg-surface-2 shadow-xl focus:outline-none sm:max-h-[85vh] sm:rounded-xl',
          DIALOG_SIZE[size],
          className,
        )}
      >
        <OverlayHeader titleId={titleId} descId={descId} title={title} description={description} onClose={onClose} />
        <div ref={bodyRef} data-overlay-body data-modal-body className={clsx('min-h-0 flex-1 overflow-y-auto px-5 pb-5 pt-1', bodyClassName)}>
          {children}
        </div>
        {footer && (
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-line-divider px-5 py-3.5">
            {footer}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}

const DRAWER_WIDTH = {
  sm: 'sm:w-[380px]',
  md: 'sm:w-[480px]',
  lg: 'sm:w-[640px]',
};

export interface DrawerProps extends OverlayProps {
  /** Width from 640px up. Under that the drawer is full width. */
  width?: keyof typeof DRAWER_WIDTH;
}

/**
 * Panel that slides in from the right, for detail that keeps the page in
 * view. Same keyboard and focus rules as Dialog.
 *
 *   <Drawer open={!!variant} onClose={close} title="Why this variant is slow">...</Drawer>
 */
export function Drawer({
  open,
  onClose,
  title,
  description,
  children,
  footer,
  width = 'md',
  disableBackdropClose = false,
  className,
  bodyClassName,
  'aria-label': ariaLabel,
}: DrawerProps) {
  const panelRef = useRef<HTMLElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const titleId = useId();
  const descId = useId();
  useOverlay(open, onClose, panelRef, bodyRef);
  if (!open) return null;

  return createPortal(
    <div className="fixed inset-0 z-[60] flex justify-end">
      <div
        className="absolute inset-0 animate-fade-in bg-black/30 dark:bg-black/55"
        onClick={disableBackdropClose ? undefined : onClose}
        aria-hidden="true"
      />
      <aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        aria-describedby={description ? descId : undefined}
        aria-label={title ? undefined : ariaLabel}
        tabIndex={-1}
        className={clsx(
          'relative flex h-full w-full max-w-full animate-slide-in-right flex-col border-l border-line bg-surface-2 shadow-xl focus:outline-none',
          DRAWER_WIDTH[width],
          className,
        )}
      >
        <OverlayHeader titleId={titleId} descId={descId} title={title} description={description} onClose={onClose} />
        <div ref={bodyRef} data-overlay-body className={clsx('min-h-0 flex-1 overflow-y-auto border-t border-line-divider px-5 py-4', bodyClassName)}>
          {children}
        </div>
        {footer && (
          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-line-divider px-5 py-3.5">
            {footer}
          </div>
        )}
      </aside>
    </div>,
    document.body,
  );
}
