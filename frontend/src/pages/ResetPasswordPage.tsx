import { useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { auth as authApi } from '@/api/client';
import { AuthCard, AuthNotice } from '@/components/Auth/AuthLayout';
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

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError("Passwords don't match.");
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
          Your new password is set. Other devices that were signed in to this account have been
          signed out.
        </AuthNotice>
        <Link to="/login" className="btn-primary mt-6 w-full py-2.5">
          Sign in
        </Link>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Choose a new password" subtitle="Use at least 10 characters. Mix letters, numbers and symbols.">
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

      <form onSubmit={handleSubmit} className="mt-7 space-y-4">
        <div>
          <label htmlFor="password" className="block text-[12px] font-medium text-fg-muted">
            New password
          </label>
          <input
            id="password"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            autoComplete="new-password"
            placeholder="At least 10 characters"
            className="input mt-1.5"
          />
        </div>
        <div>
          <label htmlFor="confirm" className="block text-[12px] font-medium text-fg-muted">
            Confirm password
          </label>
          <input
            id="confirm"
            type="password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            required
            autoComplete="new-password"
            placeholder="Repeat the new password"
            className="input mt-1.5"
          />
        </div>
        <button
          type="submit"
          disabled={loading || !token || !password || !confirm}
          className="btn-primary w-full py-2.5"
        >
          {loading ? 'Saving...' : 'Set new password'}
        </button>
      </form>

      <p className="mt-7 text-center text-[12px] text-fg-muted">
        <Link to="/login" className="font-medium text-accent hover:text-accent-hover">
          Back to sign in
        </Link>
      </p>
    </AuthCard>
  );
}
