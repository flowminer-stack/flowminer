import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Eye, EyeOff } from 'lucide-react';
import { auth } from '@/api/client';
import { useAuthStore } from '@/store';
import type { RegistrationState } from '@/types';
import { apiErrorMessage } from '@/utils/apiError';
import { AuthField, AuthFooter, AuthNotice, AuthSplit, authLinkClass } from '@/components/Auth/AuthLayout';
import { Button } from '@/components/ui';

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
  const [fieldErrors, setFieldErrors] = useState<{ password?: string; confirm?: string }>({});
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
    setFieldErrors({});

    if (password.length < 10) {
      setFieldErrors({ password: 'Use at least 10 characters.' });
      return;
    }

    if (password !== confirmPassword) {
      setFieldErrors({ confirm: "The two passwords don't match." });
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
    <AuthSplit
      title={firstAdmin ? 'Create the admin account' : 'Create your account'}
      subtitle={
        firstAdmin
          ? 'This is the first account on this install, so it becomes the admin.'
          : closed
            ? 'Accounts on this server are by invitation.'
            : 'It takes a minute. You can load your first event log straight after.'
      }
      headline="Find out where your process loses time."
      intro="Upload an event log from any system that records who did what and when. FlowMiner maps the process and points at the steps worth fixing."
      points={[
        'CSV, XES, Excel and OCEL event logs',
        'Process map and variants in seconds',
        'Bottleneck and root cause analysis',
      ]}
    >
      {closed && (
        <AuthNotice tone="info">
          Sign-up is closed on this server. Ask an admin to invite you. The invitation has a
          link that sets up your account.
        </AuthNotice>
      )}

      {error && <AuthNotice tone="error">{error}</AuthNotice>}

      {!closed && (
        <form onSubmit={handleSubmit} className="mt-6 space-y-4">
          <AuthField
            id="fullName"
            label="Full name"
            type="text"
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            required
            autoComplete="name"
            placeholder="Jane Smith"
          />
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
            help="At least 10 characters."
            error={fieldErrors.password}
            type={showPassword ? 'text' : 'password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            autoComplete="new-password"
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
          <AuthField
            id="confirmPassword"
            label="Confirm password"
            error={fieldErrors.confirm}
            type="password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            required
            autoComplete="new-password"
            placeholder="Type it again"
          />
          <Button
            type="submit"
            variant="primary"
            size="lg"
            className="w-full"
            disabled={loading || !fullName || !email || !password || !confirmPassword}
          >
            {loading ? 'Creating account...' : 'Create account'}
          </Button>
        </form>
      )}

      <AuthFooter>
        Already have an account?{' '}
        <Link to="/login" className={authLinkClass}>
          Sign in
        </Link>
      </AuthFooter>
    </AuthSplit>
  );
}
