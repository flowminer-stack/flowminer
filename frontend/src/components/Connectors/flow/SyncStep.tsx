import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import clsx from 'clsx';
import { Check } from 'lucide-react';
import { connectors as connectorsApi, mining as miningApi } from '@/api/client';
import type { Connector, SyncRun } from '@/types';
import { buttonClasses } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import { StepList, WizardShell } from '../WizardShell';
import { dataPath, stepPath, useFlowData } from './useFlowData';
import { FlowError } from './FlowError';
import { ScheduleChooser } from '../ScheduleChooser';
import { useWriteLock } from '@/store/authStore';
import { plural } from '@/utils/format';

// Step 5, ConnSync: the first sync with its stages, then the summary with
// the schedule choice. The run lives on the server, so leaving and coming
// back (the run id is in the URL) picks it up again.

const STAGES: { id: 'fetching' | 'building_log' | 'computing_stats'; label: string }[] = [
  { id: 'fetching', label: 'Fetching rows' },
  { id: 'building_log', label: 'Building the event log' },
  { id: 'computing_stats', label: 'Finding the process' },
];

// Polling survives a few failed requests (a deploy, a dropped connection)
// with a growing wait. After this many in a row it stops and offers a
// button instead.
const MAX_POLL_FAILURES = 5;
const POLL_MS = 1200;
const POLL_MAX_MS = 15000;

function stageIndex(run: SyncRun | null) {
  if (!run) return 0;
  if (run.status === 'succeeded' || run.stage === 'done') return 3;
  const i = STAGES.findIndex((s) => s.id === run.stage);
  return i < 0 ? 0 : i;
}

// The backend reports a stage, not a share of the work, so the bar moves by
// stage: connecting, fetching, building, finding.
function progressPct(run: SyncRun | null) {
  if (!run) return 2;
  if (run.status === 'succeeded') return 100;
  switch (run.stage) {
    case 'fetching':
      return 35;
    case 'building_log':
      return 75;
    case 'computing_stats':
      return 90;
    case 'done':
      return 100;
    default:
      return run.status === 'queued' ? 4 : 10;
  }
}

function monthRange(dates: string[]): string | null {
  if (!dates.length) return null;
  const sorted = [...dates].sort();
  const f = (d: string) => new Date(d).toLocaleDateString('en-GB', { month: 'short', year: 'numeric' });
  const a = f(sorted[0]);
  const b = f(sorted[sorted.length - 1]);
  return a === b ? a : `${a} – ${b}`;
}

