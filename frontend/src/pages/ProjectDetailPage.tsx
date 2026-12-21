import { useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowRight, ChevronRight, FolderInput, Layers, Lock, Plug, Plus, Trash2, Upload, Wand2 } from 'lucide-react';
import { format } from 'date-fns';
import { projects as projectsApi, eventLogs as eventLogsApi, mining } from '@/api/client';
import { useEventLogsStore, useUIStore, useProjectsStore, useAuthStore, useCanWrite } from '@/store';
import { useWriteLock } from '@/store/authStore';
import type { Project, EventLog } from '@/types';
import { Skeleton } from '@/components/common/LoadingSpinner';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { PageError } from '@/components/common/PageStates';
import { describeApiError } from '@/utils/apiError';
import { Button, ButtonLink, Card, EmptyState, LockNote, Page, PageHeader, Pill, useLockProps, type PillTone } from '@/components/ui';
import ProjectSubnav, { projectSourcesPath } from '@/components/Project/ProjectSubnav';
import { PROJECT_TOOLS, type ProjectTool } from '@/components/Project/projectTools';
import { MenuButton } from '@/components/Project/MenuButton';
import ProjectTeamControl from '@/components/Project/ProjectTeamControl';
import {
  formatRate,
  formatSeconds,
  logBand,
  healthPartsText,
  useWorkspaceMetrics,
} from '@/components/Project/workspaceMetrics';
import SlaTargetControl from '@/components/Project/SlaTargetControl';
import {
  findingPath,
  findingTag,
  findingCounts,
  isPerformanceFinding,
  rankFindings,
  useLogInsights,
  type FindingsState,
} from '@/components/Project/logFindings';
import type { OverviewLogMetrics } from '@/types/dashboardData';
import type { Insight } from '@/types';
import { plural } from '@/utils/format';

const STATUS: Record<EventLog['status'], { label: string; tone: PillTone }> = {
  ready: { label: 'Ready', tone: 'success' },
  processing: { label: 'Processing', tone: 'warning' },
  error: { label: 'Error', tone: 'accent' },
};

const DEMO_PREFIX = /^Demo\s*·\s*/;

/* ── Project tools ──────────────────────────────────────────────────────── */

// The tools card lists the project tools that are not the current tab.
const CARD_TOOLS = PROJECT_TOOLS.filter((t) => t.id !== 'logs');

function ToolLink({ tool, projectId }: { tool: ProjectTool; projectId: string }) {
  return (
    <Link
      to={tool.to(projectId)}
      className="group flex items-center gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-surface-3"
    >
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-[14px] font-medium text-fg">{tool.label}</span>
        <span className="text-[12px] text-fg-muted">{tool.description}</span>
      </span>
      <ChevronRight size={14} aria-hidden className="shrink-0 text-fg-muted" />
    </Link>
  );
}

function ProjectTools({ projectId }: { projectId: string }) {
  return (
    <aside
      aria-labelledby="tools-h"
      className="min-w-0 flex-[1_1_300px] rounded-xl border border-line bg-surface-2 px-2 pb-2 pt-4"
    >
      <h2 id="tools-h" className="mx-3 mb-1.5 text-[15px] font-semibold text-fg">
        Project tools
      </h2>
      {CARD_TOOLS.map((t) => (
        <ToolLink key={t.id} tool={t} projectId={projectId} />
      ))}
    </aside>
  );
}

/* ── Variant counts ─────────────────────────────────────────────────────── */

const variantCache = new Map<string, number>();

/** Number of variants per log, from the count endpoint (no variant list).
 * Asks for the logs on screen one at a time, so a project with several large
 * logs doesn't load them all on the server at once, and remembers the answer. */
function useVariantCounts(logIds: string[]): Record<string, number | null> {
  const key = logIds.join(',');
  const [counts, setCounts] = useState<Record<string, number | null>>({});
  useEffect(() => {
    let live = true;
    const ids = key ? key.split(',') : [];
    setCounts(Object.fromEntries(ids.map((id) => [id, variantCache.get(id) ?? null])));
    (async () => {
      for (const id of ids) {
        if (!live) return;
        if (variantCache.has(id)) continue;
        try {
          const r = await mining.getVariantCount(id);
          variantCache.set(id, r.total_variants);
          if (live) setCounts((c) => ({ ...c, [id]: r.total_variants }));
        } catch {
          /* leave the dash */
        }
      }
    })();
    return () => {
      live = false;
    };
  }, [key]);
  return counts;
}

