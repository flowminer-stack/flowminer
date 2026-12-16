import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Eye, EyeOff, ShieldCheck, UserPlus } from 'lucide-react';
import { useAuthStore } from '@/store';
import { auth as authApi, MFA_REQUIRED } from '@/api/client';
import type { RegistrationState } from '@/types';
import { returnPathFrom } from '@/utils/returnPath';
import { apiErrorMessage } from '@/utils/apiError';
import {
  apiErrorStatus,
  AuthField,
  AuthFooter,
  AuthNotice,
  AuthSplit,
  authLinkClass,
} from '@/components/Auth/AuthLayout';
import { Button, ButtonLink } from '@/components/ui';

export default function LoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const login = useAuthStore((s) => s.login);
  const loading = useAuthStore((s) => s.loading);
  const sessionExpired = useAuthStore((s) => s.sessionExpired);

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [needCode, setNeedCode] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [registration, setRegistration] = useState<RegistrationState | null>(null);

  useEffect(() => {
    authApi
      .registration()
      .then(setRegistration)
      .catch(() => setRegistration(null));
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);

    try {
      await login({ email, password, mfa_code: needCode ? code.trim() : undefined });
      // Back to the page the user was on when the session ended.
      navigate(returnPathFrom(location.state) ?? '/projects', { replace: true });
    } catch (err) {
      const status = apiErrorStatus(err);
      const detail = apiErrorMessage(err, '');
      if (status === 401 && detail === MFA_REQUIRED) {
        setNeedCode(true);
        return;
      }
      if (status === 401 && detail === 'Invalid MFA code') {
        setError("That code didn't work. Codes change every 30 seconds, and each one works once.");
        setCode('');
        return;
      }
      if (status === 429 || status === 403) {
        setError(detail || 'You can\'t sign in right now. Try again in a minute.');
        return;
      }
      if (status === 401) {
        setError('Incorrect email or password.');
        return;
      }
      setError(apiErrorMessage(err, 'Sign-in failed. Try again.'));
    }
  };

  const firstAdmin = registration?.needs_first_admin === true;

  return (
    <AuthSplit
      title="Sign in"
      subtitle="Use the email and password for your FlowMiner account."
      headline="See how your processes really run."
      intro="Load an event log and FlowMiner draws the process map, finds the slow steps and the rework, and checks it against the model you expect."
      points={[
        'Process maps, variants and conformance',
        'Bottlenecks, rework and cases at risk',
        'Your data stays on your own server',
      ]}
    >
      {firstAdmin && (
        <div className="mt-5 rounded-[10px] border border-line bg-tint px-3.5 py-3" role="status">
          <p className="flex items-center gap-2 text-[13px] font-semibold text-fg">
            <UserPlus size={14} aria-hidden />
            This install has no accounts yet
          </p>
          <p className="mt-1 text-[13px] text-fg-secondary">
            Create the first account. It becomes the admin, and you can invite your team from there.
          </p>
          <ButtonLink to="/register" variant="primary" size="md" className="mt-3 w-full">
            Create the admin account
          </ButtonLink>
        </div>
      )}

      {sessionExpired && !error && (
        <AuthNotice tone="info">Your session expired. Sign in again to pick up where you left off.</AuthNotice>
      )}

      {error && <AuthNotice tone="error">{error}</AuthNotice>}

      <form onSubmit={handleSubmit} className="mt-6 space-y-4">
        <AuthField
          id="email"
          label="Email address"
          type="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          required
          autoComplete="email"
          placeholder="you@company.com"
        />

        <AuthField
          id="password"
          label="Password"
          labelAside={
            <Link to="/forgot-password" state={{ email }} className="text-[12px] font-medium text-fg-muted hover:text-fg">
              Forgot password?
            </Link>
          }
          type={showPassword ? 'text' : 'password'}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          autoComplete="current-password"
          placeholder="Your password"
          trailing={
            <button
              type="button"
              onClick={() => setShowPassword(!showPassword)}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              aria-pressed={showPassword}
              className="text-fg-muted hover:text-fg"
            >
              {showPassword ? <EyeOff size={15} aria-hidden /> : <Eye size={15} aria-hidden />}
            </button>
          }
        />

        {needCode && (
          <AuthField
            id="mfa-code"
            label={
              <span className="flex items-center gap-1.5">
                <ShieldCheck size={13} aria-hidden />
                Authentication code
              </span>
            }
            help="Open your authenticator app and enter the code it shows for FlowMiner."
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/[^0-9]/g, '').slice(0, 6))}
            required
            autoFocus
            inputMode="numeric"
            autoComplete="one-time-code"
            placeholder="6-digit code"
            className="font-mono tracking-widest"
          />
        )}

        <Button
          type="submit"
          variant="primary"
          size="lg"
          className="w-full"
          disabled={loading || !email || !password || (needCode && code.length !== 6)}
        >
          {loading ? 'Signing in...' : 'Sign in'}
        </Button>
      </form>

      {registration && !firstAdmin && (
        <AuthFooter>
          {registration.registration_open ? (
            <>
              No account yet?{' '}
              <Link to="/register" className={authLinkClass}>
                Create one
              </Link>
            </>
          ) : (
            'Need an account? Ask an admin to invite you.'
          )}
        </AuthFooter>
      )}
    </AuthSplit>
  );
}
