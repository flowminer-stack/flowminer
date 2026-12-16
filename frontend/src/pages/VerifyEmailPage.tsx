import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { auth as authApi } from '@/api/client';
import { AuthCard, AuthNotice } from '@/components/Auth/AuthLayout';
import { apiErrorMessage } from '@/utils/apiError';
import { useAuthStore } from '@/store';
import { ButtonLink } from '@/components/ui';

// /verify-email?token=... from the email sent after an address change.
export default function VerifyEmailPage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const [state, setState] = useState<'working' | 'done' | 'failed'>(token ? 'working' : 'failed');
  const [error, setError] = useState<string>('This link is missing its token.');
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    authApi
      .verifyEmail(token)
      .then(() => setState('done'))
      .catch((err) => {
        setError(apiErrorMessage(err, 'This link is invalid or has expired.'));
        setState('failed');
      });
  }, [token]);

  return (
    <AuthCard title="Confirm your email address">
      {state === 'working' && <AuthNotice tone="info">Checking the link...</AuthNotice>}
      {state === 'done' && <AuthNotice tone="success">Your email address is confirmed.</AuthNotice>}
      {state === 'failed' && <AuthNotice tone="error">{error}</AuthNotice>}
      <ButtonLink to={isAuthenticated ? '/settings' : '/login'} variant="primary" size="lg" className="mt-6 w-full">
        {isAuthenticated ? 'Back to settings' : 'Sign in'}
      </ButtonLink>
    </AuthCard>
  );
}
