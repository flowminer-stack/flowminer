import { useEffect, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import {
  Upload,
  Activity,
  GitBranch,
  AlertTriangle,
  CheckCircle2,
  Search,
  FileText,
  Clock,
  BarChart3,
  CircleDot,
  Trash2,
  Target,
  GitCompareArrows,
  Wand2,
  Cpu,
  ChevronRight,
  Lock,
  CalendarRange,
  TrendingUp,
  Map as MapIcon,
} from 'lucide-react';
import { format } from 'date-fns';
import clsx from 'clsx';
import { projects as projectsApi, eventLogs as eventLogsApi } from '@/api/client';
import { useEventLogsStore, useUIStore, useProjectsStore, useAuthStore, useCanWrite } from '@/store';
import type { Project, EventLog } from '@/types';
import { Skeleton } from '@/components/common/LoadingSpinner';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { PageError } from '@/components/common/PageStates';
import { describeApiError } from '@/utils/apiError';
import PageHeader from '@/components/common/PageHeader';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import ProjectTeamControl from '@/components/Project/ProjectTeamControl';

const statusConfig = {
  ready: { label: 'Ready', color: 'badge-emerald', icon: CheckCircle2 },
  processing: { label: 'Processing', color: 'badge-amber', icon: Clock },
  error: { label: 'Error', color: 'badge-rose', icon: AlertTriangle },
};

// Disabled-in-demo upload button — a consistent, obvious "this is off" state.
// Upload entry point. Locked only on the public demo (DEMO_MODE=1), where
// UploadPage refuses uploads and the backend demo guard blocks writes anyway.
function UploadButton({
  label,
  projectId,
  size = 'md',
}: {
  label: string;
  projectId: string;
  size?: 'sm' | 'md';
}) {
  const navigate = useNavigate();
  const demoMode = useAuthStore((s) => s.demoMode);
  const canWrite = useCanWrite();

  if (canWrite) {
    const go = () => navigate(`/upload/${projectId}`);
    if (size === 'sm') {
      return (
        <button
          onClick={go}
          className="inline-flex items-center gap-1.5 rounded-md border border-line bg-surface-2 px-2 py-1 text-[12px] font-medium text-fg-secondary transition-colors hover:bg-surface-3 hover:text-fg"
        >
          <Upload size={11} />
          {label}
        </button>
      );
    }
    return (
      <button onClick={go} className="btn-primary shrink-0">
        <Upload size={14} />
        {label}
      </button>
    );
  }
  // A viewer can't upload: no button at all. The demo keeps its locked
  // button, which explains that uploads need a self-hosted install.
  if (!demoMode) return null;

  if (size === 'sm') {
    return (
      <button
        disabled
        title="Upload is disabled in demo mode"
        className="inline-flex items-center gap-1.5 rounded-md border border-line bg-surface-2 px-2 py-1 text-[12px] font-medium text-fg-muted cursor-not-allowed"
      >
        <Lock size={11} />
        {label}
        <span className="rounded bg-tint px-1 py-0 text-[10px] uppercase tracking-wider text-fg-faint">
          Demo
        </span>
      </button>
    );
  }
  return (
    <button
      disabled
      title="Upload is disabled in demo mode"
      className="btn-secondary shrink-0 cursor-not-allowed"
    >
      <Lock size={14} />
      {label}
      <span className="ml-1 rounded bg-tint px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-fg-muted">
        Demo
      </span>
    </button>
  );
}

// Analyze-first, then Configure. Initiatives is elevated to a header CTA
// because it spans projects rather than being a per-project tool.
const analyzeTools = [
  { label: 'Benchmark', icon: GitCompareArrows, path: (id: string) => `/benchmark/${id}`, desc: 'Compare processes' },
  { label: 'Task Mining', icon: Cpu, path: (id: string) => `/task-mining/${id}`, desc: 'Discover tasks' },
  { label: 'KPIs', icon: Target, path: (id: string) => `/kpis/${id}`, desc: 'Track custom KPIs' },
  { label: 'Journey Maps', icon: MapIcon, path: (id: string) => `/journeys/${id}`, desc: 'Customer/employee journeys' },
];
const configureTools = [
  { label: 'Log Builder', icon: Wand2, path: (id: string) => `/builder/${id}`, desc: 'Build & transform' },
  { label: 'Scheduled Reports', icon: CalendarRange, path: (id: string) => `/scheduled-reports/${id}`, desc: 'Recurring report emails' },
];

// Shell skeleton rendered while the project and event-logs are fetching.
// Mirrors the real page structure (header → stats → tool-cards → log list)
// so the layout is committed immediately and content "pops in" rather than
// the whole page appearing from nothing.
function ProjectDetailSkeleton() {
  return (
    <div>
      {/* Header skeleton */}
      <div className="mb-7">
        <Skeleton className="mb-3 h-3 w-16" />
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1 space-y-2">
            <Skeleton className="h-6 w-56 max-w-xs" />
            <Skeleton className="h-3.5 w-80 max-w-sm" />
            <Skeleton className="h-3 w-32" />
          </div>
          <div className="flex shrink-0 gap-2">
            <Skeleton className="h-8 w-24 rounded-lg" />
            <Skeleton className="h-8 w-28 rounded-lg" />
          </div>
        </div>
      </div>

      {/* Stat cards skeleton */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 mb-7">
        {Array.from({ length: 3 }).map((_, i) => (
          <div key={i} className="stat-card">
            <Skeleton className="h-9 w-9 shrink-0 rounded-lg" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-5 w-20" />
              <Skeleton className="h-3 w-24" />
            </div>
          </div>
        ))}
      </div>

      {/* Tool-cards skeleton — two groups (Analyze + Configure) */}
      <div className="mb-7">
        <Skeleton className="mb-3 h-3.5 w-14" />
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          {Array.from({ length: 2 }).map((_, i) => (
            <div key={i} className="flex items-center gap-3 rounded-xl border border-line bg-surface-2 px-4 py-3" style={{ boxShadow: 'var(--shadow-xs)' }}>
              <Skeleton className="h-9 w-9 shrink-0 rounded-lg" />
              <div className="flex-1 space-y-2">
                <Skeleton className="h-3.5 w-20" />
                <Skeleton className="h-3 w-28" />
              </div>
            </div>
          ))}
        </div>
        <Skeleton className="mb-3 mt-5 h-3.5 w-20" />
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          <div className="flex items-center gap-3 rounded-xl border border-line bg-surface-2 px-4 py-3" style={{ boxShadow: 'var(--shadow-xs)' }}>
            <Skeleton className="h-9 w-9 shrink-0 rounded-lg" />
            <div className="flex-1 space-y-2">
              <Skeleton className="h-3.5 w-20" />
              <Skeleton className="h-3 w-28" />
            </div>
          </div>
        </div>
      </div>

      {/* Event logs skeleton */}
      <div>
        <Skeleton className="mb-3 h-3.5 w-20" />
        <div className="space-y-2.5">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="card p-4">
              <div className="flex items-start gap-3.5">
                <Skeleton className="mt-0.5 h-10 w-10 shrink-0 rounded-xl" />
                <div className="flex-1 space-y-2">
                  <Skeleton className="h-3.5 w-48 max-w-xs" />
                  <Skeleton className="h-3 w-72 max-w-sm" />
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function lastIngestedAt(logs: EventLog[]): Date | null {
  if (logs.length === 0) return null;
  const times = logs.map((l) => new Date(l.created_at).getTime());
  return new Date(Math.max(...times));
}

export default function ProjectDetailPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();

  const { eventLogs, loading: logsLoading, fetchEventLogs, removeEventLog } = useEventLogsStore();
  const setCurrentProject = useProjectsStore((s) => s.setCurrentProject);
  const demoMode = useAuthStore((s) => s.demoMode);
  const addNotification = useUIStore((s) => s.addNotification);

  const [project, setProject] = useState<Project | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    if (!projectId) return;
    setLoadError(null);
    const loadProject = async () => {
      setLoading(true);
      try {
        const p = await projectsApi.get(projectId);
        setProject(p);
        setCurrentProject(p);
      } catch (e) {
        // Stay on the page and say what happened. A bad link used to bounce
        // to the list with no explanation (U-025).
        setLoadError(describeApiError(e, 'Could not load this project.').message);
      } finally {
        setLoading(false);
      }
    };
    loadProject();
    fetchEventLogs(projectId);
  }, [projectId, fetchEventLogs, setCurrentProject, addNotification, navigate]);

  // While any log is processing, poll so the badge updates on its own —
  // and announce the flip to ready/error instead of leaving the user to
  // reload the page on a hunch. (eventLogs deliberately not in deps: its
  // identity changes every poll; the initial statuses are snapshotted.)
  const hasProcessing = eventLogs.some((el) => el.status === 'processing');
  useEffect(() => {
    if (!projectId || !hasProcessing) return;
    const prev = new Map(useEventLogsStore.getState().eventLogs.map((el) => [el.id, el.status]));
    const interval = setInterval(async () => {
      await fetchEventLogs(projectId);
      for (const el of useEventLogsStore.getState().eventLogs) {
        if (prev.get(el.id) === 'processing' && el.status === 'ready') {
          addNotification({
            type: 'success',
            title: `"${el.name}" is ready`,
            message: 'Processing finished — open it to explore the process map.',
          });
        } else if (prev.get(el.id) === 'processing' && el.status === 'error') {
          addNotification({
            type: 'error',
            title: `"${el.name}" failed to process`,
            message: el.error_message ?? undefined,
          });
        }
        prev.set(el.id, el.status);
      }
    }, 3000);
    return () => clearInterval(interval);
  }, [projectId, hasProcessing, fetchEventLogs, addNotification]);

  if (loadError) {
    return <PageError title="Project" backTo="/projects" backLabel="Projects" message={loadError} />;
  }

  if (loading || !project) {
    return <ProjectDetailSkeleton />;
  }

  const readyLogs = eventLogs.filter((el) => el.status === 'ready');
  // An OCEL log stores its object count in total_cases. Objects aren't
  // cases, so they stay out of the project's case total.
  const totalCases = readyLogs
    .filter((el) => el.log_type !== 'ocel')
    .reduce((sum, el) => sum + el.total_cases, 0);
  const totalActivities = readyLogs.reduce((sum, el) => sum + el.total_activities, 0);
  const lastIngested = lastIngestedAt(readyLogs);
  // A project with no logs leads with one call to action. The stat tiles and the
  // analysis tools have nothing to show until a log is in (U-041).
  const emptyProject = !logsLoading && eventLogs.length === 0;

  return (
    <div>
      {/* Project header */}
      <div className="mb-7">
        <PageHeader
          title={project.name}
          description={project.description}
          subtitle={`Created ${format(new Date(project.created_at), 'MMM d, yyyy')}`}
          backTo="/projects"
          backLabel="Projects"
          actions={
            <div className="flex items-center gap-2">
              <ProjectTeamControl project={project} onChange={setProject} />
              <button
                onClick={() => navigate(`/initiatives/${projectId}`)}
                className="btn-secondary"
              >
                <Target size={14} />
                Initiatives
              </button>
              <UploadButton label="Upload log" projectId={projectId!} />
            </div>
          }
        />
        <ProjectSubnav projectId={projectId!} active="logs" />
      </div>

      {/* Stats — three actually-useful tiles (dropped redundant "Event Logs" count) */}
      {!emptyProject && (
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 mb-7">
        <div className="stat-card col-span-1">
          <div className="stat-icon bg-accent/10">
            <BarChart3 size={18} className="text-accent" />
          </div>
          <div>
            <p className="stat-value">{totalCases.toLocaleString()}</p>
            <p className="stat-label">Total Cases</p>
          </div>
        </div>
        <div className="stat-card col-span-1">
          <div className="stat-icon bg-success/10">
            <CircleDot size={18} className="text-success" />
          </div>
          <div>
            <p className="stat-value">{totalActivities.toLocaleString()}</p>
            <p className="stat-label">Unique Activities</p>
          </div>
        </div>
        <div className="stat-card col-span-1">
          <div className="stat-icon bg-warning/10">
            <CalendarRange size={18} className="text-warning" />
          </div>
          <div>
            <p className="stat-value text-[16px]">
              {lastIngested ? format(lastIngested, 'MMM d, yyyy') : 'No data'}
            </p>
            <p className="stat-label">Last ingested</p>
          </div>
        </div>
      </div>
      )}

      {/* Project tools — grouped by purpose */}
      {!emptyProject && (
      <div className="mb-7">
        <h2 className="section-heading mb-3">Analyze</h2>
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          {analyzeTools.map((tool) => (
            <ToolCard key={tool.label} tool={tool} projectId={projectId!} onNavigate={navigate} />
          ))}
        </div>
        <h2 className="section-heading mb-3 mt-5">Configure</h2>
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          {configureTools.map((tool) => (
            <ToolCard key={tool.label} tool={tool} projectId={projectId!} onNavigate={navigate} />
          ))}
        </div>
      </div>
      )}

      {/* Event logs */}
      <div>
        <div className="flex items-center justify-between mb-3">
          {!emptyProject && <h2 className="section-heading">Event logs</h2>}
          {eventLogs.length > 0 && <UploadButton label="Upload new" projectId={projectId!} size="sm" />}
        </div>

        {logsLoading && eventLogs.length === 0 ? (
          <div className="mt-1 space-y-2.5">
            {Array.from({ length: 3 }).map((_, i) => (
              <div key={i} className="card p-4">
                <div className="flex items-start gap-3.5">
                  <Skeleton className="mt-0.5 h-10 w-10 shrink-0 rounded-xl" />
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-3.5 w-48 max-w-xs" />
                    <Skeleton className="h-3 w-72 max-w-sm" />
                  </div>
                </div>
              </div>
            ))}
          </div>
        ) : eventLogs.length === 0 ? (
          <div className="empty-state">
            <div className="empty-state-icon">
              <Upload size={20} />
            </div>
            <h3 className="empty-state-title">
              {demoMode ? 'No demo logs loaded yet' : 'Add your first event log'}
            </h3>
            <p className="empty-state-desc">
              {demoMode
                ? 'Demo data is resetting. Refresh in a moment.'
                : 'Upload a file, connect a system, or start from the sample data. Analyses appear once a log is in.'}
            </p>
            <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
              <UploadButton label="Upload event log" projectId={projectId!} />
              {!demoMode && (
                <>
                  <button onClick={() => navigate('/connectors')} className="btn-secondary">
                    Connect a system
                  </button>
                  <button onClick={() => navigate('/projects?seed=1')} className="btn-secondary">
                    Use sample data
                  </button>
                </>
              )}
            </div>

            {!demoMode && (
              <div className="mx-auto mt-8 max-w-2xl">
                <p className="mb-3 text-[11px] font-semibold uppercase tracking-wider text-fg-faint">
                  What you'll unlock once a log is in
                </p>
                <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                  {[
                    { icon: GitBranch, label: 'Discover', desc: 'Process map, variants & happy paths' },
                    { icon: AlertTriangle, label: 'Performance', desc: 'Bottlenecks, rework & drift' },
                    { icon: CheckCircle2, label: 'Conformance', desc: 'Fitness, SLA & rule checks' },
                    { icon: TrendingUp, label: 'Prediction', desc: 'Cases at risk & automation ROI' },
                    { icon: BarChart3, label: 'Behavior', desc: 'Dotted chart, clusters & social net' },
                    { icon: Target, label: 'Value', desc: 'Health score, KPIs & sustainability' },
                  ].map((c) => (
                    <div
                      key={c.label}
                      className="flex items-start gap-2.5 rounded-lg border border-line bg-surface-1 p-3 text-left"
                    >
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-accent/10">
                        <c.icon size={14} className="text-accent" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-[12px] font-semibold text-fg">{c.label}</p>
                        <p className="mt-0.5 text-[11px] leading-snug text-fg-muted">{c.desc}</p>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-2.5">
            {eventLogs.map((eventLog) => (
              <EventLogCard
                key={eventLog.id}
                eventLog={eventLog}
                onNavigate={() =>
                  navigate(
                    eventLog.log_type === 'ocel'
                      ? `/ocpm/${eventLog.id}`
                      : `/process/${eventLog.id}`,
                  )
                }
                onDelete={async () => {
                  const ok = await confirmDialog({
                    title: `Delete "${eventLog.name}"?`,
                    message: 'All process mining analyses and results derived from this log will be permanently lost.',
                    confirmLabel: 'Delete event log',
                    danger: true,
                  });
                  if (!ok) return;
                  try {
                    await eventLogsApi.delete(eventLog.id);
                    removeEventLog(eventLog.id);
                    addNotification({ type: 'success', title: 'Event log deleted' });
                  } catch {
                    addNotification({ type: 'error', title: 'Failed to delete event log' });
                  }
                }}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function ToolCard({
  tool,
  projectId,
  onNavigate,
}: {
  tool: { label: string; icon: any; path: (id: string) => string; desc: string };
  projectId: string;
  onNavigate: (to: string) => void;
}) {
  return (
    <button
      onClick={() => onNavigate(tool.path(projectId))}
      className="group flex items-center gap-3 rounded-xl border border-line bg-surface-2 px-4 py-3 text-left transition-all duration-150 hover:border-line-strong hover:bg-surface-3"
      style={{ boxShadow: 'var(--shadow-xs)' }}
    >
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-tint transition-colors group-hover:bg-accent/10">
        <tool.icon size={16} className="text-fg-muted transition-colors group-hover:text-accent" />
      </div>
      <div className="min-w-0">
        <p className="text-[13px] font-semibold text-fg leading-tight">{tool.label}</p>
        <p className="text-[12px] text-fg-muted mt-0.5 truncate">{tool.desc}</p>
      </div>
    </button>
  );
}

function EventLogCard({
  eventLog,
  onNavigate,
  onDelete,
}: {
  eventLog: EventLog;
  onNavigate: () => void;
  onDelete: () => void;
}) {
  const navigate = useNavigate();
  const canWrite = useCanWrite();
  const status = statusConfig[eventLog.status];
  const StatusIcon = status.icon;

  const quickActions =
    eventLog.status === 'ready' && eventLog.log_type !== 'ocel'
      ? [
          // ?tab=map: a button that says "Process Map" must open the 2D map —
          // never the City tab that large logs otherwise auto-land on.
          { label: 'Process Map', icon: Activity, path: `/process/${eventLog.id}?tab=map` },
          { label: 'Variants', icon: GitBranch, path: `/variants/${eventLog.id}` },
          { label: 'Bottlenecks', icon: AlertTriangle, path: `/bottlenecks/${eventLog.id}` },
          { label: 'Concept Drift', icon: TrendingUp, path: `/drift/${eventLog.id}` },
          { label: 'Conformance', icon: CheckCircle2, path: `/conformance/${eventLog.id}` },
          { label: 'Root Cause', icon: Search, path: `/root-cause/${eventLog.id}` },
        ]
      : eventLog.status === 'ready' && eventLog.log_type === 'ocel'
        ? [{ label: 'Object-Centric View', icon: Activity, path: `/ocpm/${eventLog.id}` }]
        : [];

  return (
    <div
      className="group card cursor-pointer transition-all duration-150 hover:border-line-strong overflow-hidden"
      style={{ '--tw-shadow': 'var(--shadow-sm)' } as React.CSSProperties}
      onClick={onNavigate}
    >
      <div className="p-4">
        <div className="flex items-start justify-between gap-3">
          {/* Left: icon + info + status — all primary info lives on the left */}
          <div className="flex items-start gap-3.5 min-w-0 flex-1">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-surface-3 mt-0.5">
              <FileText size={16} className="text-fg-muted" />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-[14px] font-semibold text-fg leading-tight truncate">{eventLog.name}</h3>
                <span className={clsx('badge', status.color)}>
                  <StatusIcon size={11} />
                  {status.label}
                </span>
                {eventLog.log_type === 'ocel' && (
                  <span className="badge badge-accent">OCEL</span>
                )}
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12px] text-fg-muted">
                <span>{eventLog.total_events.toLocaleString()} events</span>
                <span className="text-fg-ghost">·</span>
                <span>
                  {eventLog.total_cases.toLocaleString()} {eventLog.log_type === 'ocel' ? 'objects' : 'cases'}
                </span>
                <span className="text-fg-ghost">·</span>
                <span>{eventLog.total_activities} activities</span>
                <span className="text-fg-ghost">·</span>
                <span className="text-fg-faint">
                  {format(new Date(eventLog.created_at), 'MMM d, yyyy')}
                </span>
              </div>
            </div>
          </div>

          {/* Right: delete only. Single action, single purpose. */}
          {canWrite && (
            <button
              onClick={(e) => { e.stopPropagation(); onDelete(); }}
              className="rounded-lg p-1.5 text-fg-faint transition-colors hover:bg-danger/10 hover:text-danger shrink-0"
              title="Delete event log"
              aria-label="Delete event log"
            >
              <Trash2 size={14} />
            </button>
          )}
        </div>
      </div>

      {/* Quick actions bar */}
      {quickActions.length > 0 && (
        <div
          className="flex flex-wrap items-center gap-1.5 border-t border-line/60 bg-surface-1/50 px-4 py-2.5"
          onClick={(e) => e.stopPropagation()}
        >
          {quickActions.map((action) => (
            <button
              key={action.label}
              onClick={() => navigate(action.path)}
              className="flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-[12px] font-medium text-fg-muted transition-colors hover:bg-surface-3 hover:text-fg"
            >
              <action.icon size={12} />
              {action.label}
            </button>
          ))}
          <div className="ml-auto">
            <button
              onClick={onNavigate}
              className="flex items-center gap-1 text-[12px] font-semibold text-accent hover:text-accent-hover transition-colors"
            >
              Open
              <ChevronRight size={13} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
