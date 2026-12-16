import { useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { auth as authApi } from '@/api/client';
import { AuthCard, AuthField, AuthFooter, AuthNotice, authLinkClass } from '@/components/Auth/AuthLayout';
import { Button, ButtonLink } from '@/components/ui';
import { apiErrorMessage } from '@/utils/apiError';

// /reset-password?token=... from the reset email, or from a link an admin
// made. Setting the password signs the account out everywhere else.
export default function ResetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [done, setDone] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mismatch, setMismatch] = useState(false);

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
      await authApi.resetPassword(token, password);
      setDone(true);
    } catch (err) {
      setError(apiErrorMessage(err, 'This reset link is invalid or has expired.'));
    } finally {
      setLoading(false);
    }
  };

  if (done) {
    return (
      <AuthCard title="Password changed">
        <AuthNotice tone="success">
          Your new password is set. We signed this account out on every other device.
        </AuthNotice>
        <ButtonLink to="/login" variant="primary" size="lg" className="mt-6 w-full">
          Sign in
        </ButtonLink>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Choose a new password" subtitle="Setting it signs this account out on every other device.">
      {!token && (
        <AuthNotice tone="error">
          This link is missing its token. Open the link from your email again, or ask for a new one.
        </AuthNotice>
      )}
      {error && (
        <AuthNotice tone="error">
          {error}{' '}
          <Link to="/forgot-password" className="font-medium underline">
            Get a new link
          </Link>
        </AuthNotice>
      )}

      <form onSubmit={handleSubmit} className="mt-6 space-y-4">
        <AuthField
          id="password"
          label="New password"
          help="At least 10 characters. A mix of letters, numbers and symbols is harder to guess."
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
          {loading ? 'Saving...' : 'Set new password'}
        </Button>
      </form>

      <AuthFooter>
        <Link to="/login" className={authLinkClass}>
          Back to sign in
        </Link>
      </AuthFooter>
    </AuthCard>
  );
}
