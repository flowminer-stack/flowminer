import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Loader2, Play, RotateCcw } from 'lucide-react';
import { mining as miningApi } from '@/api/client';
import type { ConformanceScope } from '@/api/mining';
import { useCanWrite } from '@/store/authStore';
import { formatRelativeTime } from '@/utils/format';
import type { AlignmentJobStatus, ConformanceResponse } from '@/types';

/** Plain-words name of the method behind a conformance result. */
export function conformanceMethodLabel(method: string | null | undefined): string {
  switch (method) {
    case 'alignment':
      return 'alignment';
    case 'footprints':
      return 'footprints';
    case 'jsd':
      return 'stochastic (JSD)';
    case 'jsd_fallback_token_replay':
      return 'token replay (JSD was not available)';
    default:
      return 'token replay';
  }
}

export type ConformanceView = 'token_replay' | 'alignment';

const POLL_MS = 3000;

function pct(v: number): string {
  return `${(v * 100).toFixed(1)}%`;
}

/**
 * Says which method produced the numbers on screen and runs alignment as a
 * background job on request. The page loads alignment for logs small enough
 * to align in a few seconds and token replay for the rest. For those, a full
 * alignment can take many minutes, so the worker runs it and this panel
 * polls until it is done. Once it is, the user can switch the page to it.
 */
export default function AlignmentPanel({
  eventLogId,
  pageResult,
  view,
  onViewChange,
  onAlignmentResult,
  scope,
}: {
  eventLogId: string;
  /** The model and filters the page result used; the job uses the same. */
  scope?: ConformanceScope;
  /** What GET /mining/conformance returned for the page. */
  pageResult: ConformanceResponse;
  view: ConformanceView;
  onViewChange: (view: ConformanceView) => void;
  onAlignmentResult: (result: ConformanceResponse | null) => void;
}) {
  const canWrite = useCanWrite();
  const [job, setJob] = useState<AlignmentJobStatus | null>(null);
  const [starting, setStarting] = useState(false);
  const [requestError, setRequestError] = useState<string | null>(null);

  const apply = useCallback(
    (next: AlignmentJobStatus) => {
      setJob(next);
      onAlignmentResult(next.status === 'done' ? next.result : null);
    },
    [onAlignmentResult],
  );

  // The page result is already an alignment: nothing to run.
  const pageAligned = pageResult.method === 'alignment';

  // Load the current state once per log.
  useEffect(() => {
    let cancelled = false;
    setJob(null);
    setRequestError(null);
    if (pageAligned) return;
    miningApi
      .getAlignmentJob(eventLogId, scope)
      .then((s) => {
        if (!cancelled) apply(s);
      })
      .catch(() => {
        if (!cancelled) setRequestError('Could not read the alignment status.');
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, apply, pageAligned, scope]);

  // Poll while the job is queued or running.
  const active = job?.status === 'queued' || job?.status === 'running';
  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      miningApi
        .getAlignmentJob(eventLogId, scope)
        .then((s) => {
          if (!cancelled) apply(s);
        })
        .catch(() => {
          // Keep the last known state; the next render retries.
          if (!cancelled) setJob((j) => (j ? { ...j } : j));
        });
    }, POLL_MS);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [active, job, eventLogId, apply, scope]);

  const start = async () => {
    setStarting(true);
    setRequestError(null);
    try {
      apply(await miningApi.startAlignmentJob(eventLogId, scope));
    } catch (err) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setRequestError(detail ?? 'Could not start alignment.');
    } finally {
      setStarting(false);
    }
  };

  const shown = view === 'alignment' && job?.result ? job.result : pageResult;

  let status = '';
  let action: ReactNode = null;
  const runButton = (label: string, Icon: typeof Play) =>
    canWrite ? (
      <button
        type="button"
        onClick={start}
        disabled={starting}
        className="btn-secondary flex items-center gap-1.5"
      >
        {starting ? <Loader2 size={14} className="animate-spin" /> : <Icon size={14} />}
        {label}
      </button>
    ) : null;

  switch (pageAligned ? 'page_aligned' : job?.status) {
    case 'page_aligned':
      status =
        'This log is small enough to align while the page loads, so these are exact alignment numbers.';
      break;
    case undefined:
      status = requestError ?? 'Checking whether an alignment result exists…';
      break;
    case 'not_started':
      status =
        'Token replay is fast and approximate. Alignment is exact but slow, minutes on logs with many variants. It runs in the background, so you can keep working.' +
        (canWrite ? '' : ' An analyst or admin can start it.');
      action = runButton('Run alignment', Play);
      break;
    case 'queued':
    case 'running':
      if (!job) break;
      status = `Alignment is ${job.status === 'queued' ? 'waiting for a worker' : 'running'} in the background, started ${formatRelativeTime(
        (job.started_at ?? job.queued_at) as string,
      )}. You can leave this page; the result is kept for 12 hours.`;
      action = (
        <span className="flex items-center gap-1.5 text-[12px] text-fg-muted">
          <Loader2 size={14} className="animate-spin text-accent" />
          {job.status === 'queued' ? 'Queued' : 'Running'}
        </span>
      );
      break;
    case 'done': {
      if (!job) break;
      const r = job.result;
      status = r
        ? `Alignment finished${job.finished_at ? ` ${formatRelativeTime(job.finished_at)}` : ''}: fitness ${pct(r.fitness)} against ${pct(pageResult.fitness)} with ${conformanceMethodLabel(pageResult.method)}.`
        : 'Alignment finished.';
      action = (
        <div className="segment-group" role="group" aria-label="Conformance method shown">
          <button
            type="button"
            onClick={() => onViewChange('token_replay')}
            className={`segment-btn ${view === 'token_replay' ? 'segment-btn-active' : ''}`}
            aria-pressed={view === 'token_replay'}
          >
            Token replay
          </button>
          <button
            type="button"
            onClick={() => onViewChange('alignment')}
            className={`segment-btn ${view === 'alignment' ? 'segment-btn-active' : ''}`}
            aria-pressed={view === 'alignment'}
          >
            Alignment
          </button>
        </div>
      );
      break;
    }
    case 'failed':
      status = `Alignment did not finish. ${job?.error ?? ''}`.trim();
      action = runButton('Try again', RotateCcw);
      break;
    case 'unavailable':
      status = job?.message ?? 'Alignment is not available for this log.';
      break;
  }
  if (requestError && job) status = `${status} ${requestError}`;

  return (
    <div className="card mt-6 flex flex-wrap items-center justify-between gap-3 p-4">
      <div className="min-w-0 flex-1">
        <p className="text-[12px] font-semibold text-fg">
          Showing {conformanceMethodLabel(shown.method)}
        </p>
        <p className="mt-0.5 text-[11px] leading-relaxed text-fg-muted">{status}</p>
        {shown.note && (
          <p className="mt-1 text-[11px] leading-relaxed text-warning">{shown.note}</p>
        )}
      </div>
      {action}
    </div>
  );
}
