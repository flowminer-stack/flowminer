import { useEffect, useState, useRef } from 'react';
import EmailNotSetUpNotice from '@/components/common/EmailNotSetUpNotice';
import { useEmailConfigured } from '@/hooks/useEmailConfigured';
import { Link, useParams } from 'react-router-dom';
import { Calendar, Plus, Trash2, Send, Pencil, Power, PowerOff, Mail, X, ChevronDown } from 'lucide-react';
import clsx from 'clsx';
import { scheduledReports as reportsApi } from '@/api/scheduledReports';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import { dashboards as dashboardsApi } from '@/api/dashboards';
import type { ScheduledReport, ReportFrequency, ReportFormat } from '@/types/scheduledReport';
import type { Dashboard, EventLog } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import { Button, Card, CardHeader, EmptyState, Page, PageHeader, Pill, StatCard } from '@/components/ui';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import { useWriteLock } from '@/store/authStore';
import { formatRelativeTime } from '@/utils/format';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import { useUIStore } from '@/store';
import { confirmDialog } from '@/components/common/ConfirmDialog';

// ─── Constants ───────────────────────────────────────────────────────────────

const FREQUENCY_LABELS: Record<ReportFrequency, string> = {
  daily: 'Daily',
  weekly: 'Weekly',
  monthly: 'Monthly',
};

const FORMAT_LABELS: Record<ReportFormat, string> = {
  html: 'HTML',
  csv: 'CSV',
};

const SECTION_OPTIONS: { value: string; label: string }[] = [
  { value: 'summary', label: 'Summary' },
  { value: 'bottlenecks', label: 'Bottlenecks' },
  { value: 'variants', label: 'Variants' },
  { value: 'insights', label: 'AI notes' },
];

// ─── Email tag input ─────────────────────────────────────────────────────────

function EmailTagInput({
  value,
  onChange,
}: {
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const [input, setInput] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  const addEmail = (raw: string) => {
    const email = raw.trim().toLowerCase();
    if (!email || value.includes(email)) {
      setInput('');
      return;
    }
    onChange([...value, email]);
    setInput('');
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' || e.key === ',') {
      e.preventDefault();
      addEmail(input);
    } else if (e.key === 'Backspace' && input === '' && value.length > 0) {
      onChange(value.slice(0, -1));
    }
  };

  return (
    <div
      className="flex min-h-[38px] flex-wrap items-center gap-1.5 rounded-lg border border-line bg-surface-1 px-2.5 py-1.5 focus-within:border-accent/60 focus-within:ring-1 focus-within:ring-accent/30 cursor-text"
      onClick={() => inputRef.current?.focus()}
    >
      {value.map((email) => (
        <span
          key={email}
          className="flex items-center gap-1 rounded-md bg-tint px-2 py-0.5 text-[12px] font-medium text-fg-secondary"
        >
          {email}
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onChange(value.filter((v) => v !== email));
            }}
            aria-label={`Remove ${email}`}
            className="text-fg-muted hover:text-fg"
          >
            <X size={10} />
          </button>
        </span>
      ))}
      <input
        ref={inputRef}
        type="email"
        value={input}
        onChange={(e) => setInput(e.target.value)}
        onKeyDown={handleKeyDown}
        onBlur={() => { if (input.trim()) addEmail(input); }}
        placeholder={value.length === 0 ? 'Add email address, press Enter' : ''}
        className="min-w-[180px] flex-1 bg-transparent text-[12px] text-fg placeholder:text-fg-faint outline-none"
      />
    </div>
  );
}

// ─── Report form (create + edit) ─────────────────────────────────────────────

interface ReportFormValues {
  name: string;
  event_log_id: string;
  frequency: ReportFrequency;
  report_format: ReportFormat;
  email_recipients: string[];
  include_sections: string[];
}

const DEFAULT_FORM: ReportFormValues = {
  name: '',
  event_log_id: '',
  frequency: 'weekly',
  report_format: 'html',
  email_recipients: [],
  include_sections: ['summary', 'bottlenecks', 'variants', 'insights'],
};

