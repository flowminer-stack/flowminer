import { useEffect, useRef, type ReactNode, type RefObject } from 'react';
import { Link } from 'react-router-dom';
import clsx from 'clsx';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { ScrollFade, useScrollEdges } from './ScrollFade';

export interface SectionTab {
  /** Stable key, also what `active` matches. */
  id: string;
  label: ReactNode;
  to: string;
  /** Small count or pill after the label. */
  badge?: ReactNode;
  icon?: ReactNode;
  /** Push this tab (and any after it) to the right edge. Underline variant only. */
  alignEnd?: boolean;
}

export interface SectionTabsProps {
  tabs: SectionTab[];
  /** id of the current tab. */
  active: string | null;
  /** Accessible name of the nav, e.g. "Log views". */
  label: string;
  /**
   * `underline`: the log tab bar (14px, 2px ink underline on the current tab).
   * `pills`: the sub-view row inside a tab (Bottlenecks / Rework / Root cause).
   */
  variant?: 'underline' | 'pills';
  className?: string;
}

/**
 * Navigation between sibling views. Each tab is a link; the current one
 * gets aria-current="page".
 *
 *   <SectionTabs label="Case views" variant="pills" active="all"
 *     tabs={[{ id: 'all', label: 'All cases', to: '?tab=cases' }, { id: 'risk', label: 'At risk', to: `/cases-at-risk/${id}` }]} />
 */
export function SectionTabs(props: SectionTabsProps) {
  return props.variant === 'pills' ? <PillTabs {...props} /> : <UnderlineTabs {...props} />;
}

function PillTabs({ tabs, active, label, className }: SectionTabsProps) {
  return (
    <nav aria-label={label} className={clsx('flex flex-wrap gap-1.5', className)}>
      {tabs.map((t) => {
        const current = t.id === active;
        return (
          <Link
            key={t.id}
            to={t.to}
            aria-current={current ? 'page' : undefined}
            className={clsx(
              'inline-flex h-8 items-center gap-1.5 whitespace-nowrap rounded-full px-3 text-[13px] transition-colors',
              current
                ? 'bg-ink font-medium text-ink-fg'
                : 'border border-line-strong bg-surface-2 text-fg-secondary hover:text-fg',
            )}
          >
            {t.icon}
            {t.label}
            {t.badge}
          </Link>
        );
      })}
    </nav>
  );
}

/**
 * The log tab bar. On a narrow screen it scrolls sideways: a fade and a
 * chevron on the cut-off side say there are more tabs (tap the chevron to
 * scroll), and the current tab is scrolled into view. Keyboard users reach
 * every tab with Tab, so the chevrons stay out of the tab order.
 */
function UnderlineTabs({ tabs, active, label, className }: SectionTabsProps) {
  const scroller = useRef<HTMLElement>(null);
  const edges = useScrollEdges(scroller);
  useEffect(() => {
    const nav = scroller.current;
    const cur = nav?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!nav || !cur) return;
    const left = cur.offsetLeft - nav.offsetLeft;
    if (left < nav.scrollLeft || left + cur.offsetWidth > nav.scrollLeft + nav.clientWidth) {
      nav.scrollLeft = left - 16;
    }
  }, [active]);
  return (
    <div className="relative">
      <nav
        ref={scroller}
        aria-label={label}
        // The baseline is an inset shadow, not a border, so the 2px underline of
        // the current tab can sit on it without overflowing the scroll area.
        className={clsx(
          'no-scrollbar flex items-end gap-1 overflow-x-auto shadow-[inset_0_-1px_0_rgb(var(--c-line))]',
          className,
        )}
      >
        {tabs.map((t) => {
          const current = t.id === active;
          return (
            <Link
              key={t.id}
              to={t.to}
              aria-current={current ? 'page' : undefined}
              className={clsx(
                'flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2.5 transition-colors',
                t.alignEnd ? 'ml-auto text-[13px]' : 'text-[14px]',
                current ? 'border-ink font-medium text-fg' : 'border-transparent text-fg-secondary hover:text-fg',
              )}
            >
              {t.icon && (
                <span aria-hidden className="flex">
                  {t.icon}
                </span>
              )}
              {t.label}
              {t.badge}
            </Link>
          );
        })}
      </nav>
      <ScrollFade left={edges.left} right={edges.right} tone="page" className="bottom-px" />
      {edges.left && <MoreTabsChevron side="left" scroller={scroller} />}
      {edges.right && <MoreTabsChevron side="right" scroller={scroller} />}
    </div>
  );
}

function MoreTabsChevron({ side, scroller }: { side: 'left' | 'right'; scroller: RefObject<HTMLElement> }) {
  const Icon = side === 'left' ? ChevronLeft : ChevronRight;
  return (
    <button
      type="button"
      tabIndex={-1}
      aria-hidden
      onClick={() => {
        const nav = scroller.current;
        if (nav) nav.scrollBy({ left: (side === 'left' ? -1 : 1) * nav.clientWidth * 0.7, behavior: 'smooth' });
      }}
      className={clsx(
        'absolute bottom-px top-0 z-[3] flex w-8 items-center text-fg-secondary hover:text-fg',
        side === 'left' ? 'left-0 justify-start' : 'right-0 justify-end',
      )}
    >
      <span className="flex h-6 w-6 items-center justify-center rounded-full border border-line bg-surface-0 shadow-sm">
        <Icon size={14} />
      </span>
    </button>
  );
}