/* ── Skeleton ───────────────────────────────────────────────────────────── */

function ProjectDetailSkeleton() {
  return (
    <Page gap="md">
      <div className="space-y-2">
        <Skeleton className="h-3 w-16" />
        <Skeleton className="h-7 w-56 max-w-xs" />
        <Skeleton className="h-3.5 w-[420px] max-w-full" />
      </div>
      <Skeleton className="h-10 w-full" />
      <div className="flex flex-wrap items-start gap-5">
        <div className="flex min-w-0 flex-[2_1_560px] flex-col gap-3.5">
          <Skeleton className="h-[230px] w-full rounded-xl" />
          <Skeleton className="h-[160px] w-full rounded-xl" />
        </div>
        <Skeleton className="h-[340px] min-w-0 flex-[1_1_300px] rounded-xl" />
      </div>
    </Page>
  );
}

/* ── Page ───────────────────────────────────────────────────────────────── */

export default function ProjectDetailPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();

  const { eventLogs, loading: logsLoading, fetchEventLogs, removeEventLog } = useEventLogsStore();
  const setCurrentProject = useProjectsStore((s) => s.setCurrentProject);
  const demoMode = useAuthStore((s) => s.demoMode);
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const addNotification = useUIStore((s) => s.addNotification);

  const [project, setProject] = useState<Project | null>(null);
  const [loading, setLoading] = useState(true);
  // Uploads left at the column mapping step (P2-2). Lists and pickers leave
  // them out; here they get Resume and Delete.
  const [unbuilt, setUnbuilt] = useState<EventLog[]>([]);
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
        // Stay on the page and say what happened (U-025).
        setLoadError(describeApiError(e, 'Could not load this project.').message);
      } finally {
        setLoading(false);
      }
    };
    loadProject();
    fetchEventLogs(projectId);
    eventLogsApi
      .listUnbuilt(projectId)
      .then(setUnbuilt)
      .catch(() => setUnbuilt([]));
  }, [projectId, fetchEventLogs, setCurrentProject]);

  // While any log is processing, poll so the status updates on its own and
  // announce the flip to ready or error. (eventLogs is deliberately not in
  // deps: its identity changes every poll.)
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
            message: 'Processing finished. Open it to explore the process map.',
          });
        } else if (prev.get(el.id) === 'processing' && el.status === 'error') {
          addNotification({ type: 'error', title: `"${el.name}" failed to process`, message: el.error_message ?? undefined });
        }
        prev.set(el.id, el.status);
      }
    }, 3000);
    return () => clearInterval(interval);
  }, [projectId, hasProcessing, fetchEventLogs, addNotification]);

  // The store can still hold another project's logs for a moment.
  const logs = useMemo(() => eventLogs.filter((l) => l.project_id === projectId), [eventLogs, projectId]);
  const measurable = useMemo(
    () => logs.filter((l) => l.status === 'ready' && l.log_type !== 'ocel').map((l) => l.id),
    [logs],
  );
  // Each log against its own target. The Overview's SLA chip only changes
  // the Overview, so a log's health here matches Process health.
  const { metrics, loading: metricsLoading } = useWorkspaceMetrics(null, measurable.length > 0);
  const insights = useLogInsights(measurable);
  const variants = useVariantCounts(measurable);

  if (loadError) {
    return <PageError title="Project" backTo="/projects" backLabel="Projects" message={loadError} />;
  }
  if (loading || !project) return <ProjectDetailSkeleton />;

  const isDemo = DEMO_PREFIX.test(project.name);
  const title = isDemo ? project.name.replace(DEMO_PREFIX, '') : project.name;
  const created = format(new Date(project.created_at), 'MMM d, yyyy');
  const emptyProject = !logsLoading && logs.length === 0;

  const deleteLog = async (log: EventLog) => {
    const ok = await confirmDialog({
      title: `Delete "${log.name}"?`,
      message: 'All process mining analyses and results derived from this log will be permanently lost.',
      confirmLabel: 'Delete event log',
      danger: true,
    });
    if (!ok) return;
    try {
      await eventLogsApi.delete(log.id);
      removeEventLog(log.id);
      addNotification({ type: 'success', title: 'Event log deleted' });
    } catch {
      addNotification({ type: 'error', title: 'Failed to delete event log' });
    }
  };

  const discardUnbuilt = async (log: EventLog) => {
    const ok = await confirmDialog({
      title: `Delete the upload "${log.name}"?`,
      message: 'Its columns were never mapped, so it has no cases yet. The uploaded file is deleted.',
      confirmLabel: 'Delete upload',
      danger: true,
    });
    if (!ok) return;
    try {
      await eventLogsApi.delete(log.id);
      setUnbuilt((list) => list.filter((l) => l.id !== log.id));
      addNotification({ type: 'success', title: 'Upload deleted' });
    } catch {
      addNotification({ type: 'error', title: "Couldn't delete the upload" });
    }
  };

  // One way in for every kind of new log: a file, a connected system, tables
  // joined in the log builder, or an object-centric (OCEL) log.
  const uploadButton = canWrite ? (
    <MenuButton
      label="Add a log"
      variant="primary"
      size="lg"
      icon={<Plus size={15} aria-hidden />}
      items={[
        { key: 'upload', label: 'Upload a file', hint: 'CSV, XES or Excel', icon: <Upload size={14} aria-hidden />, onSelect: () => navigate(`/upload/${project.id}`) },
        { key: 'connect', label: 'Connect a system', hint: 'A database, SAP, Jira, Salesforce and more', icon: <Plug size={14} aria-hidden />, onSelect: () => navigate(`/projects/${project.id}/connect`) },
        { key: 'build', label: 'Build from tables', hint: 'Join tables in the log builder', icon: <Wand2 size={14} aria-hidden />, onSelect: () => navigate(`/builder/${project.id}`) },
        { key: 'ocel', label: 'Object-centric log (OCEL)', hint: 'Orders, items and invoices linked in one log', icon: <Layers size={14} aria-hidden />, onSelect: () => navigate(`/ocpm?project=${project.id}&upload=1`) },
      ]}
    />
  ) : demoMode ? (
    // The public demo refuses uploads. Keep the button so people see where it lives.
    <Button variant="primary" size="lg" lockReason={writeLock} icon={<Lock size={14} />}>
      Add a log
    </Button>
  ) : null;

  return (
    <Page gap="md">
      <PageHeader
        breadcrumb={[{ label: 'Projects', to: '/projects' }]}
        documentTitle={title}
        title={
          <span className="flex flex-wrap items-center gap-2.5">
            {title}
            {isDemo && (
              <span className="rounded-full border border-line-strong px-2 py-px text-[12px] font-medium tracking-normal text-fg-secondary">
                Demo
              </span>
            )}
          </span>
        }
        subtitle={
          <span className="block max-w-[720px] leading-normal">
            {project.description ? `${project.description.replace(/\s*\.?\s*$/, '.')} ` : ''}Created {created}.
          </span>
        }
        actions={
          <>
            <ProjectTeamControl project={project} onChange={setProject} />
            {uploadButton}
          </>
        }
      />

      <ProjectSubnav projectId={project.id} active="logs" className="" />
      {!canWrite && demoMode && <LockNote reason={writeLock} />}

      <div className="flex flex-wrap items-start gap-5">
        <div className="flex min-w-0 flex-[2_1_560px] flex-col gap-3.5">
          {unbuilt.map((log) => (
            <UnbuiltUpload
              key={log.id}
              log={log}
              onResume={canWrite ? () => navigate(`/upload/${log.project_id}?resume=${encodeURIComponent(log.id)}`) : undefined}
              onDelete={canWrite ? () => void discardUnbuilt(log) : undefined}
            />
          ))}
          {logsLoading && logs.length === 0 ? (
            <>
              <Skeleton className="h-[230px] w-full rounded-xl" />
              <Skeleton className="h-[160px] w-full rounded-xl" />
            </>
          ) : emptyProject ? (
            <EmptyState
              icon={Upload}
              title={demoMode ? 'No demo logs loaded yet' : 'Add your first event log'}
              description={
                demoMode
                  ? 'Demo data is resetting. Refresh in a moment.'
                  : 'Upload a file, connect a system, or start from the sample data. Analyses appear once a log is in.'
              }
              action={
                canWrite ? (
                  <>
                    <Button variant="primary" icon={<Upload size={14} />} onClick={() => navigate(`/upload/${project.id}`)}>
                      Upload event log
                    </Button>
                    <ButtonLink to={projectSourcesPath(project.id)} icon={<FolderInput size={14} />}>
                      Connect a system
                    </ButtonLink>
                    <ButtonLink to="/projects?seed=1">Use sample data</ButtonLink>
                  </>
                ) : undefined
              }
            />
          ) : (
            logs.map((log) => (
              <LogBlock
                key={log.id}
                log={log}
                metrics={metrics?.logs.find((m) => m.event_log_id === log.id) ?? null}
                metricsLoading={metricsLoading && !metrics}
                variants={variants[log.id] ?? null}
                insights={insights}
                onDelete={canWrite ? () => void deleteLog(log) : undefined}
              />
            ))
          )}

          {!emptyProject && (canWrite || demoMode) && (
            <AddLogDropZone
              disabled={!canWrite}
              lock={writeLock}
              onFile={(file) => navigate(`/upload/${project.id}`, { state: { file } })}
              onBrowse={() => navigate(`/upload/${project.id}`)}
            />
          )}
        </div>

        <ProjectTools projectId={project.id} />
      </div>
    </Page>
  );
}

