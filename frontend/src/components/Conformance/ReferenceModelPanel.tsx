import { useRef, useState, type DragEvent } from 'react';
import { FileUp, Trash2, Loader2, FileCheck2 } from 'lucide-react';
import clsx from 'clsx';
import { mining as miningApi } from '@/api/client';
import { useCanWrite, useWriteLock } from '@/store/authStore';
import { formatRelativeTime } from '@/utils/format';
import { Button, Card, CardHeader, CardBody, Pill } from '@/components/ui';
import type { ReferenceModelInfo } from '@/types';

const ACCEPT = '.bpmn,.pnml,.xml';

function detailOf(err: unknown): string | null {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : null;
}

/** Upload and removal of the stored model, with their busy and error state. */
function useReferenceModelActions(eventLogId: string, onModelChanged: (info: ReferenceModelInfo) => void) {
  const [busy, setBusy] = useState<'upload' | 'remove' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const upload = async (file: File) => {
    setBusy('upload');
    setError(null);
    try {
      onModelChanged(await miningApi.uploadReferenceModel(eventLogId, file));
    } catch (err) {
      setError(detailOf(err) ?? 'The model could not be uploaded.');
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!window.confirm('Remove the stored reference model? Conformance then uses a model discovered from the log.')) {
      return;
    }
    setBusy('remove');
    setError(null);
    try {
      onModelChanged(await miningApi.deleteReferenceModel(eventLogId));
    } catch (err) {
      setError(detailOf(err) ?? 'The model could not be removed.');
    } finally {
      setBusy(null);
    }
  };

  return { busy, error, upload, remove };
}

function NameList({ label, names }: { label: string; names: string[] }) {
  if (names.length === 0) return null;
  const shown = names.slice(0, 12);
  return (
    <p className="text-[13px] leading-normal text-fg-secondary">
      <span className="font-medium text-fg">{label}. </span>
      {shown.join(', ')}
      {names.length > shown.length ? `, and ${names.length - shown.length} more` : ''}
    </p>
  );
}

function ErrorLine({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p className="text-[13px] text-danger" role="alert">
      {error}
    </p>
  );
}

/**
 * The dashed drop zone shown when no reference model is stored. Dropping a
 * BPMN or PNML file (or choosing one) stores it as the log's model.
 */
export function ReferenceModelDropZone({
  eventLogId,
  maxUploadBytes,
  onModelChanged,
}: {
  eventLogId: string;
  maxUploadBytes?: number;
  onModelChanged: (info: ReferenceModelInfo) => void;
}) {
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const fileRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const { busy, error, upload } = useReferenceModelActions(eventLogId, onModelChanged);
  const maxMb = Math.round((maxUploadBytes ?? 5 * 1024 * 1024) / (1024 * 1024));

  const onDrop = (e: DragEvent<HTMLElement>) => {
    e.preventDefault();
    setDragging(false);
    if (!canWrite || busy) return;
    const f = e.dataTransfer.files?.[0];
    if (f) void upload(f);
  };

  return (
    <section
      aria-label="Upload your process"
      onDragOver={(e) => {
        if (!canWrite) return;
        e.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
      className={clsx(
        'flex flex-col items-center gap-2.5 rounded-xl border-[1.5px] border-dashed px-6 py-12 text-center transition-colors',
        dragging ? 'border-accent bg-accent-soft' : 'border-line-strong bg-surface-2',
      )}
    >
      <span className="text-[17px] font-semibold text-fg">Drop your BPMN or PNML file here</span>
      <span className="max-w-[520px] text-[14px] leading-normal text-fg-secondary">
        Every case is checked against it. You'll see which cases skip steps, add steps or do them out of order, and how
        often.
      </span>
      {canWrite ? (
        <>
          <input
            ref={fileRef}
            type="file"
            accept={ACCEPT}
            className="hidden"
            aria-label="BPMN or PNML file"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void upload(f);
              e.target.value = '';
            }}
          />
          <Button
            variant="primary"
            size="lg"
            className="mt-1.5"
            disabled={busy !== null}
            icon={busy === 'upload' ? <Loader2 size={15} className="animate-spin" /> : undefined}
            onClick={() => fileRef.current?.click()}
          >
            {busy === 'upload' ? 'Uploading' : 'Choose a file'}
          </Button>
          <span className="text-[12px] text-fg-muted">
            BPMN 2.0 (one process) or PNML, up to {maxMb} MB. Task names must match the log's activity names.
          </span>
        </>
      ) : (
        <Button variant="primary" size="lg" className="mt-1.5" disabled title={writeLock ?? undefined}>
          Choose a file
        </Button>
      )}
      <ErrorLine error={error} />
    </section>
  );
}

