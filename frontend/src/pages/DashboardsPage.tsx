import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Calendar, Globe2, LayoutDashboard, Plus, Share2, Trash2 } from 'lucide-react';
import { format } from 'date-fns';
import { dashboards as dashboardsApi } from '@/api/client';
import { dashboardData } from '@/api/dashboardData';
import type { Dashboard } from '@/types';
import type { DashboardTemplate } from '@/types/dashboardData';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import PageHeader from '@/components/common/PageHeader';
import TemplateGallery from '@/components/Dashboard/TemplateGallery';
import CreateDashboardDialog from '@/components/Dashboard/CreateDashboardDialog';
import { useCanWrite, useUIStore, useProjectsStore } from '@/store';
import { confirmDialog } from '@/components/common/ConfirmDialog';

export default function DashboardsPage() {
  const navigate = useNavigate();
  const addNotification = useUIStore((s) => s.addNotification);
  const { projects, fetchProjects, currentProject } = useProjectsStore();
  // Viewers open dashboards but can't create or delete them.
  const canWrite = useCanWrite();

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
      .catch(() => setTemplatesError('Templates could not be loaded. You can still start blank.'))
      .finally(() => setTemplatesLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetchProjects]);

  const loadDashboards = async () => {
    setLoading(true);
    try {
      const list = await dashboardsApi.list();
      setDashboardList(list);
    } catch {
      addNotification({ type: 'error', title: 'Failed to load dashboards' });
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (id: string, name: string) => {
    const ok = await confirmDialog({
      title: `Delete dashboard "${name}"?`,
      message: 'All widgets and shared links for this dashboard will be permanently removed.',
      confirmLabel: 'Delete dashboard',
      danger: true,
    });
    if (!ok) return;
    try {
      await dashboardsApi.delete(id);
      setDashboardList((prev) => prev.filter((d) => d.id !== id));
      addNotification({ type: 'success', title: 'Dashboard deleted' });
    } catch {
      addNotification({ type: 'error', title: 'Failed to delete dashboard' });
    }
  };

  if (loading) {
    return <LoadingSpinner size="lg" text="Loading dashboards..." fullPage />;
  }

  const projectName = (id: string | null) => (id ? projects.find((p) => p.id === id)?.name : null);

  return (
    <div>
      <PageHeader
        title="Dashboards"
        icon={LayoutDashboard}
        description="KPIs, trends and tables that stay live, filter together and drill into the process"
        actions={
          canWrite && dashboardList.length > 0 ? (
            <button onClick={() => setCreateWith('picker')} className="btn-primary">
              <Plus size={18} />
              New dashboard
            </button>
          ) : undefined
        }
      />

      {dashboardList.length === 0 && !canWrite ? (
        <p className="mt-8 text-center text-[12px] text-fg-muted">
          No dashboards have been shared with you yet.
        </p>
      ) : dashboardList.length === 0 ? (
        <section className="mt-6">
          <h2 className="text-[14px] font-semibold text-fg">Start from a template</h2>
          <p className="mb-4 mt-0.5 text-[12px] text-fg-muted">
            Each template fills a dashboard with widgets for one event log. You pick the log next, and can change
            any widget afterwards.
          </p>
          <TemplateGallery
            templates={templates}
            loading={templatesLoading}
            error={templatesError}
            onPick={(t) => setCreateWith(t)}
          />
        </section>
      ) : (
        <div className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {dashboardList.map((dashboard) => (
            <div
              key={dashboard.id}
              role="link"
              tabIndex={0}
              className="group card cursor-pointer p-5 transition-all hover:border-line-strong hover:bg-surface-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/30"
              onClick={() => navigate(`/dashboards/${dashboard.id}`)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') navigate(`/dashboards/${dashboard.id}`);
              }}
            >
              <div className="flex items-start justify-between">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-accent/10">
                  <LayoutDashboard size={20} className="text-accent" />
                </div>
                <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                  {dashboard.is_shared && (
                    <div className="rounded-md p-1 text-accent" title="Shared by link">
                      <Share2 size={14} />
                    </div>
                  )}
                  {canWrite && (
                    <button
                      onClick={() => handleDelete(dashboard.id, dashboard.name)}
                      className="rounded-md p-1 text-fg-faint transition-colors hover:bg-tint hover:text-danger"
                      aria-label="Delete dashboard"
                      title="Delete dashboard"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              </div>

              <h3 className="mt-3 text-[13px] font-semibold text-fg">{dashboard.name}</h3>
              {dashboard.description && (
                <p className="mt-1 line-clamp-2 text-[12px] text-fg-muted">{dashboard.description}</p>
              )}

              <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-fg-faint">
                <span className="flex items-center gap-1">
                  {dashboard.project_id == null ? (
                    <>
                      <Globe2 size={12} /> All projects
                    </>
                  ) : (
                    projectName(dashboard.project_id) ?? 'Project'
                  )}
                </span>
                <span className="flex items-center gap-1">
                  <LayoutDashboard size={12} />
                  {dashboard.widgets.length} {dashboard.widgets.length === 1 ? 'widget' : 'widgets'}
                </span>
                <span className="flex items-center gap-1">
                  <Calendar size={12} />
                  {format(new Date(dashboard.updated_at), 'MMM d, yyyy')}
                </span>
              </div>
            </div>
          ))}
        </div>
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
        onCreated={(d) => {
          setCreateWith(undefined);
          addNotification({ type: 'success', title: 'Dashboard created' });
          navigate(`/dashboards/${d.id}`);
        }}
      />
    </div>
  );
}
