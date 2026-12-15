import { useEffect, useState } from 'react';
import clsx from 'clsx';
import { Plus, Sparkles } from 'lucide-react';
import Modal from '@/components/common/Modal';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import EventLogPicker from '@/components/common/EventLogPicker';
import { analytics } from '@/api/analytics';
import WidgetConfigFields, { Field } from './WidgetConfigFields';
import { PICKER_TYPES, buildWidgetConfig, getWidgetDef, sizeFor } from './registry';
import type { WidgetExtras, WidgetParams } from './registry';
import { initialLog, logLabel, rememberLog, selectableLogIds } from './logOptions';
import type { LogChoices } from './logOptions';
import { errorMessage } from './runtime';

export interface WidgetDraft {
  type: string;
  title: string;
  config: Record<string, unknown>;
  size: { w: number; h: number };
}

// Shape returned by POST /analytics/text-to-widget, a keyword router that
// picks the analysis and chart type that best answer a question.
interface TextToWidgetResponse {
  question: string;
  kind: string;
  title?: string;
  chart_type?: string;
  metric?: string;
}

/** Map the AI router's answer to a widget type and params. */
function aiToWidget(res: TextToWidgetResponse): { type: string; params: WidgetParams } {
  switch (res.kind) {
    case 'bottleneck':
      return { type: 'bottleneck_table', params: { limit: 10 } };
    case 'variants':
      return { type: 'variant_list', params: { limit: 5 } };
    case 'conformance':
      return { type: 'conformance_gauge', params: {} };
    case 'case_count':
      return { type: 'kpi', params: { metric: 'total_cases' } };
    case 'case_duration':
      return { type: 'kpi', params: { metric: 'avg_case_duration' } };
    case 'trend':
      return { type: 'trend', params: { metric: 'cases_completed' } };
    case 'rework':
      return { type: 'rework', params: { limit: 10 } };
    case 'resource_top':
    case 'agent_mining':
      return { type: 'resource_workload', params: { limit: 10 } };
    case 'activity_frequency':
    case 'sustainability':
      return { type: 'bar_chart', params: { limit: 10, by: 'events' } };
    default:
      break;
  }
  switch (res.chart_type) {
    case 'line':
      return { type: 'trend', params: { metric: 'cases_completed' } };
    case 'pie':
      return { type: 'pie_chart', params: { limit: 5, by: 'events' } };
    case 'gauge':
      return { type: 'conformance_gauge', params: {} };
    case 'histogram':
      return { type: 'duration_histogram', params: { bins: 12 } };
    case 'kpi':
      return { type: 'kpi', params: { metric: 'total_cases' } };
    default:
      return { type: 'bar_chart', params: { limit: 10, by: 'events' } };
  }
}

