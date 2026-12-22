import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Check, Upload } from 'lucide-react';
import { eventLogs as eventLogsApi, projects as projectsApi } from '@/api/client';
import type { Project, EventLogPreview, ColumnMapping } from '@/types';
import FileUpload from '@/components/common/FileUpload';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { PageError } from '@/components/common/PageStates';
import { Button, ButtonLink, EmptyState, Page, PageHeader } from '@/components/ui';
import { describeApiError, apiErrorMessage } from '@/utils/apiError';
import { useUIStore, useEventLogsStore, useAuthStore, useCanWrite } from '@/store';
import DataQualityCard from '@/components/DataQuality/DataQualityCard';
import ColumnMapper, {
  MAPPING_NOTE_BAD,
  ReviewWord,
  mappingProblem,
  valueFromGuesses,
  EMPTY_MAPPING,
  type MapperValue,
} from '@/components/ColumnMapper/ColumnMapper';
import { guessRoles } from '@/components/ColumnMapper/guessRoles';
import { FlowError } from '@/components/Connectors/flow/FlowError';
import { markOnboardingStep } from '@/utils/onboarding';
import { plural } from '@/utils/format';

// Upload a file, then map its columns with the same mapper the connection
// flow uses (ConnMap). OCEL files describe themselves and skip the mapping.

type Step = 'upload' | 'mapping' | 'done';

const ACCEPT = {
  'text/csv': ['.csv'],
  'application/xml': ['.xes', '.xmlocel'],
  'application/json': ['.json', '.jsonocel'],
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': ['.xlsx'],
  'application/gzip': ['.csv.gz', '.xes.gz', '.json.gz', '.jsonocel.gz', '.xmlocel.gz'],
  'application/octet-stream': ['.parquet', '.sqlite', '.db'],
};

