import { useEffect, useState, type RefObject } from 'react';
import clsx from 'clsx';

/**
 * Which sides of a sideways scroller have hidden content. Updates on scroll
 * and when the scroller or its content changes size.
 */
export function useScrollEdges(ref: RefObject<HTMLElement>): {
  left: boolean;
  right: boolean;
} {
  const [edges, setEdges] = useState({ left: false, right: false });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => {
      const max = el.scrollWidth - el.clientWidth;
      const left = el.scrollLeft > 1;
      const right = max - el.scrollLeft > 1;
      setEdges((e) => (e.left === left && e.right === right ? e : { left, right }));
    };
    update();
    el.addEventListener('scroll', update, { passive: true });
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(update) : null;
    ro?.observe(el);
    if (el.firstElementChild) ro?.observe(el.firstElementChild);
    return () => {
      el.removeEventListener('scroll', update);
      ro?.disconnect();
    };
  }, [ref]);
  return edges;
}

/**
 * Soft fades over the edges of a sideways scroller that has more content
 * that way, so a cut-off table or tab row reads as "scroll for more".
 * Put it inside a `relative` box next to the scroller. `tone` is the colour
 * behind the scroller: `card` (white) or `page` (the page ground).
 */
export function ScrollFade({
  left,
  right,
  tone = 'card',
  className,
}: {
  left: boolean;
  right: boolean;
  tone?: 'card' | 'page';
  className?: string;
}) {
  const from = tone === 'page' ? 'from-surface-0' : 'from-surface-2';
  return (
    <>
      <span
        aria-hidden
        className={clsx(
          'pointer-events-none absolute inset-y-0 left-0 z-[2] w-8 bg-gradient-to-r to-transparent transition-opacity',
          from,
          left ? 'opacity-100' : 'opacity-0',
          className,
        )}
      />
      <span
        aria-hidden
        className={clsx(
          'pointer-events-none absolute inset-y-0 right-0 z-[2] w-10 bg-gradient-to-l to-transparent transition-opacity',
          from,
          right ? 'opacity-100' : 'opacity-0',
          className,
        )}
      />
    </>
  );
}
