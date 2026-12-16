import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { auth as authApi } from '@/api/client';
import { AuthCard, AuthNotice } from '@/components/Auth/AuthLayout';
import { apiErrorMessage } from '@/utils/apiError';

// "Forgot password?" from the sign-in page. The server emails a single-use
// link to /reset-password when it can send mail. Without mail, an admin
// makes the link from Admin > Users instead.
export default function ForgotPasswordPage() {
  const location = useLocation();
  const initialEmail = (location.state as { email?: string } | null)?.email ?? '';
  const [email, setEmail] = useState(initialEmail);
  const [sent, setSent] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [emailEnabled, setEmailEnabled] = useState<boolean | null>(null);

  useEffect(() => {
    authApi
      .registration()
      .then((r) => setEmailEnabled(r.email_enabled))
      .catch(() => setEmailEnabled(null));
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await authApi.forgotPassword(email.trim());
      setSent(true);
    } catch (err) {
      setError(apiErrorMessage(err, 'Could not send the reset link. Try again.'));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthCard
      title="Reset your password"
      subtitle="Enter your account's email address and we'll send you a link to set a new password."
    >
      {emailEnabled === false && (
        <AuthNotice tone="info">
          This server isn't set up to send email. Ask an admin for a reset link. They can make
          one from Admin, Users.
        </AuthNotice>
      )}
      {sent && (
        <AuthNotice tone="success">
          If an account exists for {email.trim()}, a reset link is on its way. It works once,
          for one hour. Check your spam folder if it doesn't arrive.
        </AuthNotice>
      )}
      {error && <AuthNotice tone="error">{error}</AuthNotice>}

      <form onSubmit={handleSubmit} className="mt-7 space-y-4">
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
        <button type="submit" disabled={loading || !email.trim()} className="btn-primary w-full py-2.5">
          {loading ? 'Sending...' : sent ? 'Send another link' : 'Send reset link'}
        </button>
      </form>

      <p className="mt-7 text-center text-[12px] text-fg-muted">
        Remembered it?{' '}
        <Link to="/login" className="font-medium text-accent hover:text-accent-hover">
          Back to sign in
        </Link>
      </p>
    </AuthCard>
  );
}
