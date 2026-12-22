import { useEffect, useState } from 'react';
import { shareState } from '@/components/Dashboard/SharePopover';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Globe2, LayoutDashboard, Link2, Plus, Trash2 } from 'lucide-react';
import { format } from 'date-fns';
import { dashboards as dashboardsApi } from '@/api/client';
import { dashboardData } from '@/api/dashboardData';
import type { Dashboard } from '@/types';
import { plural } from '@/utils/format';
import type { DashboardTemplate } from '@/types/dashboardData';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import TemplateGallery, { LayoutThumb } from '@/components/Dashboard/TemplateGallery';
import CreateDashboardDialog from '@/components/Dashboard/CreateDashboardDialog';
import { useUIStore, useProjectsStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { Page, PageHeader, Button, Pill, EmptyState, LockNote } from '@/components/ui';

export default function DashboardsPage() {
  const navigate = useNavigate();
  const addNotification = useUIStore((s) => s.addNotification);
  const { projects, fetchProjects, currentProject } = useProjectsStore();
  // Viewers and demo visitors open dashboards but can't create or delete them.
  const lock = useWriteLock();

  const [dashboardList, setDashboardList] = useState<Dashboard[]>([]);
  const [loading, setLoading] = useState(true);
  const [templates, setTemplates] = useState<DashboardTemplate[]>([]);
  const [templatesLoading, setTemplatesLoading] = useState(true);
  const [templatesError, setTemplatesError] = useState<string | null>(null);
  // undefined: dialog closed. 'picker': open on the template picker.
  // null or a template: open on the details step.
  const [createWith, setCreateWith] = useState<DashboardTemplate | null | 'picker' | undefined>(undefined);

  useEffect(() => {
    loadDashboards();
    fetchProjects();
    dashboardData
      .listTemplates()
      .then(setTemplates)
      .catch(() => setTemplatesError("Templates didn't load. You can still start blank."))
      .finally(() => setTemplatesLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetchProjects]);

  // ?new=1 (Ctrl K "New dashboard") opens the template picker.
  // It sits above the loading return so the hook order never changes.
  const [searchParams, setSearchParams] = useSearchParams();
  useEffect(() => {
    if (searchParams.get('new') !== '1') return;
    searchParams.delete('new');
    setSearchParams(searchParams, { replace: true });
    if (!lock) setCreateWith('picker');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  const loadDashboards = async () => {
    setLoading(true);
    try {
      setDashboardList(await dashboardsApi.list());
    } catch {
      addNotification({ type: 'error', title: "Couldn't load dashboards" });
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (id: string, name: string) => {
    if (lock) return;
    const ok = await confirmDialog({
      title: `Delete "${name}"?`,
      message: 'Its widgets and any share link go with it. This cannot be undone.',
      confirmLabel: 'Delete dashboard',
      danger: true,
    });
    if (!ok) return;
    try {
      await dashboardsApi.delete(id);
      setDashboardList((prev) => prev.filter((d) => d.id !== id));
      addNotification({ type: 'success', title: 'Dashboard deleted' });
    } catch {
      addNotification({ type: 'error', title: "Couldn't delete the dashboard" });
    }
  };

  if (loading) {
    return <LoadingSpinner size="lg" text="Loading dashboards..." fullPage />;
  }

  const projectName = (id: string | null) => (id ? projects.find((p) => p.id === id)?.name : null);
  const pick = (t: DashboardTemplate | null | 'picker') => {
    if (!lock) setCreateWith(t);
  };


  const gallery = (
    <TemplateGallery
      templates={templates}
      loading={templatesLoading}
      error={templatesError}
      onPick={pick}
      disabledReason={lock}
    />
  );

  return (
    <Page width="default" gap="lg">
      <PageHeader
        title="Dashboards"
        subtitle={
          dashboardList.length > 0 ? (
            <>
              <span className="font-mono">{dashboardList.length}</span> dashboard{dashboardList.length === 1 ? '' : 's'}.
              Widgets stay live, filter together and open the process behind each number.
            </>
          ) : (
            'Widgets stay live, filter together and open the process behind each number.'
          )
        }
        actions={
          <Button
            variant="primary"
            size="lg"
            icon={<Plus size={15} />}
            onClick={() => pick('picker')}
            lockReason={lock}
          >
            New dashboard
          </Button>
        }
      />
      <LockNote reason={lock} />

      {dashboardList.length === 0 ? (
        <>
          <EmptyState
            icon={LayoutDashboard}
            title="No dashboards yet"
            description="A dashboard pins the numbers you check every week, such as median cycle time, cases over SLA and the slowest step, for one log or across projects. Start from a template below and change any widget after."
          />
          <section aria-labelledby="tpl-h" className="flex flex-col gap-3">
            <div>
              <h2 id="tpl-h" className="m-0 text-[16px] font-semibold text-fg">
                Start from a template
              </h2>
              <p className="m-0 mt-0.5 text-[13px] text-fg-muted">
                Each template fills a dashboard with widgets for one event log. You pick the log next.
              </p>
            </div>
            {gallery}
          </section>
        </>
      ) : (
        // grid-cols-1 sizes the phone column to the screen; an implicit
        // column grows to the widest card's content and runs off the side.
        <ul className="m-0 grid list-none grid-cols-1 gap-3.5 p-0 sm:grid-cols-2 lg:grid-cols-3">
          {dashboardList.map((d) => (
            <li key={d.id} className="relative min-w-0">
              <article className="group flex h-full min-w-0 flex-col gap-3 rounded-xl border border-line bg-surface-2 p-3.5 transition-colors hover:border-line-strong">
                {d.widgets.length > 0 ? (
                  <LayoutThumb widgets={d.widgets} />
                ) : (
                  <div className="flex aspect-[12/4] items-center justify-center rounded-lg bg-surface-1 text-[12px] text-fg-muted">
                    No widgets yet
                  </div>
                )}
                <div className="flex min-w-0 flex-col gap-1 px-0.5">
                  <div className="flex items-center gap-2">
                    <h2 className="m-0 min-w-0 truncate text-[15px] font-semibold text-fg">
                      {/* The stretched link makes the whole card clickable. */}
                      <Link
                        to={`/dashboards/${d.id}`}
                        className="after:absolute after:inset-0 after:rounded-xl after:content-[''] focus-visible:outline-none group-focus-within:underline"
                      >
                        {d.name}
                      </Link>
                    </h2>
                    {shareState(d) === 'live' && (
                      <Pill tone="info" shape="tag">
                        <Link2 size={11} aria-hidden /> Public link
                      </Pill>
                    )}
                  </div>
                  {d.description && (
                    <p className="m-0 line-clamp-2 text-[13px] leading-snug text-fg-secondary">{d.description}</p>
                  )}
                </div>
                <div className="mt-auto flex items-center gap-3 px-0.5 text-[12px] text-fg-muted">
                  <span className="flex min-w-0 items-center gap-1 truncate">
                    {d.project_id == null ? (
                      <>
                        <Globe2 size={12} aria-hidden /> All projects
                      </>
                    ) : (
                      projectName(d.project_id) ?? 'Project'
                    )}
                  </span>
                  <span className="shrink-0 font-mono">
                    {plural(d.widgets.length, 'widget')}
                  </span>
                  <span className="ml-auto shrink-0 font-mono">{format(new Date(d.updated_at), 'd MMM')}</span>
                  <Button
                    variant="ghost"
                    size="sm"
                    iconOnly
                    icon={<Trash2 size={14} />}
                    aria-label={`Delete ${d.name}`}
                    title="Delete dashboard"
                    lockReason={lock}
                    onClick={() => handleDelete(d.id, d.name)}
                    className="relative z-10 -my-1 h-7 w-7"
                  />
                </div>
              </article>
            </li>
          ))}
        </ul>
      )}

      <CreateDashboardDialog
        isOpen={createWith !== undefined}
        onClose={() => setCreateWith(undefined)}
        initialTemplate={createWith === 'picker' ? undefined : createWith}
        templates={templates}
        templatesLoading={templatesLoading}
        templatesError={templatesError}
        projects={projects}
        defaultProjectId={currentProject?.id}
        onCreated={(created) => {
          setCreateWith(undefined);
          addNotification({ type: 'success', title: 'Dashboard created' });
          navigate(`/dashboards/${created.id}`);
        }}
      />
    </Page>
  );
}
