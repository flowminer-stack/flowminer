import {
  FolderKanban,
  LayoutDashboard,
  Bell,
  Plug,
  BookTemplate,
  Settings,
  Activity,
  Target,
  BarChart3,
  Home,
  Inbox,
  ShieldCheck,
  Network,
  Workflow,
  Layers,
  Users,
  ClipboardList,
  BarChart2,
  type LucideIcon,
} from 'lucide-react';

// Top-level destinations. The sidebar renders these groups, and the command
// palette lists them under "Go to".

export interface NavItem {
  label: string;
  path: string;
  icon: LucideIcon;
  /** Plain-language "what is this?" shown as the hover tooltip. */
  hint?: string;
  /** Extra words the command palette matches on. */
  keywords?: string[];
  /** If true, only show this item to users with role === 'admin' */
  adminOnly?: boolean;
}

export interface NavSection {
  label: string;
  items: NavItem[];
}

// Labels are outcome-first plain language. The audit flagged the jargon ones
// ("Benchmark", "Initiatives", "Capability Map", "OCPM") as unguessable, so
// each renamed item keeps a hover hint explaining what's behind it.
export const NAV_SECTIONS: NavSection[] = [
  {
    label: 'Workspace',
    items: [
      { label: 'Overview', path: '/overview', icon: Home, keywords: ['home', 'executive', 'rollup', 'kpi'] },
      { label: 'Projects', path: '/projects', icon: FolderKanban, keywords: ['upload', 'logs'] },
      { label: 'Inbox', path: '/inbox', icon: Inbox, keywords: ['tasks', 'notifications'] },
      { label: 'Alerts', path: '/alerts', icon: Bell, keywords: ['notifications', 'thresholds'] },
      {
        label: 'Automations',
        path: '/action-rules',
        icon: Workflow,
        hint: 'When-this-then-that rules that watch your processes and act',
        keywords: ['action rules', 'triggers'],
      },
      { label: 'Dashboards', path: '/dashboards', icon: LayoutDashboard, keywords: ['reports', 'charts'] },
    ],
  },
  {
    label: 'Analyze',
    items: [
      {
        label: 'Compare Logs',
        path: '/benchmark',
        icon: BarChart3,
        hint: 'Benchmark KPIs across your event logs side by side',
        keywords: ['benchmark'],
      },
      {
        label: 'Savings Tracker',
        path: '/initiatives',
        icon: Target,
        hint: 'Track improvement initiatives and the savings they realize',
        keywords: ['initiatives', 'value', 'roi'],
      },
      {
        label: 'KPIs',
        path: '/kpis',
        icon: Activity,
        hint: 'Define custom KPIs with targets and track their status',
        keywords: ['metrics', 'targets'],
      },
      {
        label: 'Object-Centric',
        path: '/ocpm',
        icon: Layers,
        hint: 'Mine processes that span linked objects, such as orders, items and invoices (OCEL)',
        keywords: ['ocel', 'ocpm'],
      },
    ],
  },
  {
    label: 'Govern',
    items: [
      {
        label: 'Governance',
        path: '/governance',
        icon: ShieldCheck,
        hint: 'Process ownership, approvals and change requests',
        keywords: ['approvals', 'owners', 'change requests'],
      },
      {
        label: 'Process Landscape',
        path: '/capability-map',
        icon: Network,
        hint: 'Map business capabilities to the processes that support them',
        keywords: ['capability map'],
      },
      // Mission Control is scoped to /mission-control/:eventLogId. There is no
      // bare /mission-control route in App.tsx, so it has no top-level link.
    ],
  },
  {
    label: 'Admin',
    items: [
      { label: 'Connectors', path: '/connectors', icon: Plug, keywords: ['integrations', 'sap', 'jira'] },
      { label: 'Templates', path: '/templates', icon: BookTemplate },
      { label: 'Usage', path: '/admin/usage', icon: BarChart2, adminOnly: true },
      { label: 'Audit', path: '/admin/audit', icon: ClipboardList, adminOnly: true, keywords: ['audit log'] },
      { label: 'Users', path: '/admin/users', icon: Users, adminOnly: true, keywords: ['team', 'members'] },
      { label: 'Settings', path: '/settings', icon: Settings, keywords: ['preferences', 'profile', 'api keys'] },
    ],
  },
];

/** True when `pathname` is `path` or a child route of it. */
export function isNavItemActive(pathname: string, path: string): boolean {
  return pathname === path || pathname.startsWith(path + '/');
}
