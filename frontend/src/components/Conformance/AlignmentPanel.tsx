import { useCallback, useEffect, useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { ConformanceScope } from '@/api/mining';
import { useCanWrite, useWriteLock } from '@/store/authStore';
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

export interface AlignmentState {
  /** The page result is already exact alignment numbers. */
  pageAligned: boolean;
  job: AlignmentJobStatus | null;
  /** A finished alignment result, ready to show. */
  result: ConformanceResponse | null;
  /** The job is queued or running. */
  busy: boolean;
  starting: boolean;
  /** The user may start (or restart) the job. */
  canStart: boolean;
  start: () => void;
  /** What is going on, in one or two plain sentences. */
  status: string;
}

/**
 * Runs exact alignment as a background job and tracks it. The page loads
 * alignment for logs small enough to align in a few seconds and token replay
 * for the rest. For those, a full alignment can take many minutes, so the
 * worker runs it and this hook polls until it is done.
 */
export function useAlignmentJob({
  eventLogId,
  scope,
  pageResult,
  tokenReplayShown,
}: {
  eventLogId: string;
  /** The model and filters the page result used; the job uses the same. */
  scope?: ConformanceScope;
  /** What GET /mining/conformance returned for the page. */
  pageResult: ConformanceResponse | null;
  /** True while the page shows the fast result (for the status line). */
  tokenReplayShown: boolean;
}): AlignmentState {
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const [job, setJob] = useState<AlignmentJobStatus | null>(null);
  const [starting, setStarting] = useState(false);
  const [requestError, setRequestError] = useState<string | null>(null);

  const pageAligned = pageResult?.method === 'alignment';

  // Load the current state once per log and scope.
  useEffect(() => {
    let cancelled = false;
    setJob(null);
    setRequestError(null);
    if (pageAligned || !pageResult) return;
    miningApi
      .getAlignmentJob(eventLogId, scope)
      .then((s) => {
        if (!cancelled) setJob(s);
      })
      .catch(() => {
        if (!cancelled) setRequestError('Could not read the alignment status.');
      });
    return () => {
      cancelled = true;
    };
    // pageResult only matters for whether it exists and is aligned.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, pageAligned, scope, !!pageResult]);

  // Poll while the job is queued or running.
  const busy = job?.status === 'queued' || job?.status === 'running';
  useEffect(() => {
    if (!busy) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      miningApi
        .getAlignmentJob(eventLogId, scope)
        .then((s) => {
          if (!cancelled) setJob(s);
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
  }, [busy, job, eventLogId, scope]);

  const start = useCallback(async () => {
    setStarting(true);
    setRequestError(null);
    try {
      setJob(await miningApi.startAlignmentJob(eventLogId, scope));
    } catch (err) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setRequestError(detail ?? 'Could not start alignment.');
    } finally {
      setStarting(false);
    }
  }, [eventLogId, scope]);

  let status = '';
  let canStart = false;
  switch (pageAligned ? 'page_aligned' : job?.status) {
    case 'page_aligned':
      status = 'This log is small enough to align while the page loads, so these are exact alignment numbers.';
      break;
    case undefined:
      status = requestError ?? (pageResult ? 'Checking whether an alignment result exists.' : '');
      break;
    case 'not_started':
      canStart = canWrite;
      status =
        'Token replay is fast and approximate. Alignment is exact but slow, minutes on logs with many variants. It runs in the background, so you can keep working.' +
        (canWrite || !writeLock ? '' : ` ${writeLock}`);
      break;
    case 'queued':
    case 'running':
      if (!job) break;
      status = `Alignment is ${job.status === 'queued' ? 'waiting for a worker' : 'running'} in the background, started ${formatRelativeTime(
        (job.started_at ?? job.queued_at) as string,
      )}. You can leave this page. The result is kept for 12 hours.`;
      break;
    case 'done': {
      if (!job) break;
      const r = job.result;
      status = r
        ? `Alignment finished${job.finished_at ? ` ${formatRelativeTime(job.finished_at)}` : ''}. Fitness is ${pct(r.fitness)} with alignment and ${pct(pageResult?.fitness ?? 0)} with ${conformanceMethodLabel(pageResult?.method)}.`
        : 'Alignment finished.';
      if (tokenReplayShown && r) status += ' Pick "Alignment" to see its numbers.';
      break;
    }
    case 'failed':
      canStart = canWrite;
      status = `Alignment did not finish. ${job?.error ?? ''}`.trim();
      break;
    case 'unavailable':
      status = job?.message ?? 'Alignment is not available for this log.';
      break;
  }
  if (requestError && job) status = `${status} ${requestError}`;

  return {
    pageAligned,
    job,
    result: job?.status === 'done' ? job.result ?? null : null,
    busy,
    starting,
    canStart,
    start: () => void start(),
    status,
  };
}