/**
 * The stored reference model: what it is, how its activities line up with
 * the log, and buttons to replace or remove it (A-108, R-009).
 */
export default function ReferenceModelPanel({
  eventLogId,
  info,
  onModelChanged,
}: {
  eventLogId: string;
  info: ReferenceModelInfo;
  /** Called with the new state after an upload or a removal. */
  onModelChanged: (info: ReferenceModelInfo) => void;
}) {
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const fileRef = useRef<HTMLInputElement>(null);
  const { busy, error, upload, remove } = useReferenceModelActions(eventLogId, onModelChanged);

  const notInLog = info.model_activities_not_in_log ?? [];
  const notInModel = info.log_activities_not_in_model ?? [];
  const caseMismatches = info.case_mismatches ?? [];

  return (
    <Card aria-labelledby="ref-model-h" data-testid="reference-model-panel">
      <CardHeader
        id="ref-model-h"
        title={
          <span className="flex flex-wrap items-center gap-2">
            <FileCheck2 size={16} className="text-success" aria-hidden />
            <span className="font-mono text-[15px] font-medium">{info.name ?? 'Reference model'}</span>
            {info.format && <Pill shape="tag">{info.format.toUpperCase()}</Pill>}
          </span>
        }
        subtitle={[
          info.uploaded_at ? `Uploaded ${formatRelativeTime(info.uploaded_at)}` : null,
          info.uploaded_by ? `by ${info.uploaded_by}` : null,
        ]
          .filter(Boolean)
          .join(' ')}
        action={
          canWrite ? (
            <>
              <input
                ref={fileRef}
                type="file"
                accept={ACCEPT}
                className="hidden"
                aria-label="Replacement BPMN or PNML file"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void upload(f);
                  e.target.value = '';
                }}
              />
              <Button
                size="sm"
                disabled={busy !== null}
                icon={busy === 'upload' ? <Loader2 size={14} className="animate-spin" /> : <FileUp size={14} />}
                onClick={() => fileRef.current?.click()}
              >
                Replace model
              </Button>
              <Button
                size="sm"
                variant="ghost"
                disabled={busy !== null}
                icon={busy === 'remove' ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />}
                onClick={() => void remove()}
              >
                Remove
              </Button>
            </>
          ) : (
            <>
              <Button size="sm" disabled title={writeLock ?? undefined} icon={<FileUp size={14} />}>
                Replace model
              </Button>
              <Button size="sm" variant="ghost" disabled title={writeLock ?? undefined} icon={<Trash2 size={14} />}>
                Remove
              </Button>
            </>
          )
        }
      />
      <CardBody className="flex flex-col gap-2">
        <p className="text-[13px] text-fg-secondary">
          <span className="font-mono">{info.visible_transitions ?? 0}</span> activities
          {info.silent_transitions ? (
            <>
              , <span className="font-mono">{info.silent_transitions}</span> silent steps
            </>
          ) : null}
          .
          {info.matched_activities != null && (
            <>
              {' '}
              <span className="font-mono">{info.matched_activities}</span> of{' '}
              <span className="font-mono">{info.activities?.length ?? 0}</span> model activities appear in this log.
              Names must match the log exactly.
            </>
          )}
        </p>
        {caseMismatches.length > 0 && (
          <p className="text-[13px] text-warning">
            Same name, different letter case.{' '}
            {caseMismatches.map((m) => `"${m.model}" in the model, "${m.log}" in the log`).join('; ')}.
          </p>
        )}
        <NameList label="In the model, never in the log" names={notInLog} />
        <NameList label="In the log, not in the model (each run is a deviation)" names={notInModel} />
        <ErrorLine error={error} />
      </CardBody>
    </Card>
  );
}