export default function AddWidgetDialog({
  isOpen,
  onClose,
  choices,
  onAdd,
}: {
  isOpen: boolean;
  onClose: () => void;
  choices: LogChoices;
  /** Resolves true when the widget was saved. */
  onAdd: (draft: WidgetDraft) => Promise<boolean>;
}) {
  const [mode, setMode] = useState<'manual' | 'ai'>('manual');
  const [type, setType] = useState('kpi');
  const [params, setParams] = useState<WidgetParams>(getWidgetDef('kpi').defaultParams);
  const [extras, setExtras] = useState<WidgetExtras>({});
  const [title, setTitle] = useState('');
  const [titleTouched, setTitleTouched] = useState(false);
  const [eventLogId, setEventLogId] = useState('');
  const [saving, setSaving] = useState(false);
  const [question, setQuestion] = useState('');
  const [aiError, setAiError] = useState<string | null>(null);

  const def = getWidgetDef(type);
  const autoTitle = def.defaultTitle(params);
  const effectiveTitle = titleTouched ? title : autoTitle;
  const selectable = selectableLogIds(choices);
  const fallbackLog = selectable[0] ?? '';
  const effectiveLog = eventLogId || fallbackLog;

  // Fresh form on every open, with the log preselected when we can.
  useEffect(() => {
    if (!isOpen) return;
    setMode('manual');
    setType('kpi');
    setParams(getWidgetDef('kpi').defaultParams);
    setExtras({});
    setTitle('');
    setTitleTouched(false);
    setEventLogId(initialLog(choices));
    setQuestion('');
    setAiError(null);
    setSaving(false);
    // Only on open. `choices` may arrive later; the effect below covers that.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen]);

  // Logs can load after the dialog opens.
  useEffect(() => {
    if (isOpen && !eventLogId) {
      const init = initialLog(choices);
      if (init) setEventLogId(init);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, choices.logs, choices.sources]);

  const chooseType = (next: string) => {
    setType(next);
    setParams(getWidgetDef(next).defaultParams);
    setExtras((e) => ({ text: e.text }));
  };

  const blocker: string | null = (() => {
    if (def.needsEventLog && !effectiveLog) {
      return choices.sources
        ? 'No event logs to read yet. Upload a log to any project first.'
        : 'This project has no event logs yet. Upload one first.';
    }
    if (!effectiveTitle.trim()) return 'Give the widget a title.';
    if (type === 'text_note' && !(extras.text ?? '').trim()) return 'Write the note text first.';
    return null;
  })();

  const submitManual = async () => {
    if (blocker) return;
    setSaving(true);
    const logId = def.needsEventLog ? effectiveLog : undefined;
    if (logId) rememberLog(logId);
    const ok = await onAdd({
      type,
      title: effectiveTitle.trim(),
      config: buildWidgetConfig(type, params, logId, extras),
      size: sizeFor(type, extras),
    });
    setSaving(false);
    if (ok) onClose();
  };

  const submitAi = async () => {
    const q = question.trim();
    if (!q) {
      setAiError('Enter a question first.');
      return;
    }
    if (!effectiveLog) {
      setAiError('There is no event log to answer from. Upload one first.');
      return;
    }
    setSaving(true);
    setAiError(null);
    try {
      const res: TextToWidgetResponse = await analytics.textToWidget(effectiveLog, q);
      const mapped = aiToWidget(res);
      const mappedDef = getWidgetDef(mapped.type);
      const p = { ...mappedDef.defaultParams, ...mapped.params };
      rememberLog(effectiveLog);
      const ok = await onAdd({
        type: mapped.type,
        title: (res.title && res.title.trim()) || mappedDef.defaultTitle(p),
        config: buildWidgetConfig(mapped.type, p, effectiveLog),
        size: sizeFor(mapped.type),
      });
      if (ok) onClose();
    } catch (err) {
      setAiError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const fallbackName = logLabel(choices, fallbackLog);
  const picker = (
    <Field
      label="Event log"
      hint={
        !eventLogId && fallbackName
          ? `Leave unselected to use the first event log, ${fallbackName}.`
          : undefined
      }
    >
      <EventLogPicker
        logs={choices.logs}
        sources={choices.sources ?? undefined}
        value={eventLogId}
        onChange={(id) => setEventLogId(id)}
        emptyHint={
          choices.sources
            ? 'No event logs you can read yet.'
            : 'This project has no event logs yet. Upload one first.'
        }
        className="max-h-56 overflow-y-auto pr-1"
      />
    </Field>
  );

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Add widget"
      size="lg"
      disableBackdropClose
      footer={
        <div className="flex w-full items-center justify-end gap-3">
          {mode === 'manual' && blocker && (
            <p className="mr-auto text-[12px] text-fg-muted" role="status">
              {blocker}
            </p>
          )}
          <button type="button" onClick={onClose} className="btn-secondary shrink-0 whitespace-nowrap">
            Cancel
          </button>
          {mode === 'ai' ? (
            <button
              type="button"
              onClick={submitAi}
              disabled={saving || !question.trim()}
              className="btn-primary shrink-0 whitespace-nowrap"
            >
              {saving ? <LoadingSpinner size="sm" /> : <Sparkles size={16} />}
              {saving ? 'Building…' : 'Generate widget'}
            </button>
          ) : (
            <button
              type="button"
              onClick={submitManual}
              disabled={saving || !!blocker}
              className="btn-primary shrink-0 whitespace-nowrap"
            >
              <Plus size={16} />
              {saving ? 'Adding…' : 'Add widget'}
            </button>
          )}
        </div>
      }
    >
      <div className="segment-group mb-5 flex">
        <button
          type="button"
          onClick={() => setMode('manual')}
          className={clsx('segment-btn flex flex-1 items-center justify-center gap-1.5 py-1.5', mode === 'manual' && 'segment-btn-active')}
        >
          <Plus size={14} />
          Build it
        </button>
        <button
          type="button"
          onClick={() => setMode('ai')}
          className={clsx('segment-btn flex flex-1 items-center justify-center gap-1.5 py-1.5', mode === 'ai' && 'segment-btn-active')}
        >
          <Sparkles size={14} />
          Ask AI
        </button>
      </div>

      {mode === 'ai' ? (
        <div className="space-y-5">
          {picker}
          <Field label="Question" htmlFor="aw-question" hint="FlowMiner picks the chart or KPI that answers it.">
            <textarea
              id="aw-question"
              value={question}
              onChange={(e) => {
                setQuestion(e.target.value);
                if (aiError) setAiError(null);
              }}
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') submitAi();
              }}
              placeholder="e.g. Which activities are the biggest bottlenecks?"
              rows={3}
              className="input resize-none"
            />
          </Field>
          {aiError && (
            <div className="rounded-lg border border-danger/30 bg-danger/10 px-3 py-2 text-[12px] text-danger">
              {aiError}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-5">
          <div>
            <p className="mb-2 text-[12px] font-medium text-fg-muted">Widget</p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Widget type">
              {PICKER_TYPES.map((wt) => {
                const Icon = wt.icon;
                const on = type === wt.type;
                return (
                  <button
                    key={wt.type}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    onClick={() => chooseType(wt.type)}
                    className={clsx(
                      'flex items-start gap-2.5 rounded-lg border p-2.5 text-left transition-colors',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/30',
                      on
                        ? 'border-accent bg-accent/10'
                        : 'border-line bg-surface-2 hover:border-line-strong hover:bg-surface-3',
                    )}
                  >
                    <Icon size={16} className={clsx('mt-0.5 shrink-0', on ? 'text-accent' : 'text-fg-faint')} />
                    <span className="min-w-0">
                      <span className={clsx('block text-[12px] font-semibold', on ? 'text-fg' : 'text-fg-secondary')}>
                        {wt.label}
                      </span>
                      <span className="mt-0.5 block text-[11px] leading-snug text-fg-faint">{wt.description}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          {def.needsEventLog && picker}

          <WidgetConfigFields
            def={def}
            params={params}
            onParams={setParams}
            extras={extras}
            onExtras={setExtras}
            idPrefix="aw"
          />

          <Field
            label="Title"
            htmlFor="aw-title"
            hint={titleTouched && title !== autoTitle ? (
              <button
                type="button"
                className="text-accent hover:text-accent-hover"
                onClick={() => {
                  setTitle('');
                  setTitleTouched(false);
                }}
              >
                Use the suggested title, {autoTitle}
              </button>
            ) : undefined}
          >
            <input
              id="aw-title"
              type="text"
              value={effectiveTitle}
              onChange={(e) => {
                setTitle(e.target.value);
                setTitleTouched(true);
              }}
              className="input"
              maxLength={120}
            />
          </Field>
        </div>
      )}
    </Modal>
  );
}
