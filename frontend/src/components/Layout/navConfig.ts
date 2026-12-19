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
  UsersRound,
  ClipboardList,
  BarChart2,
  type LucideIcon,
} from 'lucide-react';

// Top-level destinations. The command palette lists every item under
// "Go to". The sidebar places each section by its `placement`, following the
// redesign. It shows a workspace list, an "Improve" group, recent logs (those
// come from the store), then "Settings & connectors" at the bottom. Items in
// the `more` section sit in the account menu instead of the sidebar list.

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

export type NavPlacement = 'workspace' | 'improve' | 'footer' | 'more';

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
      { label: 'Overview', path: '/overview', icon: Home, keywords: ['home', 'executive', 'rollup', 'kpi'] },
      { label: 'Projects', path: '/projects', icon: FolderKanban, keywords: ['upload', 'logs'], count: 'projects' },
      {
        label: 'Inbox & alerts',
        path: '/inbox',
        icon: Inbox,
        hint: 'Tasks assigned to you and the alerts that fired',
        keywords: ['tasks', 'notifications'],
        alsoActiveOn: ['/alerts'],
      },
      { label: 'Dashboards', path: '/dashboards', icon: LayoutDashboard, keywords: ['reports', 'charts'] },
      {
        label: 'Automations',
        path: '/action-rules',
        icon: Workflow,
        hint: 'When-this-then-that rules that watch your processes and act',
        keywords: ['action rules', 'triggers'],
      },
    ],
  },
  {
    label: 'Improve',
    placement: 'improve',
    items: [
      {
        label: 'Initiatives',
        path: '/initiatives',
        icon: Target,
        hint: 'Track improvement initiatives and the savings they realize',
        keywords: ['initiatives', 'savings tracker', 'value', 'roi'],
      },
      {
        label: 'KPIs',
        path: '/kpis',
        icon: Activity,
        hint: 'Define custom KPIs with targets and track their status',
        keywords: ['metrics', 'targets'],
      },
      {
        label: 'Compare logs',
        path: '/benchmark',
        icon: BarChart3,
        hint: 'Benchmark KPIs across your event logs side by side',
        keywords: ['benchmark'],
      },
      {
        label: 'Process landscape',
        path: '/capability-map',
        icon: Network,
        hint: 'Map business capabilities to the processes that support them',
        keywords: ['capability map', 'capabilities', 'enterprise architecture'],
      },
    ],
  },
  {
    label: 'Settings',
    placement: 'footer',
    items: [
      {
        label: 'Settings & connectors',
        path: '/settings',
        icon: Settings,
        hint: 'Your account, connected systems and, for admins, how this server is set up',
        keywords: ['preferences', 'profile', 'api keys', 'connectors', 'integrations'],
        alsoActiveOn: ['/connectors', '/templates', '/admin'],
      },
    ],
  },
  {
    // Not in the sidebar list. The account menu at the bottom of the sidebar
    // holds these, and the palette finds them by name.
    label: 'More',
    placement: 'more',
    items: [
      { label: 'Alerts', path: '/alerts', icon: Bell, keywords: ['notifications', 'thresholds'] },
      {
        label: 'Connectors',
        path: '/connectors',
        icon: Plug,
        hint: 'Every connected system across your projects',
        keywords: ['integrations', 'sources', 'connect a system', 'connect database', 'database', 'postgres', 'sap', 'jira'],
      },
      {
        label: 'Object-centric mining',
        path: '/ocpm',
        icon: Layers,
        hint: 'Mine processes that span linked objects, such as orders, items and invoices (OCEL)',
        keywords: ['ocel', 'ocpm'],
      },
      {
        label: 'Process governance',
        path: '/governance',
        icon: ShieldCheck,
        hint: 'Process ownership, approvals and change requests',
        keywords: ['approvals', 'owners', 'change requests'],
      },
      { label: 'Process templates', path: '/templates', icon: BookTemplate, keywords: ['templates', 'reference models'] },
      {
        label: 'Usage',
        path: '/admin/usage',
        icon: BarChart2,
        hint: 'Admin: AI tokens, connector syncs and mining runs per user',
        adminOnly: true,
        keywords: ['tokens', 'ai usage', 'quota', 'admin'],
      },
      {
        label: 'Audit log',
        path: '/admin/audit',
        icon: ClipboardList,
        hint: 'Admin: who signed in, changed a setting or touched data',
        adminOnly: true,
        keywords: ['audit', 'history', 'who changed', 'admin'],
      },
      {
        label: 'Users',
        path: '/admin/users',
        icon: Users,
        hint: 'Admin: invite people, change roles, open or close sign-up',
        adminOnly: true,
        keywords: ['team', 'members', 'people', 'roles', 'admin'],
      },
      {
        label: 'Teams',
        path: '/admin/teams',
        icon: UsersRound,
        hint: 'Admin: group people so they share projects',
        adminOnly: true,
        keywords: ['groups', 'members', 'share projects', 'admin'],
      },
      // Mission Control is scoped to /mission-control/:eventLogId. There is no
      // bare /mission-control route in App.tsx, so it has no top-level link.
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
