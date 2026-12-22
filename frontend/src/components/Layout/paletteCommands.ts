import {
  BarChart2,
  ClipboardList,
  FolderPlus,
  HeartPulse,
  KeyRound,
  LayoutDashboard,
  LogOut,
  Moon,
  Plug,
  ShieldCheck,
  Sparkles,
  Sun,
  Target,
  Upload,
  User,
  UserPlus,
  Users,
  UsersRound,
  Activity,
  type LucideIcon,
  Wand2,
} from 'lucide-react';
import type { EventLog } from '@/types';

/** A settings page, admin page or app action the palette finds by name. */
export type Command = {
  id: string;
  label: string;
  detail: string;
  icon: LucideIcon;
  /** Extra words people type for it ("invite", "llm", "postgres"). */
  keywords: string[];
  adminOnly?: boolean;
  /** Needs write access. Viewers and demo visitors see it with the lock reason. */
  writeOnly?: boolean;
  /** The route it opens, for the navigation coverage test. */
  path?: string;
  run: () => void;
};

export interface CommandContext {
  go: (path: string) => void;
  /** Go to a page, then scroll to the element with this id. */
  goTo: (path: string, elementId: string) => void;
  theme: 'light' | 'dark';
  toggleTheme: () => void;
  signOut: () => void;
  /** The project in scope (route, target log, last opened), if any. */
  projectId: string | null;
  /** Logs that get their own "Change SLA target" row. */
  slaLogs: EventLog[];
  /** Open the log picker to choose a log for its SLA target. */
  pickSlaLog: () => void;
}

const SLA_KEYWORDS = ['sla', 'sla target', 'target', 'deadline', 'breach', 'health score', 'due', 'time limit'];