export default function UploadPage() {
  const { projectId = '' } = useParams<{ projectId: string }>();
  const location = useLocation();
  const navigate = useNavigate();
  const addNotification = useUIStore((s) => s.addNotification);
  const addEventLog = useEventLogsStore((s) => s.addEventLog);
  const demoMode = useAuthStore((s) => s.demoMode);
  const canWrite = useCanWrite();

  const [project, setProject] = useState<Project | null>(null);
  const [projectError, setProjectError] = useState<string | null>(null);
  const [step, setStep] = useState<Step>('upload');
  const [eventLogId, setEventLogId] = useState<string | null>(null);
  const [fileName, setFileName] = useState<string>('');
  const [uploadedLogType, setUploadedLogType] = useState<string>('standard');
  const [preview, setPreview] = useState<EventLogPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [value, setValue] = useState<MapperValue>(EMPTY_MAPPING);
  const [extras, setExtras] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const handedOver = useRef(false);
  const [searchParams] = useSearchParams();
  const resumeId = searchParams.get('resume');

  useEffect(() => {
    if (!projectId) return;
    projectsApi
      .get(projectId)
      .then(setProject)
      .catch((e) => setProjectError(describeApiError(e, 'Could not load this project.').message));
  }, [projectId]);

  // Open the mapping step for an uploaded file: right after the upload, or
  // when the user resumes an upload left unbuilt (?resume=<id>).
  const openMapping = async (logId: string) => {
    setStep('mapping');
    setPreviewLoading(true);
    try {
      const p = await eventLogsApi.preview(logId);
      setPreview(p);
      setValue(valueFromGuesses(guessRoles(p.columns, p.sample_rows ?? []), p.columns));
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not read the first rows of the file.'));
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleUpload = async (file: File, signal?: AbortSignal) => {
    if (!projectId) return;
    setError(null);
    setFileName(file.name);
    const log = await eventLogsApi.upload(projectId, file, undefined, signal);
    setEventLogId(log.id);
    setUploadedLogType(log.log_type ?? 'standard');
    // Not added to the log list yet: it has no cases until it is built.
    if (log.log_type === 'ocel') addEventLog(log);
    markOnboardingStep('upload');

    if (log.log_type === 'ocel') {
      addNotification({
        type: 'success',
        title: 'OCEL file uploaded',
        message: `${plural(log.total_events, 'event')}, ${log.object_types?.length ?? 0} object types found.`,
      });
      setStep('done');
      return;
    }

    await openMapping(log.id);
  };

  // Resume an upload left at the mapping step.
  useEffect(() => {
    if (!resumeId || demoMode || !canWrite) return;
    let cancelled = false;
    eventLogsApi
      .get(resumeId)
      .then((log) => {
        if (cancelled) return;
        if (log.is_built !== false) {
          navigate(`/process/${log.id}`, { replace: true });
          return;
        }
        setEventLogId(log.id);
        setFileName(log.name);
        setUploadedLogType('standard');
        void openMapping(log.id);
      })
      .catch((e) => !cancelled && setError(apiErrorMessage(e, 'Could not open that upload.')));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resumeId]);

  // "Choose another file" throws the unbuilt upload away, so leaving the
  // mapping step this way doesn't leave a 0-case log behind (P2-2).
  const chooseAnotherFile = async () => {
    const id = eventLogId;
    setStep('upload');
    setPreview(null);
    setEventLogId(null);
    setError(null);
    if (id) {
      try {
        await eventLogsApi.delete(id);
      } catch {
        // It stays as "Not built yet" on the project page and is cleaned up later.
      }
    }
    if (resumeId) navigate(location.pathname, { replace: true });
  };

  // A file dropped on the project's data page arrives in the route state.
  useEffect(() => {
    const file = (location.state as { file?: File } | null)?.file;
    if (!file || handedOver.current || demoMode || !canWrite) return;
    handedOver.current = true;
    setUploading(true);
    handleUpload(file)
      .catch((e) => setError(apiErrorMessage(e, 'The upload failed.')))
      .finally(() => setUploading(false));
    navigate(location.pathname, { replace: true, state: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state]);

  const guesses = useMemo(() => (preview ? guessRoles(preview.columns, preview.sample_rows ?? []) : {}), [preview]);
  const problem = mappingProblem(value);

  const saveMapping = async () => {
    if (!eventLogId || problem) return;
    const mapping: ColumnMapping = {
      case_id_column: value.case,
      activity_column: value.activity,
      timestamp_column: value.timestamp,
      ...(value.resource && { resource_column: value.resource }),
      ...(value.cost && { cost_column: value.cost }),
      ...(extras.length > 0 && { additional_columns: extras }),
    };
    setSaving(true);
    try {
      await eventLogsApi.setColumnMapping(eventLogId, mapping);
      addNotification({ type: 'success', title: 'Event log built', message: 'Opening its process map.' });
      // The map, inside the log's tabs. Mission control stays one click away
      // under All analyses (P2-3).
      navigate(`/process/${eventLogId}`, { state: { justUploaded: true } });
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not save the mapping.'));
      setSaving(false);
    }
  };

  if (projectError) {
    return <PageError title="Upload a file" icon={Upload} backTo="/projects" backLabel="Projects" message={projectError} />;
  }

  const header = (
    <PageHeader
      level="sub"
      breadcrumb={[
        { label: 'Projects', to: '/projects' },
        { label: project?.name ?? 'Project', to: `/projects/${projectId}/data` },
      ]}
      title={step === 'mapping' ? 'Tell us what each column means' : 'Upload a file'}
      subtitle={
        step === 'mapping' ? (
          <>
            We've guessed from the data. Check anything marked <ReviewWord />; the preview updates as you change it.
          </>
        ) : (
          'A one-off export works fine. CSV, Excel, XES, Parquet or OCEL.'
        )
      }
    />
  );

  if (demoMode || !canWrite) {
    return (
      <Page width="narrow">
        {header}
        <EmptyState
          variant="card"
          title={demoMode ? 'Uploads are off in the public demo' : "Viewers can't upload event logs"}
          description={
            demoMode
              ? 'Every visitor sees the same preloaded logs. To upload your own, run FlowMiner yourself with docker compose up -d.'
              : 'Ask an analyst or an admin on your team to upload the log, or to change your role.'
          }
          action={
            <ButtonLink to={`/projects/${projectId}`} variant="primary">
              Back to the project
            </ButtonLink>
          }
        />
      </Page>
    );
  }

  return (
    <Page width="narrow" gap="md">
      {header}
      {error && <FlowError message={error} />}

      {step === 'upload' && (
        <section className="rounded-[14px] border border-line bg-surface-2 p-[22px]">
          {uploading ? (
            <LoadingSpinner text="Uploading…" />
          ) : (
            <FileUpload onUpload={handleUpload} accept={ACCEPT} />
          )}
        </section>
      )}
      {step === 'upload' && !uploading && (
        <p className="m-0 text-[12px] text-fg-muted">
          Object-centric log (OCEL 2.0)?{' '}
          <Link to={`/ocpm?project=${projectId}&upload=1`} className="text-fg-secondary underline hover:text-accent-strong">
            Upload it here
          </Link>
        </p>
      )}

      {step === 'mapping' && (
        <>
          {fileName && (
            <p className="m-0 text-[13px] text-fg-secondary">
              <span className="font-mono text-fg">{fileName}</span>
              {preview && (
                <>
                  {' '}
                  · <span className="font-mono">{preview.total_rows.toLocaleString()}</span> rows ·{' '}
                  <span className="font-mono">{preview.columns.length}</span> columns
                </>
              )}
            </p>
          )}
          {previewLoading ? (
            <LoadingSpinner text="Reading the first rows…" />
          ) : preview ? (
            <ColumnMapper
              columns={preview.columns}
              rows={preview.sample_rows ?? []}
              value={value}
              onChange={setValue}
              guesses={guesses}
              extras={extras}
              onExtrasChange={setExtras}
            />
          ) : null}
          <div className="sticky bottom-0 z-10 -mx-[clamp(16px,3vw,36px)] flex flex-wrap items-center gap-3 border-t border-line bg-surface-2 px-[clamp(16px,3vw,36px)] py-3.5">
            <Button variant="secondary" className="h-10 rounded-[9px] px-4 text-[14px]" onClick={() => void chooseAnotherFile()}>
              Choose another file
            </Button>
            <span className="ml-auto text-[13px] text-fg-muted max-sm:order-first max-sm:ml-0 max-sm:w-full">
              {problem
                ? MAPPING_NOTE_BAD
                : 'Not built yet. If you leave now, the project page keeps the upload for 7 days so you can resume it.'}
            </span>
            <Button
              variant="primary"
              className="h-10 rounded-[9px] px-4 text-[14px]"
              disabled={!!problem || saving || previewLoading}
              onClick={saveMapping}
            >
              {saving ? 'Saving…' : 'Build the event log'}
            </Button>
          </div>
        </>
      )}

      {step === 'done' && (
        <>
          <section className="flex flex-col gap-5 rounded-2xl border border-line bg-surface-2 p-7">
            <div className="flex items-center gap-3.5">
              <span aria-hidden className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-success/10 text-success">
                <Check size={22} />
              </span>
              <div className="flex flex-col gap-0.5">
                <h2 className="m-0 text-[22px] font-semibold tracking-[-0.02em]">Your file is in</h2>
                <span className="text-[14px] text-fg-secondary">
                  {uploadedLogType === 'ocel'
                    ? 'Object-centric files describe themselves, so there are no columns to map.'
                    : 'The log is being processed. The process map opens once it is ready.'}
                </span>
              </div>
            </div>
            <div className="flex flex-wrap gap-2.5">
              {eventLogId && (
                <ButtonLink
                  to={uploadedLogType === 'ocel' ? `/ocpm/${eventLogId}` : `/process/${eventLogId}`}
                  variant="primary"
                  size="lg"
                >
                  {uploadedLogType === 'ocel' ? 'Open the object-centric view' : 'Open the process map'}
                </ButtonLink>
              )}
              <ButtonLink to={`/projects/${projectId}`} variant="secondary" size="lg">
                Back to project
              </ButtonLink>
            </div>
          </section>
          {eventLogId && uploadedLogType !== 'ocel' && <DataQualityCard eventLogId={eventLogId} />}
        </>
      )}
    </Page>
  );
}