export default function SyncStep() {
  const { projectId = '', type = '', connectorId = '' } = useParams();
  const [search, setSearch] = useSearchParams();
  const addNotification = useUIStore((s) => s.addNotification);
  const flow = useFlowData(projectId, type, connectorId);
  const { project, steps } = flow;

  const writeLock = useWriteLock();
  const [run, setRun] = useState<SyncRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [summary, setSummary] = useState<Connector | null>(null);
  const [dateRange, setDateRange] = useState<string | null | undefined>(undefined);
  const [pollFailures, setPollFailures] = useState(0);
  const [checking, setChecking] = useState(false);
  const started = useRef(false);
  const notified = useRef<string | null>(null);

  const start = useCallback(async () => {
    // A locked visitor may open this page by its address. Don't fire a sync
    // the server will refuse; say why instead.
    if (writeLock) {
      setError(writeLock);
      return;
    }
    setError(null);
    setRun(null);
    setSummary(null);
    setPollFailures(0);
    try {
      const r = await connectorsApi.sync(connectorId);
      setRun(r);
      setSearch({ run: r.run_id }, { replace: true });
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not start the sync.'));
    }
  }, [connectorId, setSearch, writeLock]);

  // Start the sync on arrival, or pick up the run named in the URL.
  useEffect(() => {
    if (started.current || !connectorId) return;
    started.current = true;
    const runId = search.get('run');
    if (runId) {
      connectorsApi
        .getRun(connectorId, runId)
        .then(setRun)
        .catch(() => void start());
    } else {
      void start();
    }
  }, [connectorId, search, start]);

  // Poll while the run is in progress. A failed request doesn't end it:
  // the sync runs on the server either way, so wait longer and ask again.
  useEffect(() => {
    if (!run || run.status === 'succeeded' || run.status === 'failed') return;
    if (pollFailures >= MAX_POLL_FAILURES) return;
    let live = true;
    const wait = pollFailures ? Math.min(POLL_MS * 2 ** pollFailures, POLL_MAX_MS) : POLL_MS;
    const t = window.setTimeout(() => {
      connectorsApi
        .getRun(connectorId, run.run_id)
        .then((r) => {
          if (!live) return;
          setPollFailures(0);
          setRun(r);
        })
        .catch(() => {
          if (live) setPollFailures((n) => n + 1);
        });
    }, wait);
    return () => {
      live = false;
      window.clearTimeout(t);
    };
  }, [run, connectorId, pollFailures]);

  const checkAgain = async () => {
    if (!run) return;
    setChecking(true);
    try {
      const r = await connectorsApi.getRun(connectorId, run.run_id);
      setPollFailures(0);
      setRun(r);
    } catch {
      // Still out of reach: the note and the button stay.
    } finally {
      setChecking(false);
    }
  };

  // Once it finishes, read the log counts from the source and say so.
  useEffect(() => {
    if (!run || run.status !== 'succeeded') return;
    connectorsApi.get(connectorId).then(setSummary).catch(() => undefined);
    if (notified.current !== run.run_id) {
      notified.current = run.run_id;
      addNotification({ type: 'success', title: 'Sync finished', message: run.message ?? 'Your process is ready.' });
    }
    const logId = run.event_log_id;
    if (logId) {
      miningApi
        .getStatistics(logId)
        .then((s) => setDateRange(monthRange((s.cases_over_time ?? []).map((c) => c.date))))
        .catch(() => setDateRange(null));
    }
  }, [run, connectorId, addNotification]);

  const done = run?.status === 'succeeded';
  const failed = run?.status === 'failed';
  const at = stageIndex(run);
  const pct = progressPct(run);
  const log = summary?.event_log;
  const logId = run?.event_log_id ?? summary?.event_log_id;

  return (
    <WizardShell
      projectName={project?.name}
      closeTo={dataPath(projectId)}
      closeLabel="Close"
      stepList={<StepList steps={steps} current="sync" allDone={done} />}
    >
      <div className="mx-auto flex max-w-[760px] flex-col gap-[18px] pt-3">
        {flow.error && <FlowError message={flow.error} />}
        {error && <FlowError message={error} />}

        {!done && !failed && !error && (
          <section aria-live="polite" className="flex flex-col gap-[18px] rounded-2xl border border-line bg-surface-2 p-7 max-sm:p-5">
            <div className="flex flex-col gap-1">
              <h1 className="m-0 text-[24px] font-semibold tracking-[-0.02em]">Pulling your data in</h1>
              <span className="text-[14px] text-fg-secondary">
                You can leave this page. The sync keeps going, and the project's data page shows how it went.
              </span>
            </div>
            <div className="flex flex-col gap-2">
              <div
                role="progressbar"
                aria-label="Sync progress by stage"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={pct}
                className="h-2.5 overflow-hidden rounded-full bg-tint"
              >
                <div className="h-2.5 rounded-full bg-info transition-[width] duration-300" style={{ width: `${pct}%` }} />
              </div>
              <div className="flex justify-between text-[13px]">
                <span className="font-mono font-medium">{plural(run?.rows ?? 0, 'row')} fetched</span>
                <span className="text-fg-muted">{run?.status === 'queued' ? 'Waiting for a worker' : `${pct}%`}</span>
              </div>
              {pollFailures > 0 && pollFailures < MAX_POLL_FAILURES && (
                <span role="status" className="text-[12.5px] text-fg-muted">
                  Reconnecting to check on the sync…
                </span>
              )}
              {pollFailures >= MAX_POLL_FAILURES && (
                <div role="status" className="flex flex-wrap items-center gap-2.5 text-[13px] text-fg-secondary">
                  <span>We can't reach FlowMiner to check on the sync. It keeps running on the server.</span>
                  <button
                    type="button"
                    disabled={checking}
                    onClick={checkAgain}
                    className={buttonClasses({ variant: 'secondary', className: 'h-8 text-[13px]' })}
                  >
                    {checking ? 'Checking…' : 'Check again'}
                  </button>
                </div>
              )}
            </div>
            <ol className="m-0 flex list-none flex-col gap-2.5 p-0">
              {STAGES.map((s, i) => (
                <li key={s.id} className="flex items-center gap-2.5 text-[14px]">
                  <span
                    aria-hidden
                    className={clsx(
                      'box-border flex h-[22px] w-[22px] items-center justify-center rounded-full text-[12px]',
                      i < at && 'bg-success/10 text-success',
                      i === at && 'bg-info text-white dark:text-surface-0',
                      i > at && 'border-[1.5px] border-line-strong',
                    )}
                  >
                    {i < at ? <Check size={12} strokeWidth={2.6} /> : i === at ? '•' : ''}
                  </span>
                  <span className={clsx(i === at ? 'font-semibold' : i < at ? 'text-fg-secondary' : 'text-fg-muted')}>
                    {s.label}
                    <span className="sr-only">{i < at ? ', done' : i === at ? ', in progress' : ''}</span>
                  </span>
                </li>
              ))}
            </ol>
            <div className="flex gap-2.5">
              <Link to={dataPath(projectId)} className={buttonClasses({ variant: 'secondary', className: 'h-[38px] text-[13.5px] no-underline' })}>
                Go to project, keep syncing
              </Link>
            </div>
          </section>
        )}

        {failed && run && (
          <section className="flex flex-col gap-4 rounded-2xl border border-accent/40 bg-surface-2 p-7 max-sm:p-5" aria-live="polite">
            <div className="flex flex-col gap-1">
              <h1 className="m-0 text-[24px] font-semibold tracking-[-0.02em]">The sync stopped</h1>
              <span className="text-[14px] leading-normal text-accent-strong">{run.message ?? run.error ?? 'The source could not be read.'}</span>
            </div>
            <div className="flex flex-wrap gap-2.5">
              <Link to={stepPath(projectId, type, connectorId, 'connect')} className={buttonClasses({ variant: 'primary', size: 'lg', className: 'no-underline' })}>
                Fix connection
              </Link>
              {steps.includes('map') && (
                <Link to={stepPath(projectId, type, connectorId, 'map')} className={buttonClasses({ variant: 'secondary', size: 'lg', className: 'no-underline' })}>
                  Check the columns
                </Link>
              )}
              <button type="button" onClick={start} className={buttonClasses({ variant: 'ghost', size: 'lg' })}>
                Try again
              </button>
            </div>
          </section>
        )}

        {done && (
          <section className="flex flex-col gap-5 rounded-2xl border border-line bg-surface-2 p-7 max-sm:p-5" aria-live="polite">
            <div className="flex items-center gap-3.5">
              <span aria-hidden className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-success/10 text-success">
                <Check size={22} />
              </span>
              <div className="flex min-w-0 flex-col gap-0.5">
                <h1 className="m-0 text-[24px] font-semibold tracking-[-0.02em]">Your process is ready</h1>
                <span className="text-[14px] text-fg-secondary">
                  Saved as the log <b className="break-all font-mono font-medium">{log?.name ?? summary?.name ?? '…'}</b>. Every sync refreshes this same log.
                </span>
              </div>
            </div>
            {!summary ? (
              <LoadingSpinner size="sm" />
            ) : (
              <dl className="m-0 grid grid-cols-[repeat(auto-fit,minmax(140px,1fr))] gap-2.5">
                {[
                  ['Cases', log?.total_cases],
                  ['Events', log?.total_events],
                  ['Activities', log?.total_activities],
                ].map(([k, v]) => (
                  <div key={k as string} className="rounded-[10px] bg-surface-0 px-3.5 py-3">
                    <dt className="text-[12px] text-fg-muted">{k}</dt>
                    <dd className="m-0 mt-1 text-[20px] font-semibold tabular-nums">{v == null ? '—' : Number(v).toLocaleString()}</dd>
                  </div>
                ))}
                <div className="rounded-[10px] bg-surface-0 px-3.5 py-3">
                  <dt className="text-[12px] text-fg-muted">Date range</dt>
                  <dd className={clsx('m-0 mt-1 font-semibold leading-[1.6]', dateRange ? 'text-[15px]' : 'text-[13px] text-fg-muted')}>
                    {dateRange === undefined ? 'Working it out…' : dateRange ?? 'Not available'}
                  </dd>
                </div>
              </dl>
            )}
            {summary && (
              <ScheduleChooser
                connector={summary}
                onSaved={setSummary}
                variant="fieldset"
              />
            )}
            <div className="flex flex-wrap items-center gap-2.5">
              {logId && (
                <Link to={`/process/${logId}`} className={buttonClasses({ variant: 'primary', className: 'h-[44px] rounded-[10px] px-5 text-[14.5px] no-underline' })}>
                  Open the process map
                </Link>
              )}
              <Link to={dataPath(projectId)} className={buttonClasses({ variant: 'secondary', className: 'h-[44px] rounded-[10px] px-4 text-[14.5px] no-underline' })}>
                Back to project
              </Link>
              <button type="button" onClick={start} className="ml-auto border-0 bg-transparent px-3 text-[13px] text-fg-secondary hover:text-fg">
                Sync again
              </button>
            </div>
          </section>
        )}
      </div>
    </WizardShell>
  );
}
