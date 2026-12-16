import { useRef, useState } from 'react';
import { FileUp, Trash2, Loader2, FileCheck2, AlertCircle } from 'lucide-react';
import clsx from 'clsx';
import { mining as miningApi } from '@/api/client';
import { useCanWrite } from '@/store/authStore';
import { formatRelativeTime } from '@/utils/format';
import type { ConformanceModelChoice, ReferenceModelInfo } from '@/types';

function detailOf(err: unknown): string | null {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : null;
}

function NameList({ label, names }: { label: string; names: string[] }) {
  if (names.length === 0) return null;
  const shown = names.slice(0, 12);
  return (
    <p className="text-[11px] leading-relaxed text-fg-muted">
      <span className="font-medium text-fg-secondary">{label}: </span>
      {shown.join(', ')}
      {names.length > shown.length ? `, and ${names.length - shown.length} more` : ''}
    </p>
  );
}

/**
 * Picks the model the conformance page checks against, and stores a BPMN
 * or PNML file as the log's reference model (A-108, R-009). The choice
 * applies to every tab, the alignment job and the PDF.
 */
export default function ReferenceModelPanel({
  eventLogId,
  info,
  loading,
  choice,
  onChoiceChange,
  onModelChanged,
}: {
  eventLogId: string;
  info: ReferenceModelInfo | null;
  loading: boolean;
  choice: ConformanceModelChoice;
  onChoiceChange: (choice: ConformanceModelChoice) => void;
  /** Called with the new state after an upload or a removal. */
  onModelChanged: (info: ReferenceModelInfo) => void;
}) {
  const canWrite = useCanWrite();
  const fileRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState<'upload' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const stored = !!info?.stored;
  const maxMb = Math.round((info?.max_upload_bytes ?? 5 * 1024 * 1024) / (1024 * 1024));

  const upload = async (file: File) => {
    setBusy('upload');
    setError(null);
    try {
      const next = await miningApi.uploadReferenceModel(eventLogId, file);
      onModelChanged(next);
      onChoiceChange('auto');
    } catch (err) {
      setError(detailOf(err) ?? 'The model could not be uploaded.');
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const remove = async () => {
    if (!window.confirm('Remove the stored reference model? Conformance then uses a model discovered from the log.')) {
      return;
    }
    setBusy('remove');
    setError(null);
    try {
      const next = await miningApi.deleteReferenceModel(eventLogId);
      onModelChanged(next);
      onChoiceChange('auto');
    } catch (err) {
      setError(detailOf(err) ?? 'The model could not be removed.');
    } finally {
      setBusy(null);
    }
  };

  const usingStored = stored && choice !== 'discovered';
  const notInLog = info?.model_activities_not_in_log ?? [];
  const notInModel = info?.log_activities_not_in_model ?? [];
  const caseMismatches = info?.case_mismatches ?? [];

  return (
    <div className="card mt-6 p-4" data-testid="reference-model-panel">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-[13px] font-semibold text-fg">Reference model</h2>
          <p className="mt-0.5 text-[12px] text-fg-muted">
            {loading
              ? 'Checking for a stored model…'
              : stored
                ? 'The process this log should follow. Conformance compares every case with it.'
                : 'No reference model is stored with this log. Upload the process you designed as a BPMN or PNML file to check the log against it.'}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 text-[12px] text-fg-muted">
            Check against
            <select
              value={stored ? (choice === 'discovered' ? 'discovered' : 'auto') : 'discovered'}
              onChange={(e) => onChoiceChange(e.target.value as ConformanceModelChoice)}
              disabled={!stored || loading}
              className="input py-1 text-[12px]"
              aria-label="Model to check against"
            >
              {stored && <option value="auto">{info?.name ?? 'Stored reference model'}</option>}
              <option value="discovered">Model discovered from this log</option>
            </select>
          </label>
          {canWrite && (
            <>
              <input
                ref={fileRef}
                type="file"
                accept=".bpmn,.pnml,.xml"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void upload(f);
                }}
              />
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                disabled={busy !== null}
                className="btn-secondary flex items-center gap-1.5"
              >
                {busy === 'upload' ? <Loader2 size={14} className="animate-spin" /> : <FileUp size={14} />}
                {stored ? 'Replace model' : 'Upload BPMN or PNML'}
              </button>
              {stored && (
                <button
                  type="button"
                  onClick={remove}
                  disabled={busy !== null}
                  className="btn-secondary flex items-center gap-1.5"
                  title="Remove the stored reference model"
                >
                  {busy === 'remove' ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
                  Remove
                </button>
              )}
            </>
          )}
        </div>
      </div>

      {error && (
        <p className="mt-3 flex items-start gap-1.5 text-[12px] text-danger" role="alert">
          <AlertCircle size={13} className="mt-0.5 shrink-0" />
          {error}
        </p>
      )}

      {stored && info && (
        <div className={clsx('mt-3 space-y-1.5 border-t border-line pt-3', !usingStored && 'opacity-60')}>
          <p className="flex flex-wrap items-center gap-1.5 text-[12px] text-fg-secondary">
            <FileCheck2 size={13} className="text-success" />
            <span className="font-medium text-fg">{info.name}</span>
            <span className="text-fg-muted">
              {info.format ? info.format.toUpperCase() : ''}
              {info.uploaded_at ? `, uploaded ${formatRelativeTime(info.uploaded_at)}` : ''}
              {info.uploaded_by ? ` by ${info.uploaded_by}` : ''}
              {`. ${info.visible_transitions ?? 0} activities`}
              {info.silent_transitions ? `, ${info.silent_transitions} silent steps` : ''}.
            </span>
          </p>
          {info.matched_activities != null && (
            <p className="text-[11px] text-fg-muted">
              {info.matched_activities} of {info.activities?.length ?? 0} model activities appear in this log.
              Names must match the log exactly.
            </p>
          )}
          {caseMismatches.length > 0 && (
            <p className="text-[11px] text-warning">
              Same name, different letter case:{' '}
              {caseMismatches.map((m) => `"${m.model}" in the model, "${m.log}" in the log`).join('; ')}.
            </p>
          )}
          <NameList label="In the model, never in the log" names={notInLog} />
          <NameList label="In the log, not in the model (each run is a deviation)" names={notInModel} />
          {!usingStored && (
            <p className="text-[11px] text-fg-muted">Not used now: you chose the model discovered from this log.</p>
          )}
        </div>
      )}
      {!stored && canWrite && (
        <p className="mt-2 text-[11px] text-fg-faint">
          BPMN 2.0 (one process) or PNML, up to {maxMb} MB. Task names must match the log&apos;s activity names.
        </p>
      )}
    </div>
  );
}
