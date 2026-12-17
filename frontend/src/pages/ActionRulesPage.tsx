import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Plus,
  Zap,
  Trash2,
  Play,
  Power,
  PowerOff,
  Pencil,
  ChevronRight,
  Save,
  ExternalLink,
  ArrowRight,
} from 'lucide-react';
import clsx from 'clsx';
import { actionRules as actionRulesApi } from '@/api/actionRules';
import { firstProjectWith } from '@/utils/firstProjectWith';
import { connectors as connectorsApi } from '@/api/connectors';
import { eventLogs as eventLogsApi } from '@/api/client';
import type { Connector, ConnectorRegistryEntry, EventLog } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import { Button, ButtonLink, Card, CardHeader, EmptyState, Page, PageHeader, Pill, StatCard, Table, mono } from '@/components/ui';
import { useUIStore, useProjectsStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { formatDuration, formatRelativeTime } from '@/utils/format';
import { confirmDialog } from '@/components/common/ConfirmDialog';

// ─── Domain constants ─────────────────────────────────────────────────────────
// Mirror the backend action_engine: condition metrics/operators and the action
// types in scope (create_task | notify_in_app | notify_webhook | escalate |
// tag_case).

interface ActionRule {
  id: string;
  project_id: string;
  event_log_id: string | null;
  name: string;
  description: string | null;
  enabled: boolean;
  condition: Record<string, any>;
  action: Record<string, any>;
  cooldown_seconds: number;
  trigger_count: number;
  last_triggered_at: string | null;
  created_at: string;
}

interface RuleExecution {
  id: string;
  case_id: string;
  triggered_at: string | null;
  success: boolean;
  details: Record<string, any> | null;
}

const METRICS = [
  { value: 'case_duration', label: 'Case duration', unit: 'seconds' },
  { value: 'time_on_activity', label: 'Time on current activity', unit: 'seconds' },
  { value: 'event_count', label: 'Event count', unit: 'events' },
  { value: 'rework_count', label: 'Rework count', unit: 'repeats' },
  { value: 'current_activity', label: 'Current activity', unit: '' },
] as const;

const OPERATORS = [
  { value: 'gt', label: '>' },
  { value: 'gte', label: '>=' },
  { value: 'lt', label: '<' },
  { value: 'lte', label: '<=' },
  { value: 'eq', label: '=' },
  { value: 'neq', label: '!=' },
] as const;

const ACTION_TYPES = [
  { value: 'create_task', label: 'Create task' },
  { value: 'notify_in_app', label: 'Notify in-app' },
  { value: 'notify_webhook', label: 'Notify webhook' },
  { value: 'escalate', label: 'Escalate' },
  { value: 'tag_case', label: 'Tag case' },
  { value: 'create_external_record', label: 'Open a ticket' },
] as const;

const PRIORITIES = ['low', 'medium', 'high', 'urgent'] as const;

const metricLabel = (m: string) => METRICS.find((x) => x.value === m)?.label ?? m;
const operatorLabel = (o: string) => OPERATORS.find((x) => x.value === o)?.label ?? o;
const actionLabel = (a: string) => ACTION_TYPES.find((x) => x.value === a)?.label ?? a;

// ─── Rule form ────────────────────────────────────────────────────────────────

interface RuleFormState {
  name: string;
  description: string;
  eventLogId: string;
  metric: string;
  operator: string;
  value: string;
  currentActivity: string;
  actionType: string;
  cooldownSeconds: number;
  enabled: boolean;
  // action params (per type)
  taskTitle: string;
  assignee: string;
  priority: string;
  webhookUrl: string;
  escalateLevel: string;
  tag: string;
  // create_external_record params
  connectorId: string;
  extTitle: string;
  extDescription: string;
  extPriority: string;
}

function emptyForm(): RuleFormState {
  return {
    name: '',
    description: '',
    eventLogId: '',
    metric: 'case_duration',
    operator: 'gt',
    value: '',
    currentActivity: '',
    actionType: 'create_task',
    cooldownSeconds: 3600,
    enabled: true,
    taskTitle: '',
    assignee: '',
    priority: 'medium',
    webhookUrl: '',
    escalateLevel: 'manager',
    tag: 'flagged',
    connectorId: '',
    extTitle: '',
    extDescription: '',
    extPriority: 'medium',
  };
}

function formFromRule(r: ActionRule): RuleFormState {
  const c = r.condition || {};
  const a = r.action || {};
  const p = a.params || {};
  return {
    name: r.name,
    description: r.description ?? '',
    eventLogId: r.event_log_id ?? '',
    metric: c.metric ?? 'case_duration',
    operator: c.operator ?? 'gt',
    value: c.value != null ? String(c.value) : '',
    currentActivity: c.current_activity ?? '',
    actionType: a.type ?? 'create_task',
    cooldownSeconds: r.cooldown_seconds ?? 3600,
    enabled: r.enabled,
    taskTitle: p.title ?? '',
    assignee: p.assignee ?? '',
    priority: p.priority ?? 'medium',
    webhookUrl: p.url ?? '',
    escalateLevel: p.level ?? 'manager',
    tag: p.tag ?? 'flagged',
    connectorId: p.connector_id ?? '',
    extTitle: p.title ?? '',
    extDescription: p.description ?? '',
    extPriority: p.priority ?? 'medium',
  };
}

interface RuleFormProps {
  initial?: ActionRule;
  eventLogs: EventLog[];
  connectors: Connector[];
  registry: ConnectorRegistryEntry[];
  saving: boolean;
  onSave: (body: any) => void;
  onCancel: () => void;
}

function RuleForm({
  initial,
  eventLogs,
  connectors,
  registry,
  saving,
  onSave,
  onCancel,
}: RuleFormProps) {
  const [f, setF] = useState<RuleFormState>(() =>
    initial ? formFromRule(initial) : emptyForm(),
  );
  const [errors, setErrors] = useState<Record<string, string>>({});

  const set = <K extends keyof RuleFormState>(key: K, val: RuleFormState[K]) =>
    setF((prev) => ({ ...prev, [key]: val }));

  const isActivityMetric = f.metric === 'current_activity';

  // Only connector types whose registry entry advertises write-back can create
  // an external record. Keep their write_back_label handy for the hint.
  const writeBackTypes = useMemo(() => {
    const m = new Map<string, ConnectorRegistryEntry>();
    for (const e of registry) {
      if (e.supports_write_back) m.set(e.id, e);
    }
    return m;
  }, [registry]);

  const writeBackConnectors = useMemo(
    () => connectors.filter((c) => writeBackTypes.has(c.connector_type)),
    [connectors, writeBackTypes],
  );

  const selectedConnector = connectors.find((c) => c.id === f.connectorId);
  const selectedWriteBackLabel = selectedConnector
    ? writeBackTypes.get(selectedConnector.connector_type)?.write_back_label
    : null;

  const validate = (): boolean => {
    const e: Record<string, string> = {};
    if (!f.name.trim()) e.name = 'Name is required';
    if (!f.eventLogId) e.eventLogId = 'An event log is required to evaluate the rule';
    if (!String(f.value).trim()) e.value = 'A comparison value is required';
    if (f.actionType === 'notify_webhook' && !f.webhookUrl.trim())
      e.webhookUrl = 'Webhook URL is required';
    if (f.actionType === 'create_external_record' && !f.connectorId.trim())
      e.connectorId = 'A connector is required to create the external record';
    setErrors(e);
    return Object.keys(e).length === 0;
  };

  const handleSave = () => {
    if (!validate()) return;

    // Numeric metrics coerce the value to a number; current_activity stays a string.
    const value = isActivityMetric ? f.value.trim() : Number(f.value);

    const condition: Record<string, any> = {
      metric: f.metric,
      operator: f.operator,
      value,
    };
    if (!isActivityMetric && f.currentActivity.trim())
      condition.current_activity = f.currentActivity.trim();

    const params: Record<string, any> = {};
    if (f.actionType === 'create_task') {
      if (f.taskTitle.trim()) params.title = f.taskTitle.trim();
      if (f.assignee.trim()) params.assignee = f.assignee.trim();
      params.priority = f.priority;
    } else if (f.actionType === 'notify_in_app') {
      if (f.taskTitle.trim()) params.title = f.taskTitle.trim();
      params.priority = f.priority;
    } else if (f.actionType === 'notify_webhook') {
      params.url = f.webhookUrl.trim();
    } else if (f.actionType === 'escalate') {
      params.level = f.escalateLevel.trim() || 'manager';
    } else if (f.actionType === 'tag_case') {
      params.tag = f.tag.trim() || 'flagged';
    } else if (f.actionType === 'create_external_record') {
      params.connector_id = f.connectorId;
      if (f.extTitle.trim()) params.title = f.extTitle.trim();
      if (f.extDescription.trim()) params.description = f.extDescription.trim();
      if (f.extPriority) params.priority = f.extPriority;
    }

    onSave({
      name: f.name.trim(),
      description: f.description.trim() || null,
      event_log_id: f.eventLogId,
      enabled: f.enabled,
      condition,
      action: { type: f.actionType, params },
      cooldown_seconds: Number(f.cooldownSeconds) || 0,
    });
  };

  const selectedMetric = METRICS.find((m) => m.value === f.metric);

  return (
    <div className="overflow-hidden rounded-xl border border-line bg-surface-2">
      <div className="border-b border-line-divider px-6 py-4">
        <h2 className="m-0 text-[18px] font-semibold tracking-[-0.01em] text-fg">
          {initial ? 'Edit rule' : 'New rule'}
        </h2>
        <p className="m-0 mt-0.5 text-[13px] text-fg-muted">
          Pick a condition and an action. FlowMiner runs the action for each open case that matches.
        </p>
      </div>

      <div className="p-6 space-y-6">
        {/* Name + description */}
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Rule name
            </label>
            <input
              type="text"
              value={f.name}
              onChange={(e) => set('name', e.target.value)}
              placeholder="e.g. Escalate stuck approvals"
              className={clsx('input w-full', errors.name && 'border-danger/50')}
            />
            {errors.name && <p className="mt-1 text-[12px] text-danger">{errors.name}</p>}
          </div>
          <div>
            <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Event log
            </label>
            <select
              value={f.eventLogId}
              onChange={(e) => set('eventLogId', e.target.value)}
              className={clsx('select w-full', errors.eventLogId && 'border-danger/50')}
            >
              <option value="">Pick an event log</option>
              {eventLogs.map((log) => (
                <option key={log.id} value={log.id}>
                  {log.name}
                </option>
              ))}
            </select>
            {errors.eventLogId && (
              <p className="mt-1 text-[12px] text-danger">{errors.eventLogId}</p>
            )}
          </div>
        </div>

        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
            Description <span className="font-normal text-fg-faint">(optional)</span>
          </label>
          <input
            type="text"
            value={f.description}
            onChange={(e) => set('description', e.target.value)}
            placeholder="What does this rule do?"
            className="input w-full"
          />
        </div>

        {/* Condition */}
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-3">
            Condition
          </label>
          <div className="flex flex-wrap items-start gap-3 p-4 bg-surface-1 rounded-xl border border-line">
            <div className="min-w-[200px] flex-1">
              <label className="block text-[11px] text-fg-faint mb-1">When</label>
              <select
                value={f.metric}
                onChange={(e) => set('metric', e.target.value)}
                className="select w-full"
              >
                {METRICS.map((m) => (
                  <option key={m.value} value={m.value}>
                    {m.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="w-28">
              <label className="block text-[11px] text-fg-faint mb-1">Is</label>
              <select
                value={f.operator}
                onChange={(e) => set('operator', e.target.value)}
                className="select w-full"
              >
                {OPERATORS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>
            <div className="w-44">
              <label className="block text-[11px] text-fg-faint mb-1">
                Value {selectedMetric?.unit ? `(${selectedMetric.unit})` : ''}
              </label>
              <input
                type={isActivityMetric ? 'text' : 'number'}
                value={f.value}
                onChange={(e) => set('value', e.target.value)}
                placeholder={isActivityMetric ? 'Activity name' : '0'}
                className={clsx('input w-full', errors.value && 'border-danger/50')}
              />
              {errors.value && <p className="mt-1 text-[12px] text-danger">{errors.value}</p>}
            </div>
          </div>

          {!isActivityMetric && (
            <div className="mt-3">
              <label className="block text-[11px] text-fg-faint mb-1">
                Only when current activity is{' '}
                <span className="font-normal">(optional)</span>
              </label>
              <input
                type="text"
                value={f.currentActivity}
                onChange={(e) => set('currentActivity', e.target.value)}
                placeholder="e.g. Approval"
                className="input w-full max-w-sm"
              />
            </div>
          )}
        </div>

        {/* Action */}
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-3">
            Then do
          </label>
          <div className="flex flex-wrap gap-2 mb-4">
            {ACTION_TYPES.map((a) => (
              <button
                key={a.value}
                type="button"
                onClick={() => set('actionType', a.value)}
                className={clsx(
                  'px-4 py-2.5 rounded-lg text-[13px] font-medium border transition-colors',
                  f.actionType === a.value
                    ? 'border-ink bg-ink text-ink-fg'
                    : 'bg-surface-2 text-fg-muted border-line hover:border-line-strong',
                )}
              >
                {a.label}
              </button>
            ))}
          </div>

          <div className="p-4 bg-surface-1 rounded-xl border border-line space-y-4">
            {(f.actionType === 'create_task' || f.actionType === 'notify_in_app') && (
              <>
                <div>
                  <label className="block text-[11px] font-medium text-fg-faint mb-2">
                    Title <span className="font-normal">(optional)</span>
                  </label>
                  <input
                    type="text"
                    value={f.taskTitle}
                    onChange={(e) => set('taskTitle', e.target.value)}
                    placeholder="Defaults to “Review case …”"
                    className="input w-full"
                  />
                </div>
                <div className="grid gap-4 sm:grid-cols-2">
                  {f.actionType === 'create_task' && (
                    <div>
                      <label className="block text-[11px] font-medium text-fg-faint mb-2">
                        Assignee <span className="font-normal">(user id or email)</span>
                      </label>
                      <input
                        type="text"
                        value={f.assignee}
                        onChange={(e) => set('assignee', e.target.value)}
                        placeholder="owner@company.com"
                        className="input w-full"
                      />
                    </div>
                  )}
                  <div>
                    <label className="block text-[11px] font-medium text-fg-faint mb-2">
                      Priority
                    </label>
                    <select
                      value={f.priority}
                      onChange={(e) => set('priority', e.target.value)}
                      className="select w-full capitalize"
                    >
                      {PRIORITIES.map((p) => (
                        <option key={p} value={p} className="capitalize">
                          {p}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
              </>
            )}

            {f.actionType === 'notify_webhook' && (
              <div>
                <label className="block text-[11px] font-medium text-fg-faint mb-2">
                  Webhook URL
                </label>
                <input
                  type="url"
                  value={f.webhookUrl}
                  onChange={(e) => set('webhookUrl', e.target.value)}
                  placeholder="https://your-service.com/webhook"
                  className={clsx('input w-full', errors.webhookUrl && 'border-danger/50')}
                />
                {errors.webhookUrl && (
                  <p className="mt-1 text-[12px] text-danger">{errors.webhookUrl}</p>
                )}
                <p className="mt-1.5 text-[11px] text-fg-faint">
                  A POST with the rule + matched-case context is sent per matching case.
                </p>
              </div>
            )}

            {f.actionType === 'escalate' && (
              <div>
                <label className="block text-[11px] font-medium text-fg-faint mb-2">
                  Escalation level
                </label>
                <input
                  type="text"
                  value={f.escalateLevel}
                  onChange={(e) => set('escalateLevel', e.target.value)}
                  placeholder="e.g. manager"
                  className="input w-full max-w-sm"
                />
                <p className="mt-1.5 text-[11px] text-fg-faint">
                  Creates an urgent task in the inbox for the matched case.
                </p>
              </div>
            )}

            {f.actionType === 'tag_case' && (
              <div>
                <label className="block text-[11px] font-medium text-fg-faint mb-2">
                  Tag
                </label>
                <input
                  type="text"
                  value={f.tag}
                  onChange={(e) => set('tag', e.target.value)}
                  placeholder="e.g. flagged"
                  className="input w-full max-w-sm"
                />
              </div>
            )}

            {f.actionType === 'create_external_record' && (
              <>
                <div>
                  <label className="block text-[11px] font-medium text-fg-faint mb-2">
                    Connector
                  </label>
                  {writeBackConnectors.length === 0 ? (
                    <p className="text-[12px] text-fg-muted">
                      No write-back-capable connectors yet. Create a Jira,
                      ServiceNow, GitHub, Zendesk, or Salesforce connector first,
                      then come back to point this rule at it.
                    </p>
                  ) : (
                    <>
                      <select
                        value={f.connectorId}
                        onChange={(e) => set('connectorId', e.target.value)}
                        className={clsx(
                          'select w-full',
                          errors.connectorId && 'border-danger/50',
                        )}
                      >
                        <option value="">Select connector...</option>
                        {writeBackConnectors.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name} ({c.connector_type})
                          </option>
                        ))}
                      </select>
                      {errors.connectorId && (
                        <p className="mt-1 text-[12px] text-danger">
                          {errors.connectorId}
                        </p>
                      )}
                      {selectedWriteBackLabel && (
                        <p className="mt-1.5 text-[11px] text-fg-faint">
                          Creates a {selectedWriteBackLabel} in the connected
                          system for each matching case.
                        </p>
                      )}
                    </>
                  )}
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-fg-faint mb-2">
                    Title <span className="font-normal">(optional)</span>
                  </label>
                  <input
                    type="text"
                    value={f.extTitle}
                    onChange={(e) => set('extTitle', e.target.value)}
                    placeholder="e.g. Stuck case {case_id} at {current_activity}"
                    className="input w-full"
                  />
                  <p className="mt-1.5 text-[11px] text-fg-faint">
                    Use {'{case_id}'} and {'{current_activity}'} placeholders.
                  </p>
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-fg-faint mb-2">
                    Description <span className="font-normal">(optional)</span>
                  </label>
                  <textarea
                    value={f.extDescription}
                    onChange={(e) => set('extDescription', e.target.value)}
                    placeholder="What needs attention? Supports {case_id} / {current_activity}."
                    rows={3}
                    className="input w-full"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-fg-faint mb-2">
                    Priority
                  </label>
                  <select
                    value={f.extPriority}
                    onChange={(e) => set('extPriority', e.target.value)}
                    className="select w-full max-w-xs capitalize"
                  >
                    {PRIORITIES.map((p) => (
                      <option key={p} value={p} className="capitalize">
                        {p}
                      </option>
                    ))}
                  </select>
                </div>
              </>
            )}
          </div>
        </div>

        {/* Cooldown + enabled */}
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Cooldown (seconds)
            </label>
            <input
              type="number"
              min={0}
              value={f.cooldownSeconds}
              onChange={(e) => set('cooldownSeconds', Number(e.target.value))}
              className="input w-full max-w-xs"
            />
            <p className="mt-1.5 text-[11px] text-fg-faint">
              Minimum gap between automatic firings.
            </p>
          </div>
          <div className="flex items-center gap-3 pt-6">
            <button
              type="button"
              onClick={() => set('enabled', !f.enabled)}
              className={clsx(
                'flex items-center gap-2 px-4 py-2 rounded-lg text-[13px] font-medium border transition-colors',
                f.enabled
                  ? 'bg-success/10 text-success border-line-strong'
                  : 'bg-surface-2 text-fg-muted border-line',
              )}
            >
              {f.enabled ? <Power className="w-4 h-4" /> : <PowerOff className="w-4 h-4" />}
              {f.enabled ? 'Enabled' : 'Disabled'}
            </button>
          </div>
        </div>
      </div>

      <div className="flex items-center justify-end gap-2 border-t border-line-divider bg-surface-1 px-6 py-4">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button variant="primary" icon={<Save size={14} />} onClick={handleSave} disabled={saving}>
          {saving ? 'Saving…' : initial ? 'Save rule' : 'Create rule'}
        </Button>
      </div>
    </div>
  );
}

// ─── Rule display helpers ─────────────────────────────────────────────────────

const SECONDS_METRICS = new Set(['case_duration', 'time_on_activity']);

/** "Case duration > 3d", with seconds turned into a readable span. */
function conditionText(c: Record<string, any>): string {
  if (!c || !c.metric) return 'No condition set';
  const op = operatorLabel(c.operator ?? 'gt');
  const raw = c.value;
  const value =
    SECONDS_METRICS.has(c.metric) && raw !== '' && raw != null && !Number.isNaN(Number(raw))
      ? formatDuration(Number(raw))
      : String(raw ?? '');
  if (c.metric === 'current_activity') return `Current activity ${op} "${value}"`;
  return `${metricLabel(c.metric)} ${op} ${value}`;
}

/** The detail that goes with an action, e.g. "high priority" or the tag name. */
function actionDetail(a: Record<string, any>): string | null {
  const p = a?.params ?? {};
  switch (a?.type) {
    case 'create_task':
    case 'notify_in_app':
      return [p.title ? `"${p.title}"` : null, p.priority ? `${p.priority} priority` : null].filter(Boolean).join(', ') || null;
    case 'notify_webhook':
      try {
        return p.url ? new URL(p.url).host : null;
      } catch {
        return p.url ?? null;
      }
    case 'escalate':
      return p.level ? `to ${p.level}` : null;
    case 'tag_case':
      return p.tag ? `as "${p.tag}"` : null;
    case 'create_external_record':
      return p.title ? `"${p.title}"` : null;
    default:
      return null;
  }
}

function cooldownText(seconds: number): string {
  if (!seconds) return 'no cooldown';
  return `${formatDuration(seconds)} cooldown`;
}

/** One "When ... then ..." line. Used by rule cards and the empty-state example. */
function RuleSentence({ when, then, detail }: { when: string; then: string; detail?: string | null }) {
  return (
    <p className="m-0 flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[13px] text-fg-secondary">
      <span className="text-fg-muted">When</span>
      <span className="rounded-md bg-surface-1 px-2 py-0.5 text-[12.5px] text-fg ring-1 ring-inset ring-line">
        {when}
      </span>
      <ArrowRight size={14} aria-hidden className="text-fg-faint" />
      <span className="text-fg-muted">then</span>
      <span className="rounded-md bg-tint px-2 py-0.5 text-[12.5px] font-medium text-fg">{then}</span>
      {detail && <span className="text-fg-muted">{detail}</span>}
    </p>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function ActionRulesPage() {
  const addNotification = useUIStore((s) => s.addNotification);
  const { projects, fetchProjects } = useProjectsStore();
  const lock = useWriteLock();
  const lockTitle = lock ?? undefined;

  const [projectId, setProjectId] = useState('');
  const [rules, setRules] = useState<ActionRule[]>([]);
  const [logs, setLogs] = useState<EventLog[]>([]);
  const [connectorList, setConnectorList] = useState<Connector[]>([]);
  const [registry, setRegistry] = useState<ConnectorRegistryEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [runningId, setRunningId] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ActionRule | null>(null);

  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [executions, setExecutions] = useState<Record<string, RuleExecution[]>>({});

  const logName = useMemo(() => {
    const m = new Map(logs.map((l) => [l.id, l.name]));
    return (id: string | null) => (id ? m.get(id) ?? 'Unknown log' : 'No log');
  }, [logs]);

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  // Default to the first project that has rules, else the first project.
  useEffect(() => {
    if (projectId || projects.length === 0) return;
    let live = true;
    firstProjectWith(projects, async (pid) => (await actionRulesApi.list(pid)).length > 0).then((pid) => {
      if (live && pid) setProjectId((cur) => cur || pid);
    });
    return () => {
      live = false;
    };
  }, [projects, projectId]);

  const loadForProject = useCallback(async (pid: string) => {
    if (!pid) return;
    setLoading(true);
    try {
      const [ruleList, logList, connList] = await Promise.all([
        actionRulesApi.list(pid),
        eventLogsApi.list(pid),
        connectorsApi.list(pid).catch(() => [] as Connector[]),
      ]);
      setRules(ruleList);
      setLogs(logList);
      setConnectorList(connList);
    } catch {
      addNotification({ type: 'error', title: 'Could not load automations' });
    } finally {
      setLoading(false);
    }
  }, [addNotification]);

  // Registry is project-independent and drives which connector types support
  // write-back; best-effort, the picker just shows nothing if it fails.
  useEffect(() => {
    connectorsApi
      .getRegistry()
      .then(setRegistry)
      .catch(() => setRegistry([]));
  }, []);

  useEffect(() => {
    if (projectId) loadForProject(projectId);
  }, [projectId, loadForProject]);

  const openCreate = () => {
    if (lock) return;
    setEditing(null);
    setModalOpen(true);
  };

  const openEdit = (rule: ActionRule) => {
    if (lock) return;
    setEditing(rule);
    setModalOpen(true);
  };

  const handleSave = async (body: any) => {
    setSaving(true);
    try {
      if (editing) {
        await actionRulesApi.update(editing.id, body);
        addNotification({ type: 'success', title: 'Rule updated' });
      } else {
        await actionRulesApi.create({ ...body, project_id: projectId });
        addNotification({ type: 'success', title: 'Rule created' });
      }
      setModalOpen(false);
      setEditing(null);
      await loadForProject(projectId);
    } catch {
      addNotification({
        type: 'error',
        title: editing ? 'Could not update the rule' : 'Could not create the rule',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleToggle = async (rule: ActionRule) => {
    if (lock) return;
    try {
      const updated = await actionRulesApi.update(rule.id, { enabled: !rule.enabled });
      setRules((prev) => prev.map((r) => (r.id === rule.id ? updated : r)));
    } catch {
      addNotification({ type: 'error', title: 'Could not update the rule' });
    }
  };

  const handleDelete = async (rule: ActionRule) => {
    if (lock) return;
    const ok = await confirmDialog({
      title: `Delete rule "${rule.name}"?`,
      message: 'The rule is removed and stops acting on new cases. Tasks it already created stay in the inbox.',
      confirmLabel: 'Delete rule',
      danger: true,
    });
    if (!ok) return;
    try {
      await actionRulesApi.delete(rule.id);
      setRules((prev) => prev.filter((r) => r.id !== rule.id));
      addNotification({ type: 'success', title: 'Rule deleted' });
    } catch {
      addNotification({ type: 'error', title: 'Could not delete the rule' });
    }
  };

  const loadExecutions = useCallback(async (ruleId: string) => {
    try {
      const list = await actionRulesApi.executions(ruleId, 25);
      setExecutions((prev) => ({ ...prev, [ruleId]: list }));
    } catch {
      setExecutions((prev) => ({ ...prev, [ruleId]: [] }));
    }
  }, []);

  const handleRunNow = async (rule: ActionRule) => {
    if (lock) return;
    setRunningId(rule.id);
    try {
      // dry_run=false actually dispatches the action against matching cases.
      const res = await actionRulesApi.evaluate(rule.id, false);
      const matched = res?.matched ?? 0;
      const dispatched = Array.isArray(res?.dispatched) ? res.dispatched : [];
      const failures = dispatched.filter((d: any) => d && d.success === false).length;
      if (matched === 0) {
        addNotification({ type: 'info', title: 'Rule ran', message: 'No cases matched the condition.' });
      } else if (failures > 0) {
        addNotification({
          type: 'error',
          title: 'Rule ran with errors',
          message: `${matched} matching cases, ${failures} actions failed.`,
        });
      } else {
        addNotification({
          type: 'success',
          title: 'Rule ran',
          message: `${matched} matching cases. ${actionLabel(rule.action?.type)} sent for each.`,
        });
      }
      await loadForProject(projectId);
      if (expandedId === rule.id) await loadExecutions(rule.id);
    } catch {
      addNotification({ type: 'error', title: 'Could not run the rule' });
    } finally {
      setRunningId(null);
    }
  };

  const toggleHistory = (ruleId: string) => {
    if (expandedId === ruleId) {
      setExpandedId(null);
      return;
    }
    setExpandedId(ruleId);
    if (!executions[ruleId]) loadExecutions(ruleId);
  };

  const enabledCount = rules.filter((r) => r.enabled).length;
  const totalFired = rules.reduce((s, r) => s + (r.trigger_count ?? 0), 0);
  const lastFired: string | undefined = rules
    .map((r) => r.last_triggered_at)
    .filter((t): t is string => !!t)
    .sort()
    .slice(-1)[0];

  const projectPicker = (
    <label className="flex min-w-0 items-center gap-2">
      <span className="sr-only">Project</span>
      <select
        value={projectId}
        onChange={(e) => {
          setProjectId(e.target.value);
          setExpandedId(null);
        }}
        className="select h-[38px] max-w-[280px] text-[13px]"
      >
        {!projectId && <option value="">Pick a project</option>}
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <Page width="default" gap="lg">
      <PageHeader
        title="Automations"
        subtitle="Rules that act on open cases for you, by project."
        actions={
          <>
            {projectPicker}
            <Button
              variant="primary"
              size="lg"
              icon={<Plus size={15} />}
              onClick={openCreate}
              disabled={!projectId || !!lock}
              title={lockTitle}
            >
              New rule
            </Button>
          </>
        }
      />

      {loading ? (
        <LoadingSpinner size="lg" text="Loading automations…" />
      ) : !projectId ? (
        <EmptyState
          icon={Zap}
          title="Pick a project"
          description="Automations belong to a project. Choose one above to see its rules."
        />
      ) : rules.length === 0 ? (
        <AutomationsEmpty lock={lock} onCreate={openCreate} />
      ) : (
        <>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3.5">
            <StatCard
              label="Rules"
              value={rules.length}
              unit={`${enabledCount} on`}
              footnote={enabledCount === rules.length ? 'All rules are switched on.' : `${rules.length - enabledCount} paused.`}
            />
            <StatCard label="Times fired" value={totalFired.toLocaleString('en-US')} footnote="One firing is one matching case." />
            <StatCard
              label="Last fired"
              value={<span className="text-[24px]">{lastFired ? formatRelativeTime(lastFired) : 'Not yet'}</span>}
              footnote="FlowMiner checks every rule every five minutes."
            />
          </div>

          <Card aria-labelledby="rules-h">
            <CardHeader
              id="rules-h"
              title="Rules"
              subtitle={`${rules.length} ${rules.length === 1 ? 'rule' : 'rules'} in this project`}
            />
            <ul className="m-0 list-none p-0">
              {rules.map((rule) => {
                const isExpanded = expandedId === rule.id;
                const ruleExecs = executions[rule.id];
                return (
                  <li key={rule.id} className="border-b border-line-divider px-5 py-4 last:border-b-0">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div className="flex min-w-0 flex-[1_1_420px] flex-col gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className={clsx('m-0 text-[14px] font-semibold', rule.enabled ? 'text-fg' : 'text-fg-muted')}>
                            {rule.name}
                          </h3>
                          {rule.enabled ? (
                            <Pill tone="success" dot>
                              On
                            </Pill>
                          ) : (
                            <Pill dot>Paused</Pill>
                          )}
                        </div>
                        {rule.description && <p className="m-0 text-[13px] text-fg-muted">{rule.description}</p>}
                        <RuleSentence
                          when={conditionText(rule.condition)}
                          then={actionLabel(rule.action?.type)}
                          detail={actionDetail(rule.action)}
                        />
                        <p className="m-0 flex flex-wrap gap-x-3 gap-y-1 text-[12px] text-fg-muted">
                          <span className="font-mono">{logName(rule.event_log_id)}</span>
                          <span>{cooldownText(rule.cooldown_seconds)}</span>
                          <span>
                            fired <span className="font-mono">{rule.trigger_count}</span>{' '}
                            {rule.trigger_count === 1 ? 'time' : 'times'}
                          </span>
                          <span>
                            last run {rule.last_triggered_at ? formatRelativeTime(rule.last_triggered_at) : 'never'}
                          </span>
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        <Button
                          size="sm"
                          variant="secondary"
                          icon={<Play size={13} className={runningId === rule.id ? 'animate-pulse' : undefined} />}
                          onClick={() => handleRunNow(rule)}
                          disabled={!!lock || runningId === rule.id || !rule.event_log_id}
                          title={lockTitle ?? 'Run now: act on every matching case, ignoring the cooldown'}
                        >
                          Run now
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          iconOnly
                          aria-label={rule.enabled ? 'Pause rule' : 'Switch rule on'}
                          title={lockTitle ?? (rule.enabled ? 'Pause rule' : 'Switch rule on')}
                          icon={rule.enabled ? <PowerOff size={14} /> : <Power size={14} />}
                          onClick={() => handleToggle(rule)}
                          disabled={!!lock}
                        />
                        <Button
                          size="sm"
                          variant="ghost"
                          iconOnly
                          aria-label="Edit rule"
                          title={lockTitle ?? 'Edit rule'}
                          icon={<Pencil size={14} />}
                          onClick={() => openEdit(rule)}
                          disabled={!!lock}
                        />
                        <Button
                          size="sm"
                          variant="ghost"
                          iconOnly
                          aria-label="Delete rule"
                          title={lockTitle ?? 'Delete rule'}
                          icon={<Trash2 size={14} />}
                          onClick={() => handleDelete(rule)}
                          disabled={!!lock}
                        />
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => toggleHistory(rule.id)}
                      aria-expanded={isExpanded}
                      className="mt-2.5 flex items-center gap-1 text-[12px] font-medium text-fg-secondary hover:text-fg"
                    >
                      <ChevronRight size={13} aria-hidden className={clsx('transition-transform', isExpanded && 'rotate-90')} />
                      Recent runs
                    </button>

                    {isExpanded && (
                      <div className="mt-2.5 overflow-hidden rounded-lg border border-line-divider bg-surface-1">
                        {!ruleExecs ? (
                          <p className="m-0 px-4 py-3 text-[12px] text-fg-muted">Loading runs…</p>
                        ) : ruleExecs.length === 0 ? (
                          <p className="m-0 px-4 py-3 text-[12px] text-fg-muted">
                            No runs yet. The rule acts the first time a case matches.
                          </p>
                        ) : (
                          <Table minWidth={420} pinFirst={false}>
                            <thead>
                              <tr>
                                <th>Case</th>
                                <th>When</th>
                                <th>Result</th>
                              </tr>
                            </thead>
                            <tbody>
                              {ruleExecs.map((ex) => (
                                <tr key={ex.id}>
                                  <td className={mono}>{ex.case_id}</td>
                                  <td className="text-fg-muted">
                                    {ex.triggered_at ? formatRelativeTime(ex.triggered_at) : 'Unknown'}
                                  </td>
                                  <td>
                                    {ex.success ? (
                                      <span className="inline-flex flex-wrap items-center gap-2">
                                        <Pill tone="success" shape="tag">
                                          Done
                                        </Pill>
                                        {ex.details?.external_url && (
                                          <a
                                            href={ex.details.external_url}
                                            target="_blank"
                                            rel="noopener noreferrer"
                                            className="inline-flex items-center gap-1 text-[12px] text-accent-strong hover:underline"
                                            title={`Open in ${ex.details.external_system ?? 'the other system'}`}
                                          >
                                            <ExternalLink size={12} aria-hidden />
                                            {ex.details.external_id || ex.details.external_system || 'Open'}
                                          </a>
                                        )}
                                      </span>
                                    ) : (
                                      <span
                                        className="inline-flex items-center gap-2"
                                        title={ex.details?.error || ex.details?.note}
                                      >
                                        <Pill tone="accent" shape="tag">
                                          Failed
                                        </Pill>
                                        <span className="text-[12px] text-fg-muted">
                                          {ex.details?.error || ex.details?.note || ''}
                                        </span>
                                      </span>
                                    )}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </Table>
                        )}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </Card>
          <p className="m-0 text-[12px] text-fg-muted">
            Run now checks the rule against its log straight away and acts on every matching case, ignoring the cooldown.
          </p>
        </>
      )}

      <Modal
        isOpen={modalOpen}
        onClose={() => {
          setModalOpen(false);
          setEditing(null);
        }}
        size="xl"
      >
        {modalOpen && (
          <RuleForm
            initial={editing ?? undefined}
            eventLogs={logs}
            connectors={connectorList}
            registry={registry}
            saving={saving}
            onSave={handleSave}
            onCancel={() => {
              setModalOpen(false);
              setEditing(null);
            }}
          />
        )}
      </Modal>
    </Page>
  );
}

/** What a project with no rules shows: what automations do, with a worked example. */
function AutomationsEmpty({ lock, onCreate }: { lock: string | null; onCreate: () => void }) {
  const examples = [
    {
      when: 'Time on current activity > 3d',
      then: 'Create task',
      detail: 'high priority, on "Approve invoice"',
    },
    { when: 'Rework count > 2', then: 'Tag case', detail: 'as "rework"' },
    { when: 'Case duration > 14d', then: 'Escalate', detail: 'to manager' },
  ];
  return (
    <section
      aria-labelledby="auto-empty-h"
      className="flex flex-col gap-5 rounded-xl border border-dashed border-line-strong bg-surface-2 px-6 py-8"
    >
      <div className="flex flex-col gap-1.5">
        <div className="mb-1 flex h-10 w-10 items-center justify-center rounded-[10px] bg-tint text-fg-secondary">
          <Zap size={18} aria-hidden />
        </div>
        <h2 id="auto-empty-h" className="m-0 text-[16px] font-semibold text-fg">
          No automations in this project yet
        </h2>
        <p className="m-0 max-w-[620px] text-[13px] leading-relaxed text-fg-secondary">
          An automation is a rule with a condition and an action. FlowMiner checks open cases against the condition
          every five minutes. When a case matches, it runs the action once, then waits for the cooldown before acting
          on that case again. Tasks it creates land in the inbox, with a link back to the case.
        </p>
      </div>
      <div className="flex flex-col gap-2">
        <span className="text-[12px] font-medium text-fg-muted">Rules people start with</span>
        <ul className="m-0 flex list-none flex-col gap-2 p-0">
          {examples.map((ex) => (
            <li key={ex.when} className="rounded-lg border border-line bg-surface-1 px-3.5 py-2.5">
              <RuleSentence when={ex.when} then={ex.then} detail={ex.detail} />
            </li>
          ))}
        </ul>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" icon={<Plus size={15} />} onClick={onCreate} disabled={!!lock} title={lock ?? undefined}>
          New rule
        </Button>
        <ButtonLink to="/inbox" variant="secondary">
          Open the inbox
        </ButtonLink>
        {lock && <span className="text-[12px] text-fg-muted">{lock}</span>}
      </div>
    </section>
  );
}
