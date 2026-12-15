import { useEffect, useState } from 'react';
import { Save } from 'lucide-react';
import Modal from '@/components/common/Modal';
import EventLogPicker from '@/components/common/EventLogPicker';
import type { WidgetConfig } from '@/types';
import WidgetConfigFields, { Field } from './WidgetConfigFields';
import { buildWidgetConfig, readExtras, resolveWidget } from './registry';
import type { WidgetExtras, WidgetParams } from './registry';
import { logLabel } from './logOptions';
import type { LogChoices } from './logOptions';

/**
 * Edit one widget. Saving always writes the current config shape
 * (`kind` + `params`), which also upgrades widgets saved before it existed.
 */
export default function WidgetSettingsDialog({
  widget,
  onClose,
  choices,
  onSave,
}: {
  widget: WidgetConfig | null;
  onClose: () => void;
  choices: LogChoices;
  onSave: (widget: WidgetConfig) => Promise<boolean>;
}) {
  const [title, setTitle] = useState('');
  const [eventLogId, setEventLogId] = useState('');
  const [params, setParams] = useState<WidgetParams>({});
  const [extras, setExtras] = useState<WidgetExtras>({});
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!widget) return;
    const r = resolveWidget(widget);
    setTitle(widget.title);
    setEventLogId(r.eventLogId ?? '');
    setParams(r.params);
    setExtras(readExtras(widget.config ?? {}));
    setSaving(false);
  }, [widget]);

  if (!widget) return null;
  const { def } = resolveWidget(widget);

  const blocker = !title.trim()
    ? 'Give the widget a title.'
    : def.needsEventLog && !eventLogId
      ? 'Pick the event log this widget reads.'
      : null;

  const save = async () => {
    if (blocker) return;
    setSaving(true);
    const config = buildWidgetConfig(widget.type, params, eventLogId || undefined, extras);
    const ok = await onSave({ ...widget, title: title.trim(), config });
    setSaving(false);
    if (ok) onClose();
  };

  // A bound log outside the offered list, e.g. a flattened OCEL view.
  const boundName = logLabel(choices, eventLogId);

  return (
    <Modal
      isOpen={!!widget}
      onClose={onClose}
      title={`${def.label} settings`}
      size="md"
      disableBackdropClose
      footer={
        <div className="flex w-full items-center justify-end gap-3">
          {blocker && (
            <p className="mr-auto text-[12px] text-fg-muted" role="status">
              {blocker}
            </p>
          )}
          <button type="button" onClick={onClose} className="btn-secondary shrink-0 whitespace-nowrap">
            Cancel
          </button>
          <button type="button" onClick={save} disabled={saving || !!blocker} className="btn-primary shrink-0 whitespace-nowrap">
            <Save size={16} />
            {saving ? 'Saving…' : 'Save'}
          </button>
        </div>
      }
    >
      <div className="space-y-5">
        <Field label="Title" htmlFor="ws-title">
          <input
            id="ws-title"
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            className="input"
            maxLength={120}
          />
        </Field>
        {def.needsEventLog && (
          <Field
            label="Event log"
            hint={eventLogId && !boundName ? 'Bound to a log that is not listed here, such as a flattened OCEL view.' : undefined}
          >
            <EventLogPicker
              logs={choices.logs}
              sources={choices.sources ?? undefined}
              value={eventLogId}
              onChange={(id) => setEventLogId(id)}
              className="max-h-56 overflow-y-auto pr-1"
            />
          </Field>
        )}
        <WidgetConfigFields
          def={def}
          params={params}
          onParams={setParams}
          extras={extras}
          onExtras={setExtras}
          idPrefix="ws"
        />
      </div>
    </Modal>
  );
}
