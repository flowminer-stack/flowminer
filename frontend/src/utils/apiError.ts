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
