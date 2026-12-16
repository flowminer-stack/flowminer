import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, Mail, MailWarning, Pause, Play, Trash2 } from 'lucide-react';
import Modal from '@/components/common/Modal';
import { scheduledReports } from '@/api/scheduledReports';
import type { ReportFrequency, ScheduledReport } from '@/types/scheduledReport';
import type { Dashboard } from '@/types';
import { Field, Segmented } from './WidgetConfigFields';
import { errorMessage } from './runtime';
import EmailNotSetUpNotice from '@/components/common/EmailNotSetUpNotice';
import { useEmailConfigured } from '@/hooks/useEmailConfigured';

const FREQUENCIES: Array<{ value: ReportFrequency; label: string }> = [
  { value: 'daily', label: 'Daily' },
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
];

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function parseRecipients(text: string): { valid: string[]; invalid: string[] } {
  const parts = text
    .split(/[\s,;]+/)
    .map((p) => p.trim())
    .filter(Boolean);
  const unique = Array.from(new Set(parts));
  return {
    valid: unique.filter((p) => EMAIL.test(p)),
    invalid: unique.filter((p) => !EMAIL.test(p)),
  };
}

/** Create a scheduled email report that renders this dashboard. */
export default function ScheduleEmailDialog({
  dashboard,
  isOpen,
  onClose,
}: {
  dashboard: Dashboard;
  isOpen: boolean;
  onClose: () => void;
}) {
  const emailConfigured = useEmailConfigured();
  const [name, setName] = useState('');
  const [frequency, setFrequency] = useState<ReportFrequency>('weekly');
  const [recipients, setRecipients] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<ScheduledReport | null>(null);
  // Schedules that already mail this dashboard. Listed here because a
  // cross-project dashboard has no project page to manage them on.
  const [existing, setExisting] = useState<ScheduledReport[]>([]);
  const [busyId, setBusyId] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    setName(`${dashboard.name} (weekly)`);
    setFrequency('weekly');
    setRecipients('');
    setSaving(false);
    setError(null);
    setCreated(null);
    let cancelled = false;
    scheduledReports
      .listForDashboard(dashboard.id)
      .then((list) => {
        if (!cancelled) setExisting(list);
      })
      .catch(() => {
        if (!cancelled) setExisting([]);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, dashboard.name, dashboard.id]);

  const toggleActive = async (report: ScheduledReport) => {
    setBusyId(report.id);
    setError(null);
    try {
      const updated = await scheduledReports.update(report.id, { is_active: !report.is_active });
      setExisting((list) => list.map((r) => (r.id === updated.id ? updated : r)));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (report: ScheduledReport) => {
    setBusyId(report.id);
    setError(null);
    try {
      await scheduledReports.delete(report.id);
      setExisting((list) => list.filter((r) => r.id !== report.id));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyId(null);
    }
  };

  const { valid, invalid } = parseRecipients(recipients);
  const blocker =
    !name.trim()
      ? 'Name the report.'
      : valid.length === 0
        ? 'Add at least one recipient.'
        : invalid.length > 0
          ? `Not an email address: ${invalid.join(', ')}`
          : null;

  const create = async () => {
    if (blocker) return;
    setSaving(true);
    setError(null);
    try {
      const report = await scheduledReports.create({
        project_id: dashboard.project_id,
        dashboard_id: dashboard.id,
        name: name.trim(),
        frequency,
        report_format: 'html',
        email_recipients: valid,
        include_sections: [],
      });
      setCreated(report);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const manageLink = dashboard.project_id ? `/scheduled-reports/${dashboard.project_id}` : null;

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Email this dashboard"
      size="md"
      footer={
        created ? (
          <button type="button" onClick={onClose} className="btn-primary shrink-0 whitespace-nowrap">
            Done
          </button>
        ) : (
          <div className="flex w-full items-center justify-end gap-3">
            {blocker && recipients.trim() !== '' && (
              <p className="mr-auto text-[12px] text-fg-muted" role="status">
                {blocker}
              </p>
            )}
            <button type="button" onClick={onClose} className="btn-secondary shrink-0 whitespace-nowrap">
              Cancel
            </button>
            <button type="button" onClick={create} disabled={saving || !!blocker} className="btn-primary shrink-0 whitespace-nowrap">
              <Mail size={16} />
              {saving ? 'Scheduling…' : 'Schedule'}
            </button>
          </div>
        )
      }
    >
      {created ? (
        <div className="flex gap-3">
          {emailConfigured === false ? (
            <MailWarning className="mt-0.5 h-5 w-5 shrink-0 text-warning" />
          ) : (
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" />
          )}
          <div className="text-[13px] text-fg-secondary">
            <p className="font-semibold text-fg">
              {emailConfigured === false ? 'Report saved, but email is not set up' : 'Report scheduled'}
            </p>
            {emailConfigured === false && <EmailNotSetUpNotice after className="mt-2" onNavigate={onClose} />}
            <p className="mt-2">
              {emailConfigured === false ? 'Once mail works, it' : 'It'} goes out {created.frequency} to{' '}
              {created.email_recipients.join(', ')}. It lists each KPI with its change against the previous period
              and the top rows of each table widget, with this dashboard's filters applied.
            </p>
            {manageLink ? (
              <Link to={manageLink} onClick={onClose} className="mt-2 inline-block font-medium text-accent hover:text-accent-hover">
                Manage it in Scheduled reports
              </Link>
            ) : (
              <p className="mt-2 text-[12px] text-fg-muted">
                To pause or delete it later, open this dialog again.
              </p>
            )}
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {emailConfigured === false && <EmailNotSetUpNotice />}
          <p className="text-[12px] text-fg-muted">
            The email lists each KPI with its change against the previous period and the top rows of the table
            widgets, using this dashboard's filters, plus a link back here.
          </p>
          <Field label="Report name" htmlFor="se-name">
            <input id="se-name" value={name} onChange={(e) => setName(e.target.value)} className="input" maxLength={200} />
          </Field>
          <Field label="Frequency">
            <Segmented
              ariaLabel="Frequency"
              value={frequency}
              options={FREQUENCIES}
              onChange={(v) => {
                setFrequency(v);
                setName((n) => n.replace(/\((daily|weekly|monthly)\)$/, `(${v})`));
              }}
            />
          </Field>
          <Field label="Recipients" htmlFor="se-to" hint="Separate addresses with commas, spaces or new lines.">
            <textarea
              id="se-to"
              value={recipients}
              onChange={(e) => setRecipients(e.target.value)}
              rows={3}
              placeholder="ops-lead@example.com, finance@example.com"
              className="input resize-none"
            />
          </Field>
          {error && (
            <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-[12px] text-danger">{error}</div>
          )}
          {existing.length > 0 && (
            <div>
              <p className="mb-1.5 text-[12px] font-medium text-fg-muted">Already scheduled for this dashboard</p>
              <ul className="divide-y divide-line/60 rounded-lg border border-line">
                {existing.map((r) => (
                  <li key={r.id} className="flex items-center gap-2 px-3 py-2 text-[12px]">
                    <div className="min-w-0 flex-1">
                      <p className={r.is_active ? 'truncate font-medium text-fg' : 'truncate font-medium text-fg-faint'}>
                        {r.name}
                      </p>
                      <p className="truncate text-[11px] text-fg-faint">
                        {r.is_active ? r.frequency : 'paused'} · {r.email_recipients.join(', ') || 'no recipients'}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => toggleActive(r)}
                      disabled={busyId === r.id}
                      className="rounded p-1 text-fg-faint transition-colors hover:bg-tint hover:text-fg-muted"
                      title={r.is_active ? 'Pause' : 'Resume'}
                      aria-label={r.is_active ? `Pause ${r.name}` : `Resume ${r.name}`}
                    >
                      {r.is_active ? <Pause size={14} /> : <Play size={14} />}
                    </button>
                    <button
                      type="button"
                      onClick={() => remove(r)}
                      disabled={busyId === r.id}
                      className="rounded p-1 text-fg-faint transition-colors hover:bg-danger/10 hover:text-danger"
                      title="Delete"
                      aria-label={`Delete ${r.name}`}
                    >
                      <Trash2 size={14} />
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
