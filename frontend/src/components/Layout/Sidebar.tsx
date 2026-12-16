import { useCallback, useEffect, useRef, useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { X, Activity, ChevronsLeft, ChevronsRight, ChevronDown, LogOut } from 'lucide-react';
import clsx from 'clsx';
import { useAuthStore, useUIStore } from '@/store';
import { DESKTOP_QUERY } from '@/store/uiStore';
import ProjectSwitcher from './ProjectSwitcher';
import ActiveLogNav from './ActiveLogNav';
import { NAV_SECTIONS, isNavItemActive } from './navConfig';

// Collapsed section labels, persisted so the sidebar keeps its shape across
// reloads.
const COLLAPSED_KEY = 'flowminer-sidebar-collapsed-sections';

function loadCollapsed(): Set<string> {
  try {
    const raw = localStorage.getItem(COLLAPSED_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === 'string') : []);
  } catch {
    return new Set();
  }
}

function saveCollapsed(collapsed: Set<string>) {
  try {
    localStorage.setItem(COLLAPSED_KEY, JSON.stringify([...collapsed]));
  } catch {
    /* localStorage unavailable */
  }
}

/**
 * Tracks whether a scroll container has content above or below its visible
 * area, so the sidebar can show fade cues at the edges.
 */
function useScrollEdges<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [edges, setEdges] = useState({ above: false, below: false });

  const measure = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const above = el.scrollTop > 1;
    const below = el.scrollTop + el.clientHeight < el.scrollHeight - 1;
    setEdges((prev) => (prev.above === above && prev.below === below ? prev : { above, below }));
  }, []);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    measure();
    el.addEventListener('scroll', measure, { passive: true });
    // Content height changes when groups collapse or the active-log links
    // appear; the container height changes with the window.
    const resize = new ResizeObserver(measure);
    resize.observe(el);
    if (el.firstElementChild) resize.observe(el.firstElementChild);
    return () => {
      el.removeEventListener('scroll', measure);
      resize.disconnect();
    };
  }, [measure]);

  return { ref, edges };
}

