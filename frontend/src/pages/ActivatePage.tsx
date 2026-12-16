import { useState, type FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { auth as authApi } from '@/api/client';
import { useAuthStore } from '@/store';
import { AuthCard, AuthField, AuthFooter, AuthNotice, authLinkClass } from '@/components/Auth/AuthLayout';
import { Button } from '@/components/ui';

// Set-password page for the emailed activation link
// (/activate?token=…). Used by the bootstrap-admin flow and any operator who
// creates a pending user. On success it signs the user straight in.
export default function ActivatePage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const navigate = useNavigate();
  const setToken = useAuthStore((s) => s.setToken);
  const validateToken = useAuthStore((s) => s.validateToken);

  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [mismatch, setMismatch] = useState(false);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setMismatch(false);
    if (password !== confirm) {
      setMismatch(true);
      return;
    }
    setLoading(true);
    try {
      const { access_token } = await authApi.activate(token, password);
      setToken(access_token);
      await validateToken();
      navigate('/projects');
    } catch (err: unknown) {
      const detail =
        (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ??
        'This activation link is invalid or has expired.';
      setError(typeof detail === 'string' ? detail : 'Activation failed.');
      setLoading(false);
    }
  };

  return (
    <AuthCard title="Set your password" subtitle="Choose a password to finish setting up your account. You're signed in straight after.">
      {!token && (
        <AuthNotice tone="error">This link is missing its token. Open the link from your email again.</AuthNotice>
      )}
      {error && <AuthNotice tone="error">{error}</AuthNotice>}

      <form onSubmit={handleSubmit} className="mt-6 space-y-4">
        <AuthField
          id="password"
          label="New password"
          help="At least 10 characters."
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          required
          autoComplete="new-password"
        />
        <AuthField
          id="confirm"
          label="Confirm password"
          error={mismatch ? "The two passwords don't match." : null}
          type="password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          required
          autoComplete="new-password"
          placeholder="Type it again"
        />
        <Button
          type="submit"
          variant="primary"
          size="lg"
          className="w-full"
          disabled={loading || !token || !password || !confirm}
        >
          {loading ? 'Activating...' : 'Activate account'}
        </Button>
      </form>

      <AuthFooter>
        Already activated?{' '}
        <Link to="/login" className={authLinkClass}>
          Sign in
        </Link>
      </AuthFooter>
    </AuthCard>
  );
}
