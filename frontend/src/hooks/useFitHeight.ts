import { useLayoutEffect, useState, type RefObject } from 'react';

/** Fewest and most pixels a canvas gets. */
export const FIT_MIN = 360;
export const FIT_MAX = 760;
const GAP = 12;

/**
 * The height that lets an element end at the bottom of the window when the
 * page is scrolled to the top: the window height minus the element's own
 * top on the page, between FIT_MIN and FIT_MAX. A process map sized this
 * way shows its controls (Fit to screen, Minimap, Export) on load, and the
 * page above it stays in view to scroll on. The page still scrolls as one
 * document (docs/design/redesign-foundation.md).
 *
 * Returns null until measured, so callers keep their CSS fallback.
 */
export function useFitHeight(ref: RefObject<HTMLElement | null>, deps: unknown[] = []): number | null {
  const [height, setHeight] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof window === 'undefined') return;
    let frame = 0;
    const measure = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const node = ref.current;
        if (!node) return;
        const top = node.getBoundingClientRect().top + window.scrollY;
        const next = Math.round(Math.min(FIT_MAX, Math.max(FIT_MIN, window.innerHeight - top - GAP)));
        setHeight((prev) => (prev === next ? prev : next));
      });
    };
    measure();
    window.addEventListener('resize', measure);
    // Notices and toolbars above the canvas come and go; the canvas's own
    // height does not change its top, so this can't loop.
    const main = document.getElementById('main');
    const ro = typeof ResizeObserver !== 'undefined' && main ? new ResizeObserver(measure) : null;
    if (ro && main) ro.observe(main);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('resize', measure);
      ro?.disconnect();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return height;
}