function ReportForm({
  initial,
  eventLogs,
  dashboardReport = false,
  onSave,
  onCancel,
  saving,
}: {
  initial?: Partial<ReportFormValues>;
  eventLogs: EventLog[];
  // A dashboard report renders the dashboard's widgets, so it has no event
  // log or section choices to edit.
  dashboardReport?: boolean;
  onSave: (v: ReportFormValues) => void;
  onCancel: () => void;
  saving: boolean;
}) {
  const [form, setForm] = useState<ReportFormValues>({
    ...DEFAULT_FORM,
    ...(initial ?? {}),
  });
  const [errors, setErrors] = useState<Partial<Record<keyof ReportFormValues, string>>>({});

  const set = <K extends keyof ReportFormValues>(key: K, val: ReportFormValues[K]) =>
    setForm((prev) => ({ ...prev, [key]: val }));

  const toggleSection = (section: string) => {
    const current = form.include_sections;
    set(
      'include_sections',
      current.includes(section)
        ? current.filter((s) => s !== section)
        : [...current, section],
    );
  };

  const validate = (): boolean => {
    const e: typeof errors = {};
    if (!form.name.trim()) e.name = 'Name is required';
    if (!dashboardReport && !form.event_log_id) e.event_log_id = 'Select an event log';
    if (form.email_recipients.length === 0) e.email_recipients = 'Add at least one recipient';
    if (!dashboardReport && form.include_sections.length === 0)
      e.include_sections = 'Select at least one section';
    setErrors(e);
    return Object.keys(e).length === 0;
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (validate()) onSave(form);
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-5">
      {/* Name */}
      <div>
        <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
          Report name <span className="text-danger">*</span>
        </label>
        <input
          className="input w-full"
          placeholder="e.g. Weekly process health"
          value={form.name}
          onChange={(e) => set('name', e.target.value)}
          autoFocus
        />
        {errors.name && <p className="mt-1 text-[11px] text-danger">{errors.name}</p>}
      </div>

      {/* Event log */}
      {!dashboardReport && (
      <div>
        <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
          Event log <span className="text-danger">*</span>
        </label>
        <div className="relative">
          <select
            className="input w-full appearance-none pr-8"
            value={form.event_log_id}
            onChange={(e) => set('event_log_id', e.target.value)}
          >
            <option value="">Select event log…</option>
            {eventLogs.map((log) => (
              <option key={log.id} value={log.id}>
                {log.name}
              </option>
            ))}
          </select>
          <ChevronDown
            size={14}
            className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-fg-faint"
          />
        </div>
        {errors.event_log_id && (
          <p className="mt-1 text-[11px] text-danger">{errors.event_log_id}</p>
        )}
      </div>
      )}

      {/* Frequency + Format */}
      <div className="grid grid-cols-2 gap-4">
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
            Frequency
          </label>
          <div className="relative">
            <select
              className="input w-full appearance-none pr-8"
              value={form.frequency}
              onChange={(e) => set('frequency', e.target.value as ReportFrequency)}
            >
              {(Object.keys(FREQUENCY_LABELS) as ReportFrequency[]).map((f) => (
                <option key={f} value={f}>
                  {FREQUENCY_LABELS[f]}
                </option>
              ))}
            </select>
            <ChevronDown
              size={14}
              className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-fg-faint"
            />
          </div>
        </div>
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
            Format
          </label>
          <div className="relative">
            <select
              className="input w-full appearance-none pr-8"
              value={form.report_format}
              onChange={(e) => set('report_format', e.target.value as ReportFormat)}
            >
              {(Object.keys(FORMAT_LABELS) as ReportFormat[]).map((f) => (
                <option key={f} value={f}>
                  {FORMAT_LABELS[f]}
                </option>
              ))}
            </select>
            <ChevronDown
              size={14}
              className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-fg-faint"
            />
          </div>
        </div>
      </div>

      {/* Recipients */}
      <div>
        <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
          Recipients <span className="text-danger">*</span>
        </label>
        <EmailTagInput
          value={form.email_recipients}
          onChange={(v) => set('email_recipients', v)}
        />
        {errors.email_recipients && (
          <p className="mt-1 text-[11px] text-danger">{errors.email_recipients}</p>
        )}
      </div>

      {/* Sections */}
      {!dashboardReport && (
      <div>
        <label className="block text-[12px] font-medium text-fg-muted mb-2">
          Report sections <span className="text-danger">*</span>
        </label>
        <div className="grid grid-cols-2 gap-2">
          {SECTION_OPTIONS.map((s) => {
            const checked = form.include_sections.includes(s.value);
            return (
              <button
                key={s.value}
                type="button"
                onClick={() => toggleSection(s.value)}
                className={clsx(
                  'flex items-center gap-2 rounded-lg border px-3 py-2 text-left text-[12px] font-medium transition-colors',
                  checked
                    ? 'border-line-strong bg-surface-2 text-fg'
                    : 'border-line bg-surface-1 text-fg-muted hover:border-line-strong hover:text-fg',
                )}
              >
                <span
                  className={clsx(
                    'flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[9px] font-bold',
                    checked
                      ? 'border-ink bg-ink text-ink-fg'
                      : 'border-line bg-transparent',
                  )}
                >
                  {checked && '✓'}
                </span>
                {s.label}
              </button>
            );
          })}
        </div>
        {errors.include_sections && (
          <p className="mt-1 text-[11px] text-danger">{errors.include_sections}</p>
        )}
      </div>
      )}

      <div className="flex justify-end gap-2 border-t border-line-divider pt-4">
        <Button variant="ghost" onClick={onCancel} disabled={saving}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={saving}>
          {saving ? 'Saving…' : 'Save report'}
        </Button>
      </div>
    </form>
  );
}

