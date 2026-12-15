// Where to send the user after signing in. ProtectedRoute puts the page they
// were on into the login route's location state.

interface FromState {
  from?: { pathname?: string; search?: string; hash?: string };
}

/** The in-app path in a login redirect's state, or null when it is missing or unsafe. */
export function returnPathFrom(state: unknown): string | null {
  const from = (state as FromState | null)?.from;
  const pathname = from?.pathname;
  if (!pathname || !pathname.startsWith('/') || pathname.startsWith('//')) return null;
  if (pathname === '/login' || pathname === '/register') return null;
  return `${pathname}${from?.search ?? ''}${from?.hash ?? ''}`;
}
