import { useEffect, useId, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { X, Search, Sparkles, LogOut, Moon, Sun, UserRound } from 'lucide-react';
import { templates as templatesApi } from '@/api/templates';
import { governance as governanceApi } from '@/api/governance';
import clsx from 'clsx';
import { useAuthStore, useProjectsStore, useUIStore } from '@/store';
import { DESKTOP_QUERY } from '@/store/uiStore';
import { useHomePath } from '@/store/authStore';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import ProjectSwitcher from './ProjectSwitcher';
import { navItems, isNavItemCurrent, type NavItem } from './navConfig';
import { PALETTE_SHORTCUT_LABEL } from './paletteShortcut';
import { useActiveContext } from './useActiveContext';
import { Logo } from './Logo';

function initialsOf(name: string | undefined | null) {
  if (!name) return '?';
  return name
    .split(' ')
    .filter(Boolean)
    .map((n) => n[0])
    .join('')
    .toUpperCase()
    .slice(0, 2);
}

const GROUP_LABEL = 'px-2.5 pb-1.5 text-[11px] font-medium uppercase tracking-[0.06em] text-fg-muted';

function navRowClass(current: boolean, height: 'h-9' | 'h-[34px]' | 'h-8') {
  return clsx(
    'flex items-center gap-2.5 rounded-lg px-2.5 text-[14px] transition-colors',
    height,
    current ? 'bg-tint font-medium text-fg' : 'text-fg-secondary hover:bg-surface-3 hover:text-fg',
  );
}

export default function Sidebar() {
  const home = useHomePath();
  const location = useLocation();
  const navigate = useNavigate();
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const demoMode = useAuthStore((s) => s.demoMode);
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);
  const openPalette = useUIStore((s) => s.openPalette);
  const paletteOpen = useUIStore((s) => s.paletteOpen);
  const toggleAiChat = useUIStore((s) => s.toggleAiChat);
  const theme = useUIStore((s) => s.theme);
  const toggleTheme = useUIStore((s) => s.toggleTheme);
  const recentLogs = useUIStore((s) => s.recentLogs);
  const projects = useProjectsStore((s) => s.projects);
  const projectsLoading = useProjectsStore((s) => s.loading);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);

  const context = useActiveContext();
  const libraryInUse = useProcessLibraryInUse(user?.role === 'admin');
  // Admins always see the Process library; others once it holds something,
  // or while they are on one of its pages.
  const showLibrary =
    user?.role === 'admin' ||
    libraryInUse ||
    navItems('library', false).some((i) => isNavItemCurrent(location.pathname, i));
  const closeRef = useRef<HTMLButtonElement>(null);
  const isAdmin = user?.role === 'admin';

  // The Projects count. The Projects page fetches the list too; this only
  // fills it when the user lands somewhere else first.
  const [askedForProjects, setAskedForProjects] = useState(false);
  useEffect(() => {
    if (askedForProjects || projects.length > 0 || projectsLoading) return;
    setAskedForProjects(true);
    void fetchProjects();
  }, [askedForProjects, projects.length, projectsLoading, fetchProjects]);

  // On a phone the sidebar is a drawer. Following a link closes it.
  const closeOnPhone = () => {
    if (!window.matchMedia(DESKTOP_QUERY).matches) setSidebarOpen(false);
  };

  // When the drawer opens on a small screen, focus moves into it. When it
  // closes, focus goes back to the menu button that opened it.
  useEffect(() => {
    if (!sidebarOpen || window.matchMedia(DESKTOP_QUERY).matches) return;
    const opener = document.activeElement as HTMLElement | null;
    // The drawer leaves visibility:hidden as it starts to slide in, and a
    // hidden element can't take focus, so try again once it has begun.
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

  const renderItem = (item: NavItem, height: 'h-9' | 'h-[34px]', withIcon: boolean) => {
    const current = isNavItemCurrent(location.pathname, item);
    const count = item.count === 'projects' && projects.length > 0 ? projects.length : null;
    return (
      // A plain Link: NavLink drops aria-current on rows lit by alsoActiveOn.
      <Link
        key={item.path}
        to={item.path}
        onClick={closeOnPhone}
        title={item.hint}
        aria-current={current ? 'page' : undefined}
        className={navRowClass(current, height)}
      >
        {withIcon && <item.icon size={16} strokeWidth={1.6} aria-hidden className="shrink-0" />}
        <span className="min-w-0 truncate">{item.label}</span>
        {count !== null && (
          <span className="ml-auto font-mono text-[12px] font-normal text-fg-muted">
            {count}
            <span className="sr-only"> projects</span>
          </span>
        )}
      </Link>
    );
  };

  return (
    <>
      {/* Phone overlay behind the drawer */}
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-40 bg-ink/40 md:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      <aside
        id="app-sidebar"
        aria-label="Sidebar"
        className={clsx(
          'fixed inset-y-0 left-0 z-50 flex w-[232px] flex-col border-r border-line bg-surface-2 transition-transform duration-200 ease-out',
          'max-md:w-[min(300px,86vw)] max-md:shadow-modal',
          // A closed drawer is off screen, so it also leaves the tab order.
          sidebarOpen ? 'translate-x-0' : 'max-md:invisible max-md:-translate-x-full',
        )}
      >
        <div className="flex min-h-0 flex-1 flex-col gap-[18px] overflow-y-auto px-3 py-4 [&>*]:shrink-0">
          {/* Brand */}
          <div className="flex items-center gap-2.5 px-2 py-0.5">
            <Link to={home} onClick={closeOnPhone} className="flex min-w-0 items-center gap-2.5 text-fg">
              <Logo />
              <span className="text-[16px] font-semibold tracking-[-0.01em]">FlowMiner</span>
            </Link>
            <span className="ml-auto rounded-md border border-line px-1.5 py-px font-mono text-[11px] text-fg-muted">
              {demoMode ? 'demo' : 'alpha'}
            </span>
            <button
              ref={closeRef}
              type="button"
              onClick={() => setSidebarOpen(false)}
              aria-label="Close navigation"
              className="-mr-1 rounded-md p-1.5 text-fg-muted hover:bg-tint hover:text-fg md:hidden"
            >
              <X size={16} aria-hidden />
            </button>
          </div>

          <button
            type="button"
            onClick={() => {
              closeOnPhone();
              openPalette();
            }}
            aria-haspopup="dialog"
            aria-expanded={paletteOpen}
            aria-keyshortcuts="/ Control+K Meta+K"
            className="flex h-[38px] items-center gap-2 rounded-lg border border-line bg-surface-0 px-2.5 text-left text-[13px] text-fg-muted transition-colors hover:border-line-strong hover:text-fg-secondary"
          >
            <Search size={15} aria-hidden className="shrink-0" />
            <span className="min-w-0 flex-1 truncate">Search or jump to…</span>
            <span aria-hidden className="font-mono text-[11px]">
              {PALETTE_SHORTCUT_LABEL}
            </span>
          </button>

          <ProjectSwitcher context={context} onNavigate={closeOnPhone} />

          <nav aria-label="Workspace" className="flex flex-col gap-0.5">
            {navItems('workspace', isAdmin).map((item) => renderItem(item, 'h-9', true))}
          </nav>

          <nav aria-labelledby="sidebar-track" className="flex flex-col gap-0.5">
            <span id="sidebar-track" className={GROUP_LABEL}>
              Track and act
            </span>
            {navItems('track', isAdmin).map((item) => renderItem(item, 'h-[34px]', false))}
          </nav>

          {showLibrary && (
            <nav aria-labelledby="sidebar-library" className="flex flex-col gap-0.5">
              <span id="sidebar-library" className={GROUP_LABEL}>
                Process library
              </span>
              {navItems('library', isAdmin).map((item) => renderItem(item, 'h-[34px]', false))}
            </nav>
          )}

          <nav aria-labelledby="sidebar-recent" className="flex flex-col gap-0.5">
            <span id="sidebar-recent" className={GROUP_LABEL}>
              Recent logs
            </span>
            {recentLogs.length === 0 ? (
              <p className="px-2.5 text-[12px] leading-snug text-fg-muted">Logs you open show up here.</p>
            ) : (
              recentLogs.map((l) => {
                const current = context.logId === l.id;
                return (
                  <Link
                    key={l.id}
                    to={l.ocel ? `/ocpm/${l.id}` : `/process/${l.id}`}
                    onClick={closeOnPhone}
                    title={l.name}
                    aria-current={current ? 'page' : undefined}
                    className={clsx(navRowClass(current, 'h-8'), 'font-mono !text-[12.5px]')}
                  >
                    <span aria-hidden className="h-[7px] w-[7px] shrink-0 rounded-full bg-accent" />
                    <span className="min-w-0 truncate">{l.name}</span>
                  </Link>
                );
              })
            )}
          </nav>
        </div>

        {/* Bottom: settings and the account */}
        <div className="flex shrink-0 flex-col gap-0.5 border-t border-line-divider px-3 pb-4 pt-3">
          {/* The global way into the AI chat. Log pages also have "Ask about
              this log" in their header. */}
          <button
            type="button"
            data-tour="sidebar-ask-ai"
            onClick={() => {
              closeOnPhone();
              toggleAiChat();
            }}
            className={clsx(navRowClass(false, 'h-[34px]'), 'w-full text-left')}
          >
            <Sparkles size={16} strokeWidth={1.6} aria-hidden className="shrink-0" />
            Ask AI
          </button>
          {navItems('footer', isAdmin).map((item) => renderItem(item, 'h-[34px]', true))}
          <AccountMenu
            name={user?.full_name ?? 'Signed in'}
            email={user?.email}
            role={user?.role}
            theme={theme}
            onToggleTheme={toggleTheme}
            onNavigate={closeOnPhone}
            onSignOut={() => {
              logout();
              navigate('/login');
            }}
          />
        </div>
      </aside>
    </>
  );
}

/**
 * The user row at the bottom of the sidebar. Its menu holds the profile, the
 * theme switch and sign out, nothing else. Every page has a sidebar
 * row, a Settings tab or a Ctrl K entry instead.
 */
function AccountMenu({
  name,
  email,
  role,
  theme,
  onToggleTheme,
  onNavigate,
  onSignOut,
}: {
  name: string;
  email?: string;
  role?: string;
  theme: 'light' | 'dark';
  onToggleTheme: () => void;
  onNavigate: () => void;
  onSignOut: () => void;
}) {
  const [open, setOpen] = useState(false);
  // Which item takes focus when the menu opens: the first, or the last
  // when it was opened with the up arrow.
  const [focusOnOpen, setFocusOnOpen] = useState<'first' | 'last'>('first');
  const rootRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const location = useLocation();

  const menuItems = () => Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);

  const openMenu = (focus: 'first' | 'last') => {
    setFocusOnOpen(focus);
    setOpen(true);
  };

  // Menu button pattern: opening moves focus into the menu.
  useEffect(() => {
    if (!open) return;
    const items = Array.from(menuRef.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
    (focusOnOpen === 'last' ? items[items.length - 1] : items[0])?.focus();
  }, [open, focusOnOpen]);

  const onTriggerKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      openMenu(e.key === 'ArrowUp' ? 'last' : 'first');
    }
  };

  const onMenuKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const items = menuItems();
    if (!items.length) return;
    const at = items.indexOf(document.activeElement as HTMLElement);
    let next: number | null = null;
    if (e.key === 'ArrowDown') next = at < 0 ? 0 : (at + 1) % items.length;
    else if (e.key === 'ArrowUp') next = at < 0 ? items.length - 1 : (at - 1 + items.length) % items.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = items.length - 1;
    else if (e.key === ' ' && at >= 0 && items[at].tagName === 'A') {
      // Space activates a menu item; links only answer to Enter by default.
      e.preventDefault();
      items[at].click();
      return;
    } else if (e.key === 'Tab') {
      setOpen(false);
      return;
    }
    if (next !== null) {
      e.preventDefault();
      items[next].focus();
    }
  };

  useEscapeKey(() => {
    setOpen(false);
    triggerRef.current?.focus();
  }, open);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [open]);

  // Close when the route changes (a link in the menu was followed).
  useEffect(() => setOpen(false), [location.pathname]);

  const roleLabel = role ? role.charAt(0).toUpperCase() + role.slice(1) : '';

  return (
    <div ref={rootRef} className="relative mt-1">
      {open && (
        <div
          ref={menuRef}
          id={menuId}
          role="menu"
          aria-label={`Your account, signed in as ${name}`}
          onKeyDown={onMenuKeyDown}
          className="absolute bottom-full left-0 right-0 z-50 mb-2 animate-fade-in rounded-lg border border-line bg-surface-2 p-1 shadow-popover"
        >
          <div role="presentation" className="border-b border-line-divider px-2.5 pb-2 pt-1.5">
            <p className="truncate text-[13px] font-medium text-fg">{name}</p>
            {email && <p className="truncate text-[12px] text-fg-muted">{email}</p>}
          </div>
          <div role="group" aria-label="Account" className="flex flex-col py-1">
            <Link
              to="/settings?tab=profile"
              role="menuitem"
              tabIndex={-1}
              onClick={onNavigate}
              className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] text-fg-secondary transition-colors hover:bg-surface-3 hover:text-fg"
            >
              <UserRound size={14} aria-hidden className="shrink-0" />
              Profile
            </Link>
          </div>
          <div role="group" className="flex flex-col border-t border-line-divider pt-1">
            <button
              type="button"
              role="menuitem"
              tabIndex={-1}
              onClick={onToggleTheme}
              className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-[13px] text-fg-secondary transition-colors hover:bg-surface-3 hover:text-fg"
            >
              {theme === 'light' ? <Moon size={14} aria-hidden /> : <Sun size={14} aria-hidden />}
              {theme === 'light' ? 'Dark theme' : 'Light theme'}
            </button>
            <button
              type="button"
              role="menuitem"
              tabIndex={-1}
              onClick={onSignOut}
              className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-[13px] text-danger transition-colors hover:bg-danger/10"
            >
              <LogOut size={14} aria-hidden />
              Sign out
            </button>
          </div>
        </div>
      )}
      <button
        ref={triggerRef}
        type="button"
        onClick={() => (open ? setOpen(false) : openMenu('first'))}
        onKeyDown={onTriggerKeyDown}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={`Your account, signed in as ${name}`}
        className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left transition-colors hover:bg-surface-3"
      >
        <span
          aria-hidden
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-ink text-[11px] font-semibold text-ink-fg"
        >
          {initialsOf(name)}
        </span>
        <span aria-hidden className="flex min-w-0 flex-col text-[13px] leading-[1.3]">
          <span className="truncate font-medium text-fg">{name}</span>
          {roleLabel && <span className="truncate text-[12px] text-fg-muted">{roleLabel}</span>}
        </span>
      </button>
    </div>
  );
}

const LIBRARY_KEY = 'flowminer-process-library-in-use';

/**
 * True once the install's process library holds a template or a governed
 * process. Checked once per browser session, and skipped for admins (who
 * always see the group).
 */
function useProcessLibraryInUse(skip: boolean): boolean {
  const [inUse, setInUse] = useState(() => sessionStorage.getItem(LIBRARY_KEY) === '1');
  useEffect(() => {
    if (skip || sessionStorage.getItem(LIBRARY_KEY) !== null) return;
    let live = true;
    Promise.allSettled([templatesApi.list(), governanceApi.listEntries()]).then((res) => {
      const used = res.some((r) => r.status === 'fulfilled' && r.value.length > 0);
      sessionStorage.setItem(LIBRARY_KEY, used ? '1' : '0');
      if (live) setInUse(used);
    });
    return () => {
      live = false;
    };
  }, [skip]);
  return inUse;
}
