import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Activity, Eye, EyeOff, AlertCircle, ShieldCheck, UserPlus } from 'lucide-react';
import { useAuthStore } from '@/store';
import { auth as authApi, MFA_REQUIRED } from '@/api/client';
import type { RegistrationState } from '@/types';
import { returnPathFrom } from '@/utils/returnPath';
import { apiErrorMessage } from '@/utils/apiError';
import { apiErrorStatus } from '@/components/Auth/AuthLayout';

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
    <div className="flex min-h-screen bg-surface-0">
      {/* Left panel */}
      <div className="hidden w-1/2 flex-col justify-between border-r border-line/60 p-12 lg:flex">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent">
            <Activity className="text-white" size={16} strokeWidth={2.5} />
          </div>
          <span className="text-[15px] font-bold tracking-tight text-fg">
            FlowMiner
          </span>
        </div>

        <div className="max-w-sm">
          <h1 className="text-[2rem] font-bold leading-tight tracking-tight text-fg">
            Discover, analyze, and optimize your business processes.
          </h1>
          <p className="mt-4 text-[14px] leading-relaxed text-fg-muted">
            Upload event logs, mine process models, identify bottlenecks, and
            gain actionable insights with our open-source process mining
            platform.
          </p>
        </div>

        <p className="text-[12px] text-fg-ghost">
          Open-source process mining platform.{' '}
          <span className="text-fg-faint">MIT licensed. Embed it, fork it, host it yourself.</span>
        </p>
      </div>

      {/* Right panel */}
      <div className="flex w-full items-center justify-center px-6 lg:w-1/2">
        <div className="w-full max-w-sm">
          {/* Mobile logo */}
          <div className="mb-8 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-8 w-8 items-center justify-center rounded-md bg-accent">
              <Activity className="text-surface-0" size={16} />
            </div>
            <span className="text-[15px] font-bold tracking-tight text-fg">
              FlowMiner
            </span>
          </div>

          <h2 className="text-xl font-bold tracking-tight text-fg">Sign in</h2>
          <p className="mt-1 text-[13px] text-fg-muted">
            Sign in to your FlowMiner account to continue.
          </p>

          {firstAdmin && (
            <div className="mt-5 rounded-xl border border-accent/30 bg-accent/5 px-3.5 py-3" role="status">
              <p className="flex items-center gap-2 text-[13px] font-semibold text-fg">
                <UserPlus size={14} className="text-accent" />
                This install has no accounts yet
              </p>
              <p className="mt-1 text-[12px] text-fg-secondary">
                Create the first account. It becomes the admin, and you can invite your team
                from there.
              </p>
              <Link to="/register" className="btn-primary mt-3 w-full py-2">
                Create the admin account
              </Link>
            </div>
          )}

          {sessionExpired && !error && (
            <div
              className="mt-5 flex items-center gap-2.5 rounded-xl border border-line bg-tint px-3.5 py-3"
              role="status"
            >
              <AlertCircle size={14} className="shrink-0 text-fg-muted" />
              <p className="text-[13px] text-fg-secondary">
                Your session expired. Sign in again to pick up where you left off.
              </p>
            </div>
          )}

          {error && (
            <div className="mt-5 flex items-center gap-2.5 rounded-xl border border-danger/20 bg-danger/5 px-3.5 py-3">
              <AlertCircle size={14} className="shrink-0 text-danger" />
              <p className="text-[13px] text-danger">{error}</p>
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-7 space-y-4">
            <div>
              <label
                htmlFor="email"
                className="block text-[12px] font-medium text-fg-muted"
              >
                Email address
              </label>
              <input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                autoComplete="email"
                placeholder="you@company.com"
                className="input mt-1.5"
              />
            </div>

            <div>
              <div className="flex items-center justify-between">
                <label
                  htmlFor="password"
                  className="block text-[12px] font-medium text-fg-muted"
                >
                  Password
                </label>
                <Link
                  to="/forgot-password"
                  state={{ email }}
                  className="text-[12px] font-medium text-accent hover:text-accent-hover"
                >
                  Forgot password?
                </Link>
              </div>
              <div className="relative mt-1.5">
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  autoComplete="current-password"
                  placeholder="Enter your password"
                  className="input pr-10"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-fg-faint hover:text-fg-muted"
                >
                  {showPassword ? <EyeOff size={15} aria-hidden /> : <Eye size={15} aria-hidden />}
                </button>
              </div>
            </div>

            {needCode && (
              <div>
                <label htmlFor="mfa-code" className="flex items-center gap-1.5 text-[12px] font-medium text-fg-muted">
                  <ShieldCheck size={13} />
                  Authentication code
                </label>
                <input
                  id="mfa-code"
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/[^0-9]/g, '').slice(0, 6))}
                  required
                  autoFocus
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  placeholder="6-digit code"
                  className="input mt-1.5 font-mono tracking-widest"
                />
                <p className="mt-1.5 text-[11px] text-fg-faint">
                  Open your authenticator app and enter the code it shows for FlowMiner.
                </p>
              </div>
            )}

            <button
              type="submit"
              disabled={loading || !email || !password || (needCode && code.length !== 6)}
              className="btn-primary w-full py-2.5"
            >
              {loading ? (
                <div className="flex items-center gap-2">
                  <div className="h-3.5 w-3.5 animate-spin rounded-full border-[1.5px] border-surface-0/30 border-t-surface-0" />
                  Signing in...
                </div>
              ) : (
                'Sign in'
              )}
            </button>
          </form>

          {registration && !firstAdmin && (
            <p className="mt-7 text-center text-[12px] text-fg-muted">
              {registration.registration_open ? (
                <>
                  Don&apos;t have an account?{' '}
                  <Link to="/register" className="font-medium text-accent hover:text-accent-hover">
                    Create one
                  </Link>
                </>
              ) : (
                'Need an account? Ask an admin to invite you.'
              )}
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
