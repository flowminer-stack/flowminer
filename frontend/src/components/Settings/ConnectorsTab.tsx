import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronRight, Plug } from 'lucide-react';
import { connectors as connectorsApi, projects as projectsApi } from '@/api/client';
import type { Connector, Project } from '@/types';
import { ButtonLink, Card, CardHeader, EmptyState, Pill, type PillTone } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { useCanWrite } from '@/store';
import { describeApiError } from '@/utils/apiError';
import { useRegistry } from '@/components/Connectors/flow/useFlowData';
import { plural } from '@/utils/format';

function statusOf(c: Connector): { label: string; tone: PillTone } {
  if (c.sync_status === 'syncing') return { label: 'Syncing', tone: 'info' };
  if (c.sync_status === 'failing') return { label: 'Failing', tone: 'critical' };
  if (c.sync_status === 'healthy') return { label: 'Healthy', tone: 'success' };
  return { label: 'Not synced yet', tone: 'neutral' };
}

/**
 * Every connected system across the projects you can see. Sources are set up
 * and edited from each project's Data tab, so each row links there. The full
 * Connectors page adds BI export and the extraction copilot.
 */
export default function ConnectorsTab() {
  const canWrite = useCanWrite();
  const { registry } = useRegistry();
  const [list, setList] = useState<Connector[] | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    connectorsApi
      .list()
      .then(setList)
      .catch((e) => setError(describeApiError(e, 'Could not load the connected systems.').message));
    projectsApi
      .list()
      .then(setProjects)
      .catch(() => undefined);
  }, []);

  const groups = useMemo(() => {
    const byProject = new Map<string, Connector[]>();
    for (const c of list ?? []) byProject.set(c.project_id, [...(byProject.get(c.project_id) ?? []), c]);
    return projects
      .map((p) => ({ project: p, items: byProject.get(p.id) ?? [] }))
      .sort((a, b) => b.items.length - a.items.length || a.project.name.localeCompare(b.project.name));
  }, [list, projects]);

  const total = list?.length ?? 0;

  return (
    <Card aria-labelledby="connectors-h">
      <CardHeader
        id="connectors-h"
        title="Connectors"
        subtitle={
          list
            ? `${plural(total, 'connected system')} across ${plural(groups.filter((g) => g.items.length).length, 'project')}. Each project sets up its own on its Data tab.`
            : 'Systems that feed event logs into your projects.'
        }
        action={
          <ButtonLink to="/connectors" size="sm" variant="secondary">
            Open Connectors
          </ButtonLink>
        }
      />
      {error ? (
        <EmptyState variant="inline" title="Could not load the connected systems" description={error} />
      ) : !list ? (
        <div className="px-5 py-6">
          <LoadingSpinner size="sm" text="Loading connected systems…" />
        </div>
      ) : groups.length === 0 ? (
        <EmptyState
          variant="inline"
          icon={Plug}
          title="No projects yet"
          description="Connectors belong to a project. Create a project first, then connect a system from its Data tab."
          action={<ButtonLink to="/projects">Go to projects</ButtonLink>}
        />
      ) : (
        <ul className="divide-y divide-line-divider">
          {groups.map(({ project, items }) => (
            <li key={project.id} className="px-5 py-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Link
                  to={`/projects/${project.id}/data`}
                  className="flex min-w-0 items-center gap-1 text-[14px] font-medium text-fg no-underline hover:text-accent-strong"
                >
                  <span className="truncate">{project.name}</span>
                  <ChevronRight size={14} aria-hidden className="shrink-0 text-fg-muted" />
                  <span className="sr-only">, open its Data tab</span>
                </Link>
                {canWrite && (
                  <Link
                    to={`/projects/${project.id}/connect`}
                    className="text-[13px] text-fg-secondary no-underline hover:text-accent-strong"
                  >
                    Connect a system<span className="sr-only"> to {project.name}</span>
                  </Link>
                )}
              </div>
              {items.length === 0 ? (
                <p className="m-0 mt-1 text-[12px] text-fg-muted">No connected systems. Logs here come from uploads.</p>
              ) : (
                <ul className="m-0 mt-2 flex list-none flex-col gap-1.5 p-0">
                  {items.map((c) => {
                    const s = statusOf(c);
                    return (
                      <li key={c.id} className="flex items-center justify-between gap-3 text-[13px]">
                        <span className="min-w-0 truncate text-fg-secondary">
                          {c.name} <span className="text-fg-muted">· {registry?.find((r) => r.id === c.connector_type)?.label ?? c.connector_type}</span>
                        </span>
                        <Pill tone={s.tone} className="!px-2 !py-px !text-[11.5px]">
                          {s.label}
                        </Pill>
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
