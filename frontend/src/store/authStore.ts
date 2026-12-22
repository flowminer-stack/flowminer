import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import type { User, LoginRequest } from '@/types';
import { auth as authApi, demo as demoApi } from '@/api/client';
import { setUnauthorizedHandler } from '@/api/http';

// ─── Auth Slice ──────────────────────────────────────────────────────────────

/**
 * What validateToken learned about the stored token.
 * - ok: the server accepted it and the user is loaded.
 * - invalid: the server refused it (401, or 403 for a deactivated account).
 * - unreachable: the server did not answer (502, 500, timeout, network down).
 *   The token may still be good, so the caller must keep it and try again.
 */
export type SessionCheck = 'ok' | 'invalid' | 'unreachable';

interface AuthSlice {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;
  loading: boolean;
  // True when the backend reports DEMO_MODE=1 and the SPA is running
  // against a locked-down demo instance. Drives the top banner and
  // lets components disable upload / settings UI without relying on
  // role-based checks (viewer role is already used for other things).
  demoMode: boolean;
  // Flips to true as soon as bootstrapDemo resolves (success or
  // failure). App.tsx gates the route tree on this so a fresh visitor
  // to demo.flowminer.io never sees a flash of /login before the
  // anonymous demo JWT is acquired. Not persisted.
  bootstrapChecked: boolean;
  // True while the stored token couldn't be checked because the server
  // didn't answer. App shows a "reconnecting" screen and keeps retrying.
  reconnecting: boolean;
  // True after the server rejected a token that was in use, so the login
  // page can say why the user is back there. Not persisted.
  sessionExpired: boolean;
  login: (credentials: LoginRequest) => Promise<void>;
  logout: () => void;
  setUser: (user: User | null) => void;
  setToken: (token: string | null) => void;
  validateToken: () => Promise<SessionCheck>;
  // Called when any API call answers 401 for a token we were using.
  expireSession: () => void;
  // One-shot bootstrap: fetch /demo/status, and if the backend is in
  // demo mode AND we have no token yet, anonymously log in as the
  // pre-seeded demo user. Called once from App on mount.
  bootstrapDemo: () => Promise<void>;
}

