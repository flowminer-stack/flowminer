import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import Modal from '@/components/common/Modal';
import EventLogPicker from '@/components/common/EventLogPicker';
import { dashboards as dashboardsApi } from '@/api/dashboards';
import { dashboardData } from '@/api/dashboardData';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import type { Dashboard, Project } from '@/types';
import type { DashboardTemplate, DataSourceLog } from '@/types/dashboardData';
import TemplateGallery from './TemplateGallery';
import { Button } from '@/components/ui';
import { Field } from './WidgetConfigFields';
import { errorMessage } from './runtime';
import { rememberLog } from './logOptions';

const ALL_PROJECTS = '__all__';

/**
 * Two steps: pick a template or a blank dashboard, then name it and choose
 * its scope (one project or all projects) and, for a template, the event log
 * its widgets read.
 */
export default function CreateDashboardDialog({
  isOpen,
  onClose,
  initialTemplate,
  templates,
  templatesLoading,
  templatesError,
  projects,
  defaultProjectId,
  onCreated,
}: {
  isOpen: boolean;
  onClose: () => void;
  /** undefined opens on the picker, null or a template opens on the details. */
  initialTemplate: DashboardTemplate | null | undefined;
  templates: DashboardTemplate[];
  templatesLoading: boolean;
  templatesError: string | null;
  projects: Project[];
  defaultProjectId?: string;
  onCreated: (dashboard: Dashboard) => void;
}) {
  const [step, setStep] = useState<'pick' | 'details'>('pick');
  const [template, setTemplate] = useState<DashboardTemplate | null>(null);
  const [name, setName] = useState('');
  const [nameTouched, setNameTouched] = useState(false);
  const [description, setDescription] = useState('');
  const [scope, setScope] = useState('');
  // Set once the user picks a scope, so a late-loading list never overrides them.
  const [scopeTouched, setScopeTouched] = useState(false);
  const [eventLogId, setEventLogId] = useState('');
  const [sources, setSources] = useState<DataSourceLog[] | null>(null);
  const [sourcesError, setSourcesError] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    setStep(initialTemplate === undefined ? 'pick' : 'details');
    setTemplate(initialTemplate ?? null);
    setName('');
    setNameTouched(false);
    setDescription('');
    setScope(defaultProjectId ?? projects[0]?.id ?? ALL_PROJECTS);
    setScopeTouched(false);
    setEventLogId('');
    setError(null);
    setSaving(false);
    setSourcesError(false);
    dashboardData
      .listSources()
      .then(setSources)
      .catch(() => {
        setSources([]);
        setSourcesError(true);
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  // Projects can load after the dialog opens.
  useEffect(() => {
    if (isOpen && !scope && projects[0]) setScope(defaultProjectId ?? projects[0].id);
  }, [isOpen, scope, projects, defaultProjectId]);

  // With no current project, start on the first project that has a log a
  // template can read, not on whichever project was created last (U-013).
  useEffect(() => {
    if (!isOpen || scopeTouched || defaultProjectId || !sources) return;
    const usableProjects = new Set(sources.filter((s) => s.log_type !== 'ocel').map((s) => s.project_id));
    const first = projects.find((p) => usableProjects.has(p.id));
    if (first) setScope(first.id);
  }, [isOpen, scopeTouched, defaultProjectId, sources, projects]);

  const scopedSources = useMemo(() => {
    const usable = (sources ?? []).filter((s) => s.log_type !== 'ocel');
    return scope === ALL_PROJECTS ? usable : usable.filter((s) => s.project_id === scope);
  }, [sources, scope]);

  // The sources list only holds ready logs, so a log the worker is still
  // processing is missing until it finishes. While the dialog waits on a
  // template, look at the project's logs every few seconds and reload the
  // list when one finishes, so the user doesn't have to close and reopen.
  const [processingInScope, setProcessingInScope] = useState(false);
  const scopeIsEmptyRef = useRef(false);
  scopeIsEmptyRef.current = !!sources && scopedSources.length === 0;
  useEffect(() => {
    setProcessingInScope(false);
    if (!isOpen || step !== 'details' || !template || scope === ALL_PROJECTS || !scope) return;
    let cancelled = false;
    let hadProcessing = false;
    const tick = async () => {
      try {
        const logs = await eventLogsApi.list(scope);
        if (cancelled) return;
        const processing = logs.some((l) => l.status === 'processing');
        setProcessingInScope(processing);
        // Reload while something is processing, once more when it ends, and
        // while the project shows no usable log (an upload may not be listed yet).
        if (processing || hadProcessing || scopeIsEmptyRef.current) {
          const fresh = await dashboardData.listSources();
          if (!cancelled) setSources(fresh);
        }
        hadProcessing = processing;
      } catch {
        // Keep the list we have. The next tick tries again.
      }
    };
    void tick();
    const id = window.setInterval(tick, 4000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [isOpen, step, template, scope]);

  // Keep the log valid for the scope; pick it when there is only one.
  useEffect(() => {
    if (!template) return;
    if (eventLogId && scopedSources.some((s) => s.id === eventLogId)) return;
    setEventLogId(scopedSources.length === 1 ? scopedSources[0].id : '');
  }, [template, scopedSources, eventLogId]);

  // A project whose only logs are object-centric has nothing a template reads.
  const onlyOcel =
    scope !== ALL_PROJECTS &&
    !!sources &&
    scopedSources.length === 0 &&
    sources.some((s) => s.project_id === scope && s.log_type === 'ocel');
  const noLogsMessage = processingInScope
    ? 'An uploaded log is still processing. It appears here when it is ready.'
    : scope === ALL_PROJECTS
      ? 'There are no event logs to build from yet.'
      : onlyOcel
        ? "This project only has object-centric logs, which templates don't support yet. Pick another project."
        : 'This project has no event logs yet. Upload one or pick another project.';

  // A template's name says which process it was made for. Name the log too, so a
  // dashboard named after one process can't quietly show another (M-018).
  const pickedLogName = scopedSources.find((s) => s.id === eventLogId)?.name;
  const effectiveName = nameTouched
    ? name
    : template
      ? pickedLogName ? `${template.name}: ${pickedLogName}` : template.name
      : '';

  const blocker = (() => {
    if (!effectiveName.trim()) return 'Name the dashboard.';
    if (!scope) return 'Pick a project.';
    if (template && !eventLogId) {
      if (sources && scopedSources.length === 0) {
        return noLogsMessage;
      }
      return 'Pick the event log the widgets read.';
    }
    return null;
  })();

  const create = async () => {
    if (blocker) return;
    setSaving(true);
    setError(null);
    const projectId = scope === ALL_PROJECTS ? null : scope;
    try {
      const d = template
        ? await dashboardData.createFromTemplate({
            template_id: template.id,
            name: effectiveName.trim(),
            project_id: projectId,
            event_log_id: eventLogId,
          })
        : await dashboardsApi.create({
            project_id: projectId,
            name: effectiveName.trim(),
            description: description.trim() || undefined,
          });
      if (template && eventLogId) rememberLog(eventLogId);
      onCreated(d);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={step === 'pick' ? 'New dashboard' : template ? `New dashboard from ${template.name}` : 'New blank dashboard'}
      size={step === 'pick' ? 'xl' : 'md'}
      disableBackdropClose={step === 'details'}
      footer={
        step === 'details' ? (
          <div className="flex w-full items-center justify-end gap-3">
            <Button variant="ghost" icon={<ArrowLeft size={15} />} onClick={() => setStep('pick')} className="mr-auto">
              Templates
            </Button>
            {blocker && blocker !== noLogsMessage && (
              <p className="min-w-0 text-right text-[12px] text-fg-muted" role="status">
                {blocker}
              </p>
            )}
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button variant="primary" onClick={create} disabled={saving || !!blocker}>
              {saving ? 'Creating…' : 'Create dashboard'}
            </Button>
          </div>
        ) : undefined
      }
    >
      {step === 'pick' ? (
        <div className="flex flex-col gap-3">
          <p className="m-0 text-[13px] text-fg-secondary">
            Pick a starting point. A template fills the dashboard with widgets for one event log, and you can change any
            of them after.
          </p>
          <TemplateGallery
          templates={templates}
          loading={templatesLoading}
          error={templatesError}
          compact={false}
          onPick={(t) => {
            setTemplate(t);
            setStep('details');
          }}
          />
        </div>
      ) : (
        <div className="space-y-4">
          <Field label="Name" htmlFor="cd-name">
            <input
              id="cd-name"
              autoFocus
              value={effectiveName}
              onChange={(e) => {
                setName(e.target.value);
                setNameTouched(true);
              }}
              placeholder="Order-to-cash weekly review"
              className="input"
              maxLength={200}
            />
          </Field>
          <Field
            label="Scope"
            htmlFor="cd-scope"
            hint={
              scope === ALL_PROJECTS
                ? 'Widgets can read logs from any project you can access. Only you and admins can open it.'
                : 'Widgets read logs from this project. Project members can open it.'
            }
          >
            <select id="cd-scope" value={scope} onChange={(e) => {
                setScope(e.target.value);
                setScopeTouched(true);
              }}
              className="select"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
              <option value={ALL_PROJECTS}>All projects (cross-project)</option>
            </select>
          </Field>
          {template && (
            <Field label="Event log" hint="Every widget in the template reads this log. You can change each one later.">
              {sources == null ? (
                <div className="skeleton h-10" />
              ) : sourcesError ? (
                <p className="text-[13px] text-accent-strong">Couldn't load event logs.</p>
              ) : (
                <EventLogPicker
                  logs={[]}
                  sources={scopedSources}
                  value={eventLogId}
                  onChange={(id) => setEventLogId(id)}
                  emptyHint={noLogsMessage}
                  className="max-h-56 overflow-y-auto pr-1"
                />
              )}
            </Field>
          )}
          {!template && (
            <Field label="Description (optional)" htmlFor="cd-desc">
              <textarea
                id="cd-desc"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                rows={2}
                className="input resize-none"
              />
            </Field>
          )}
          {error && (
            <div role="alert" className="rounded-lg border border-accent/30 bg-accent-soft px-3 py-2 text-[13px] text-accent-strong">
              {error}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
