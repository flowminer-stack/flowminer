import { useEffect, type RefObject } from 'react';

const FOCUSABLE =
  'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Focus handling for overlays that don't use the shared Modal: moves focus
 * into `ref` when `active` turns true, keeps Tab inside it, and gives focus
 * back to the element that had it before. Pair it with useEscapeKey and put
 * role="dialog", aria-modal and a name on the container.
 *
 * Focus goes to the element marked `data-autofocus` if there is one, else to
 * the first focusable element. It never scrolls the page to get there.
 */
export function useDialogFocus(ref: RefObject<HTMLElement>, active: boolean = true): void {
  useEffect(() => {
    if (!active) return;
    const previous = document.activeElement as HTMLElement | null;

    const raf = requestAnimationFrame(() => {
      const root = ref.current;
      if (!root || root.contains(document.activeElement)) return;
      const target =
        root.querySelector<HTMLElement>('[data-autofocus]') ??
        root.querySelector<HTMLElement>(FOCUSABLE) ??
        root;
      if (target === root && !root.hasAttribute('tabindex')) root.tabIndex = -1;
      target.focus({ preventScroll: true });
    });

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key !== 'Tab') return;
      const root = ref.current;
      if (!root) return;
      const items = Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      const inside = root.contains(document.activeElement);
      if (e.shiftKey && (document.activeElement === first || !inside)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (document.activeElement === last || !inside)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown);

    return () => {
      cancelAnimationFrame(raf);
      document.removeEventListener('keydown', onKeyDown);
      if (previous && document.body.contains(previous)) previous.focus({ preventScroll: true });
    };
  }, [ref, active]);
}
