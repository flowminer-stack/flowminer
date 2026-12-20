import {
  Activity,
  BarChart3,
  CalendarRange,
  Cpu,
  Database,
  FolderKanban,
  Route,
  Target,
  Wand2,
  type LucideIcon,
} from 'lucide-react';

/**
 * The one list of project tools. The project tabs, the sidebar project
 * switcher, the project page's tools card and the command palette all read
 * it, so a tool has the same name and order everywhere.
 *
 * `tab` places it in the project tab row: `main` is a tab, `more` sits in the
 * "More" menu at the end of the row.
 */
export type ProjectToolId =
  | 'logs'
  | 'data'
  | 'kpis'
  | 'initiatives'
  | 'compare'
  | 'journeys'
  | 'reports'
  | 'builder'
  | 'task-mining';

export interface ProjectTool {
  id: ProjectToolId;
  label: string;
  description: string;
  icon: LucideIcon;
  /** Extra words the command palette matches on. */
  keywords: string[];
  /** First route segment, for the navigation coverage check. */
  segment: string;
  to: (projectId: string) => string;
  tab: 'main' | 'more';
}

export const PROJECT_TOOLS: ProjectTool[] = [
  {
    id: 'logs',
    label: 'Event logs',
    description: "The project's logs and what they found",
    icon: FolderKanban,
    keywords: ['project home', 'logs', 'project'],
    segment: 'projects',
    to: (id) => `/projects/${id}`,
    tab: 'main',
  },
  {
    id: 'data',
    label: 'Data sources',
    description: 'Systems that keep these logs up to date',
    icon: Database,
    keywords: ['connectors', 'connected systems', 'sync', 'sources', 'integrations'],
    segment: 'projects',
    to: (id) => `/projects/${id}/data`,
    tab: 'main',
  },
  {
    id: 'kpis',
    label: 'KPIs',
    description: 'Set targets and track them over time',
    icon: Activity,
    keywords: ['metrics', 'targets', 'kpi'],
    segment: 'kpis',
    to: (id) => `/kpis/${id}`,
    tab: 'main',
  },
  {
    id: 'initiatives',
    label: 'Initiatives',
    description: 'Improvement work and the savings it realizes',
    icon: Target,
    keywords: ['savings tracker', 'value', 'roi', 'improvement projects'],
    segment: 'initiatives',
    to: (id) => `/initiatives/${id}`,
    tab: 'main',
  },
  {
    id: 'compare',
    label: 'Compare logs',
    description: "This project's logs side by side, or two logs in detail",
    icon: BarChart3,
    keywords: ['benchmark', 'compare', 'versus', 'two logs', 'side by side', 'cycle time across logs'],
    segment: 'compare',
    to: (id) => `/compare/${id}`,
    tab: 'main',
  },
  {
    id: 'journeys',
    label: 'Journeys',
    description: 'Customer or employee journeys across logs',
    icon: Route,
    keywords: ['journey maps', 'customer journey', 'touchpoints', 'experience'],
    segment: 'journeys',
    to: (id) => `/journeys/${id}`,
    tab: 'main',
  },
  {
    id: 'reports',
    label: 'Scheduled reports',
    description: 'Email a report on a schedule',
    icon: CalendarRange,
    keywords: ['reports', 'email', 'schedule', 'recurring'],
    segment: 'scheduled-reports',
    to: (id) => `/scheduled-reports/${id}`,
    tab: 'main',
  },
  {
    id: 'builder',
    label: 'Log builder',
    description: 'Join tables into an event log',
    icon: Wand2,
    keywords: ['event log builder', 'etl', 'transform', 'join', 'build', 'tables', 'ocel'],
    segment: 'builder',
    to: (id) => `/builder/${id}`,
    tab: 'more',
  },
  {
    id: 'task-mining',
    label: 'Task mining',
    description: 'Find repeated desktop tasks in recordings',
    icon: Cpu,
    keywords: ['desktop', 'recordings', 'rpa', 'user actions'],
    segment: 'task-mining',
    to: (id) => `/task-mining/${id}`,
    tab: 'more',
  },
];

export const PROJECT_TOOL_BY_ID = Object.fromEntries(PROJECT_TOOLS.map((t) => [t.id, t])) as Record<
  ProjectToolId,
  ProjectTool
>;

/** Where a project's data sources live. */
export function projectSourcesPath(projectId: string): string {
  return PROJECT_TOOL_BY_ID.data.to(projectId);
}
