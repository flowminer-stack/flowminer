import { Suspense, useCallback, useEffect, useRef } from 'react';
import { Outlet, useLocation } from 'react-router-dom';
import Sidebar from './Sidebar';
import Header, { RouteBreadcrumb } from './Header';
import { useUIStore } from '@/store';
import { DESKTOP_QUERY } from '@/store/uiStore';
import { X, CheckCircle, AlertTriangle, AlertCircle, Info } from 'lucide-react';
import clsx from 'clsx';
import ErrorBoundary from '@/components/common/ErrorBoundary';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ShortcutsModal from '@/components/common/ShortcutsModal';
import { useKeyboardShortcuts } from '@/hooks/useKeyboardShortcuts';
import { ProductTour } from '@/components/Onboarding/ProductTour';
import FloatingAIChat from '@/components/AI/FloatingAIChat';
import CommandPalette from './CommandPalette';
import ConfirmDialogHost from '@/components/common/ConfirmDialog';
// Dev-only API mock. It installs nothing unless the dev server runs with
// VITE_OVERVIEW_MOCK=1, and production builds drop it.
import '@/dev/overviewMock';

const notificationIcons = {
  success: CheckCircle,
  error: AlertCircle,
  warning: AlertTriangle,
  info: Info,
};

const notificationStyles = {
  success: 'border-success/20 bg-success/5 text-success',
  error: 'border-danger/20 bg-danger/5 text-danger',
  warning: 'border-warning/20 bg-warning/5 text-warning',
  info: 'border-accent/20 bg-accent/5 text-accent-hover',
};

const notificationIconStyles = {
  success: 'text-success',
  error: 'text-danger',
  warning: 'text-warning',
  info: 'text-accent',
};

export default function Layout() {
  const notifications = useUIStore((s) => s.notifications);
  const removeNotification = useUIStore((s) => s.removeNotification);
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const setSidebarOpen = useUIStore((s) => s.setSidebarOpen);
  const location = useLocation();
  const mainRef = useRef<HTMLElement>(null);

  useKeyboardShortcuts();

  // Below the md breakpoint the sidebar is a drawer. Close it when the route
  // changes (however the user got there: sidebar, palette, a link in the
  // page), and follow the breakpoint when the window is resized or rotated.
  useEffect(() => {
    if (!window.matchMedia(DESKTOP_QUERY).matches) setSidebarOpen(false);
  }, [location.pathname, setSidebarOpen]);
  useEffect(() => {
    const mq = window.matchMedia(DESKTOP_QUERY);
    const onChange = (e: MediaQueryListEvent) => setSidebarOpen(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, [setSidebarOpen]);

  // Escape closes the drawer on small screens.
  useEffect(() => {
    if (!sidebarOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !window.matchMedia(DESKTOP_QUERY).matches) setSidebarOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [sidebarOpen, setSidebarOpen]);

  const skipToContent = useCallback((e: React.MouseEvent) => {
    e.preventDefault();
    mainRef.current?.focus({ preventScroll: false });
  }, []);

  return (
    <div className="min-h-app bg-surface-0">
      <a
        href="#main"
        onClick={skipToContent}
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-[300] focus:rounded-lg focus:bg-accent focus:px-3 focus:py-2 focus:text-[13px] focus:font-semibold focus:text-white"
      >
        Skip to content
      </a>
      <Sidebar />

      {/* Page frame. The sidebar is 232px and fixed; under md it is a drawer
          and the phone top bar (Header) takes its place. Pages set their own
          max width with ui/Page. */}
      <div className="md:pl-[232px]">
        <Header />
        <main
          id="main"
          ref={mainRef}
          tabIndex={-1}
          className="px-[clamp(16px,3vw,36px)] pb-12 pt-5 outline-none md:pt-7"
        >
          <RouteBreadcrumb />
          <ErrorBoundary>
            {/* Suspense lives here — inside the layout — so first-time
                lazy page chunks only swap the <main> content for the
                spinner. The sidebar + header above stay mounted, which
                is what kept the whole page from flashing on a tab's
                first visit. */}
            <Suspense
              fallback={
                <div className="flex min-h-[60vh] items-center justify-center">
                  <LoadingSpinner size="md" />
                </div>
              }
            >
              <Outlet />
            </Suspense>
          </ErrorBoundary>
        </main>
      </div>

      <ShortcutsModal />
      <ProductTour />
      <FloatingAIChat />
      {/* The one search: entities, pages and analyses. Opened from the sidebar
          trigger, "/", Cmd/Ctrl+K, the process-view toolbar and the
          active-log quick links. */}
      <CommandPalette />
      {/* Styled confirm/prompt dialogs (window.confirm replacement) — host for
          the imperative confirmDialog()/promptDialog() API. */}
      <ConfirmDialogHost />

      {/* Toast notifications */}
      <div
        className="fixed bottom-5 right-5 z-[100] flex flex-col gap-2"
        role="region"
        aria-label="Notifications"
        aria-live="polite"
      >
        {notifications.map((notification) => {
          const Icon = notificationIcons[notification.type];
          return (
            <div
              key={notification.id}
              className={clsx(
                'flex w-[300px] items-start gap-3 rounded-xl border p-3.5 animate-slide-up backdrop-blur-xl',
                notificationStyles[notification.type],
              )}
              style={{ boxShadow: 'var(--shadow-xl)' }}
            >
              <Icon
                size={15}
                className={clsx(
                  'mt-0.5 shrink-0',
                  notificationIconStyles[notification.type],
                )}
              />
              <div className="min-w-0 flex-1">
                <p className="text-[12px] font-semibold">{notification.title}</p>
                {notification.message && (
                  <p className="mt-0.5 text-[11px] opacity-70">
                    {notification.message}
                  </p>
                )}
              </div>
              <button
                onClick={() => removeNotification(notification.id)}
                aria-label="Dismiss notification"
                className="shrink-0 rounded p-0.5 opacity-40 transition-opacity hover:opacity-80"
              >
                <X size={12} aria-hidden />
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
