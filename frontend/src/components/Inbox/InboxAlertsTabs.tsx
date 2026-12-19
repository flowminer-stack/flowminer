import { SectionTabs } from '@/components/ui';

/**
 * The two views behind the sidebar's "Inbox & alerts": tasks to act on, and
 * the alert rules that raise them. Shown under the page header of both.
 */
export function InboxAlertsTabs({ active }: { active: 'inbox' | 'alerts' }) {
  return (
    <SectionTabs
      label="Inbox and alerts"
      variant="pills"
      active={active}
      tabs={[
        { id: 'inbox', label: 'Tasks', to: '/inbox' },
        { id: 'alerts', label: 'Alerts', to: '/alerts' },
      ]}
    />
  );
}
