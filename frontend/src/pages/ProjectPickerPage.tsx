import { useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { FolderKanban, ChevronRight, type LucideIcon } from 'lucide-react';
import { useProjectsStore, useUIStore } from '@/store';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { ButtonLink, Card, CardHeader, EmptyState, Page, PageHeader } from '@/components/ui';

interface ProjectPickerPageProps {
  title: string;
  description: string;
  /** Kept for callers; the redesigned header has no icon. */
  icon?: LucideIcon;
  // Template path where `:projectId` will be replaced, e.g.
  // "/initiatives/:projectId" or "/benchmark/:projectId".
  nextPathTemplate: string;
}

export default function ProjectPickerPage({
  title,
  description,
  nextPathTemplate,
}: ProjectPickerPageProps) {
  const navigate = useNavigate();
  const projects = useProjectsStore((s) => s.projects);
  const loading = useProjectsStore((s) => s.loading);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);
  const lastProjectId = useUIStore((s) => s.lastProjectId);

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  // Auto-continue when the choice is obvious — the project the user was just
  // working in (KPIs-page pattern), or the only project there is. The picker
  // only renders when there is genuinely no context to go on; switching
  // projects explicitly goes through the sidebar project switcher.
  const autoTarget = !loading
    ? projects.find((p) => p.id === lastProjectId)?.id ??
      (projects.length === 1 ? projects[0].id : null)
    : null;

  useEffect(() => {
    if (autoTarget) {
      navigate(nextPathTemplate.replace(':projectId', autoTarget), { replace: true });
    }
  }, [autoTarget, nextPathTemplate, navigate]);

  const go = (projectId: string) => {
    navigate(nextPathTemplate.replace(':projectId', projectId));
  };

  if (loading && projects.length === 0) {
    return <LoadingSpinner size="lg" text="Loading projects…" fullPage />;
  }

  // Still rendering the spinner while the auto-continue redirect is pending
  // (loading finished but the navigate call hasn't flushed yet).
  if (autoTarget) {
    return <LoadingSpinner size="lg" text="Loading projects…" fullPage />;
  }

  return (
    <Page gap="md">
      <PageHeader title={title} subtitle={description} />

      {projects.length === 0 ? (
        <EmptyState
          icon={FolderKanban}
          title="No projects yet"
          description="Create a project first, then come back here to pick one."
          action={<ButtonLink to="/projects">Go to projects</ButtonLink>}
        />
      ) : (
        <Card aria-labelledby="pick-h">
          <CardHeader id="pick-h" title="Pick a project" subtitle={`${projects.length} you can open`} />
          <ul>
            {projects.map((project) => (
              <li key={project.id} className="border-b border-line-divider last:border-b-0">
                <button
                  type="button"
                  onClick={() => go(project.id)}
                  className="group flex w-full items-center gap-4 px-5 py-3.5 text-left transition-colors hover:bg-row-hover"
                >
                  <span className="flex min-w-0 flex-1 flex-col gap-1">
                    <span className="text-[14px] font-semibold text-fg group-hover:text-accent-strong">
                      {project.name}
                    </span>
                    {project.description && (
                      <span className="line-clamp-2 text-[13px] leading-[1.45] text-fg-secondary">
                        {project.description}
                      </span>
                    )}
                  </span>
                  <span className="shrink-0 text-[12px] text-fg-muted">
                    <span className="font-mono">{project.event_log_count}</span>{' '}
                    {project.event_log_count === 1 ? 'log' : 'logs'}
                  </span>
                  <ChevronRight size={15} aria-hidden className="shrink-0 text-fg-muted" />
                </button>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </Page>
  );
}
