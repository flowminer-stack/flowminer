import { Link, useLocation } from 'react-router-dom';
import { Menu, Search } from 'lucide-react';
import { useUIStore } from '@/store';
import { getEventLogName } from '@/store/analysisCache';
import { useHomePath } from '@/store/authStore';
import { routeSegmentLabel } from '@/utils/routeLabels';
import { Breadcrumb, type Crumb } from '@/components/ui/Breadcrumb';
import { Logo } from './Logo';

/**
 * The redesign has no top bar on wide screens. The sidebar holds search and
 * every page draws its own header. Under 768px this bar takes its place,
 * with the menu button that opens the sidebar drawer and a search button.
 */
export default function Header() {
  const home = useHomePath();
  const sidebarOpen = useUIStore((s) => s.sidebarOpen);
  const toggleSidebar = useUIStore((s) => s.toggleSidebar);
  const openPalette = useUIStore((s) => s.openPalette);
  const paletteOpen = useUIStore((s) => s.paletteOpen);

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-line bg-surface-2 px-3 md:hidden">
      <button
        type="button"
        onClick={toggleSidebar}
        aria-label="Open navigation"
        aria-expanded={sidebarOpen}
        aria-controls="app-sidebar"
        className="flex h-10 w-10 items-center justify-center rounded-lg text-fg-secondary hover:bg-tint hover:text-fg"
      >
        <Menu size={18} aria-hidden />
      </button>
      <Link to={home} className="flex min-h-10 items-center gap-2 text-fg">
        <Logo size={22} />
        <span className="text-[15px] font-semibold tracking-[-0.01em]">FlowMiner</span>
      </Link>
      <button
        type="button"
        onClick={openPalette}
        aria-haspopup="dialog"
        aria-expanded={paletteOpen}
        aria-label="Search or jump to"
        className="ml-auto flex h-10 w-10 items-center justify-center rounded-lg border border-line bg-surface-0 text-fg-secondary hover:text-fg"
      >
        <Search size={17} aria-hidden />
      </button>
    </header>
  );
}

function useRouteCrumbs(): Crumb[] {
  const location = useLocation();
  const segments = location.pathname.split('/').filter(Boolean);
  const crumbs: Crumb[] = [];
  let currentPath = '';
  segments.forEach((segment, i) => {
    currentPath += `/${segment}`;
    const isLast = i === segments.length - 1;
    const isId = /^[0-9a-f]{8}-/.test(segment) || segment.length > 20;
    if (isId) {
      // The page heading already names the last id, so skip it. Other ids
      // resolve from the analysis cache; no network calls here.
      if (isLast) return;
      const name = getEventLogName(segment);
      crumbs.push({ label: name ?? `${segment.slice(0, 8)}…`, to: currentPath, mono: !!name });
    } else {
      crumbs.push({ label: routeSegmentLabel(segment), to: isLast ? undefined : currentPath });
    }
  });
  return crumbs;
}

/**
 * A breadcrumb for pages that do not draw a header of their own yet. It
 * hides itself while any PageHeader or LogPageHeader is mounted, and on
 * top-level pages where it would only repeat the sidebar.
 */
export function RouteBreadcrumb() {
  const pageHeaders = useUIStore((s) => s.pageHeaders);
  const crumbs = useRouteCrumbs();
  if (pageHeaders > 0 || crumbs.length < 2) return null;
  return <Breadcrumb items={crumbs} className="mb-4" />;
}