/* ── Upload left at the mapping step ───────────────────────────────────── */

function UnbuiltUpload({ log, onResume, onDelete }: { log: EventLog; onResume?: () => void; onDelete?: () => void }) {
  const uploaded = format(new Date(log.created_at.includes('T') ? log.created_at : log.created_at.replace(' ', 'T')), 'MMM d');
  return (
    <Card className="flex flex-wrap items-center gap-x-4 gap-y-2 border-dashed px-4 py-3">
      <div className="flex min-w-0 flex-[1_1_280px] flex-col gap-1">
        <span className="flex flex-wrap items-center gap-2">
          <span className="truncate font-mono text-[14px] font-medium text-fg">{log.name}</span>
          <Pill tone="warning" shape="tag">
            Not built yet
          </Pill>
        </span>
        <span className="text-[13px] leading-normal text-fg-secondary">
          Uploaded {uploaded}. The columns were never mapped, so it has no cases. Unbuilt uploads are deleted after 7 days.
        </span>
      </div>
      {(onResume || onDelete) && (
        <div className="flex shrink-0 gap-2">
          {onDelete && (
            <Button variant="ghost" icon={<Trash2 size={14} />} onClick={onDelete}>
              Delete
            </Button>
          )}
          {onResume && (
            <Button variant="primary" onClick={onResume}>
              Resume
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}

/* ── Add another log ────────────────────────────────────────────────────── */

const ACCEPT_EXT = '.csv,.xes,.xmlocel,.json,.jsonocel';

/** Dashed drop target under the log cards. A dropped or picked file goes to
 * the upload page, which uploads it and opens the column mapping. */
function AddLogDropZone({
  disabled,
  lock,
  onFile,
  onBrowse,
}: {
  disabled: boolean;
  lock: string | null;
  onFile: (file: File) => void;
  onBrowse: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const locked = useLockProps(disabled ? lock : null);

  const onDragOver = (e: DragEvent) => {
    if (disabled) return;
    e.preventDefault();
    setOver(true);
  };
  const onDrop = (e: DragEvent) => {
    if (disabled) return;
    e.preventDefault();
    setOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file) onFile(file);
  };

  return (
    <>
      <button
        type="button"
        {...locked.props}
        onClick={() => (input.current ? input.current.click() : onBrowse())}
        onDragOver={onDragOver}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
        className={`flex flex-col items-center gap-1 rounded-xl border-[1.5px] border-dashed p-[22px] text-center text-[13px] text-fg-secondary transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40 aria-disabled:cursor-not-allowed aria-disabled:opacity-60 ${
          over ? 'border-accent bg-accent-soft' : 'border-line-strong [&:not([aria-disabled])]:hover:bg-surface-2'
        }`}
      >
        <span className="text-[14px] font-medium text-fg">Add another log to this project</span>
        <span>
          {disabled
            ? 'Upload is off in the demo'
            : 'Drop a CSV, XES or OCEL file, or join tables with the Log builder'}
        </span>
        {locked.description}
      </button>
      {!disabled && (
        <input
          ref={input}
          type="file"
          accept={ACCEPT_EXT}
          className="hidden"
          tabIndex={-1}
          aria-hidden
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (file) onFile(file);
          }}
        />
      )}
    </>
  );
}

/* ── Finding counts ─────────────────────────────────────────────────────── */

// Insights carry no count field, so read it from the description, e.g.
// "744 out of 1050 cases", "in the 1,046 cases of 1,500", "500 cases show".
const COUNT_RE = /(\d[\d,]*)\s+(?:(?:out\s+)?of\s+\d[\d,]*\s+)?(cases?|events?|runs?)\b/i;

function findingCount(f: Insight): string | null {
  const m = COUNT_RE.exec(f.description ?? '');
  if (!m) return null;
  const n = Number(m[1].replace(/,/g, ''));
  if (!Number.isFinite(n)) return null;
  const unit = m[2].toLowerCase().replace(/s$/, '');
  return `${n.toLocaleString()} ${n === 1 ? unit : `${unit}s`}`;
}

/* ── One log: summary card and its findings ─────────────────────────────── */

function LogBlock({
  log,
  metrics,
  metricsLoading,
  variants,
  insights,
  onDelete,
}: {
  log: EventLog;
  metrics: OverviewLogMetrics | null;
  metricsLoading: boolean;
  variants: number | null;
  insights: FindingsState;
  onDelete?: () => void;
}) {
  const isOcel = log.log_type === 'ocel';
  const ready = log.status === 'ready';
  const status = STATUS[log.status];
  // ?sla=<log id> (Ctrl K "Change SLA target") opens that log's target editor.
  const [search] = useSearchParams();
  const slaLogId = search.get('sla');
  const openPath = isOcel ? `/ocpm/${log.id}` : `/process/${log.id}`;
  const findings = insights[log.id];
  const ranked = Array.isArray(findings) ? rankFindings(findings) : [];
  // The same counts as the log page: the API sends them with the findings.
  const counts = Array.isArray(findings) ? findingCounts(log.id) : undefined;
  const perfCount = counts ? counts.performance : ranked.filter(isPerformanceFinding).length;
  const totalFindings = counts ? counts.findings : Array.isArray(findings) ? findings.length : ranked.length;
  const band = metrics ? logBand(metrics) : null;

  const meta = [
    `${plural(log.total_events, 'event')}`,
    `${log.total_cases.toLocaleString()} ${isOcel ? 'objects' : 'cases'}`,
    `${plural(log.total_activities, 'activity', 'activities')}`,
    `ingested ${format(new Date(log.created_at), 'MMM d, yyyy')}`,
  ].join(' · ');

  return (
    <>
      <Card aria-label={log.name}>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3 px-5 py-[18px]">
          <div className="flex min-w-0 flex-[1_1_320px] flex-col gap-1">
            <div className="flex min-w-0 flex-wrap items-center gap-2.5">
              <h2 className="truncate font-mono text-[17px] font-medium text-fg">{log.name}</h2>
              <Pill tone={status.tone}>{status.label}</Pill>
              {isOcel && (
                <Pill tone="info" shape="tag" className="font-medium">
                  Object-centric
                </Pill>
              )}
            </div>
            <span className="text-[13px] text-fg-secondary">{meta}</span>
            {log.status === 'error' && log.error_message && (
              <span className="text-[13px] text-accent-strong">{log.error_message}</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            {onDelete && (
              <Button
                variant="ghost"
                size="lg"
                iconOnly
                aria-label={`Delete ${log.name}`}
                title="Delete event log"
                onClick={onDelete}
                icon={<Trash2 size={15} />}
              />
            )}
            {ready && (
              <ButtonLink to={openPath} variant="primary" size="lg" className="px-4">
                Open log
                <ArrowRight size={15} aria-hidden />
              </ButtonLink>
            )}
          </div>
        </div>

        {ready && !isOcel && (
          <>
            <dl className="m-0 grid grid-cols-[repeat(auto-fit,minmax(130px,1fr))] border-t border-line-divider">
              <Metric label="Health" loading={metricsLoading}>
                {band && metrics?.health_score != null ? (
                  <Link
                    to={`/health/${log.id}`}
                    title={healthPartsText(metrics) ?? undefined}
                    className="flex items-baseline gap-1.5 rounded text-fg underline-offset-4 hover:underline"
                  >
                    <span>{Math.round(metrics.health_score)}</span>
                    <span className={`text-[12px] font-medium ${band.text}`}>{band.label}</span>
                    <span className="sr-only">. {healthPartsText(metrics)}. Open the breakdown.</span>
                  </Link>
                ) : (
                  '—'
                )}
              </Metric>
              <Metric label="Median cycle" loading={metricsLoading}>
                {formatSeconds(metrics?.median_cycle_time_s)}
              </Metric>
              <Metric label="Over the target" loading={metricsLoading}>
                {formatRate(metrics?.sla_breach_rate)}
              </Metric>
              <Metric label="Rework" loading={metricsLoading}>
                {formatRate(metrics?.rework_rate)}
              </Metric>
              <Metric label="Variants" loading={variants === null && !metrics && metricsLoading} last>
                {variants !== null ? variants.toLocaleString() : '—'}
              </Metric>
            </dl>
            <SlaTargetControl logId={log.id} metrics={metrics} openOnLoad={slaLogId === log.id} />
            <nav
              aria-label={`Jump to a view of ${log.name}`}
              className="flex flex-wrap items-center gap-2 border-t border-line-divider bg-surface-1 px-5 py-3.5"
            >
              <span className="mr-1 text-[12px] text-fg-muted">Jump to</span>
              <JumpLink to={`/process/${log.id}?tab=map`}>Map</JumpLink>
              <JumpLink to={`/variants/${log.id}`}>Variants</JumpLink>
              <JumpLink
                to={`/bottlenecks/${log.id}`}
                badge={
                  perfCount > 0 ? (
                    <Pill tone="critical" shape="count" aria-label={`${plural(perfCount, 'bottleneck')}`}>
                      {perfCount}
                    </Pill>
                  ) : undefined
                }
              >
                Performance
              </JumpLink>
              <JumpLink to={`/conformance/${log.id}`}>Conformance</JumpLink>
              <JumpLink to={`/process/${log.id}?tab=cases`}>Cases</JumpLink>
              <JumpLink to={`/process/${log.id}?tab=analysis`}>All analyses</JumpLink>
            </nav>
          </>
        )}
      </Card>

      {ready && !isOcel && <Findings log={log} state={findings} ranked={ranked} total={totalFindings} />}
    </>
  );
}

function Metric({
  label,
  loading,
  last = false,
  children,
}: {
  label: string;
  loading: boolean;
  last?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={`flex flex-col gap-1 px-5 py-3.5 ${last ? '' : 'border-r border-line-divider'}`}>
      <dt className="text-[12px] text-fg-muted">{label}</dt>
      <dd className="m-0 text-[22px] font-semibold tabular-nums text-fg">
        {loading ? <span className="skeleton mt-1 block h-6 w-16" aria-label="Loading" /> : children}
      </dd>
    </div>
  );
}

function JumpLink({ to, badge, children }: { to: string; badge?: ReactNode; children: ReactNode }) {
  return (
    <Link
      to={to}
      className="flex h-[30px] items-center gap-1.5 rounded-[7px] border border-line-strong bg-surface-2 px-2.5 text-[13px] text-fg transition-colors hover:bg-surface-3"
    >
      {children}
      {badge}
    </Link>
  );
}

function Findings({
  log,
  state,
  ranked,
  total,
}: {
  log: EventLog;
  state: FindingsState[string] | undefined;
  ranked: ReturnType<typeof rankFindings>;
  /** Every finding in the log, notes included, as the log page counts them. */
  total: number;
}) {
  const headingId = `fd-${log.id}`;
  const shown = ranked.slice(0, 3);
  const more = total - shown.length;
  return (
    <Card aria-labelledby={headingId} className="px-5 pb-1.5 pt-4">
      <div className="mb-1 flex items-baseline justify-between gap-3">
        <h2 id={headingId} className="text-[15px] font-semibold text-fg">
          Findings in <span className="font-mono font-medium">{log.name}</span>
        </h2>
        {more > 0 && (
          <Link
            to={`/process/${log.id}?tab=analysis`}
            className="shrink-0 text-[13px] font-medium text-fg hover:text-accent-strong"
          >
            All {total} →
          </Link>
        )}
      </div>
      {state === undefined || state === 'loading' ? (
        <div className="space-y-3 py-3" aria-label="Loading findings" role="status">
          {[0, 1, 2].map((i) => (
            <div key={i} className="flex items-center gap-3">
              <div className="skeleton h-4 w-14" />
              <div className="skeleton h-3.5 flex-1" />
            </div>
          ))}
        </div>
      ) : state === 'error' ? (
        <p className="py-3 text-[13px] text-fg-muted">Findings didn't load. Open the log to run the analyses.</p>
      ) : shown.length === 0 ? (
        <p className="py-3 text-[13px] text-fg-muted">Nothing stands out in this log.</p>
      ) : (
        <ul>
          {shown.map((f, i) => {
            const tag = findingTag(f);
            const count = findingCount(f);
            return (
              <li key={`${f.category}-${i}`} className="border-b border-line-divider last:border-b-0">
                <Link to={findingPath(log.id, f)} className="group flex items-center gap-3 py-3">
                  <Pill tone={tag.tone} shape="tag">
                    {tag.label}
                  </Pill>
                  <span className="min-w-0 flex-1 text-[14px] text-fg group-hover:text-accent-strong">{f.title}</span>
                  {count && <span className="shrink-0 text-[12px] text-fg-muted">{count}</span>}
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
