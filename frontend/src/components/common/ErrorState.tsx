import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, ChevronDown, RefreshCw } from 'lucide-react';
import { describeApiError, lookupApiError, type ApiErrorInfo, type ApiErrorKind } from '@/utils/apiError';

interface ErrorStateProps {
  /** Overrides the heading the failure kind would give. */
  title?: string;
  /** What to tell the user. A string an API call produced is matched back to its details. */
  message?: string | null;
  /** The raw error from a failed call. Takes the place of `message`. */
  error?: unknown;
  onRetry?: () => void;
  compact?: boolean;
  /** Where "Back" goes when retrying can't help. Defaults to the projects list. */
  backTo?: string;
  backLabel?: string;
}

const TITLES: Record<ApiErrorKind, string> = {
  auth: 'Signed out',
  forbidden: 'No access',
  not_found: 'Not found',
  invalid: "That didn't work",
  rate_limited: 'Too many requests',
  server: 'The server had a problem',
  network: "Can't reach the server",
  timeout: 'This took too long',
  unknown: 'Something went wrong',
};

/**
 * The one error box. It says what happened in a plain sentence, offers Retry
 * only when trying again can help (server, network, timeout, rate limit),
 * offers a way back otherwise, and keeps the raw request and status behind a
 * "Show details" toggle (U-025).
 */
export default function ErrorState({
  title,
  message,
  error,
  onRetry,
  compact,
  backTo = '/projects',
  backLabel = 'Back to projects',
}: ErrorStateProps) {
  const [showDetails, setShowDetails] = useState(false);

  const info: ApiErrorInfo | undefined = error ? describeApiError(error, message ?? undefined) : lookupApiError(message);
  const text = info?.message ?? message ?? null;
  // A string with no recorded request is a page's own message. Retrying is
  // what the page asked for, so honour it.
  const canRetry = !!onRetry && (info ? info.retryable : true);
  const wrongPlace = info && (info.kind === 'not_found' || info.kind === 'forbidden');
  const heading = title ?? (info ? TITLES[info.kind] : 'Something went wrong');
  const details = info?.details;

  if (compact) {
    return (
      <div
        role="alert"
        className="rounded-lg border border-danger/30 bg-danger/5 px-3 py-2 text-[12px] text-danger"
      >
        <div className="flex items-center gap-2">
          <AlertCircle size={14} aria-hidden="true" className="shrink-0" />
          <span className="flex-1">{text || title || 'Something went wrong'}</span>
          {details && (
            <button
              type="button"
              onClick={() => setShowDetails((v) => !v)}
              aria-expanded={showDetails}
              className="rounded-md px-1.5 py-0.5 text-[11px] font-medium hover:bg-danger/10"
            >
              {showDetails ? 'Hide details' : 'Details'}
            </button>
          )}
          {canRetry && (
            <button
              onClick={onRetry}
              className="inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-medium text-danger hover:bg-danger/10"
              aria-label="Retry"
            >
              <RefreshCw size={10} /> Retry
            </button>
          )}
        </div>
        {details && showDetails && (
          <pre className="mt-2 whitespace-pre-wrap break-words rounded bg-surface-3 p-2 text-[11px] text-fg-muted">{details}</pre>
        )}
      </div>
    );
  }

  return (
    <div
      role="alert"
      className="flex min-h-[240px] flex-col items-center justify-center gap-3 rounded-xl border border-dashed border-danger/30 bg-danger/5 p-10 text-center"
    >
      <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-danger/10">
        <AlertCircle size={20} aria-hidden="true" className="text-danger" />
      </div>
      <div>
        <h3 className="text-[13px] font-semibold text-fg">{heading}</h3>
        {text && <p className="mt-1 max-w-md text-[12px] text-fg-muted">{text}</p>}
      </div>
      <div className="mt-1 flex flex-wrap items-center justify-center gap-2">
        {canRetry && (
          <button onClick={onRetry} className="btn-secondary text-[12px]">
            <RefreshCw size={12} /> Try again
          </button>
        )}
        {(wrongPlace || !canRetry) && (
          <Link to={backTo} className="btn-secondary text-[12px]">
            {backLabel}
          </Link>
        )}
      </div>
      {details && (
        <div className="w-full max-w-md text-left">
          <button
            type="button"
            onClick={() => setShowDetails((v) => !v)}
            aria-expanded={showDetails}
            className="mx-auto flex items-center gap-1 text-[11px] font-medium text-fg-muted hover:text-fg"
          >
            <ChevronDown size={12} className={showDetails ? 'rotate-180 transition-transform' : 'transition-transform'} />
            {showDetails ? 'Hide details' : 'Show details'}
          </button>
          {showDetails && (
            <pre className="mt-2 whitespace-pre-wrap break-words rounded-lg bg-surface-3 p-3 text-[11px] text-fg-muted">{details}</pre>
          )}
        </div>
      )}
    </div>
  );
}
