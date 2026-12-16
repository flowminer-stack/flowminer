import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import { apiErrorMessage } from '@/utils/apiError';
import { formatDuration } from '@/utils/format';

// Small shared pieces for the R-006 hub views (predictions, what-if, rule
// check, staff assignment, clusters, export, case tags).

/** Text for a failed request. A client timeout gets its own message: the
 *  server keeps working and caches the result, so trying again later helps. */
export function requestErrorText(err: unknown, fallback: string): string {
  const e = err as { code?: string; message?: string } | null;
  if (e?.code === 'ECONNABORTED' || /timeout/i.test(e?.message ?? '')) {
    return 'This took too long for the browser to wait. The server may still be working on it. Try again in a minute or two.';
  }
  return apiErrorMessage(err, fallback);
}

interface RequestState<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
  elapsedSec: number;
  /** Start ``fn``; its result is cached under the hook's key. */
  run: (fn: () => Promise<T>, fallback: string) => void;
}

/**
 * One request at a time, with its result kept in the analysis cache under
 * ``cacheKey`` so a remount (switching hub tabs) shows it again without a
 * new call. A response for an older key or an unmounted view is dropped.
 */
export function useRequest<T>(eventLogId: string, cacheKey: string): RequestState<T> {
  const [data, setData] = useState<T | null>(() => getCached<T>(eventLogId, cacheKey));
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const seq = useRef(0);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopTimer = () => {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
  };

  // A new key (another log, other filters or parameters) shows that key's
  // cached result, or nothing, and forgets the request in flight.
  useEffect(() => {
    seq.current += 1;
    stopTimer();
    setData(getCached<T>(eventLogId, cacheKey));
    setLoading(false);
    setError(null);
    setElapsedSec(0);
  }, [eventLogId, cacheKey]);

  useEffect(() => () => {
    seq.current += 1;
    stopTimer();
  }, []);

  const run = useCallback(
    (fn: () => Promise<T>, fallback: string) => {
      const id = ++seq.current;
      const started = Date.now();
      stopTimer();
      setLoading(true);
      setError(null);
      setElapsedSec(0);
      timer.current = setInterval(() => {
        if (seq.current === id) setElapsedSec(Math.round((Date.now() - started) / 1000));
      }, 1000);
      fn()
        .then((result) => {
          setCached(eventLogId, cacheKey, result);
          if (seq.current === id) setData(result);
        })
        .catch((err) => {
          if (seq.current === id) setError(requestErrorText(err, fallback));
        })
        .finally(() => {
          if (seq.current === id) {
            setLoading(false);
            stopTimer();
          }
        });
    },
    [eventLogId, cacheKey],
  );

  return { data, loading, error, elapsedSec, run };
}

/** Spinner with what is happening, the time so far and, after a while, what
 *  to expect. */
export function RequestProgress({ label, hint, elapsedSec }: { label: string; hint?: string; elapsedSec: number }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-12 text-center">
      <LoadingSpinner size="md" />
      <div>
        <p className="text-[12px] font-medium text-fg-muted">{label}</p>
        {elapsedSec > 0 && <p className="mt-1 text-[11px] tabular-nums text-fg-faint">{elapsedSec} s so far</p>}
        {hint && elapsedSec >= 8 && <p className="mx-auto mt-2 max-w-sm text-[11px] text-fg-faint">{hint}</p>}
      </div>
    </div>
  );
}

/** An inline failure message with a retry button. */
export function RequestError({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger/5 px-3 py-2">
      <p className="flex-1 text-[12px] text-fg-secondary">{message}</p>
      {onRetry && (
        <button onClick={onRetry} className="btn-secondary shrink-0 text-[11px]">
          <RefreshCw size={11} /> Try again
        </button>
      )}
    </div>
  );
}

/** A short note under a result: what the numbers mean and their limits. */
export function Note({ children }: { children: React.ReactNode }) {
  return <p className="text-[11px] leading-relaxed text-fg-faint">{children}</p>;
}

/** One labelled number in a row of facts. */
export function Fact({ label, value, title }: { label: string; value: React.ReactNode; title?: string }) {
  return (
    <div className="rounded-lg border border-line bg-surface-2 px-3 py-2" title={title}>
      <p className="text-[10px] font-medium uppercase tracking-wider text-fg-faint">{label}</p>
      <p className="mt-0.5 text-[13px] font-semibold tabular-nums text-fg">{value}</p>
    </div>
  );
}

/** Seconds as "3d 4h", or a dash for a missing value. */
export function duration(seconds: number | null | undefined): string {
  if (seconds == null || Number.isNaN(seconds)) return '-';
  return formatDuration(Math.max(0, seconds));
}

/** A 0-1 share as a percentage string. */
export function pct(share: number | null | undefined, digits = 0): string {
  if (share == null || Number.isNaN(share)) return '-';
  return `${(share * 100).toFixed(digits)}%`;
}
