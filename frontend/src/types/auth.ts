// ─── Auth ────────────────────────────────────────────────────────────────────

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: 'admin' | 'analyst' | 'viewer';
  team_id: string | null;
  is_active: boolean;
  created_at: string;
  email_verified?: boolean;
  mfa_enabled?: boolean;
  /** Invited, and hasn't set a password yet. */
  invite_pending?: boolean;
}

export interface Team {
  id: string;
  name: string;
  created_at: string;
  member_count: number;
  project_count?: number;
}

export interface TeamMember {
  id: string;
  email: string;
  full_name: string;
  role: 'admin' | 'analyst' | 'viewer';
  is_active: boolean;
  invite_pending: boolean;
}

export interface LoginRequest {
  email: string;
  password: string;
  /** Six-digit code from the authenticator app, when the account has MFA. */
  mfa_code?: string;
}

/** GET /auth/registration: what the sign-in and register pages offer. */
export interface RegistrationState {
  registration_open: boolean;
  needs_first_admin: boolean;
  /** ALLOW_REGISTRATION is set on the server, so the admin switch is read-only. */
  locked_by_env: boolean;
  default_role: 'viewer' | 'analyst';
  /** The server can send mail, so "Forgot password" emails a link. */
  email_enabled: boolean;
}

export interface InviteResult {
  user: User;
  invite_url: string;
  email_sent: boolean;
  expires_at: string | null;
}

export interface MfaEnrollment {
  secret: string;
  provisioning_uri: string;
  qr_svg: string | null;
}

export type ApiKeyScope = 'read' | 'read_write';

export interface ApiKeyRecord {
  id: string;
  name: string;
  key_prefix: string;
  scope: ApiKeyScope;
  created_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  expires_at: string | null;
  expired: boolean;
}

export interface NewApiKey extends ApiKeyRecord {
  key: string;
}

export interface RegisterRequest {
  email: string;
  password: string;
  full_name: string;
  role?: string;
}

export interface Token {
  access_token: string;
  token_type: string;
}
