import { useEffect, useMemo, useRef, useState } from 'react';
import DemoWelcome, { DEMO_WELCOME_KEY, demoWelcomeDismissed } from '@/components/Onboarding/DemoWelcome';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import {
  Download,
  FlaskConical,
  FolderKanban,
  Lock,
  MoreHorizontal,
  Plus,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { format } from 'date-fns';
import type { Project, ProjectExportManifest } from '@/types';
import { useProjectsStore, useUIStore, useAuthStore, useCanWrite, useCanDeleteProject } from '@/store';
import { useWriteLock } from '@/store/authStore';
import Modal from '@/components/common/Modal';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { projects as projectsApi, eventLogs as eventLogsApi } from '@/api/client';
import OnboardingWizard from '@/components/Onboarding/OnboardingWizard';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { markOnboardingStep } from '@/utils/onboarding';
import { Button, Card, Dot, EmptyState, Input, Page, PageHeader, Pill, Table, Textarea, LockNote, num } from '@/components/ui';
import { MenuButton } from '@/components/Project/MenuButton';
import {
  groupBand,
  plural,
  readSlaDays,
  slaSourceText,
  useWorkspaceMetrics,
  weightedHealth,
} from '@/components/Project/workspaceMetrics';
import type { OverviewLogMetrics } from '@/types/dashboardData';

// ─── Filters ──────────────────────────────────────────────────────────────

// The keys stay as they were so links from the Overview (?filter=has_cost)
// keep working.
type FilterKey = 'all' | 'has_logs' | 'has_cost' | 'has_ocel' | 'empty';

interface FilterDef {
  key: FilterKey;
  label: string;
  description: string;
  matches: (p: Project) => boolean;
}

const FILTERS: FilterDef[] = [
  { key: 'all', label: 'All', description: 'Every project you can see', matches: () => true },
  {
    key: 'has_logs',
    label: 'With logs',
    description: 'At least one uploaded event log',
    matches: (p) => (p.event_log_count ?? 0) > 0,
  },
  {
    key: 'has_cost',
    label: 'Cost-tracked',
    description: 'At least one log with a mapped cost column',
    matches: (p) => (p.cost_log_count ?? 0) > 0,
  },
  {
    key: 'has_ocel',
    label: 'Object-centric',
    description: 'At least one object-centric event log',
    matches: (p) => (p.ocel_log_count ?? 0) > 0,
  },
  {
    key: 'empty',
    label: 'Empty',
    description: 'Projects with no event logs yet',
    matches: (p) => (p.event_log_count ?? 0) === 0,
  },
];

function isFilterKey(v: string | null): v is FilterKey {
  return !!v && FILTERS.some((f) => f.key === v);
}

const TIP_KEY = 'flowminer-projects-tip-dismissed';
const ONBOARDING_KEY = 'flowminer-onboarding-minimized';

export default function ProjectsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { projects, loading, fetchProjects, createProject, deleteProject } = useProjectsStore();
  const demoMode = useAuthStore((s) => s.demoMode);
  // Viewers (and the demo user, who is one) can't create or delete.
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const canDeleteProject = useCanDeleteProject();
  const addNotification = useUIStore((s) => s.addNotification);

  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [newProjectName, setNewProjectName] = useState('');
  const [newProjectDescription, setNewProjectDescription] = useState('');
  const [creating, setCreating] = useState(false);
  const [seedingLoading, setSeedingLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [exportingId, setExportingId] = useState<string | null>(null);
  const [importing, setImporting] = useState(false);
  const importInputRef = useRef<HTMLInputElement>(null);
  const [welcomeDismissed, setWelcomeDismissed] = useState(demoWelcomeDismissed);
  const dismissWelcome = () => {
    setWelcomeDismissed(true);
    try {
      localStorage.setItem(DEMO_WELCOME_KEY, '1');
    } catch {
      /* private mode: hidden for this visit */
    }
  };
  const [tipDismissed, setTipDismissed] = useState(() => {
    try {
      return !!localStorage.getItem(TIP_KEY);
    } catch {
      return false;
    }
  });

  // Cases and health per project come from the same per-log metrics the
  // Overview uses, grouped by project.
  const hasLogs = projects.some((p) => (p.event_log_count ?? 0) > 0);
  const { metrics, loading: metricsLoading } = useWorkspaceMetrics(readSlaDays(), hasLogs);
  const logsByProject = useMemo(() => {
    const m = new Map<string, OverviewLogMetrics[]>();
    for (const l of metrics?.logs ?? []) {
      const list = m.get(l.project_id) ?? [];
      list.push(l);
      m.set(l.project_id, list);
    }
    return m;
  }, [metrics]);

  // Active filter lives in the URL so deep-links from Overview / Initiatives
  // can drop the user straight into a filtered view.
  const filterParam = searchParams.get('filter');
  const activeFilter: FilterKey = isFilterKey(filterParam) ? filterParam : 'all';

  const setActiveFilter = (key: FilterKey) => {
    const next = new URLSearchParams(searchParams);
    if (key === 'all') next.delete('filter');
    else next.set('filter', key);
    setSearchParams(next, { replace: true });
  };

  const filteredProjects = useMemo(() => {
    const def = FILTERS.find((f) => f.key === activeFilter) ?? FILTERS[0];
    let out = projects.filter(def.matches);
    const q = searchQuery.trim().toLowerCase();
    if (q) {
      out = out.filter((p) => p.name.toLowerCase().includes(q) || (p.description || '').toLowerCase().includes(q));
    }
    return out;
  }, [projects, searchQuery, activeFilter]);

  const filterCounts = useMemo(() => {
    const counts: Record<FilterKey, number> = { all: projects.length, has_logs: 0, has_cost: 0, has_ocel: 0, empty: 0 };
    for (const p of projects) {
      for (const f of FILTERS) {
        if (f.key !== 'all' && f.matches(p)) counts[f.key]++;
      }
    }
    return counts;
  }, [projects]);

  // Onboarding visibility is tri-state: null = automatic (open only while the
  // workspace is empty), true/false = the user's explicit choice through
  // dismiss or "Getting started". An explicit minimize persists.
  const [onboardingChoice, setOnboardingChoice] = useState<boolean | null>(() =>
    localStorage.getItem(ONBOARDING_KEY) ? false : null,
  );
  const onboardingHandled = useRef(false);
  // Where to go after the create dialog saves. null means the project page.
  const afterCreateRef = useRef<'upload' | null>(null);

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  useEffect(() => {
    if (onboardingHandled.current) return;
    if (searchParams.get('seed') === '1') {
      onboardingHandled.current = true;
      searchParams.delete('seed');
      setSearchParams(searchParams, { replace: true });
      void handleSeedSample();
    } else if (searchParams.get('new') === '1') {
      onboardingHandled.current = true;
      searchParams.delete('new');
      // "New project + upload" goes on to the upload page once the project exists.
      afterCreateRef.current = searchParams.get('next') === 'upload' ? 'upload' : null;
      searchParams.delete('next');
      setSearchParams(searchParams, { replace: true });
      setCreateModalOpen(true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const openCreate = (thenUpload = false) => {
    afterCreateRef.current = thenUpload ? 'upload' : null;
    setCreateModalOpen(true);
  };

  const closeCreate = () => {
    afterCreateRef.current = null;
    setCreateModalOpen(false);
    setNewProjectName('');
    setNewProjectDescription('');
  };

  const handleCreate = async () => {
    if (!newProjectName.trim()) return;
    setCreating(true);
    try {
      const project = await createProject({
        name: newProjectName.trim(),
        description: newProjectDescription.trim() || undefined,
      });
      setCreateModalOpen(false);
      setNewProjectName('');
      setNewProjectDescription('');
      addNotification({ type: 'success', title: 'Project created', message: `"${project.name}" is ready.` });
      const goUpload = afterCreateRef.current === 'upload';
      afterCreateRef.current = null;
      navigate(goUpload ? `/upload/${project.id}` : `/projects/${project.id}`);
    } catch {
      addNotification({ type: 'error', title: 'Failed to create project' });
    } finally {
      setCreating(false);
    }
  };

  const handleSeedSample = async () => {
    setSeedingLoading(true);
    try {
      const project = await projectsApi.seedSample();
      markOnboardingStep('sample');
      await fetchProjects();
      addNotification({ type: 'success', title: 'Sample project loaded', message: `"${project.name}" is ready to explore.` });
      // Land on a mined process map rather than an empty-feeling project page.
      try {
        const logs = await eventLogsApi.list(project.id);
        const ready = logs.find((l) => l.status === 'ready') ?? logs[0];
        if (ready) {
          navigate(`/process/${ready.id}`);
          return;
        }
      } catch {
        /* fall back to the project page below */
      }
      navigate(`/projects/${project.id}`);
    } catch {
      addNotification({ type: 'error', title: 'Failed to load sample data' });
    } finally {
      setSeedingLoading(false);
    }
  };

  const handleDelete = async (projectId: string, projectName: string) => {
    const ok = await confirmDialog({
      title: `Delete project "${projectName}"?`,
      message: 'All of its event logs, analyses, dashboards and KPIs are permanently removed. This cannot be undone.',
      confirmLabel: 'Delete project',
      danger: true,
    });
    if (!ok) return;
    try {
      await deleteProject(projectId);
      addNotification({ type: 'success', title: 'Project deleted' });
    } catch {
      addNotification({ type: 'error', title: 'Failed to delete project' });
    }
  };

  // Download the project manifest (metadata, dashboards, alerts, KPIs,
  // initiatives, action rules). Event-log files are referenced by checksum,
  // not embedded, and are re-uploaded after import.
  const handleExport = async (projectId: string, projectName: string) => {
    setExportingId(projectId);
    try {
      await projectsApi.downloadExport(projectId, projectName);
      addNotification({
        type: 'success',
        title: 'Project exported',
        message: 'Manifest downloaded. Event-log files are referenced by checksum, so re-upload them after import.',
      });
    } catch {
      addNotification({ type: 'error', title: 'Failed to export project' });
    } finally {
      setExportingId(null);
    }
  };

  const handleImportFile = async (file: File) => {
    setImporting(true);
    try {
      const text = await file.text();
      let manifest: ProjectExportManifest;
      try {
        manifest = JSON.parse(text) as ProjectExportManifest;
      } catch {
        addNotification({
          type: 'error',
          title: 'Invalid manifest',
          message: 'The selected file is not valid FlowMiner project JSON.',
        });
        return;
      }
      const result = await projectsApi.import(manifest);
      await fetchProjects();
      const counts = result.imported;
      addNotification({
        type: 'success',
        title: 'Project imported',
        message:
          `Restored ${plural(counts.event_logs, 'log')}, ${plural(counts.dashboards, 'dashboard')}, ` +
          `${plural(counts.alerts, 'alert')}. ${result.notice}`,
      });
      navigate(`/projects/${result.project_id}`);
    } catch {
      addNotification({ type: 'error', title: 'Failed to import project' });
    } finally {
      setImporting(false);
    }
  };

  if (loading && projects.length === 0) {
    return <LoadingSpinner size="lg" text="Loading projects…" fullPage />;
  }

  const showOnboarding = onboardingChoice ?? projects.length === 0;
  const totalLogs = projects.reduce((s, p) => s + (p.event_log_count ?? 0), 0);
  const totalOcel = projects.reduce((s, p) => s + (p.ocel_log_count ?? 0), 0);
  const starter = projects.find((p) => /running example/i.test(p.name) && (p.event_log_count ?? 0) > 0);
  // Demo visitors get the welcome panel instead of the one-line tip (P1-3).
  const showWelcome = demoMode && !welcomeDismissed && projects.length > 0;
  const showTip = !!starter && !tipDismissed && !showOnboarding && !showWelcome;

  // "Open it" goes to the starter's process map, not its project page.
  const openStarter = async () => {
    if (!starter) return;
    try {
      const logs = await eventLogsApi.list(starter.id);
      const ready = logs.find((l) => l.status === 'ready' && l.log_type !== 'ocel');
      if (ready) {
        navigate(`/process/${ready.id}`);
        return;
      }
    } catch {
      /* fall back to the project page */
    }
    navigate(`/projects/${starter.id}`);
  };

  const dismissTip = () => {
    setTipDismissed(true);
    try {
      localStorage.setItem(TIP_KEY, '1');
    } catch {
      /* ignore */
    }
  };

  const toggleOnboarding = () => {
    if (showOnboarding) {
      setOnboardingChoice(false);
      localStorage.setItem(ONBOARDING_KEY, '1');
    } else {
      setOnboardingChoice(true);
      localStorage.removeItem(ONBOARDING_KEY);
    }
  };

  const headerActions = (
    <>
      {canWrite ? (
        <MenuButton
          label="Upload a log"
          align="right"
          heading="Upload to which project?"
          items={[
            ...projects.map((p) => ({
              key: p.id,
              label: p.name,
              onSelect: () => navigate(`/upload/${p.id}`),
            })),
            { key: '__new', label: 'A new project…', icon: <Plus size={14} />, onSelect: () => openCreate(true) },
          ]}
        />
      ) : writeLock ? (
        <Button size="lg" lockReason={writeLock} icon={<Lock size={14} />}>
          Upload a log
        </Button>
      ) : null}
      {canWrite ? (
        <Button variant="primary" size="lg" onClick={() => openCreate(false)}>
          New project
        </Button>
      ) : writeLock ? (
        <Button variant="primary" size="lg" lockReason={writeLock}>
          New project
        </Button>
      ) : null}
      <MenuButton
        iconOnly
        ariaLabel="More project actions"
        icon={<MoreHorizontal size={16} />}
        variant="ghost"
        items={[
          {
            key: 'guide',
            label: showOnboarding ? 'Hide getting started' : 'Getting started',
            icon: <Sparkles size={14} />,
            onSelect: toggleOnboarding,
          },
          ...(canWrite
            ? [
                {
                  key: 'sample',
                  label: seedingLoading ? 'Loading sample data…' : 'Load sample data',
                  hint: 'A ready-made project to explore',
                  icon: <FlaskConical size={14} />,
                  disabled: seedingLoading,
                  onSelect: () => void handleSeedSample(),
                },
                {
                  key: 'import',
                  label: importing ? 'Importing…' : 'Import a project',
                  hint: 'From an exported .flowminer.json file',
                  icon: <Upload size={14} />,
                  disabled: importing,
                  onSelect: () => importInputRef.current?.click(),
                },
              ]
            : []),
        ]}
      />
    </>
  );

  return (
    <Page gap="md">
      <PageHeader
        title="Projects"
        subtitle={
          <>
            {plural(projects.length, 'project')} · {plural(totalLogs, 'event log')}
            {totalOcel > 0 && <>, {totalOcel === 1 ? '1 of them' : `${totalOcel} of them`} object-centric</>}
          </>
        }
        actions={headerActions}
      />
      {!canWrite && <LockNote reason={writeLock} />}

      <input
        ref={importInputRef}
        type="file"
        accept=".json,application/json"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) void handleImportFile(file);
          // Reset so selecting the same file again re-triggers onChange.
          e.target.value = '';
        }}
      />

      {showOnboarding && (
        <OnboardingWizard onDismiss={toggleOnboarding} onNavigate={(path) => navigate(path)} />
      )}

      {showWelcome && <DemoWelcome projects={projects} onDismiss={dismissWelcome} />}

      {showTip && starter && (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3 rounded-xl border border-line bg-surface-2 py-3.5 pl-5 pr-4">
          <p className="min-w-0 flex-[1_1_360px] text-[14px] leading-normal text-fg">
            <b className="font-semibold">New to process mining?</b> Start with{' '}
            <b className="font-semibold">Running example</b>: six clean cases you can click through in a few minutes.
          </p>
          <Button variant="ghost" size="sm" className="bg-tint font-medium text-fg" onClick={() => void openStarter()}>
            Open its map
          </Button>
          <Button variant="ghost" size="sm" iconOnly aria-label="Dismiss" onClick={dismissTip} icon={<X size={16} />} />
        </div>
      )}

      {projects.length === 0 ? (
        <EmptyState
          icon={FolderKanban}
          title={demoMode ? 'No demo projects loaded' : 'No projects yet'}
          description={
            demoMode
              ? 'The demo loads its sample logs on start. If this list is empty, the hourly reset is running. Refresh in a moment.'
              : canWrite
                ? 'Create your first project, or explore with sample data.'
                : 'No projects have been shared with you yet. Ask an analyst or admin to add you to a team project.'
          }
          action={
            canWrite ? (
              <>
                <Button variant="primary" onClick={() => openCreate(false)}>
                  New project
                </Button>
                <Button onClick={handleSeedSample} disabled={seedingLoading} icon={<FlaskConical size={14} />}>
                  Try with sample data
                </Button>
                <Button onClick={() => importInputRef.current?.click()} disabled={importing} icon={<Upload size={14} />}>
                  Import a project
                </Button>
              </>
            ) : undefined
          }
        />
      ) : (
        <Card aria-label="All projects">
          <div className="flex flex-wrap items-center gap-2.5 border-b border-line-divider px-3.5 py-3">
            <div role="group" aria-label="Filter projects" className="flex flex-wrap gap-1.5">
              {FILTERS.map((f) => {
                const active = activeFilter === f.key;
                return (
                  <button
                    key={f.key}
                    type="button"
                    aria-pressed={active}
                    title={f.description}
                    onClick={() => setActiveFilter(f.key)}
                    className={
                      active
                        ? 'flex h-8 items-center gap-1.5 rounded-full border border-ink bg-ink px-3 text-[13px] font-medium text-ink-fg'
                        : 'flex h-8 items-center gap-1.5 rounded-full border border-line-strong bg-surface-2 px-3 text-[13px] text-fg-secondary transition-colors hover:text-fg'
                    }
                  >
                    {f.label}
                    <span className="font-mono text-[12px] opacity-75">{filterCounts[f.key]}</span>
                  </button>
                );
              })}
            </div>
            <label className="ml-auto flex h-[34px] items-center gap-2 rounded-lg border border-line-strong px-2.5 text-[13px] text-fg-muted focus-within:border-fg-muted">
              <Search size={14} aria-hidden />
              <input
                type="text"
                aria-label="Search projects"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search projects…"
                className="w-[170px] border-0 bg-transparent p-0 text-[13px] text-fg outline-none placeholder:text-fg-muted focus:ring-0"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  className="text-fg-muted hover:text-fg"
                  aria-label="Clear search"
                >
                  <X size={13} />
                </button>
              )}
            </label>
          </div>

          {filteredProjects.length > 0 && (
            <Table minWidth={760}>
              <thead>
                <tr>
                  <th scope="col" style={{ width: '46%' }}>
                    Project
                  </th>
                  <th scope="col" style={{ width: '12%' }}>
                    Logs
                  </th>
                  <th scope="col" style={{ width: '14%' }} className="text-right">
                    Cases
                  </th>
                  <th scope="col" style={{ width: '14%' }} title={slaSourceText(metrics)}>
                    Health
                  </th>
                  <th scope="col" style={{ width: '14%' }} className="text-right">
                    Created
                  </th>
                  {!demoMode && (
                    <th scope="col" className="w-12">
                      <span className="sr-only">Actions</span>
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {filteredProjects.map((p) => {
                  const logs = logsByProject.get(p.id) ?? [];
                  const cases = logs.reduce((s, l) => s + l.cases, 0);
                  const health = weightedHealth(logs);
                  const band = groupBand(logs, health);
                  const onlyOcel = (p.event_log_count ?? 0) > 0 && p.ocel_log_count === p.event_log_count;
                  const pendingMetrics = metricsLoading && !metrics && (p.event_log_count ?? 0) > 0;
                  return (
                    <tr key={p.id}>
                      <th scope="row" className="!py-3.5">
                        <div className="flex min-w-0 flex-col gap-1">
                          <Link
                            to={`/projects/${p.id}`}
                            className="text-[14px] font-semibold text-fg hover:text-accent-strong"
                          >
                            {p.name}
                          </Link>
                          {p.description && (
                            <span className="line-clamp-2 text-[13px] leading-[1.45] text-fg-secondary">
                              {p.description}
                            </span>
                          )}
                        </div>
                      </th>
                      <td className="!py-3.5">
                        <div className="flex flex-col items-start gap-1">
                          <span className="font-mono">{p.event_log_count ?? 0}</span>
                          {p.ocel_log_count > 0 && (
                            <Pill tone="info" shape="tag" className="font-medium">
                              Object-centric
                            </Pill>
                          )}
                        </div>
                      </td>
                      <td className={`${num} !py-3.5`}>
                        {pendingMetrics ? (
                          <span className="skeleton ml-auto block h-3.5 w-14" aria-label="Loading" />
                        ) : logs.length > 0 ? (
                          cases.toLocaleString()
                        ) : (
                          <span className="text-fg-muted" title={onlyOcel ? 'Object-centric logs have objects, not cases' : undefined}>
                            —
                          </span>
                        )}
                      </td>
                      <td className="!py-3.5">
                        {pendingMetrics ? (
                          <span className="skeleton block h-3.5 w-16" aria-label="Loading" />
                        ) : band && health !== null ? (
                          <span className="inline-flex items-center gap-1.5 text-[13px] text-fg">
                            <Dot tone={band.dot} />
                            <span className="font-mono">{Math.round(health)}</span> · {band.label}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1.5 text-[13px] text-fg-muted">
                            <Dot tone="neutral" />
                            Not scored
                          </span>
                        )}
                      </td>
                      <td className="!py-3.5 text-right text-fg-secondary">
                        {format(new Date(p.created_at), 'MMM d, yyyy')}
                      </td>
                      {!demoMode && (
                        <td className="!py-2 text-right">
                          <MenuButton
                            iconOnly
                            size="sm"
                            variant="ghost"
                            ariaLabel={`Actions for ${p.name}`}
                            icon={<MoreHorizontal size={15} />}
                            items={[
                              {
                                key: 'export',
                                label: exportingId === p.id ? 'Exporting…' : 'Export',
                                hint: 'Download the project as a .flowminer.json file',
                                icon: <Download size={14} />,
                                disabled: exportingId === p.id,
                                onSelect: () => void handleExport(p.id, p.name),
                              },
                              ...(canDeleteProject(p)
                                ? [
                                    {
                                      key: 'delete',
                                      label: 'Delete',
                                      icon: <Trash2 size={14} />,
                                      danger: true,
                                      onSelect: () => void handleDelete(p.id, p.name),
                                    },
                                  ]
                                : []),
                            ]}
                          />
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          )}
          {filteredProjects.length > 0 && metrics && (
            <p className="border-t border-line-divider px-5 py-3 text-[12px] text-fg-muted">
              Health counts SLA breaches, rework and the throughput trend. {slaSourceText(metrics)}
            </p>
          )}

          {filteredProjects.length === 0 && (
            <div className="flex flex-col items-center gap-3 px-5 py-7 text-center text-[14px] text-fg-secondary">
              <p>
                {searchQuery ? `No projects match "${searchQuery}" in this filter.` : 'No projects match this filter yet.'}
              </p>
              <div className="flex flex-wrap justify-center gap-2">
                {activeFilter !== 'all' && (
                  <Button size="sm" variant="ghost" onClick={() => setActiveFilter('all')}>
                    Show all projects
                  </Button>
                )}
                {searchQuery && (
                  <Button size="sm" variant="ghost" onClick={() => setSearchQuery('')}>
                    Clear search
                  </Button>
                )}
              </div>
            </div>
          )}
        </Card>
      )}

      <Modal
        isOpen={createModalOpen}
        onClose={closeCreate}
        title="New project"
        footer={
          <>
            <Button onClick={closeCreate}>Cancel</Button>
            <Button variant="primary" onClick={handleCreate} disabled={creating || !newProjectName.trim()}>
              {creating ? 'Creating…' : 'Create project'}
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <Input
            id="new-project-name"
            label="Project name"
            type="text"
            value={newProjectName}
            onChange={(e) => setNewProjectName(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && handleCreate()}
            placeholder="Order to cash"
            autoFocus
          />
          <Textarea
            id="new-project-desc"
            label={
              <>
                Description <span className="font-normal text-fg-muted">(optional)</span>
              </>
            }
            value={newProjectDescription}
            onChange={(e) => setNewProjectDescription(e.target.value)}
            placeholder="What process is this, and where does the data come from?"
            rows={3}
            controlClassName="resize-none"
          />
        </div>
      </Modal>
    </Page>
  );
}
