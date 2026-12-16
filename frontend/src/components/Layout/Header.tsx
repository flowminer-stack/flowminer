import { useState, useRef, useEffect, Fragment, useId } from 'react';
import { useNavigate, useLocation, Link } from 'react-router-dom';
import {
  Menu,
  Search,
  ChevronRight,
  User,
  Settings,
  LogOut,
  Sun,
  Moon,
  Sparkles,
} from 'lucide-react';
import { useAuthStore, useUIStore } from '@/store';
import { getEventLogName } from '@/store/analysisCache';
import { PALETTE_SHORTCUT_LABEL } from './paletteShortcut';

interface BreadcrumbItem {
  label: string;
  path?: string;
}

function useBreadcrumbs(): BreadcrumbItem[] {
  const location = useLocation();
  const segments = location.pathname.split('/').filter(Boolean);
  const crumbs: BreadcrumbItem[] = [];

  let currentPath = '';
  for (let i = 0; i < segments.length; i++) {
    const segment = segments[i];
    currentPath += `/${segment}`;

    const isId = /^[0-9a-f]{8}-/.test(segment) || segment.length > 20;

    if (isId) {
      // Attempt to resolve the UUID to a human-readable name from the cache.
      // getEventLogName returns null if the log hasn't been fetched yet;
      // in that case fall back to a truncated ID. No network calls.
      const resolvedName = getEventLogName(segment);
      const label = resolvedName ?? segment.slice(0, 8) + '…';

      // Skip trailing ID segments. The page heading already shows the name.
      if (i === segments.length - 1) continue;
      crumbs.push({ label, path: currentPath });
    } else {
      const label = segment
        .replace(/-/g, ' ')
        .replace(/\b\w/g, (c) => c.toUpperCase());

      if (i < segments.length - 1) {
        crumbs.push({ label, path: currentPath });
      } else {
        crumbs.push({ label });
      }
    }
  }

  return crumbs;
}