// ─── Page ────────────────────────────────────────────────────────────────────

export default function ScheduledReportsPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const addNotification = useUIStore((s) => s.addNotification);
  const project = useActiveContextStore((s) => s.project);
  const lock = useWriteLock();
  const lockTitle = lock ?? undefined;

  const [reports, setReports] = useState<ScheduledReport[]>([]);
  const [eventLogs, setEventLogs] = useState<EventLog[]>([]);
  const [dashboardList, setDashboardList] = useState<Dashboard[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Modal state
  const emailConfigured = useEmailConfigured();
  const [showCreate, setShowCreate] = useState(false);
  const [editTarget, setEditTarget] = useState<ScheduledReport | null>(null);
  const [saving, setSaving] = useState(false);

  // Per-row in-flight trackers
  const [sendingId, setSendingId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const [reps, logs, dashes] = await Promise.all([
        reportsApi.list(projectId),
        projectId ? eventLogsApi.list(projectId) : Promise.resolve([] as EventLog[]),
        // Only used to name dashboard reports; a failure here must not
        // hide the report list.
        projectId
          ? dashboardsApi.list(projectId).catch(() => [] as Dashboard[])
          : Promise.resolve([] as Dashboard[]),
      ]);
      setReports(reps);
      setEventLogs(logs);
      setDashboardList(dashes);
    } catch {
      setError('Failed to load scheduled reports. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  const handleCreate = async (values: {
    name: string;
    event_log_id: string;
    frequency: ReportFrequency;
    report_format: ReportFormat;
    email_recipients: string[];
    include_sections: string[];
  }) => {
    if (!projectId) return;
    setSaving(true);
    try {
      const created = await reportsApi.create({
        project_id: projectId,
        ...values,
      });
      setReports((prev) => [created, ...prev]);
      setShowCreate(false);
      addNotification({ type: 'success', title: `Report "${created.name}" created` });
    } catch {
      addNotification({ type: 'error', title: 'Failed to create report' });
    } finally {
      setSaving(false);
    }
  };

  const handleEdit = async (values: {
    name: string;
    event_log_id: string;
    frequency: ReportFrequency;
    report_format: ReportFormat;
    email_recipients: string[];
    include_sections: string[];
  }) => {
    if (!editTarget) return;
    setSaving(true);
    try {
      const updated = await reportsApi.update(editTarget.id, {
        name: values.name,
        frequency: values.frequency,
        email_recipients: values.email_recipients,
        include_sections: values.include_sections,
      });
      setReports((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      setEditTarget(null);
      addNotification({ type: 'success', title: `Report "${updated.name}" updated` });
    } catch {
      addNotification({ type: 'error', title: 'Failed to update report' });
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (report: ScheduledReport) => {
    if (lock) return;
    const ok = await confirmDialog({
      title: `Delete "${report.name}"?`,
      message: 'This scheduled report and all its delivery history will be permanently removed.',
      confirmLabel: 'Delete report',
      danger: true,
    });
    if (!ok) return;
    setDeletingId(report.id);
    try {
      await reportsApi.delete(report.id);
      setReports((prev) => prev.filter((r) => r.id !== report.id));
      addNotification({ type: 'success', title: 'Report deleted' });
    } catch {
      addNotification({ type: 'error', title: 'Failed to delete report' });
    } finally {
      setDeletingId(null);
    }
  };

  const handleToggleActive = async (report: ScheduledReport) => {
    if (lock) return;
    setTogglingId(report.id);
    try {
      const updated = await reportsApi.update(report.id, {
        is_active: !report.is_active,
      });
      setReports((prev) => prev.map((r) => (r.id === updated.id ? updated : r)));
      addNotification({
        type: 'success',
        title: updated.is_active
          ? `Report "${updated.name}" enabled`
          : `Report "${updated.name}" paused`,
      });
    } catch {
      addNotification({ type: 'error', title: 'Failed to update report' });
    } finally {
      setTogglingId(null);
    }
  };

  const handleSendNow = async (report: ScheduledReport) => {
    if (lock) return;
    setSendingId(report.id);
    try {
      await reportsApi.sendNow(report.id);
      addNotification({
        type: 'success',
        title: 'Report queued',
        message: `"${report.name}" will be sent to ${report.email_recipients.length} recipient${report.email_recipients.length !== 1 ? 's' : ''} shortly.`,
      });
    } catch {
      addNotification({ type: 'error', title: 'Failed to queue report' });
    } finally {
      setSendingId(null);
    }
  };

  // ─── Derived stats ──────────────────────────────────────────────────────

  const activeCount = reports.filter((r) => r.is_active).length;
  const totalSends = reports.reduce((sum, r) => sum + r.send_count, 0);

  const lastSent: string | undefined = reports
    .map((r) => r.last_sent_at)
    .filter((t): t is string => !!t)
    .sort()
    .slice(-1)[0];

  const logName = (id: string | null) =>
    id ? eventLogs.find((l) => l.id === id)?.name ?? id.slice(0, 8) + '…' : 'No event log';
  const dashboardName = (id: string) =>
    dashboardList.find((d) => d.id === id)?.name ?? null;

  // ─── Render ─────────────────────────────────────────────────────────────

  const breadcrumb = [
    { label: 'Projects', to: '/projects' },
    ...(projectId ? [{ label: project?.id === projectId ? project.name : 'Project', to: `/projects/${projectId}` }] : []),
  ];

  const header = (
    <PageHeader
      breadcrumb={breadcrumb}
      title="Scheduled reports"
      subtitle="Process reports that FlowMiner emails to your team on a schedule."
      actions={
        <Button
          variant="primary"
          size="lg"
          icon={<Plus size={15} />}
          onClick={() => !lock && setShowCreate(true)}
          disabled={!!lock || !projectId}
          title={lockTitle}
        >
          New report
        </Button>
      }
    />
  );

  if (loading) {
    return (
      <Page width="default" gap="lg">
        {header}
        <LoadingSpinner size="lg" text="Loading scheduled reports…" />
      </Page>
    );
  }

  return (
    <Page width="default" gap="lg">
      {header}
      {projectId && <ProjectSubnav projectId={projectId} active="reports" className="" />}

      {error ? (
        <EmptyState
          title="Could not load the reports"
          description={error}
          action={
            <Button variant="secondary" onClick={load}>
              Try again
            </Button>
          }
        />
      ) : (
        <>
          {emailConfigured === false && reports.length > 0 && <EmailNotSetUpNotice />}

          {reports.length === 0 ? (
            <ReportsEmpty lock={lock} onCreate={() => !lock && setShowCreate(true)} />
          ) : (
            <>
              <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3.5">
                <StatCard
                  label="Reports"
                  value={reports.length}
                  unit={`${activeCount} on`}
                  footnote={activeCount === reports.length ? 'All reports are on.' : `${reports.length - activeCount} paused.`}
                />
                <StatCard label="Emails sent" value={totalSends.toLocaleString('en-US')} footnote="Across every report in this project." />
                <StatCard
                  label="Last sent"
                  value={<span className="text-[24px]">{lastSent ? formatRelativeTime(lastSent) : 'Not yet'}</span>}
                  footnote="Each report goes out when its day, week or month comes round."
                />
              </div>

              <Card aria-labelledby="reports-h">
                <CardHeader id="reports-h" title="Reports" subtitle={`${reports.length} in this project`} />
                <ul className="m-0 list-none p-0">
                  {reports.map((report) => {
                    const notSending = report.is_active && emailConfigured === false;
                    return (
                      <li
                        key={report.id}
                        className="flex flex-wrap items-start justify-between gap-3 border-b border-line-divider px-5 py-4 last:border-b-0"
                      >
                        <div className="flex min-w-0 flex-[1_1_420px] flex-col gap-1.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className={clsx('m-0 text-[14px] font-semibold', report.is_active ? 'text-fg' : 'text-fg-muted')}>
                              {report.name}
                            </h3>
                            {!report.is_active ? (
                              <Pill dot>Paused</Pill>
                            ) : notSending ? (
                              <Pill tone="warning" dot>
                                On, email not set up
                              </Pill>
                            ) : (
                              <Pill tone="success" dot>
                                On
                              </Pill>
                            )}
                          </div>
                          <p className="m-0 text-[13px] text-fg-secondary">
                            {FREQUENCY_LABELS[report.frequency as ReportFrequency] ?? report.frequency},{' '}
                            {FORMAT_LABELS[report.report_format as ReportFormat] ?? report.report_format} email
                            {report.dashboard_id ? (
                              <>
                                {' '}of {dashboardName(report.dashboard_id) ? 'the dashboard ' : 'a '}
                                <Link
                                  to={`/dashboards/${report.dashboard_id}`}
                                  className="font-medium text-fg underline-offset-2 hover:text-accent-strong hover:underline"
                                >
                                  {dashboardName(report.dashboard_id) ?? 'dashboard'}
                                </Link>
                              </>
                            ) : (
                              <>
                                {' '}about <span className="font-mono text-fg">{logName(report.event_log_id)}</span>
                              </>
                            )}
                          </p>
                          {!report.dashboard_id && report.include_sections.length > 0 && (
                            <div className="flex flex-wrap gap-1.5">
                              {report.include_sections.map((s) => (
                                <Pill key={s} shape="tag">
                                  {SECTION_OPTIONS.find((o) => o.value === s)?.label ?? s}
                                </Pill>
                              ))}
                            </div>
                          )}
                          <p className="m-0 flex flex-wrap gap-x-3 gap-y-1 text-[12px] text-fg-muted">
                            <span className="inline-flex items-center gap-1">
                              <Mail size={12} aria-hidden />
                              {report.email_recipients.length === 0
                                ? 'No recipients'
                                : report.email_recipients.length === 1
                                  ? report.email_recipients[0]
                                  : `${report.email_recipients[0]} and ${report.email_recipients.length - 1} more`}
                            </span>
                            <span>
                              sent <span className="font-mono">{report.send_count}</span>{' '}
                              {report.send_count === 1 ? 'time' : 'times'}
                            </span>
                            <span>last sent {report.last_sent_at ? formatRelativeTime(report.last_sent_at) : 'never'}</span>
                          </p>
                        </div>
                        <div className="flex shrink-0 items-center gap-1">
                          <Button
                            size="sm"
                            variant="secondary"
                            icon={<Send size={13} />}
                            onClick={() => handleSendNow(report)}
                            disabled={!!lock || sendingId === report.id}
                            title={lockTitle ?? 'Email this report now'}
                          >
                            {sendingId === report.id ? 'Sending…' : 'Send now'}
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            iconOnly
                            aria-label={report.is_active ? `Pause ${report.name}` : `Switch on ${report.name}`}
                            title={lockTitle ?? (report.is_active ? 'Pause report' : 'Switch report on')}
                            icon={report.is_active ? <PowerOff size={14} /> : <Power size={14} />}
                            onClick={() => handleToggleActive(report)}
                            disabled={!!lock || togglingId === report.id}
                          />
                          <Button
                            size="sm"
                            variant="ghost"
                            iconOnly
                            aria-label={`Edit ${report.name}`}
                            title={lockTitle ?? 'Edit report'}
                            icon={<Pencil size={14} />}
                            onClick={() => !lock && setEditTarget(report)}
                            disabled={!!lock}
                          />
                          <Button
                            size="sm"
                            variant="ghost"
                            iconOnly
                            aria-label={`Delete ${report.name}`}
                            title={lockTitle ?? 'Delete report'}
                            icon={<Trash2 size={14} />}
                            onClick={() => handleDelete(report)}
                            disabled={!!lock || deletingId === report.id}
                          />
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </Card>
            </>
          )}
        </>
      )}

      {/* Create modal */}
      <Modal isOpen={showCreate} onClose={() => setShowCreate(false)} title="New scheduled report" size="lg">
        {showCreate && (
          <ReportForm eventLogs={eventLogs} onSave={handleCreate} onCancel={() => setShowCreate(false)} saving={saving} />
        )}
      </Modal>

      {/* Edit modal */}
      <Modal isOpen={editTarget !== null} onClose={() => setEditTarget(null)} title="Edit scheduled report" size="lg">
        {editTarget && (
          <ReportForm
            initial={{
              name: editTarget.name,
              event_log_id: editTarget.event_log_id ?? '',
              frequency: editTarget.frequency as ReportFrequency,
              report_format: editTarget.report_format as ReportFormat,
              email_recipients: editTarget.email_recipients,
              include_sections: editTarget.include_sections,
            }}
            eventLogs={eventLogs}
            dashboardReport={!!editTarget.dashboard_id}
            onSave={handleEdit}
            onCancel={() => setEditTarget(null)}
            saving={saving}
          />
        )}
      </Modal>
    </Page>
  );
}

/** No reports yet: what a report contains, how often it goes out, and an example. */
function ReportsEmpty({ lock, onCreate }: { lock: string | null; onCreate: () => void }) {
  return (
    <section
      aria-labelledby="reports-empty-h"
      className="flex flex-col gap-5 rounded-xl border border-dashed border-line-strong bg-surface-2 px-6 py-8"
    >
      <div className="flex flex-col gap-1.5">
        <div className="mb-1 flex h-10 w-10 items-center justify-center rounded-[10px] bg-tint text-fg-secondary">
          <Calendar size={18} aria-hidden />
        </div>
        <h2 id="reports-empty-h" className="m-0 text-[16px] font-semibold text-fg">
          No scheduled reports yet
        </h2>
        <p className="m-0 max-w-[620px] text-[13px] leading-relaxed text-fg-secondary">
          A scheduled report emails a summary of one event log, or a whole dashboard, every day, week or month. People
          who never open FlowMiner still see how the process is doing.
        </p>
      </div>
      <div className="flex max-w-[620px] flex-col gap-2 rounded-lg border border-line bg-surface-1 px-4 py-3.5">
        <span className="text-[12px] font-medium text-fg-muted">Example</span>
        <span className="text-[14px] font-medium text-fg">Weekly process health</span>
        <span className="text-[13px] text-fg-secondary">
          Once a week to ops@company.com, with the summary, the slowest steps, the most common paths and AI notes on
          what changed.
        </span>
        <div className="flex flex-wrap gap-1.5">
          {SECTION_OPTIONS.map((s) => (
            <Pill key={s.value} shape="tag">
              {s.label}
            </Pill>
          ))}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" icon={<Plus size={15} />} onClick={onCreate} disabled={!!lock} title={lock ?? undefined}>
          New report
        </Button>
        {lock && <span className="text-[12px] text-fg-muted">{lock}</span>}
      </div>
    </section>
  );
}
