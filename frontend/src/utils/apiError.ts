// The text to show for a failed API call. FastAPI answers 4xx with
// {"detail": "..."} and request validation errors with
// {"detail": [{"loc": [...], "msg": "..."}]}.

interface ApiErrorShape {
  response?: { status?: number; data?: { detail?: unknown } };
  code?: string;
  message?: string;
}

export function apiErrorMessage(err: unknown, fallback: string): string {
  const e = err as ApiErrorShape | null;
  const detail = e?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    const parts = detail
      .map((d) => {
        if (typeof d === 'string') return d;
        const msg = typeof d?.msg === 'string' ? d.msg : '';
        // Drop the leading "body" and show the field the message is about.
        const field = Array.isArray(d?.loc)
          ? d.loc.filter((x: unknown) => x !== 'body').join('.')
          : '';
        return field && msg ? `${field}: ${msg}` : msg;
      })
      .filter(Boolean);
    if (parts.length > 0) return parts.join('; ');
  }
  const status = e?.response?.status;
  if (!e?.response) return 'Could not reach the server. Check your connection and try again.';
  if (status && status >= 500) return `${fallback} The server returned an error (${status}).`;
  return fallback;
}

// ─── Plain-language errors (U-025) ──────────────────────────────────────────
//
// Every failed API call goes through `describeApiError` in the axios response
// interceptor. It rewrites `error.message` to a plain sentence, so the many
// places that show `e.message` stop printing "Request failed with status code
// 404". It also remembers the raw details, keyed by the sentence it produced.
// `ErrorState` receives only a string from most pages, so it looks the
// sentence up here to learn the kind of failure and to offer the details.

export type ApiErrorKind =
  | 'auth'
  | 'forbidden'
  | 'not_found'
  | 'invalid'
  | 'rate_limited'
  | 'server'
  | 'network'
  | 'timeout'
  | 'unknown';

export interface ApiErrorInfo {
  /** The server's own text, when it sent one. Stores that keep it find this error by it. */
  served?: string;
  kind: ApiErrorKind;
  status?: number;
  /** One short sentence for the user. */
  message: string;
  /** The raw request and response, for the "Show details" toggle. */
  details?: string;
  /** Trying again can help (server, network, timeout and rate limit). */
  retryable: boolean;
}

interface AxiosLike {
  response?: { status?: number; data?: unknown; statusText?: string };
  config?: { method?: string; url?: string };
  code?: string;
  message?: string;
}

const PLAIN: Record<Exclude<ApiErrorKind, 'invalid' | 'unknown'>, string> = {
  auth: 'Your session has ended. Sign in again to continue.',
  forbidden: "You don't have access to this. Ask a project admin if you need it.",
  not_found: "We couldn't find this. It may have been deleted, or the link is wrong.",
  rate_limited: 'Too many requests in a short time. Wait a moment, then try again.',
  server: 'The server hit a problem while doing this. Try again in a moment.',
  network: "Can't reach the server. Check your connection, then try again.",
  timeout: 'This is taking longer than the server allows. Try again, or use a smaller filter.',
};

const KINDS_BY_SENTENCE = new Map<string, ApiErrorInfo>();

function kindFor(status: number | undefined, hasResponse: boolean, code?: string): ApiErrorKind {
  if (!hasResponse) return code === 'ECONNABORTED' || code === 'ETIMEDOUT' ? 'timeout' : 'network';
  if (status === 401) return 'auth';
  if (status === 403) return 'forbidden';
  if (status === 404) return 'not_found';
  if (status === 429) return 'rate_limited';
  if (status === 408 || status === 504) return 'timeout';
  if (status && status >= 500) return 'server';
  if (status === 400 || status === 409 || status === 413 || status === 422) return 'invalid';
  return 'unknown';
}

/** The server's own explanation, when it sent one a person can read. */
function readableDetail(data: unknown): string | null {
  const detail = (data as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail.trim();
  if (Array.isArray(detail) && detail.length > 0) {
    const parts = detail
      .map((d) => {
        if (typeof d === 'string') return d;
        const msg = typeof d?.msg === 'string' ? d.msg : '';
        const field = Array.isArray(d?.loc)
          ? d.loc.filter((x: unknown) => x !== 'body' && x !== 'query').join('.')
          : '';
        return field && msg ? `${field}: ${msg}` : msg;
      })
      .filter(Boolean);
    if (parts.length > 0) return parts.join('; ');
  }
  return null;
}

/**
 * Turn a failed request into a plain sentence plus raw details. Use the
 * server's `detail` when it is a sentence on a 4xx (it names what was wrong),
 * and a fixed sentence for the statuses where the raw text is not useful.
 */
export function describeApiError(err: unknown, fallback?: string): ApiErrorInfo {
  const e = (err ?? {}) as AxiosLike & { isAxiosError?: boolean };
  // A plain JavaScript error (a bug, not a failed request) keeps its own text.
  if (!e.response && !e.code && !e.isAxiosError) {
    return {
      kind: 'unknown',
      message: (typeof e.message === 'string' && e.message) || fallback || 'Something went wrong. Try again.',
      retryable: true,
    };
  }
  const status = e.response?.status;
  const kind = kindFor(status, !!e.response, e.code);
  const served = readableDetail(e.response?.data);

  let message: string;
  if (kind === 'invalid') {
    message = served ?? fallback ?? 'The server could not accept this request. Check the values and try again.';
  } else if (kind === 'not_found') {
    // "Event log not found" is better than the generic sentence.
    message = served && served.length < 120 ? `${served.replace(/\.$/, '')}.` : PLAIN.not_found;
  } else if (kind === 'forbidden') {
    message = served && served.length < 120 ? `${served.replace(/\.$/, '')}.` : PLAIN.forbidden;
  } else if (kind === 'unknown') {
    message = served ?? fallback ?? 'Something went wrong. Try again.';
  } else {
    message = PLAIN[kind];
  }

  const method = e.config?.method?.toUpperCase();
  const lines: string[] = [];
  if (method || e.config?.url) lines.push(`Request: ${method ?? ''} ${e.config?.url ?? ''}`.trim());
  if (status) lines.push(`Status: ${status}${e.response?.statusText ? ` ${e.response.statusText}` : ''}`);
  if (e.code) lines.push(`Code: ${e.code}`);
  if (served && served !== message) lines.push(`Server said: ${served}`);
  else if (!served && e.response?.data && typeof e.response.data === 'string') {
    lines.push(`Server said: ${e.response.data.slice(0, 300)}`);
  }
  if (e.message) lines.push(`Original message: ${e.message}`);

  const info: ApiErrorInfo = {
    kind,
    status,
    served: served ?? undefined,
    message,
    details: lines.length > 0 ? lines.join('\n') : undefined,
    retryable: kind === 'server' || kind === 'network' || kind === 'timeout' || kind === 'rate_limited',
  };
  return info;
}

/** Called by the axios interceptor: remembers `info` under its sentence. */
export function rememberApiError(info: ApiErrorInfo): void {
  if (KINDS_BY_SENTENCE.size > 200) KINDS_BY_SENTENCE.clear();
  KINDS_BY_SENTENCE.set(info.message, info);
  // Several stores keep the server's raw text, not the plain sentence.
  if (info.served) KINDS_BY_SENTENCE.set(info.served, info);
}

/** What the interceptor learned about a message a page now holds as a string. */
export function lookupApiError(message: string | null | undefined): ApiErrorInfo | undefined {
  return message ? KINDS_BY_SENTENCE.get(message) : undefined;
}
