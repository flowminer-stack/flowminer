import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import type { LucideIcon } from 'lucide-react';
import { PageHeader } from '@/components/ui';
import ErrorState from '@/components/common/ErrorState';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { eventLogs as eventLogsApi } from '@/api/client';
import { getCached } from '@/store/analysisCache';
import type { EventLog } from '@/types';
import { plural } from '@/utils/format';

// A log with this many cases takes long enough to need an explanation.
const LARGE_LOG_CASES = 50_000;

interface ShellProps {
  title: string;
  /** Ignored. The redesign's page header has no icon tile. */
  icon?: LucideIcon;
  /** A path shows a breadcrumb back to it. -1 (the default) shows none. */
  backTo?: string | -1;
  backLabel?: string;
}

function ShellHeader({ title, backTo, backLabel }: ShellProps) {
  return (
    <PageHeader
      title={title}
      breadcrumb={typeof backTo === 'string' ? [{ label: backLabel ?? 'Back', to: backTo }] : undefined}
    />
  );
}

function useLogSize(eventLogId: string | undefined): EventLog | null {
  const [log, setLog] = useState<EventLog | null>(
    eventLogId ? getCached<EventLog>(eventLogId, 'eventLog') : null,
  );
  useEffect(() => {
    if (!eventLogId || log) return;
    let ignore = false;
    eventLogsApi
      .get(eventLogId)
      .then((l) => !ignore && setLog(l))
      .catch(() => undefined);
    return () => {
      ignore = true;
    };
  }, [eventLogId, log]);
  return log;
}

function useElapsed(): number {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    const started = Date.now();
    const t = setInterval(() => setSec(Math.round((Date.now() - started) / 1000)), 1000);
    return () => clearInterval(t);
  }, []);
  return sec;
}

interface PageLoadingProps extends ShellProps {
  /** What is being worked out, as a phrase: "process variants". */
  what: string;
}

/**
 * The loading state for a whole page. The page header stays on screen, and the
 * body says what is loading, which log it is, how big it is and how long it has
 * been. On a large log it says plainly that this can take a minute or more
 * (U-039).
 */
export function PageLoading({ title, backTo = -1, backLabel, what }: PageLoadingProps) {
  return (
    <div>
      <ShellHeader title={title} backTo={backTo} backLabel={backLabel} />
      <LoadingPanel what={what} />
    </div>
  );
}

/**
 * The body of the loading state, for pages that already render their own
 * header while a slow request runs.
 */
export function LoadingPanel({ what }: { what: string }) {
  const { eventLogId } = useParams<{ eventLogId?: string }>();
  const log = useLogSize(eventLogId);
  const elapsed = useElapsed();
  const large = (log?.total_cases ?? 0) >= LARGE_LOG_CASES;

  return (
    <div role="status" aria-live="polite" className="flex min-h-[40vh] flex-col items-center justify-center gap-3 py-12 text-center">
        <LoadingSpinner size="lg" />
        <div>
          <p className="text-[13px] font-medium text-fg">Working out {what}</p>
          {log && (
            <p className="mt-1 text-[12px] text-fg-muted">
              {log.name}: {plural(log.total_cases, 'case')}, {plural(log.total_events, 'event')}
            </p>
          )}
          {large && (
            <p className="mx-auto mt-2 max-w-md text-[12px] text-fg-muted">
              This log is large, so this can take a minute or more. The page has not stalled.
            </p>
          )}
          {!large && elapsed >= 10 && (
            <p className="mx-auto mt-2 max-w-md text-[12px] text-fg-muted">
              This is taking a while. It is still running.
            </p>
          )}
          {elapsed >= 3 && (
            <p className="mt-1 text-[11px] tabular-nums text-fg-faint">{elapsed}s so far</p>
          )}
        </div>
    </div>
  );
}

interface PageErrorProps extends ShellProps {
  message?: string | null;
  error?: unknown;
  onRetry?: () => void;
}

/** The error state for a whole page. The header, title and back link stay. */
export function PageError({ title, backTo = -1, backLabel, message, error, onRetry }: PageErrorProps) {
  return (
    <div>
      <ShellHeader title={title} backTo={backTo} backLabel={backLabel} />
      <div className="mt-6">
        <ErrorState message={message} error={error} onRetry={onRetry} />
      </div>
    </div>
  );
}
