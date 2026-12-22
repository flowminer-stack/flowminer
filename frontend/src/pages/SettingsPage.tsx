import { useSearchParams } from 'react-router-dom';
import { Lock } from 'lucide-react';
import clsx from 'clsx';
import { useAuthStore } from '@/store';
import { PageHeader, SectionTabs } from '@/components/ui';
import { Callout } from '@/components/patterns';
import ProfileTab from '@/components/Settings/ProfileTab';
import SecurityTab from '@/components/Settings/SecurityTab';
import AISettingsTab from '@/components/Settings/AISettingsTab';
import HealthTab from '@/components/Settings/HealthTab';
import ConnectorsTab from '@/components/Settings/ConnectorsTab';
import VersionNote from '@/components/Settings/VersionNote';
import UserManagementPage from '@/pages/UserManagementPage';
import TeamsPage from '@/pages/TeamsPage';
import UsageAdminPage from '@/pages/UsageAdminPage';
import AuditLogPage from '@/pages/AuditLogPage';

type Tab = 'profile' | 'security' | 'connectors' | 'users' | 'teams' | 'usage' | 'audit' | 'ai' | 'health';

const ALL_TABS: { id: Tab; label: string; admin: boolean; wide: boolean }[] = [
  { id: 'profile', label: 'Profile', admin: false, wide: false },
  { id: 'security', label: 'Security', admin: false, wide: false },
  { id: 'connectors', label: 'Connectors', admin: false, wide: false },
  { id: 'users', label: 'Users', admin: true, wide: true },
  { id: 'teams', label: 'Teams', admin: true, wide: true },
  { id: 'usage', label: 'Usage', admin: true, wide: true },
  { id: 'audit', label: 'Audit log', admin: true, wide: true },
  { id: 'ai', label: 'AI provider', admin: true, wide: false },
  { id: 'health', label: 'System health', admin: true, wide: false },
];

export default function SettingsPage() {
  const user = useAuthStore((s) => s.user);
  const demoMode = useAuthStore((s) => s.demoMode);
  const isAdmin = user?.role === 'admin';

  const [searchParams] = useSearchParams();
  // The old Workspace tab was a list of links to the admin pages. Users is its first stop.
  const rawTab = searchParams.get('tab');
  const requested = rawTab === 'workspace' ? 'users' : rawTab;
  const visibleTabs = ALL_TABS.filter((t) => isAdmin || !t.admin);
  const current = visibleTabs.find((t) => t.id === requested) ?? visibleTabs[0];
  const activeTab = current.id;

  const tabs = visibleTabs.map((t) => ({ id: t.id, label: t.label, to: `?tab=${t.id}` }));

  return (
    <div className={clsx('mx-auto flex w-full flex-col gap-6', current.wide ? 'max-w-[1140px]' : 'max-w-[860px]')}>
      <PageHeader
        title="Settings"
        documentTitle={`${current.label} · Settings`}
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
      {activeTab === 'users' && isAdmin && <UserManagementPage embedded />}
      {activeTab === 'teams' && isAdmin && <TeamsPage embedded />}
      {activeTab === 'usage' && isAdmin && <UsageAdminPage embedded />}
      {activeTab === 'audit' && isAdmin && <AuditLogPage embedded />}
      {activeTab === 'ai' && isAdmin && <AISettingsTab />}
      {activeTab === 'health' && isAdmin && <HealthTab />}

      <VersionNote />
    </div>
  );
}