export default function Header() {
  const navigate = useNavigate();
  const toggleSidebar = useUIStore((s) => s.toggleSidebar);
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const theme = useUIStore((s) => s.theme);
  const toggleTheme = useUIStore((s) => s.toggleTheme);
  const user = useAuthStore((s) => s.user);
  const logout = useAuthStore((s) => s.logout);
  const breadcrumbs = useBreadcrumbs();

  // ── User menu ──────────────────────────────────────────────────────────────
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const userMenuRef = useRef<HTMLDivElement>(null);
  const userMenuTriggerRef = useRef<HTMLButtonElement>(null);
  const userMenuItemRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const [userMenuFocusIdx, setUserMenuFocusIdx] = useState(-1);

  // ── Search ─────────────────────────────────────────────────────────────────
  // The header only holds the trigger. CommandPalette (mounted by Layout)
  // owns the dialog and the "/" and Cmd/Ctrl+K shortcuts.
  const paletteOpen = useUIStore((s) => s.paletteOpen);
  const openPalette = useUIStore((s) => s.openPalette);

  const userMenuId = useId();

  // ── Click-outside handler ──────────────────────────────────────────────────
  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      if (
        userMenuRef.current &&
        !userMenuRef.current.contains(event.target as Node)
      ) {
        setUserMenuOpen(false);
        setUserMenuFocusIdx(-1);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  // ── User menu logic ────────────────────────────────────────────────────────
  const USER_MENU_ITEMS = 3; // Profile, Settings, Sign out

  const handleUserMenuKeyDown = (e: React.KeyboardEvent) => {
    if (!userMenuOpen) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      const next = (userMenuFocusIdx + 1) % USER_MENU_ITEMS;
      setUserMenuFocusIdx(next);
      userMenuItemRefs.current[next]?.focus();
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      const prev = (userMenuFocusIdx - 1 + USER_MENU_ITEMS) % USER_MENU_ITEMS;
      setUserMenuFocusIdx(prev);
      userMenuItemRefs.current[prev]?.focus();
    } else if (e.key === 'Escape' || e.key === 'Tab') {
      setUserMenuOpen(false);
      setUserMenuFocusIdx(-1);
      userMenuTriggerRef.current?.focus();
    }
  };

  const openUserMenu = () => {
    const next = !userMenuOpen;
    setUserMenuOpen(next);
    if (next) {
      setUserMenuFocusIdx(0);
      // Focus first item after paint
      requestAnimationFrame(() => {
        userMenuItemRefs.current[0]?.focus();
      });
    } else {
      setUserMenuFocusIdx(-1);
    }
  };

  const initials = user?.full_name
    ? user.full_name
        .split(' ')
        .map((n) => n[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : '??';

  const handleLogout = () => {
    setUserMenuOpen(false);
    setUserMenuFocusIdx(-1);
    logout();
    navigate('/login');
  };

  return (
    <header className="sticky top-0 z-30 flex h-[52px] items-center gap-3 border-b border-line/70 bg-surface-0/90 px-4 backdrop-blur-xl">
      {/* Mobile menu toggle */}
      <button
        onClick={toggleSidebar}
        aria-label="Toggle navigation"
        aria-expanded={sidebarOpen}
        className="rounded-lg p-2 text-fg-muted hover:bg-tint hover:text-fg transition-colors lg:hidden"
      >
        <Menu size={17} aria-hidden />
      </button>

      {/* Breadcrumbs */}
      <nav aria-label="Breadcrumb" className="hidden items-center gap-1 text-[13px] lg:flex min-w-0 flex-1">
        {breadcrumbs.map((crumb, index) => (
          <Fragment key={index}>
            {index > 0 && (
              <ChevronRight size={12} className="text-fg-ghost shrink-0" aria-hidden />
            )}
            {crumb.path ? (
              <Link
                to={crumb.path}
                className="text-fg-muted transition-colors hover:text-fg truncate max-w-[160px]"
              >
                {crumb.label}
              </Link>
            ) : (
              <span aria-current="page" className="font-semibold text-fg truncate max-w-[200px]">{crumb.label}</span>
            )}
          </Fragment>
        ))}
      </nav>

      {/* Spacer (mobile) */}
      <div className="flex-1 lg:hidden" aria-hidden />

      {/* Search trigger. Opens the one command palette. */}
      <button
        type="button"
        onClick={openPalette}
        aria-haspopup="dialog"
        aria-expanded={paletteOpen}
        aria-keyshortcuts="/ Control+K Meta+K"
        aria-label="Search projects, logs, dashboards and analyses"
        title={`Search (/ or ${PALETTE_SHORTCUT_LABEL})`}
        className="group flex h-8 items-center gap-2 rounded-lg border border-line bg-surface-1 px-2.5 text-[12px] text-fg-faint transition-colors hover:border-line-strong hover:text-fg-muted focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/30 sm:w-56 md:w-64"
        style={{ boxShadow: 'var(--shadow-xs)' }}
      >
        <Search size={13} className="shrink-0" aria-hidden />
        <span className="hidden flex-1 truncate text-left sm:inline">Search</span>
        {/* Drawn from an attribute so it isn't part of the button's text. The
            shortcut is announced through aria-keyshortcuts. */}
        <kbd
          data-key={PALETTE_SHORTCUT_LABEL}
          className="hidden rounded border border-line bg-surface-2 px-1 py-px text-[11px] font-medium text-fg-muted before:content-[attr(data-key)] sm:inline-block"
          aria-hidden
        />
      </button>

      {/* Ask AI toggle. The single global entry point for the AI chat (the
          process-view toolbar duplicate was removed); also the tour anchor. */}
      <button
        onClick={() => useUIStore.getState().toggleAiChat()}
        className="flex items-center gap-1.5 rounded-lg border border-accent/30 px-2.5 py-1 text-[11px] font-semibold text-accent transition-colors hover:bg-accent/10"
        title="Ask AI about this event log"
        data-tour="ask-ai"
      >
        <Sparkles size={13} aria-hidden />
        <span className="hidden sm:inline">Ask AI</span>
      </button>

      {/* Theme toggle */}
      <button
        onClick={toggleTheme}
        className="rounded-lg p-1.5 text-fg-muted transition-colors hover:bg-tint hover:text-fg"
        title={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
        aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
      >
        {theme === 'light' ? <Moon size={15} aria-hidden /> : <Sun size={15} aria-hidden />}
      </button>

      {/* User menu: menu / menuitem pattern */}
      <div className="relative" ref={userMenuRef} onKeyDown={handleUserMenuKeyDown}>
        <button
          ref={userMenuTriggerRef}
          onClick={openUserMenu}
          aria-haspopup="menu"
          aria-expanded={userMenuOpen}
          aria-controls={userMenuId}
          className="flex items-center gap-2 rounded-lg p-1 transition-colors hover:bg-tint"
          title={user?.full_name}
          aria-label={`User menu for ${user?.full_name ?? 'user'}`}
        >
          {/* The initials are drawn from an attribute, not text, so the button's
              name ("User menu for ...") is the only text a screen reader or a
              voice control user has to match. */}
          <div
            data-initials={initials}
            className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent/15 text-[11px] font-bold text-accent before:content-[attr(data-initials)]"
            aria-hidden
          />
        </button>

        {userMenuOpen && (
          <div
            id={userMenuId}
            role="menu"
            aria-label="User menu"
            className="absolute right-0 top-full mt-2 w-52 animate-fade-in rounded-xl border border-line bg-surface-2 overflow-hidden"
            style={{ boxShadow: 'var(--shadow-lg)' }}
          >
            <div className="border-b border-line/60 px-4 py-3" role="presentation">
              <p className="text-[13px] font-semibold text-fg truncate">
                {user?.full_name}
              </p>
              <p className="text-[12px] text-fg-muted truncate mt-0.5">{user?.email}</p>
            </div>
            <div className="py-1.5" role="presentation">
              <button
                role="menuitem"
                ref={(el) => { userMenuItemRefs.current[0] = el; }}
                onClick={() => { setUserMenuOpen(false); setUserMenuFocusIdx(-1); navigate('/settings'); }}
                className="flex w-full items-center gap-2.5 px-4 py-2 text-[13px] text-fg-muted transition-colors hover:bg-tint hover:text-fg focus:bg-tint focus:outline-none"
              >
                <User size={13} className="shrink-0" aria-hidden />
                Profile
              </button>
              <button
                role="menuitem"
                ref={(el) => { userMenuItemRefs.current[1] = el; }}
                onClick={() => { setUserMenuOpen(false); setUserMenuFocusIdx(-1); navigate('/settings'); }}
                className="flex w-full items-center gap-2.5 px-4 py-2 text-[13px] text-fg-muted transition-colors hover:bg-tint hover:text-fg focus:bg-tint focus:outline-none"
              >
                <Settings size={13} className="shrink-0" aria-hidden />
                Settings
              </button>
            </div>
            <div className="border-t border-line/60 py-1.5" role="presentation">
              <button
                role="menuitem"
                ref={(el) => { userMenuItemRefs.current[2] = el; }}
                onClick={handleLogout}
                className="flex w-full items-center gap-2.5 px-4 py-2 text-[13px] text-danger transition-colors hover:bg-danger/10 focus:bg-danger/10 focus:outline-none"
              >
                <LogOut size={13} className="shrink-0" aria-hidden />
                Sign out
              </button>
            </div>
          </div>
        )}
      </div>
    </header>
  );
}