export const useAuthStore = create<AuthSlice>()(
  persist(
    (set, get) => ({
      user: null,
      token: null,
      isAuthenticated: false,
      loading: false,
      demoMode: false,
      bootstrapChecked: false,
      reconnecting: false,
      sessionExpired: false,

      login: async (credentials: LoginRequest) => {
        set({ loading: true, sessionExpired: false });
        try {
          const tokenResponse = await authApi.login(credentials);
          const token = tokenResponse.access_token;
          localStorage.setItem('flowminer_token', token);
          set({ token, isAuthenticated: true });

          const user = await authApi.getMe();
          set({ user, loading: false });
        } catch (error) {
          set({ loading: false, token: null, isAuthenticated: false });
          throw error;
        }
      },

      logout: () => {
        // Fire the server-side revocation first so the jti is on
        // the Redis blocklist before we drop the local token.
        // authApi.logout swallows its own errors, so the local
        // cleanup below always runs.
        void authApi.logout();
        localStorage.removeItem('flowminer_token');
        set({
          user: null,
          token: null,
          isAuthenticated: false,
          sessionExpired: false,
        });
      },

      expireSession: () => {
        // Several in-flight calls can answer 401 together. Only the first
        // one finds a session to end.
        if (!get().token && !localStorage.getItem('flowminer_token')) return;
        localStorage.removeItem('flowminer_token');
        if (get().demoMode) {
          // The demo token is anonymous. Reloading fetches a fresh one.
          set({ user: null, token: null, isAuthenticated: false });
          window.location.reload();
          return;
        }
        set({
          user: null,
          token: null,
          isAuthenticated: false,
          reconnecting: false,
          sessionExpired: true,
        });
      },

      setUser: (user: User | null) => set({ user }),

      setToken: (token: string | null) => {
        if (token) {
          localStorage.setItem('flowminer_token', token);
          set({ token, isAuthenticated: true });
        } else {
          localStorage.removeItem('flowminer_token');
          set({ token: null, isAuthenticated: false, user: null });
        }
      },

      validateToken: async (): Promise<SessionCheck> => {
        const { token } = get();
        if (!token) {
          set({ isAuthenticated: false, user: null, reconnecting: false });
          return 'invalid';
        }
        try {
          localStorage.setItem('flowminer_token', token);
          const user = await authApi.getMe();
          set({ user, isAuthenticated: true, reconnecting: false });
          return 'ok';
        } catch (err) {
          const status = (err as { response?: { status?: number } })?.response?.status;
          // Only a refusal ends the session: 401 for a bad or expired token,
          // 403 for a deactivated account. Anything else (a 502 while the
          // backend restarts, a 500, a timeout) says nothing about the token.
          if (status === 401 || status === 403) {
            localStorage.removeItem('flowminer_token');
            set({ token: null, isAuthenticated: false, user: null, reconnecting: false });
            return 'invalid';
          }
          set({ reconnecting: true });
          return 'unreachable';
        }
      },

      bootstrapDemo: async () => {
        // Ask the backend whether this deployment is a demo instance.
        // On a normal deployment the /demo/status endpoint returns
        // {demo_mode: false} and we leave the auth state alone.
        //
        // The outer try/finally guarantees bootstrapChecked flips in
        // every exit path — including when the backend is unreachable
        // or the endpoint isn't mounted — so App.tsx can release its
        // "Loading…" gate and render the login page for non-demo
        // deployments instead of hanging forever.
        try {
          let status: { demo_mode: boolean } | null = null;
          try {
            status = await demoApi.status();
          } catch {
            // Backend unreachable or endpoint not mounted — not a demo.
            return;
          }
          if (!status?.demo_mode) {
            // Not a demo instance; nothing to do.
            set({ demoMode: false });
            return;
          }

          // Demo instance. If we already have a token (returning visitor
          // within the 24h JWT lifetime), just mark demoMode and let the
          // existing validateToken flow continue.
          if (get().token) {
            set({ demoMode: true });
            return;
          }

          // Fresh visit: grab an anonymous demo JWT and stash it in
          // localStorage so subsequent axios calls carry it. Then fetch
          // the demo user profile so the UI can render properly.
          try {
            const tokenResp = await authApi.demoLogin();
            const token = tokenResp.access_token;
            localStorage.setItem('flowminer_token', token);
            set({ token, isAuthenticated: true, demoMode: true });
            try {
              const user = await authApi.getMe();
              set({ user });
            } catch {
              // Still OK — the token is valid even if /me failed for
              // some reason; ProtectedRoute will let the user through.
            }
          } catch {
            // Seed might not have run yet — the /auth/demo endpoint
            // returns 503 in that case. Mark the mode anyway so the
            // banner can render and the user can retry by reloading.
            set({ demoMode: true });
          }
        } finally {
          set({ bootstrapChecked: true });
        }
      },
    }),
    {
      name: 'flowminer-auth',
      partialize: (state) => ({ token: state.token, demoMode: state.demoMode }),
    },
  ),
);

// A 401 on any call ends the session through the store, so the router can
// send the user to /login and bring them back to the page they were on.
setUnauthorizedHandler(() => useAuthStore.getState().expireSession());

// ─── Role helpers ────────────────────────────────────────────────────────────
// The API refuses every write from a viewer (app/api/write_guard.py), so the
// UI hides write actions instead of offering buttons that answer 403. The
// demo user is a viewer too, so demo mode is covered by the same check.

/** True when the signed-in user may create, edit or delete project data. */
/** Where "home" is. Demo visitors land on Overview, everyone else on Projects. */
export const homePath = (demoMode: boolean): string => (demoMode ? '/overview' : '/projects');
export const useHomePath = (): string => useAuthStore((s) => homePath(s.demoMode));

export const useCanWrite = () =>
  useAuthStore((s) => !s.demoMode && (s.user?.role === 'admin' || s.user?.role === 'analyst'));

/**
 * Why a write action is off for this user, or null when it's allowed. Pass it
 * to a Button as `lockReason` instead of hiding the action, so demo visitors
 * can see what the product does. The button stays focusable and gives the
 * reason to screen readers, on hover and on tap. Add a LockNote where there
 * is room to show it as text:
 *
 *   const lock = useWriteLock();
 *   <Button lockReason={lock}>New task</Button>
 *   <LockNote reason={lock} />
 */
export const useWriteLock = (): string | null =>
  useAuthStore((s) => {
    if (s.demoMode) return 'Off in the demo. Self-host FlowMiner to try this with your own data.';
    if (s.user && s.user.role !== 'admin' && s.user.role !== 'analyst') return 'Viewers can look but not change anything.';
    return null;
  });

/** Only a project's creator or an admin may delete it (team members can't). */
export const useCanDeleteProject = () => {
  const user = useAuthStore((s) => s.user);
  const demoMode = useAuthStore((s) => s.demoMode);
  return (project: { created_by: string }) =>
    !demoMode &&
    (user?.role === 'admin' || (user?.role === 'analyst' && project.created_by === user.id));
};
