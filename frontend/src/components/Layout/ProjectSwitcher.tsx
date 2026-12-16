import { useEffect, useId, useRef, useState } from 'react';
import { NavLink } from 'react-router-dom';
import {
  FolderKanban,
  Activity,
  Map,
  FileText,
  ChevronDown,
  Gauge,
  Share2,
  GitBranch,
  Wrench,
  BarChart3,
  Target,
} from 'lucide-react';
import clsx from 'clsx';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import type { ActiveContext } from './useActiveContext';

interface SwitcherLink {
  label: string;
  icon: React.ElementType;
  to: (id: string) => string;
}

// Project tools without a sidebar entry of their own. This menu is how
// people reach them from inside a project or log.
const PROJECT_LINKS: SwitcherLink[] = [
  { label: 'Project home', icon: FolderKanban, to: (id) => `/projects/${id}` },
  { label: 'KPIs', icon: Activity, to: (id) => `/kpis/${id}` },
  { label: 'Journeys', icon: Map, to: (id) => `/journeys/${id}` },
  { label: 'Compare logs', icon: BarChart3, to: (id) => `/benchmark/${id}` },
  { label: 'Initiatives & savings', icon: Target, to: (id) => `/initiatives/${id}` },
  { label: 'Log builder', icon: Wrench, to: (id) => `/builder/${id}` },
  { label: 'Reports', icon: FileText, to: (id) => `/scheduled-reports/${id}` },
];

// Log pages without a log tab of their own.
const LOG_LINKS: SwitcherLink[] = [
  { label: 'Process map', icon: GitBranch, to: (id) => `/process/${id}?tab=map` },
  { label: 'Mission control', icon: Gauge, to: (id) => `/mission-control/${id}` },
  { label: 'Data lineage', icon: Share2, to: (id) => `/lineage/${id}` },
];

/**
 * "Current project" block in the sidebar. Only shown inside a project or a
 * log. It opens a menu of the project's tools and the log's extra pages.
 */
export default function ProjectSwitcher({
  context,
  onNavigate,
}: {
  context: ActiveContext;
  onNavigate: () => void;
}) {
  const { projectId, project, logId, log } = context;
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuId = useId();

  useEscapeKey(() => {
    setOpen(false);
    triggerRef.current?.focus();
  }, open);

  useEffect(() => {
    if (!open) return;
    function handler(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [open]);

  if (!projectId && !logId) return null;

  const displayName = project?.name ?? log?.name ?? 'Current project';

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    clsx(
      'flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] transition-colors',
      isActive ? 'bg-tint font-medium text-fg' : 'text-fg-secondary hover:bg-surface-3 hover:text-fg',
    );

  const go = () => {
    setOpen(false);
    onNavigate();
  };

  return (
    <div className="relative" ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls={menuId}
        className="flex h-9 w-full items-center gap-2 rounded-lg border border-line px-2.5 text-left text-[13px] text-fg transition-colors hover:bg-surface-3"
      >
        <FolderKanban size={15} aria-hidden className="shrink-0 text-fg-muted" />
        <span className="min-w-0 flex-1 truncate">
          <span className="sr-only">Current project: </span>
          {displayName}
        </span>
        <ChevronDown
          size={14}
          aria-hidden
          className={clsx('shrink-0 text-fg-muted transition-transform duration-150', open && 'rotate-180')}
        />
      </button>

      {open && (
        <div
          id={menuId}
          className="absolute left-0 right-0 top-full z-50 mt-1 animate-fade-in rounded-lg border border-line bg-surface-2 p-1 shadow-popover"
        >
          {projectId && (
            <nav aria-label="Project tools">
              <p className="px-2.5 pb-1 pt-1.5 text-[11px] font-medium uppercase tracking-[0.06em] text-fg-muted">
                Project
              </p>
              {PROJECT_LINKS.map(({ label, icon: Icon, to }) => (
                <NavLink key={label} to={to(projectId)} onClick={go} className={linkClass} end>
                  <Icon size={14} aria-hidden className="shrink-0" />
                  {label}
                </NavLink>
              ))}
            </nav>
          )}
          {logId && (
            <nav aria-label="Log pages" className="mt-1 border-t border-line-divider pt-1">
              <p
                className="truncate px-2.5 pb-1 pt-1.5 font-mono text-[11px] text-fg-muted"
                title={log?.name ?? undefined}
              >
                {log?.name ?? 'Current log'}
              </p>
              {LOG_LINKS.map(({ label, icon: Icon, to }) => (
                <NavLink key={label} to={to(logId)} onClick={go} className={linkClass} end>
                  <Icon size={14} aria-hidden className="shrink-0" />
                  {label}
                </NavLink>
              ))}
            </nav>
          )}
        </div>
      )}
    </div>
  );
}
