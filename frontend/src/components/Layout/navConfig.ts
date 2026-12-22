import {
  FolderKanban,
  LayoutDashboard,
  Bell,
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
  type LucideIcon,
} from 'lucide-react';

// Top-level destinations. The command palette lists every item under
// "Go to". The sidebar places each section by its `placement`: the workspace
// list (Projects is home), "Track and act", the "Process library" (shown to
// admins and once the library holds something), recent logs (from the store),
// then Settings at the bottom. Items placed `palette` have no sidebar row and
// are found through Ctrl K or the page that links them (Alerts is an Inbox tab).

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
  /** Other routes that also mark this item as the current page. */
  alsoActiveOn?: string[];
  /** Show a live count after the label. */
  count?: 'projects';
}

export type NavPlacement = 'workspace' | 'track' | 'library' | 'footer' | 'palette';

export interface NavSection {
  label: string;
  placement: NavPlacement;
  items: NavItem[];
}

// Labels are outcome-first plain language. Items whose name is not obvious
// keep a hover hint explaining what's behind it.
export const NAV_SECTIONS: NavSection[] = [
  {
    label: 'Workspace',
    placement: 'workspace',
    items: [
      {
        label: 'Projects',
        path: '/projects',
        icon: FolderKanban,
        keywords: ['home', 'upload', 'logs'],
        count: 'projects',
        // Object-centric logs live in projects too; their list has no row of its own.
        alsoActiveOn: ['/ocpm'],
      },
      { label: 'Overview', path: '/overview', icon: Home, keywords: ['executive', 'rollup', 'kpi', 'summary'] },
      {
        label: 'Inbox',
        path: '/inbox',
        icon: Inbox,
        hint: 'Tasks assigned to you, and the alerts that fired',
        keywords: ['tasks', 'notifications', 'alerts', 'inbox and alerts'],
        alsoActiveOn: ['/alerts'],
      },
      { label: 'Dashboards', path: '/dashboards', icon: LayoutDashboard, keywords: ['reports', 'charts'] },
    ],
  },
  {
    label: 'Track and act',
    placement: 'track',
    items: [
      {
        label: 'Initiatives',
        path: '/initiatives',
        icon: Target,
        hint: 'Improvement work across your projects and the savings it realizes',
        keywords: ['initiatives', 'savings tracker', 'savings', 'value', 'roi', 'improvement projects', 'promised'],
      },
      {
        label: 'KPIs',
        path: '/kpis',
        icon: Activity,
        hint: 'Targets for the numbers you report on, across your projects',
        keywords: ['metrics', 'targets'],
      },
      {
        label: 'Automations',
        path: '/automations',
        icon: Workflow,
        hint: 'When-this-then-that rules that watch your processes and act',
        keywords: ['action rules', 'triggers', 'rules'],
        alsoActiveOn: ['/action-rules'],
      },
      {
        label: 'Compare logs',
        path: '/compare',
        icon: BarChart3,
        hint: 'Logs side by side in a table, or two logs in detail',
        keywords: ['benchmark', 'compare', 'cycle time across logs', 'two logs', 'versus'],
        alsoActiveOn: ['/benchmark'],
      },
    ],
  },
  {
    label: 'Process library',
    placement: 'library',
    items: [
      {
        label: 'Process landscape',
        path: '/landscape',
        icon: Network,
        hint: 'Map business capabilities to the processes that support them',
        keywords: ['capability map', 'capabilities', 'enterprise architecture'],
        alsoActiveOn: ['/capability-map'],
      },
      {
        label: 'Process governance',
        path: '/governance',
        icon: ShieldCheck,
        hint: 'Who owns each process model, approvals and change requests',
        keywords: ['approvals', 'owners', 'change requests', 'official model', 'who approves'],
      },
      {
        label: 'Process templates',
        path: '/templates',
        icon: BookTemplate,
        hint: 'Reference process models to start from',
        keywords: ['templates', 'reference models'],
      },
    ],
  },
  {
    label: 'Settings',
    placement: 'footer',
    items: [
      {
        label: 'Settings',
        path: '/settings',
        icon: Settings,
        hint: 'Your account, connectors and, for admins, users and how this server is set up',
        keywords: ['preferences', 'profile', 'api keys', 'connectors', 'integrations', 'admin'],
        alsoActiveOn: ['/connectors', '/admin'],
      },
    ],
  },
  {
    // No sidebar row. Ctrl K finds these by name.
    label: 'More',
    placement: 'palette',
    items: [
      { label: 'Alerts', path: '/alerts', icon: Bell, hint: 'The Alerts tab of the Inbox', keywords: ['notifications', 'thresholds'] },
      {
        label: 'Object-centric logs',
        path: '/ocpm',
        icon: Layers,
        hint: 'Logs that span linked objects, such as orders, items and invoices (OCEL, OCPM)',
        keywords: ['ocel', 'ocpm', 'object-centric', 'object centric mining'],
      },
    ],
  },
];

/** The items of one sidebar placement, minus admin-only ones for non-admins. */
export function navItems(placement: NavPlacement, isAdmin: boolean): NavItem[] {
  return NAV_SECTIONS.filter((s) => s.placement === placement)
    .flatMap((s) => s.items)
    .filter((i) => !i.adminOnly || isAdmin);
}

/** True when `pathname` is `path` or a child route of it. */
export function isNavItemActive(pathname: string, path: string): boolean {
  return pathname === path || pathname.startsWith(path + '/');
}

/** True when the item's own path or one of its `alsoActiveOn` routes matches. */
export function isNavItemCurrent(pathname: string, item: NavItem): boolean {
  return [item.path, ...(item.alsoActiveOn ?? [])].some((p) => isNavItemActive(pathname, p));
}
