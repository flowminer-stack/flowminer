import React, { useEffect, useState } from 'react';
import clsx from 'clsx';
import {
  ChevronDown,
  Mail,
  Globe,
  Hash,
  Users,
  Inbox,
  X,
  Plus,
  Save,
  AlertTriangle,
} from 'lucide-react';
import { eventLogs as eventLogsApi } from '@/api/client';
import { Button } from '@/components/ui';

interface Alert {
  id: string;
  name: string;
  event_log_id: string;
  metric: string;
  condition: string;
  threshold: number;
  channel: string;
  channel_config: Record<string, any>;
  is_active: boolean;
  last_triggered?: string;
  last_value?: number;
  created_at: string;
}

export interface AlertConfigSave {
  project_id: string;
  name: string;
  event_log_id: string;
  metric: string;
  condition: string;
  threshold: number;
  channel: string;
  channel_config: Record<string, any>;
}

interface Named {
  id: string;
  name: string;
}

interface AlertConfigProps {
  alert?: Alert & { project_id?: string };
  /** Projects to pick from. The log list follows the chosen project. */
  projects: Named[];
  onSave: (alert: AlertConfigSave) => void;
  onCancel: () => void;
  // Preselects a notification channel when creating a new alert. Ignored
  // when `alert` (edit mode) is also provided.
  initialChannel?: string;
}

const metrics = [
  { value: 'avg_cycle_time', label: 'Average cycle time', unit: 'seconds' },
  { value: 'median_cycle_time', label: 'Median cycle time', unit: 'seconds' },
  { value: 'max_cycle_time', label: 'Longest cycle time', unit: 'seconds' },
  { value: 'rework_rate', label: 'Rework rate', unit: '%' },
  { value: 'case_count', label: 'Cases', unit: 'cases' },
  { value: 'variant_count', label: 'Variants', unit: 'variants' },
  { value: 'automation_rate', label: 'Automation rate', unit: '%' },
];

const conditions = [
  { value: 'gt', label: 'Greater than', symbol: '>' },
  { value: 'lt', label: 'Less than', symbol: '<' },
  { value: 'eq', label: 'Equal to', symbol: '=' },
  { value: 'gte', label: 'Greater than or equal', symbol: '>=' },
  { value: 'lte', label: 'Less than or equal', symbol: '<=' },
];

const channels = [
  { value: 'email', label: 'Email', icon: Mail },
  { value: 'slack', label: 'Slack', icon: Hash },
  { value: 'teams', label: 'Teams', icon: Users },
  { value: 'webhook', label: 'Webhook', icon: Globe },
  { value: 'in_app', label: 'In-app', icon: Inbox },
];