/** Every command, before the admin and write filters. */
export function buildCommands(ctx: CommandContext): Command[] {
  const { go, goTo, projectId } = ctx;
  const sla: Command[] = ctx.slaLogs.length
    ? ctx.slaLogs.map((l) => ({
        id: `sla-${l.id}`,
        label: ctx.slaLogs.length > 1 ? `Change SLA target: ${l.name}` : 'Change SLA target',
        detail: `The target ${l.name}'s health score and "over the target" rate are measured against`,
        icon: Target,
        keywords: SLA_KEYWORDS,
        path: `/projects/${l.project_id}?sla=${l.id}`,
        run: () => go(`/projects/${l.project_id}?sla=${l.id}`),
      }))
    : [
        {
          id: 'sla-pick',
          label: 'Change SLA target',
          detail: 'Pick a log, then set the target its health score is measured against',
          icon: Target,
          keywords: SLA_KEYWORDS,
          run: ctx.pickSlaLog,
        },
      ];

  return [
    ...sla,
    {
      id: 'new-project',
      label: 'New project',
      detail: 'Create a project to hold event logs',
      icon: FolderPlus,
      keywords: ['create project', 'add project', 'new project', 'start'],
      writeOnly: true,
      path: '/projects?new=1',
      run: () => go('/projects?new=1'),
    },
    {
      id: 'add-log',
      label: 'Add a log',
      detail: projectId ? 'Upload a file, connect a system or build one from tables' : 'Pick a project, then upload or connect',
      icon: Upload,
      keywords: ['upload', 'upload a file', 'add log', 'import', 'csv', 'xes', 'ocel', 'new log', 'event log'],
      writeOnly: true,
      path: projectId ? `/upload/${projectId}` : '/projects',
      run: () => go(projectId ? `/upload/${projectId}` : '/projects'),
    },
    {
      id: 'connect-system',
      label: 'Connect a system',
      detail: 'Pull an event log from a database, SAP, Jira, Salesforce and more',
      icon: Plug,
      keywords: ['connect database', 'database', 'postgres', 'postgresql', 'mysql', 'sql server', 'sap', 'jira', 'salesforce', 'import', 'connector', 'integration'],
      writeOnly: true,
      path: projectId ? `/projects/${projectId}/connect` : '/projects',
      run: () => go(projectId ? `/projects/${projectId}/connect` : '/projects'),
    },
    {
      id: 'find-process',
      label: 'Find my process',
      detail: 'AI reads your tables or files and proposes an event log',
      icon: Wand2,
      keywords: ['discover log', 'ai mapping', 'map tables', 'join tables', 'agent', 'import', 'event log'],
      writeOnly: true,
      path: projectId ? `/projects/${projectId}/discover` : '/projects',
      run: () => go(projectId ? `/projects/${projectId}/discover` : '/projects'),
    },
    {
      id: 'new-dashboard',
      label: 'New dashboard',
      detail: 'Start a dashboard from a template',
      icon: LayoutDashboard,
      keywords: ['create dashboard', 'add dashboard', 'report'],
      writeOnly: true,
      path: '/dashboards?new=1',
      run: () => go('/dashboards?new=1'),
    },
    {
      id: 'new-kpi',
      label: 'New KPI',
      detail: 'Set a target for a number and track it',
      icon: Activity,
      keywords: ['create kpi', 'add kpi', 'metric', 'target'],
      writeOnly: true,
      path: projectId ? `/kpis/${projectId}?new=1` : '/kpis?new=1',
      run: () => go(projectId ? `/kpis/${projectId}?new=1` : '/kpis?new=1'),
    },
    {
      id: 'profile',
      label: 'Profile',
      detail: 'Settings: your name, email and password',
      icon: User,
      keywords: ['settings', 'account', 'name', 'email', 'password', 'preferences'],
      path: '/settings?tab=profile',
      run: () => go('/settings?tab=profile'),
    },
    {
      id: 'security',
      label: 'Security',
      detail: 'Settings: two-step sign-in and API keys',
      icon: ShieldCheck,
      keywords: ['settings', 'mfa', '2fa', 'two factor', 'totp', 'password'],
      path: '/settings?tab=security',
      run: () => go('/settings?tab=security'),
    },
    {
      id: 'api-keys',
      label: 'API keys',
      detail: 'Settings, Security: create and revoke keys for scripts and BI tools',
      icon: KeyRound,
      keywords: ['api key', 'token', 'access token', 'settings'],
      path: '/settings?tab=security',
      run: () => goTo('/settings?tab=security', 'keys-h'),
    },
    {
      id: 'connectors-settings',
      label: 'Connectors',
      detail: 'Settings: every connected system across your projects',
      icon: Plug,
      keywords: ['connected systems', 'connectors', 'integrations', 'sources', 'connect database', 'database', 'settings'],
      path: '/settings?tab=connectors',
      run: () => go('/settings?tab=connectors'),
    },
    {
      id: 'users',
      label: 'Users',
      detail: 'Settings: invite people, change roles, open or close sign-up',
      icon: Users,
      keywords: ['team', 'members', 'people', 'roles', 'admin', 'view-only', 'viewer', 'access'],
      adminOnly: true,
      path: '/settings?tab=users',
      run: () => go('/settings?tab=users'),
    },
    {
      id: 'invite',
      label: 'Invite a user',
      detail: 'Settings, Users: send someone an invitation link',
      icon: UserPlus,
      keywords: ['invite', 'add user', 'new user', 'add member', 'add people', 'colleague'],
      adminOnly: true,
      writeOnly: true,
      path: '/settings?tab=users&invite=1',
      run: () => go('/settings?tab=users&invite=1'),
    },
    {
      id: 'registration',
      label: 'Open sign-up',
      detail: 'Settings, Users: let people create their own account, or keep it invitation only',
      icon: UserPlus,
      keywords: ['registration', 'sign up', 'signup', 'self sign-up', 'invitation only'],
      adminOnly: true,
      path: '/settings?tab=users',
      run: () => goTo('/settings?tab=users', 'sign-up'),
    },
    {
      id: 'teams',
      label: 'Teams',
      detail: 'Settings: group people so they share projects',
      icon: UsersRound,
      keywords: ['groups', 'members', 'share projects', 'admin'],
      adminOnly: true,
      path: '/settings?tab=teams',
      run: () => go('/settings?tab=teams'),
    },
    {
      id: 'usage',
      label: 'Usage',
      detail: 'Settings: AI tokens, connector syncs and mining runs per user',
      icon: BarChart2,
      keywords: ['tokens', 'ai usage', 'quota', 'admin'],
      adminOnly: true,
      path: '/settings?tab=usage',
      run: () => go('/settings?tab=usage'),
    },
    {
      id: 'audit',
      label: 'Audit log',
      detail: 'Settings: who signed in, changed a setting or touched data',
      icon: ClipboardList,
      keywords: ['audit', 'history', 'who changed', 'admin'],
      adminOnly: true,
      path: '/settings?tab=audit',
      run: () => go('/settings?tab=audit'),
    },
    {
      id: 'ai-provider',
      label: 'AI provider',
      detail: 'Settings: the model and key behind Ask AI',
      icon: Sparkles,
      keywords: ['llm', 'openrouter', 'openai', 'model', 'ai key', 'ask ai settings'],
      adminOnly: true,
      path: '/settings?tab=ai',
      run: () => go('/settings?tab=ai'),
    },
    {
      id: 'health',
      label: 'System health',
      detail: 'Settings: database, workers and storage on this server',
      icon: HeartPulse,
      keywords: ['status', 'server', 'workers', 'celery', 'redis', 'database', 'version'],
      adminOnly: true,
      path: '/settings?tab=health',
      run: () => go('/settings?tab=health'),
    },
    {
      id: 'theme',
      label: ctx.theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme',
      detail: 'Change how FlowMiner looks on this device',
      icon: ctx.theme === 'dark' ? Sun : Moon,
      keywords: ['theme', 'dark mode', 'light mode', 'appearance', 'colors'],
      run: ctx.toggleTheme,
    },
    {
      id: 'sign-out',
      label: 'Sign out',
      detail: 'End your session on this device',
      icon: LogOut,
      keywords: ['log out', 'logout', 'sign off', 'exit'],
      run: ctx.signOut,
    },
  ];
}