export default function Sidebar() {
  const location = useLocation();
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);
  const toggleSidebar = useUIStore((s) => s.toggleSidebar);

  const closeRef = useRef<HTMLButtonElement>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(loadCollapsed);
  const { ref: navRef, edges } = useScrollEdges<HTMLElement>();

  const isAdmin = user?.role === 'admin';
  // On desktop a closed sidebar is the icon rail. Section headers are hidden
  // there, so every group shows its icons.
  const iconRail = !sidebarOpen;

  const toggleSection = (label: string) => {
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(label)) next.delete(label);
      else next.add(label);
      saveCollapsed(next);
      return next;
    });
  };

  const initials = user?.full_name
    ? user.full_name
        .split(' ')
        .map((n) => n[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : '??';

  // When the drawer opens on a small screen, focus moves into it. When it
  // closes, focus goes back to the menu button that opened it.
  useEffect(() => {
    if (!sidebarOpen || window.matchMedia(DESKTOP_QUERY).matches) return;
    const opener = document.activeElement as HTMLElement | null;
    // The drawer leaves visibility:hidden as it starts to slide in, and a
    // hidden element can't take focus, so the first try can miss. Try again
    // once the transition has begun.
    const focusClose = () => closeRef.current?.focus({ preventScroll: true });
    const raf = requestAnimationFrame(focusClose);
    const retry = setTimeout(() => {
      if (document.activeElement !== closeRef.current) focusClose();
    }, 80);
    return () => {
      cancelAnimationFrame(raf);
      clearTimeout(retry);
      if (opener && document.body.contains(opener) && opener !== document.body) {
        opener.focus({ preventScroll: true });
      }
    };
  }, [sidebarOpen]);

  const labelVisibility = sidebarOpen ? 'opacity-100' : 'opacity-0 lg:opacity-0 max-lg:opacity-100';

  return (
    <>
      {/* Mobile overlay */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-40 bg-black/50 backdrop-blur-sm lg:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Sidebar */}
      <aside
        aria-label="Sidebar"
        className={clsx(
          'fixed inset-y-0 left-0 z-50 flex flex-col border-r border-line bg-surface-1 transition-all duration-200 ease-out',
          sidebarOpen ? 'w-56' : 'w-[52px]',
          'max-lg:w-56',
          // A closed drawer is off screen, so it also leaves the tab order.
          sidebarOpen ? 'max-lg:translate-x-0' : 'max-lg:invisible max-lg:-translate-x-full lg:translate-x-0',
        )}
      >
        {/* Logo */}
        <div className="flex h-[52px] shrink-0 items-center justify-between px-3 border-b border-line/50">
          <NavLink to="/projects" className="flex items-center gap-2.5 overflow-hidden min-w-0">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-accent">
              <Activity className="text-white" size={14} strokeWidth={2.5} />
            </div>
            <span
              className={clsx(
                'whitespace-nowrap text-[14px] font-bold tracking-tight text-fg transition-opacity duration-150',
                labelVisibility,
              )}
            >
              FlowMiner
              <span className="ml-1.5 rounded bg-accent/15 px-1.5 py-0.5 text-[9px] font-semibold uppercase leading-none tracking-widest text-accent">
                alpha
              </span>
            </span>
          </NavLink>
          <button
            ref={closeRef}
            onClick={() => setSidebarOpen(false)}
            aria-label="Close navigation"
            className="rounded-md p-2 text-fg-faint hover:bg-tint hover:text-fg-muted lg:hidden transition-colors"
          >
            <X size={15} aria-hidden />
          </button>
        </div>

        {/* Project context switcher */}
        <ProjectSwitcher />

        {/* Navigation. The wrapper holds the scroll fades. */}
        <div className="relative min-h-0 flex-1">
          <nav ref={navRef} aria-label="Main" className="h-full overflow-y-auto px-2 py-3">
            <div>
              {/* Context-aware quick links to the active log's analyses. */}
              <ActiveLogNav />

              {NAV_SECTIONS.map((section, sIdx) => {
                const visibleItems = section.items.filter((item) => !item.adminOnly || isAdmin);
                if (visibleItems.length === 0) return null;

                const holdsActive = visibleItems.some((item) =>
                  isNavItemActive(location.pathname, item.path),
                );
                // The group with the current page always stays open.
                const expanded = iconRail || holdsActive || !collapsed.has(section.label);
                const groupId = `sidebar-section-${section.label.toLowerCase()}`;

                return (
                  <div key={section.label} className={clsx(sIdx > 0 && 'mt-3')}>
                    {iconRail && sIdx > 0 && (
                      // Icon rail: headers are hidden, so a thin rule separates groups.
                      <div className="mx-2.5 mb-2 hidden border-t border-line/70 lg:block" aria-hidden />
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        if (!holdsActive) toggleSection(section.label);
                      }}
                      aria-expanded={expanded}
                      aria-controls={groupId}
                      aria-disabled={holdsActive || undefined}
                      title={holdsActive ? 'This section holds the page you are on' : undefined}
                      className={clsx(
                        'group/section flex w-full items-center gap-1 rounded-md px-2.5 pb-1 pt-0.5 text-left text-[10px] font-bold uppercase tracking-widest text-fg-faint transition-colors',
                        !holdsActive && 'hover:text-fg-muted',
                        holdsActive && 'cursor-default',
                        'focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40',
                        iconRail && 'lg:hidden',
                      )}
                    >
                      <span className="flex-1">{section.label}</span>
                      {!expanded && (
                        <span className="font-semibold normal-case tracking-normal text-fg-ghost tabular-nums">
                          {visibleItems.length}
                        </span>
                      )}
                      <ChevronDown
                        size={12}
                        aria-hidden
                        className={clsx(
                          'shrink-0 transition-transform duration-150',
                          !expanded && '-rotate-90',
                          holdsActive ? 'opacity-30' : 'opacity-60 group-hover/section:opacity-100',
                        )}
                      />
                    </button>
                    {expanded && (
                      <div id={groupId} className="space-y-0.5">
                        {visibleItems.map((item) => {
                          const isActive = isNavItemActive(location.pathname, item.path);
                          return (
                            <NavLink
                              key={item.path}
                              to={item.path}
                              onClick={() => {
                                if (window.innerWidth < 1024) setSidebarOpen(false);
                              }}
                              title={!sidebarOpen ? item.label : item.hint}
                              aria-current={isActive ? 'page' : undefined}
                              className={clsx(
                                'relative group flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[13px] font-medium transition-all duration-100',
                                isActive
                                  ? 'bg-accent/10 text-accent'
                                  : 'text-fg-muted hover:bg-surface-3 hover:text-fg',
                              )}
                            >
                              {isActive && (
                                <span
                                  className="absolute -left-2 top-1.5 bottom-1.5 w-[3px] rounded-r-full bg-accent"
                                  aria-hidden
                                />
                              )}
                              <item.icon
                                size={16}
                                strokeWidth={isActive ? 2.2 : 1.8}
                                className="shrink-0"
                              />
                              <span className={clsx('whitespace-nowrap transition-opacity duration-150', labelVisibility)}>
                                {item.label}
                              </span>
                            </NavLink>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </nav>

          {/* Scroll cues: a fade at each edge that has hidden content, and a
              chevron that scrolls down for mouse users. */}
          <div
            aria-hidden
            className={clsx(
              'pointer-events-none absolute inset-x-0 top-0 h-5 bg-gradient-to-b from-surface-1 to-transparent transition-opacity duration-150',
              edges.above ? 'opacity-100' : 'opacity-0',
            )}
          />
          <div
            aria-hidden
            className={clsx(
              'pointer-events-none absolute inset-x-0 bottom-0 flex h-12 items-end justify-center bg-gradient-to-t from-surface-1 via-surface-1/85 to-transparent pb-1 transition-opacity duration-150',
              edges.below ? 'opacity-100' : 'opacity-0',
            )}
          >
            <button
              type="button"
              tabIndex={-1}
              onClick={() => navRef.current?.scrollBy({ top: navRef.current.clientHeight * 0.7, behavior: 'smooth' })}
              className={clsx(
                'flex h-5 w-8 items-center justify-center rounded-full border border-line bg-surface-2 text-fg-faint transition-colors hover:text-fg-muted',
                edges.below && 'pointer-events-auto',
              )}
              style={{ boxShadow: 'var(--shadow-xs)' }}
            >
              <ChevronDown size={12} />
            </button>
          </div>
        </div>

        {/* Footer: user, sign out and the desktop collapse toggle */}
        <div className="shrink-0 border-t border-line">
          <div
            className={clsx(
              'flex items-center gap-1 p-2',
              !sidebarOpen && 'lg:flex-col lg:gap-1.5',
            )}
          >
            <div
              className={clsx('flex min-w-0 flex-1 items-center gap-2.5 px-1', !sidebarOpen && 'lg:flex-none lg:px-0')}
              title={!sidebarOpen ? `${user?.full_name ?? 'Unknown'} (${user?.role ?? ''})` : undefined}
            >
              <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-accent/15 text-[11px] font-bold text-accent">
                {initials}
              </div>
              <div className={clsx('min-w-0 flex-1', !sidebarOpen && 'lg:hidden')}>
                <p className="truncate text-[12px] font-semibold text-fg-secondary leading-tight">
                  {user?.full_name ?? 'Unknown'}
                </p>
                <p className="truncate text-[11px] text-fg-faint capitalize mt-0.5">{user?.role ?? ''}</p>
              </div>
            </div>
            <button
              type="button"
              onClick={logout}
              title="Sign out"
              aria-label="Sign out"
              className="rounded-lg p-1.5 text-fg-faint transition-colors hover:bg-tint hover:text-fg-muted"
            >
              <LogOut size={14} aria-hidden />
            </button>
            <button
              type="button"
              onClick={toggleSidebar}
              title={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              aria-label={sidebarOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              className="hidden rounded-lg p-1.5 text-fg-faint transition-colors hover:bg-tint hover:text-fg-muted lg:flex"
            >
              {sidebarOpen ? <ChevronsLeft size={14} aria-hidden /> : <ChevronsRight size={14} aria-hidden />}
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