const AlertConfig: React.FC<AlertConfigProps> = ({
  alert,
  projects,
  onSave,
  onCancel,
  initialChannel,
}) => {
  const [projectId, setProjectId] = useState(alert?.project_id || projects[0]?.id || '');
  const [eventLogs, setEventLogs] = useState<Named[]>([]);
  const [name, setName] = useState(alert?.name || '');
  const [eventLogId, setEventLogId] = useState(alert?.event_log_id || '');
  const [metric, setMetric] = useState(alert?.metric || 'avg_cycle_time');
  const [condition, setCondition] = useState(alert?.condition || 'gt');
  const [threshold, setThreshold] = useState<number>(alert?.threshold ?? 0);
  const [channel, setChannel] = useState(
    alert?.channel || initialChannel || 'email'
  );
  const [emailRecipients, setEmailRecipients] = useState<string[]>(
    alert?.channel_config?.recipients || []
  );
  const [emailInput, setEmailInput] = useState('');
  const [webhookUrl, setWebhookUrl] = useState(
    alert?.channel_config?.url || ''
  );
  const [slackWebhookUrl, setSlackWebhookUrl] = useState(
    alert?.channel_config?.slack_webhook_url || ''
  );
  const [teamsWebhookUrl, setTeamsWebhookUrl] = useState(
    alert?.channel_config?.teams_webhook_url || alert?.channel_config?.url || ''
  );

  const [errors, setErrors] = useState<Record<string, string>>({});

  // Projects load after the dialog opens on a cold page.
  useEffect(() => {
    if (!projectId && projects[0]) setProjectId(projects[0].id);
  }, [projects, projectId]);

  useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    eventLogsApi
      .list(projectId)
      .then((logs) => {
        if (cancelled) return;
        setEventLogs(logs);
        setEventLogId((cur) => (logs.some((l) => l.id === cur) ? cur : logs[0]?.id ?? ''));
      })
      .catch(() => !cancelled && setEventLogs([]));
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const validate = (): boolean => {
    const newErrors: Record<string, string> = {};

    if (!name.trim()) newErrors.name = 'Give the alert a name';
    if (!eventLogId) newErrors.eventLogId = 'Pick the event log to watch';
    if (threshold < 0) newErrors.threshold = 'The line must be zero or more';

    if (channel === 'email' && emailRecipients.length === 0) {
      newErrors.channel = 'At least one email recipient is required';
    }
    if (channel === 'webhook' && !webhookUrl.trim()) {
      newErrors.channel = 'Webhook URL is required';
    }
    if (channel === 'slack' && !slackWebhookUrl.trim()) {
      newErrors.channel = 'Slack webhook URL is required';
    }
    if (channel === 'teams' && !teamsWebhookUrl.trim()) {
      newErrors.channel = 'Teams webhook URL is required';
    }
    // in_app needs no channel-specific config.

    setErrors(newErrors);
    return Object.keys(newErrors).length === 0;
  };

  const handleSave = () => {
    if (!validate()) return;

    const channelConfig: Record<string, any> = {};
    if (channel === 'email') channelConfig.recipients = emailRecipients;
    if (channel === 'webhook') channelConfig.url = webhookUrl;
    if (channel === 'slack') channelConfig.slack_webhook_url = slackWebhookUrl;
    if (channel === 'teams') {
      // Teams uses the same webhook_url backend column; expose it under `url`
      // so the parent's create mapping (channel_config.url -> webhook_url) picks
      // it up, and keep a typed alias for round-tripping in edit mode.
      channelConfig.url = teamsWebhookUrl;
      channelConfig.teams_webhook_url = teamsWebhookUrl;
    }
    // in_app: no channel_config payload required.

    onSave({
      project_id: projectId,
      name,
      event_log_id: eventLogId,
      metric,
      condition,
      threshold,
      channel,
      channel_config: channelConfig,
    });
  };

  const addEmailRecipient = () => {
    const email = emailInput.trim();
    if (!email) return;
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return;
    if (emailRecipients.includes(email)) return;
    setEmailRecipients((prev) => [...prev, email]);
    setEmailInput('');
  };

  const removeEmailRecipient = (email: string) => {
    setEmailRecipients((prev) => prev.filter((e) => e !== email));
  };

  const selectedMetric = metrics.find((m) => m.value === metric);

  return (
    <div className="overflow-hidden rounded-xl border border-line bg-surface-2">
      <div className="border-b border-line-divider px-6 py-4">
        <h2 className="m-0 text-[18px] font-semibold tracking-[-0.01em] text-fg">{alert ? 'Edit alert' : 'New alert'}</h2>
        <p className="m-0 mt-0.5 text-[13px] text-fg-muted">
          Pick a number to watch, the line it must not cross, and where to send the message.
        </p>
      </div>

      <div className="p-6 space-y-6">
        {/* Alert name */}
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
            Name
          </label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Cycle time over 10 days"
            className={clsx(
              'input w-full',
              errors.name && 'border-danger/50'
            )}
          />
          {errors.name && (
            <p className="mt-1 text-[12px] text-danger">{errors.name}</p>
          )}
        </div>

        {/* Project and event log */}
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="alert-project" className="mb-1.5 block text-[12px] font-medium text-fg-muted">
              Project
            </label>
            <select id="alert-project" value={projectId} onChange={(e) => setProjectId(e.target.value)} className="select w-full">
              {projects.length === 0 && <option value="">No projects yet</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor="alert-log" className="mb-1.5 block text-[12px] font-medium text-fg-muted">
              Event log
            </label>
            <select
              id="alert-log"
              value={eventLogId}
              onChange={(e) => setEventLogId(e.target.value)}
              className={clsx('select w-full', errors.eventLogId && 'border-danger/50')}
            >
              {eventLogs.length === 0 && <option value="">No logs in this project</option>}
              {eventLogs.map((log) => (
                <option key={log.id} value={log.id}>
                  {log.name}
                </option>
              ))}
            </select>
            {errors.eventLogId && <p className="mt-1 text-[12px] text-danger">{errors.eventLogId}</p>}
          </div>
        </div>

        {/* Condition builder */}
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-3">
            Fires when
          </label>
          <div className="flex flex-wrap items-start gap-3 p-4 bg-surface-1 rounded-xl border border-line">
            <div className="min-w-[180px] flex-1">
              <label className="block text-[11px] text-fg-faint mb-1">Number</label>
              <div className="relative">
                <select
                  value={metric}
                  onChange={(e) => setMetric(e.target.value)}
                  className="select w-full"
                >
                  {metrics.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </select>
                <ChevronDown className="absolute right-3 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-fg-faint pointer-events-none" />
              </div>
            </div>

            <div className="w-44">
              <label className="block text-[11px] text-fg-faint mb-1">Is</label>
              <div className="relative">
                <select
                  value={condition}
                  onChange={(e) => setCondition(e.target.value)}
                  className="select w-full"
                >
                  {conditions.map((c) => (
                    <option key={c.value} value={c.value}>
                      {c.label}
                    </option>
                  ))}
                </select>
                <ChevronDown className="absolute right-3 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-fg-faint pointer-events-none" />
              </div>
            </div>

            <div className="w-36">
              <label className="block text-[11px] text-fg-faint mb-1">
                Threshold {selectedMetric?.unit ? `(${selectedMetric.unit})` : ''}
              </label>
              <input
                type="number"
                value={threshold}
                onChange={(e) => setThreshold(Number(e.target.value))}
                min={0}
                className={clsx(
                  'input w-full',
                  errors.threshold && 'border-danger/50'
                )}
              />
            </div>
          </div>

          {/* Human-readable summary */}
          <div className="mt-2 flex items-center gap-2 px-1">
            <AlertTriangle className="w-3.5 h-3.5 text-warning" />
            <p className="text-[12px] text-fg-muted">
              Fires when{' '}
              <span className="font-medium text-fg-secondary">
                {selectedMetric?.label}
              </span>{' '}
              is{' '}
              <span className="font-medium text-fg-secondary">
                {conditions.find((c) => c.value === condition)?.label.toLowerCase()}
              </span>{' '}
              <span className="font-medium text-fg-secondary">
                {threshold} {selectedMetric?.unit}
              </span>
            </p>
          </div>
        </div>

        {/* Notification channel */}
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-3">
            Send the message to
          </label>

          {/* Channel selector */}
          <div className="flex flex-wrap items-center gap-2 mb-4">
            {channels.map((ch) => {
              const Icon = ch.icon;
              return (
                <button
                  key={ch.value}
                  onClick={() => setChannel(ch.value)}
                  className={clsx(
                    'flex items-center gap-2 px-3.5 py-2 rounded-lg text-[13px] font-medium border transition-colors',
                    channel === ch.value
                      ? 'border-ink bg-ink text-ink-fg'
                      : 'bg-surface-2 text-fg-muted border-line hover:border-line-strong'
                  )}
                >
                  <Icon className="w-4 h-4" />
                  {ch.label}
                </button>
              );
            })}
          </div>

          {/* Channel config */}
          <div className="p-4 bg-surface-1 rounded-xl border border-line">
            {channel === 'email' && (
              <div>
                <label className="block text-[11px] font-medium text-fg-faint mb-2">
                  Recipients
                </label>
                <div className="flex flex-wrap gap-2 mb-2">
                  {emailRecipients.map((email) => (
                    <span
                      key={email}
                      className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-tint text-fg-secondary"
                    >
                      <Mail className="w-3 h-3" />
                      {email}
                      <button
                        onClick={() => removeEmailRecipient(email)}
                        className="ml-0.5 hover:text-accent-hover transition-colors"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex items-center gap-2">
                  <input
                    type="email"
                    value={emailInput}
                    onChange={(e) => setEmailInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        addEmailRecipient();
                      }
                    }}
                    placeholder="name@company.com, then Enter"
                    className="input flex-1"
                  />
                  <button
                    onClick={addEmailRecipient}
                    className="btn-secondary p-2"
                  >
                    <Plus className="w-4 h-4" />
                  </button>
                </div>
              </div>
            )}

            {channel === 'webhook' && (
              <div>
                <label className="block text-[11px] font-medium text-fg-faint mb-2">
                  Webhook URL
                </label>
                <input
                  type="url"
                  value={webhookUrl}
                  onChange={(e) => setWebhookUrl(e.target.value)}
                  placeholder="https://your-service.com/webhook"
                  className="input w-full"
                />
                <p className="mt-1.5 text-[11px] text-fg-faint">
                  FlowMiner POSTs the alert as JSON to this URL.
                </p>
              </div>
            )}

            {channel === 'slack' && (
              <div>
                <label className="block text-[11px] font-medium text-fg-faint mb-2">
                  Slack webhook URL
                </label>
                <input
                  type="url"
                  value={slackWebhookUrl}
                  onChange={(e) => setSlackWebhookUrl(e.target.value)}
                  placeholder="https://hooks.slack.com/services/..."
                  className="input w-full"
                />
                <p className="mt-1.5 text-[11px] text-fg-faint">
                  Create an incoming webhook in your Slack workspace settings, then paste its URL.
                </p>
              </div>
            )}

            {channel === 'teams' && (
              <div>
                <label className="block text-[11px] font-medium text-fg-faint mb-2">
                  Teams webhook URL
                </label>
                <input
                  type="url"
                  value={teamsWebhookUrl}
                  onChange={(e) => setTeamsWebhookUrl(e.target.value)}
                  placeholder="https://outlook.office.com/webhook/..."
                  className="input w-full"
                />
                <p className="mt-1.5 text-[11px] text-fg-faint">
                  Add an Incoming Webhook connector to your Teams channel and
                  paste its URL. Alerts post as an Adaptive Card.
                </p>
              </div>
            )}

            {channel === 'in_app' && (
              <div className="flex items-start gap-2">
                <Inbox className="mt-0.5 w-4 h-4 text-fg-faint" />
                <p className="text-[11px] text-fg-muted">
                  No setup required. In-app alerts surface inside FlowMiner when
                  the condition is met. Nothing leaves FlowMiner.
                </p>
              </div>
            )}
          </div>

          {errors.channel && (
            <p className="mt-2 text-[12px] text-danger flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" />
              {errors.channel}
            </p>
          )}
        </div>
      </div>

      <div className="flex items-center justify-end gap-2 border-t border-line-divider bg-surface-1 px-6 py-4">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button variant="primary" icon={<Save size={14} />} onClick={handleSave}>
          {alert ? 'Save alert' : 'Create alert'}
        </Button>
      </div>
    </div>
  );
};

export default AlertConfig;
