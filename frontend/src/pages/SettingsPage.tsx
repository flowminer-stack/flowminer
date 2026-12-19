import { Link, useSearchParams } from 'react-router-dom';
import { BarChart2, ChevronRight, Lock, ScrollText, Users, UsersRound } from 'lucide-react';
import { useAuthStore } from '@/store';
import { Card, CardHeader, PageHeader, SectionTabs } from '@/components/ui';
import { Callout } from '@/components/patterns';
import ProfileTab from '@/components/Settings/ProfileTab';
import SecurityTab from '@/components/Settings/SecurityTab';
import AISettingsTab from '@/components/Settings/AISettingsTab';
import HealthTab from '@/components/Settings/HealthTab';
import ConnectorsTab from '@/components/Settings/ConnectorsTab';
import VersionNote from '@/components/Settings/VersionNote';

type Tab = 'profile' | 'security' | 'connectors' | 'workspace' | 'ai' | 'health';

const ADMIN_LINKS = [
  { to: '/admin/users', icon: Users, title: 'Users', text: 'Invite people, change roles and decide who can sign up.' },
  { to: '/admin/teams', icon: UsersRound, title: 'Teams', text: 'Group people so they share projects.' },
  { to: '/admin/audit', icon: ScrollText, title: 'Audit log', text: 'Who signed in, changed a setting or touched data.' },
  { to: '/admin/usage', icon: BarChart2, title: 'Usage', text: 'AI tokens, connector syncs and mining runs per user.' },
];

function WorkspaceTab() {
  return (
    <Card aria-labelledby="workspace-h">
      <CardHeader id="workspace-h" title="Workspace" subtitle="Admin pages for the people and records on this server." />
      <ul className="divide-y divide-line-divider">
        {ADMIN_LINKS.map(({ to, icon: Icon, title, text }) => (
          <li key={to}>
            <Link to={to} className="flex items-center gap-3.5 px-5 py-3.5 transition-colors hover:bg-row-hover">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-tint text-fg-secondary">
                <Icon size={15} aria-hidden />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block text-[14px] font-medium text-fg">{title}</span>
                <span className="block text-[12px] text-fg-muted">{text}</span>
              </span>
              <ChevronRight size={15} className="shrink-0 text-fg-muted" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export default function SettingsPage() {
  const user = useAuthStore((s) => s.user);
  const demoMode = useAuthStore((s) => s.demoMode);
  const isAdmin = user?.role === 'admin';

  const [searchParams] = useSearchParams();
  const requested = searchParams.get('tab') as Tab | null;
  const adminOnly: Tab[] = ['workspace', 'ai', 'health'];
  const activeTab: Tab =
    requested && ['profile', 'security', 'connectors', ...adminOnly].includes(requested) && (isAdmin || !adminOnly.includes(requested))
      ? requested
      : 'profile';

  const tabs = [
    { id: 'profile', label: 'Profile', to: '?tab=profile' },
    { id: 'security', label: 'Security', to: '?tab=security' },
    { id: 'connectors', label: 'Connectors', to: '?tab=connectors' },
    ...(isAdmin
      ? [
          { id: 'workspace', label: 'Workspace', to: '?tab=workspace' },
          { id: 'ai', label: 'AI provider', to: '?tab=ai' },
          { id: 'health', label: 'System health', to: '?tab=health' },
        ]
      : []),
  ];

  return (
    <div className="mx-auto flex w-full max-w-[860px] flex-col gap-6">
      <PageHeader
        title="Settings"
        subtitle={isAdmin ? 'Your account, and how this server is set up.' : 'Your account and how you sign in.'}
      />

      {demoMode && (
        <Callout tone="info" icon={<Lock size={15} />}>
          Every demo visitor shares this account, so changes here are off. You can look around.
          Self-host FlowMiner to set up your own account.
        </Callout>
      )}

      <SectionTabs label="Settings sections" active={activeTab} tabs={tabs} />

      {activeTab === 'profile' && <ProfileTab />}
      {activeTab === 'security' && <SecurityTab />}
      {activeTab === 'connectors' && <ConnectorsTab />}
      {activeTab === 'workspace' && isAdmin && <WorkspaceTab />}
      {activeTab === 'ai' && isAdmin && <AISettingsTab />}
      {activeTab === 'health' && isAdmin && <HealthTab />}

      <VersionNote />
    </div>
  );
}
