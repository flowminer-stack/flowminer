import { useEffect, useRef, type ReactNode } from 'react';

/**
 * Text alternative for a Recharts chart. Recharts puts role="img" on every
 * pie sector and scatter point and gives none of them a name, so a screen
 * reader meets thousands of unnamed images. This wrapper names the chart as
 * one image with `label` (put the numbers in it), and hides the marks.
 *
 * Pass no `label` when the same numbers are already in text next to the chart.
 * The chart is then hidden from assistive technology.
 */
export default function ChartA11y({
  label,
  className,
  children,
}: {
  label?: string;
  className?: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const root = ref.current;
    if (!root) return;
    const hideMarks = () => {
      root.querySelectorAll('[role="img"]:not([aria-hidden])').forEach((el) => {
        if (el !== root) el.setAttribute('aria-hidden', 'true');
      });
      // Recharts makes the chart's <svg> a tab stop. Inside a hidden or
      // image-role wrapper that would be a focusable element nobody can name.
      root.querySelectorAll('[tabindex="0"]').forEach((el) => el.setAttribute('tabindex', '-1'));
    };
    hideMarks();
    // Recharts draws its marks after layout and again on every data change.
    const observer = new MutationObserver(hideMarks);
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  return label ? (
    <div ref={ref} role="img" aria-label={label} className={className}>
      {children}
    </div>
  ) : (
    <div ref={ref} aria-hidden="true" className={className}>
      {children}
    </div>
  );
}
