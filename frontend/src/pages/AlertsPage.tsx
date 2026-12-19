import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, Bell, Trash2, Play, Power, PowerOff, Mail, Globe, MessageSquare, Users, Inbox } from 'lucide-react';
import { alerts as alertsApi } from '@/api/client';
import type { Alert } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import AlertConfig, { type AlertConfigSave } from '@/components/Alerts/AlertConfig';
import { Button, Card, CardHeader, EmptyState, Page, PageHeader, Pill, StatCard, Table, num, useLockProps } from '@/components/ui';
import { useProjectsStore, useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { apiErrorMessage } from '@/utils/apiError';
import { formatDuration, formatRelativeTime } from '@/utils/format';
import { InboxAlertsTabs } from '@/components/Inbox/InboxAlertsTabs';

const CHANNELS: Record<string, { label: string; icon: typeof Mail; hint: string }> = {
  email: { label: 'Email', icon: Mail, hint: 'Any list of people' },
  slack: { label: 'Slack', icon: MessageSquare, hint: 'A channel webhook' },
  teams: { label: 'Teams', icon: Users, hint: 'A channel webhook' },
  webhook: { label: 'Webhook', icon: Globe, hint: 'Any HTTP endpoint' },
  in_app: { label: 'In-app', icon: Inbox, hint: 'A notification here' },
};

const METRICS: Record<string, { label: string; unit: 'seconds' | 'percent' | 'count' }> = {
  avg_cycle_time: { label: 'Average cycle time', unit: 'seconds' },
  median_cycle_time: { label: 'Median cycle time', unit: 'seconds' },
  max_cycle_time: { label: 'Longest cycle time', unit: 'seconds' },
  rework_rate: { label: 'Rework rate', unit: 'percent' },
  case_count: { label: 'Cases', unit: 'count' },
  variant_count: { label: 'Variants', unit: 'count' },
  automation_rate: { label: 'Automation rate', unit: 'percent' },
};

const CONDITION_WORDS: Record<string, string> = {
  gt: 'above',
  gte: 'at or above',
  lt: 'below',
  lte: 'at or below',
  eq: 'equal to',
};
const CONDITION_SIGNS: Record<string, string> = { gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=' };

const metricLabel = (m: string) => METRICS[m]?.label ?? m.replace(/_/g, ' ');

function metricValue(metric: string, v: number | null | undefined): string {
  if (v == null || Number.isNaN(v)) return 'none';
  const unit = METRICS[metric]?.unit;
  if (unit === 'seconds') return formatDuration(v);
  if (unit === 'percent') return `${Number(v.toFixed(1))}%`;
  return v.toLocaleString('en-US');
}

const DAY = 86400e3;

/** Whether the last reading is on the wrong side of the line. */
function crossed(a: Alert): boolean {
  const v = a.last_value;
  if (v == null) return false;
  switch (a.condition) {
    case 'gt':
      return v > a.threshold;
    case 'gte':
      return v >= a.threshold;
    case 'lt':
      return v < a.threshold;
    case 'lte':
      return v <= a.threshold;
    default:
      return v === a.threshold;
  }
}

export default function AlertsPage() {
  const addNotification = useUIStore((s) => s.addNotification);
  const projects = useProjectsStore((s) => s.projects);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);
  const lock = useWriteLock();

  const [alertList, setAlertList] = useState<Alert[]>([]);
  const [loading, setLoading] = useState(true);
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [presetChannel, setPresetChannel] = useState<string | undefined>();
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  useEffect(() => {
    loadAlerts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadAlerts = async () => {
    setLoading(true);
    try {
      setAlertList(await alertsApi.list());
    } catch {
      addNotification({ type: 'error', title: 'Could not load alerts' });
    } finally {
      setLoading(false);
    }
  };

  const projectName = useMemo(() => {
    const m = new Map(projects.map((p) => [p.id, p.name]));
    return (id: string) => m.get(id) ?? null;
  }, [projects]);

  const openCreate = (channel?: string) => {
    if (lock) return;
    setPresetChannel(channel);
    setShowCreateModal(true);
  };

  const handleDelete = async (alert: Alert) => {
    if (lock) return;
    const ok = await confirmDialog({
      title: `Delete alert "${alert.name}"?`,
      message: 'The alert stops watching this number and its last reading is removed.',
      confirmLabel: 'Delete alert',
      danger: true,
    });
    if (!ok) return;
    try {
      await alertsApi.delete(alert.id);
      setAlertList((prev) => prev.filter((a) => a.id !== alert.id));
      addNotification({ type: 'success', title: 'Alert deleted' });
    } catch {
      addNotification({ type: 'error', title: 'Could not delete the alert' });
    }
  };

  const handleToggle = async (alert: Alert) => {
    if (lock) return;
    setBusyId(alert.id);
    try {
      const updated = await alertsApi.update(alert.id, { is_active: !alert.is_active } as never);
      setAlertList((prev) => prev.map((a) => (a.id === alert.id ? updated : a)));
    } catch {
      addNotification({ type: 'error', title: 'Could not update the alert' });
    } finally {
      setBusyId(null);
    }
  };

  const handleTest = async (alert: Alert) => {
    if (lock) return;
    setBusyId(alert.id);
    try {
      const result = await alertsApi.test(alert.id);
      addNotification({
        type: result.success ? 'success' : 'error',
        title: result.success ? 'Test message sent' : 'Test failed',
        message: result.message,
      });
    } catch {
      addNotification({ type: 'error', title: 'Test failed' });
    } finally {
      setBusyId(null);
    }
  };

  const handleCreateAlert = async (data: AlertConfigSave) => {
    try {
      await alertsApi.create({
        project_id: data.project_id,
        name: data.name,
        event_log_id: data.event_log_id,
        metric: data.metric,
        condition: data.condition,
        threshold: data.threshold,
        notification_channel: data.channel,
        webhook_url: data.channel_config?.url || data.channel_config?.slack_webhook_url,
        email_recipients: data.channel_config?.recipients,
      });
      await loadAlerts();
      setShowCreateModal(false);
      addNotification({ type: 'success', title: 'Alert created', message: `"${data.name}" is now watching.` });
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'Could not create the alert',
        message: apiErrorMessage(err, 'The alert was not saved.'),
      });
    }
  };

  const activeCount = alertList.filter((a) => a.is_active).length;
  const events = useMemo(
    () =>
      alertList
        .filter((a) => a.last_triggered)
        .sort((a, b) => (b.last_triggered ?? '').localeCompare(a.last_triggered ?? '')),
    [alertList],
  );
  const firedThisWeek = events.filter((a) => Date.now() - new Date(a.last_triggered as string).getTime() < 7 * DAY).length;

  return (
    <Page width="default" gap="lg">
      <PageHeader
        title="Alerts"
        subtitle="Get a message when a process number crosses a line you set."
        actions={
          <Button
            variant="primary"
            size="lg"
            icon={<Plus size={15} />}
            onClick={() => openCreate()}
            lockReason={lock}
          >
            New alert
          </Button>
        }
      />
      <InboxAlertsTabs active="alerts" />

      {loading ? (
        <LoadingSpinner size="lg" text="Loading alerts…" />
      ) : alertList.length === 0 ? (
        <AlertsEmpty lock={lock} onCreate={openCreate} />
      ) : (
        <>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3.5">
            <StatCard
              label="Alerts"
              value={alertList.length}
              unit={`${activeCount} on`}
              footnote={activeCount === alertList.length ? 'All alerts are watching.' : `${alertList.length - activeCount} paused.`}
            />
            <StatCard
              label="Fired in the last 7 days"
              value={firedThisWeek}
              emphasis={firedThisWeek > 0}
              footnote={firedThisWeek > 0 ? 'Each one crossed its line at least once.' : 'Nothing crossed its line this week.'}
            />
            <StatCard
              label="Last fired"
              value={<span className="text-[24px]">{events[0]?.last_triggered ? formatRelativeTime(events[0].last_triggered) : 'Not yet'}</span>}
              footnote={events[0] ? events[0].name : 'FlowMiner checks alerts every five minutes.'}
            />
          </div>

          <div className="flex flex-wrap items-start gap-3.5">
            <Card aria-labelledby="alert-defs-h" className="min-w-0 flex-[2_1_560px]">
              <CardHeader
                id="alert-defs-h"
                title="Alert definitions"
                subtitle="What each alert watches and where it sends the message"
              />
              <Table minWidth={720}>
                <thead>
                  <tr>
                    <th>Alert</th>
                    <th>Fires when</th>
                    <th>Sends to</th>
                    <th className="text-right">Last reading</th>
                    <th>Status</th>
                    <th>
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {alertList.map((alert) => {
                    const ch = CHANNELS[alert.notification_channel] ?? CHANNELS.webhook;
                    const ChIcon = ch.icon;
                    const over = crossed(alert);
                    return (
                      <tr key={alert.id}>
                        <th scope="row" className="font-normal">
                          <span className="block text-[14px] font-medium text-fg">{alert.name}</span>
                          {projectName(alert.project_id) && (
                            <span className="block text-[12px] text-fg-muted">{projectName(alert.project_id)}</span>
                          )}
                        </th>
                        <td className="text-[13px] text-fg-secondary">
                          {metricLabel(alert.metric)}{' '}
                          <span className="font-mono text-fg">
                            {CONDITION_SIGNS[alert.condition] ?? alert.condition} {metricValue(alert.metric, alert.threshold)}
                          </span>
                        </td>
                        <td>
                          <span className="inline-flex items-center gap-1.5 text-[13px] text-fg-secondary">
                            <ChIcon size={13} aria-hidden className="text-fg-muted" />
                            {ch.label}
                          </span>
                        </td>
                        <td className={num}>
                          <span className={over ? 'text-accent-strong' : undefined}>{metricValue(alert.metric, alert.last_value)}</span>
                        </td>
                        <td>
                          {alert.is_active ? (
                            <Pill tone="success" dot>
                              On
                            </Pill>
                          ) : (
                            <Pill dot>Paused</Pill>
                          )}
                        </td>
                        <td>
                          <div className="flex items-center justify-end gap-0.5">
                            <Button
                              size="sm"
                              variant="ghost"
                              iconOnly
                              aria-label={`Send a test message for ${alert.name}`}
                              title="Send a test message"
                              icon={<Play size={14} />}
                              onClick={() => handleTest(alert)}
                              lockReason={lock}
                              disabled={busyId === alert.id}
                            />
                            <Button
                              size="sm"
                              variant="ghost"
                              iconOnly
                              aria-label={alert.is_active ? `Pause ${alert.name}` : `Switch on ${alert.name}`}
                              title={alert.is_active ? 'Pause alert' : 'Switch alert on'}
                              icon={alert.is_active ? <PowerOff size={14} /> : <Power size={14} />}
                              onClick={() => handleToggle(alert)}
                              lockReason={lock}
                              disabled={busyId === alert.id}
                            />
                            <Button
                              size="sm"
                              variant="ghost"
                              iconOnly
                              aria-label={`Delete ${alert.name}`}
                              title="Delete alert"
                              icon={<Trash2 size={14} />}
                              onClick={() => handleDelete(alert)}
                              lockReason={lock}
                            />
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            </Card>

            <Card aria-labelledby="alert-events-h" className="min-w-0 flex-[1_1_300px]">
              <CardHeader id="alert-events-h" title="Recent alerts" subtitle="The last time each alert fired" />
              {events.length === 0 ? (
                <EmptyState
                  variant="inline"
                  title="Nothing has fired yet"
                  description="When a number crosses its line, the alert shows up here with the reading that set it off."
                />
              ) : (
                <ul className="m-0 list-none p-0">
                  {events.map((a) => (
                    <li key={a.id} className="flex flex-col gap-0.5 border-b border-line-divider px-5 py-3 last:border-b-0">
                      <div className="flex items-center justify-between gap-2">
                        <span className="min-w-0 truncate text-[14px] font-medium text-fg">{a.name}</span>
                        <span className="shrink-0 text-[12px] text-fg-muted">
                          {formatRelativeTime(a.last_triggered as string)}
                        </span>
                      </div>
                      <span className="text-[13px] text-fg-secondary">
                        {metricLabel(a.metric)} was{' '}
                        <span className="font-mono text-accent-strong">{metricValue(a.metric, a.last_value)}</span>,{' '}
                        {CONDITION_WORDS[a.condition] ?? a.condition}{' '}
                        <span className="font-mono">{metricValue(a.metric, a.threshold)}</span>
                      </span>
                      {a.event_log_id && (
                        <Link
                          to={`/process/${a.event_log_id}`}
                          className="w-fit text-[12px] text-fg-muted underline-offset-2 hover:text-accent-strong hover:underline"
                        >
                          Open the log
                        </Link>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}

      <Modal
        isOpen={showCreateModal}
        onClose={() => {
          setShowCreateModal(false);
          setPresetChannel(undefined);
        }}
        size="xl"
      >
        {showCreateModal && (
          <AlertConfig
            projects={projects}
            onSave={handleCreateAlert}
            onCancel={() => {
              setShowCreateModal(false);
              setPresetChannel(undefined);
            }}
            initialChannel={presetChannel}
          />
        )}
      </Modal>
    </Page>
  );
}

/** No alerts yet: what an alert is, an example, and where messages can go. */
function AlertsEmpty({ lock, onCreate }: { lock: string | null; onCreate: (channel?: string) => void }) {
  const channelLock = useLockProps(lock);
  return (
    <section
      aria-labelledby="alerts-empty-h"
      className="flex flex-col gap-5 rounded-xl border border-dashed border-line-strong bg-surface-2 px-6 py-8"
    >
      <div className="flex flex-col gap-1.5">
        <div className="mb-1 flex h-10 w-10 items-center justify-center rounded-[10px] bg-tint text-fg-secondary">
          <Bell size={18} aria-hidden />
        </div>
        <h2 id="alerts-empty-h" className="m-0 text-[16px] font-semibold text-fg">
          No alerts yet
        </h2>
        <p className="m-0 max-w-[620px] text-[13px] leading-relaxed text-fg-secondary">
          An alert watches one number on one event log, such as average cycle time or rework rate. FlowMiner checks it
          every five minutes and sends a message when it crosses the line you set. For example, "tell #ops in Slack
          when average cycle time goes above 10 days".
        </p>
      </div>
      <div className="flex flex-col gap-2">
        <span className="text-[12px] font-medium text-fg-muted">Where an alert can send its message</span>
        {channelLock.description}
        <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(160px,1fr))] gap-2 p-0">
          {Object.entries(CHANNELS).map(([id, c]) => {
            const Icon = c.icon;
            return (
              <li key={id}>
                <button
                  type="button"
                  onClick={() => onCreate(id)}
                  title={`New alert that sends to ${c.label}`}
                  {...channelLock.props}
                  className="flex w-full items-start gap-2.5 rounded-lg border border-line bg-surface-1 p-3 text-left transition-colors hover:border-line-strong hover:bg-surface-3 aria-disabled:cursor-default aria-disabled:hover:border-line aria-disabled:hover:bg-surface-1"
                >
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-tint text-fg-secondary">
                    <Icon size={14} aria-hidden />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-[13px] font-medium text-fg">{c.label}</span>
                    <span className="block text-[12px] text-fg-muted">{c.hint}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" icon={<Plus size={15} />} onClick={() => onCreate()} lockReason={lock}>
          New alert
        </Button>
        {lock && <span className="text-[12px] text-fg-muted">{lock}</span>}
      </div>
    </section>
  );
}
