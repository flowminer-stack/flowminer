import api from './http';
import type {
  ApiKeyRecord,
  ApiKeyScope,
  MfaEnrollment,
  NewApiKey,
  RegistrationState,
  Token,
  LoginRequest,
  RegisterRequest,
  User,
} from '@/types';

// ─── Auth ────────────────────────────────────────────────────────────────────

/** The API's answer when the password was right and a TOTP code is needed. */
export const MFA_REQUIRED = 'MFA code required';

export const auth = {
  // JSON sign-in, so an MFA code can travel with the password.
  login: async (data: LoginRequest): Promise<Token> => {
    const response = await api.post<Token>('/auth/login/json', {
      email: data.email,
      password: data.password,
      mfa_code: data.mfa_code || undefined,
    });
    return response.data;
  },

  // Public: whether registration is open, whether the install still needs
  // its first admin, and whether the server can send email.
  registration: async (): Promise<RegistrationState> => {
    const response = await api.get<RegistrationState>('/auth/registration', { timeout: 15000 });
    return response.data;
  },

  // Admin only.
  updateRegistration: async (
    data: Partial<Pick<RegistrationState, 'registration_open' | 'default_role'>>,
  ): Promise<RegistrationState> => {
    const response = await api.put<RegistrationState>('/auth/registration', data);
    return response.data;
  },

  forgotPassword: async (email: string): Promise<void> => {
    await api.post('/auth/forgot-password', { email });
  },

  resetPassword: async (token: string, newPassword: string): Promise<void> => {
    await api.post('/auth/reset-password', { token, new_password: newPassword });
  },

  verifyEmail: async (token: string): Promise<void> => {
    await api.post('/auth/verify-email', { token });
  },

  // Returns a fresh token: the change signs out every other session,
  // including the one this tab was using.
  changePassword: async (currentPassword: string, newPassword: string): Promise<Token> => {
    const response = await api.post<Token>('/users/me/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    });
    return response.data;
  },

  updateMe: async (data: { full_name?: string; email?: string; current_password?: string }): Promise<User> => {
    const response = await api.patch<User>('/users/me', data);
    return response.data;
  },

  register: async (data: RegisterRequest): Promise<User> => {
    const response = await api.post<User>('/auth/register', data);
    return response.data;
  },

  // Activate a pending account (e.g. the bootstrap admin) via the emailed
  // single-use token, setting the initial password. Returns a JWT so the SPA
  // can sign the user straight in.
  activate: async (token: string, password: string): Promise<Token> => {
    const response = await api.post<Token>('/auth/activate', { token, password });
    return response.data;
  },

  getMe: async (): Promise<User> => {
    // Short timeout: this call gates the whole app on load, and a backend that
    // is restarting should read as unreachable in seconds, not two minutes.
    const response = await api.get<User>('/auth/me', { timeout: 15000 });
    return response.data;
  },

  // Server-side JWT revocation. We intentionally don't await the
  // response-level error — even if the request fails the client still
  // clears its local token so the user is signed out of this tab.
  logout: async (): Promise<void> => {
    try {
      await api.post('/auth/logout');
    } catch {
      // Silent — the blocklist entry is nice-to-have; the client
      // clearing its own token is the primary sign-out action.
    }
  },

  // Anonymous demo login. Only reachable when the backend has
  // DEMO_MODE=1 — returns 404 otherwise. The resulting JWT is
  // read-only outside an analytics allowlist enforced by the
  // demo write-guard middleware.
  demoLogin: async (): Promise<Token> => {
    const response = await api.post<Token>('/auth/demo');
    return response.data;
  },
};

// ─── MFA (TOTP) ───────────────────────────────────────────────────────────

export const mfa = {
  // A new secret and QR code. Nothing is stored until verify succeeds.
  enroll: async (): Promise<MfaEnrollment> => {
    const response = await api.post<MfaEnrollment>('/auth/mfa/enroll');
    return response.data;
  },

  verify: async (secret: string, code: string): Promise<void> => {
    await api.post('/auth/mfa/verify', { secret, code });
  },

  // Needs a current code or the account password.
  disable: async (proof: { code?: string; password?: string }): Promise<void> => {
    await api.post('/auth/mfa/disable', proof);
  },
};

// ─── API keys ────────────────────────────────────────────────────────────

export const apiKeys = {
  list: async (): Promise<ApiKeyRecord[]> => {
    const response = await api.get<ApiKeyRecord[]>('/api-keys');
    return response.data;
  },

  create: async (data: {
    name: string;
    scope: ApiKeyScope;
    expires_in_days?: number | null;
  }): Promise<NewApiKey> => {
    const response = await api.post<NewApiKey>('/api-keys', {
      ...data,
      expires_in_days: data.expires_in_days || undefined,
    });
    return response.data;
  },

  revoke: async (id: string): Promise<void> => {
    await api.delete(`/api-keys/${id}`);
  },
};

// ─── Demo mode ────────────────────────────────────────────────────────────

export const demo = {
  status: async (): Promise<{ demo_mode: boolean; demo_user_email: string | null }> => {
    // Runs before anything renders. A backend that is down must not hold the
    // whole app on its loading screen for the default two-minute timeout.
    const response = await api.get('/demo/status', { timeout: 8000 });
    return response.data;
  },
};
