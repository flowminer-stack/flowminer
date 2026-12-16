import { useEffect, useState, type FormEvent } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { auth as authApi } from '@/api/client';
import { AuthCard, AuthField, AuthFooter, AuthNotice, authLinkClass } from '@/components/Auth/AuthLayout';
import { Button } from '@/components/ui';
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
      subtitle="Enter the email address on your account. We'll send a link to set a new password."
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
        <Button type="submit" variant="primary" size="lg" className="w-full" disabled={loading || !email.trim()}>
          {loading ? 'Sending...' : sent ? 'Send another link' : 'Send reset link'}
        </Button>
      </form>

      <AuthFooter>
        Remembered it?{' '}
        <Link to="/login" className={authLinkClass}>
          Back to sign in
        </Link>
      </AuthFooter>
    </AuthCard>
  );
}
