import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Activity, Eye, EyeOff, AlertCircle, Lock } from 'lucide-react';
import { auth } from '@/api/client';
import { useAuthStore } from '@/store';
import type { RegistrationState } from '@/types';
import { apiErrorMessage } from '@/utils/apiError';

export default function RegisterPage() {
  const navigate = useNavigate();
  const login = useAuthStore((s) => s.login);

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [registration, setRegistration] = useState<RegistrationState | null>(null);

  useEffect(() => {
    auth
      .registration()
      .then(setRegistration)
      .catch(() => setRegistration(null));
  }, []);

  const firstAdmin = registration?.needs_first_admin === true;
  const closed = registration !== null && !registration.registration_open;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);

    if (password !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    if (password.length < 10) {
      setError('Password must be at least 10 characters.');
      return;
    }

    setLoading(true);
    try {
      await auth.register({ email, password, full_name: fullName });
      await login({ email, password });
      navigate('/projects');
    } catch (err) {
      setError(apiErrorMessage(err, 'Registration failed. Try again.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen bg-surface-0">
      {/* Left panel */}
      <div className="hidden w-1/2 flex-col justify-between border-r border-line/60 p-12 lg:flex">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-accent">
            <Activity className="text-surface-0" size={16} />
          </div>
          <span className="text-[15px] font-bold tracking-tight text-fg">
            FlowMiner
          </span>
        </div>

        <div className="max-w-sm">
          <h1 className="text-3xl font-bold leading-tight tracking-tight text-fg">
            Start mining your processes today.
          </h1>
          <p className="mt-4 text-[15px] leading-relaxed text-fg-muted">
            Create a free account and begin discovering insights hidden in your
            event data.
          </p>

          <div className="mt-8 space-y-3">
            {[
              'Upload CSV, XES, or Excel event logs',
              'Automatic process model discovery',
              'Bottleneck and root cause analysis',
              'Custom dashboards and alerts',
            ].map((feature) => (
              <div key={feature} className="flex items-center gap-2.5">
                <div className="h-1 w-1 shrink-0 rounded-full bg-accent" />
                <span className="text-[13px] text-fg-muted">{feature}</span>
              </div>
            ))}
          </div>
        </div>

        <p className="text-[12px] text-fg-ghost">
          Open-source process mining for everyone.{' '}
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

          <h2 className="text-xl font-bold tracking-tight text-fg">
            {firstAdmin ? 'Create the admin account' : 'Create your account'}
          </h2>
          <p className="mt-1 text-[13px] text-fg-muted">
            {firstAdmin
              ? 'This is the first account on this install, so it becomes the admin.'
              : 'Get started with FlowMiner in a minute.'}
          </p>

          {closed && (
            <div className="mt-5 flex items-start gap-2.5 rounded-xl border border-line bg-tint px-3.5 py-3" role="status">
              <Lock size={14} className="mt-0.5 shrink-0 text-fg-muted" />
              <p className="text-[13px] text-fg-secondary">
                Registration is closed on this server. Ask an admin to invite you. The
                invitation has a link that sets up your account.
              </p>
            </div>
          )}

          {error && (
            <div className="mt-5 flex items-center gap-2 rounded-lg border border-danger/20 bg-danger/5 px-3 py-2.5">
              <AlertCircle size={14} className="shrink-0 text-danger" />
              <p className="text-[12px] text-danger">{error}</p>
            </div>
          )}

          {!closed && (
          <form onSubmit={handleSubmit} className="mt-7 space-y-4">
            <div>
              <label htmlFor="fullName" className="block text-[12px] font-medium text-fg-muted">
                Full name
              </label>
              <input
                id="fullName"
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                required
                autoComplete="name"
                placeholder="Jane Smith"
                className="input mt-1.5"
              />
            </div>

            <div>
              <label htmlFor="email" className="block text-[12px] font-medium text-fg-muted">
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
              <label htmlFor="password" className="block text-[12px] font-medium text-fg-muted">
                Password
              </label>
              <div className="relative mt-1.5">
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  autoComplete="new-password"
                  placeholder="At least 10 characters"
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

            <div>
              <label htmlFor="confirmPassword" className="block text-[12px] font-medium text-fg-muted">
                Confirm password
              </label>
              <input
                id="confirmPassword"
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                required
                autoComplete="new-password"
                placeholder="Repeat your password"
                className="input mt-1.5"
              />
            </div>

            <button
              type="submit"
              disabled={loading || !fullName || !email || !password || !confirmPassword}
              className="btn-primary w-full py-2.5"
            >
              {loading ? (
                <div className="flex items-center gap-2">
                  <div className="h-3.5 w-3.5 animate-spin rounded-full border-[1.5px] border-surface-0/30 border-t-surface-0" />
                  Creating account...
                </div>
              ) : (
                'Create account'
              )}
            </button>
          </form>
          )}

          <p className="mt-7 text-center text-[12px] text-fg-muted">
            Already have an account?{' '}
            <Link
              to="/login"
              className="font-medium text-accent hover:text-accent-hover"
            >
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </div>
  );
}
