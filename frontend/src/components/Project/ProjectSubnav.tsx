import { SectionTabs } from '@/components/ui';

export type ProjectSubnavTab = 'logs' | 'data' | 'kpis' | 'journeys' | 'reports';

const TABS: Array<{ id: ProjectSubnavTab; label: string; href: (projectId: string) => string }> = [
  { id: 'logs', label: 'Event logs', href: (id) => `/projects/${id}` },
  { id: 'data', label: 'Data', href: (id) => `/projects/${id}/data` },
  { id: 'kpis', label: 'KPIs', href: (id) => `/kpis/${id}` },
  { id: 'journeys', label: 'Journeys', href: (id) => `/journeys/${id}` },
  { id: 'reports', label: 'Reports', href: (id) => `/scheduled-reports/${id}` },
];

/**
 * Where a project's data sources live. The connector pages own this view;
 * point it at their project-scoped route once it exists.
 */
export function projectSourcesPath(projectId: string): string {
  return `/projects/${projectId}/data`;
}

interface ProjectSubnavProps {
  projectId: string;
  active: ProjectSubnavTab;
  className?: string;
}

/** The tab row under a project's header: Event logs, KPIs, Journeys, Reports. */
export default function ProjectSubnav({ projectId, active, className = 'mt-4' }: ProjectSubnavProps) {
  return (
    <SectionTabs
      label="Project sections"
      active={active}
      className={className}
      tabs={TABS.map((t) => ({ id: t.id, label: t.label, to: t.href(projectId) }))}
    />
  );
}
