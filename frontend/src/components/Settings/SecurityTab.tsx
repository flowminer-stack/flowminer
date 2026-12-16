import { useState } from 'react';
import axios from 'axios';
import { Eye, EyeOff } from 'lucide-react';
import { auth as authApi } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import { Button, Card, CardBody, CardHeader } from '@/components/ui';
import MfaCard from './MfaCard';
import ApiKeysCard from './ApiKeysCard';
import { CardActions, Field, useSelfServiceLock } from './fields';

type Errors = { current?: string; next?: string; confirm?: string };

export default function SecurityTab() {
  const setToken = useAuthStore((s) => s.setToken);
  const addNotification = useUIStore((s) => s.addNotification);
  const lock = useSelfServiceLock();

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPasswords, setShowPasswords] = useState(false);
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<Errors>({});

  const handleChangePassword = async () => {
    const next: Errors = {};
    if (!currentPassword) next.current = 'Enter your current password.';
    if (newPassword.length < 10) next.next = 'Use at least 10 characters.';
    else if (currentPassword && currentPassword === newPassword) next.next = 'Pick a password you are not using now.';
    if (newPassword !== confirmPassword) next.confirm = "The two passwords don't match.";
    setErrors(next);
    if (Object.keys(next).length) return;

    setSaving(true);
    try {
      // The change signs out every other session, this tab's token too, so
      // keep going with the fresh token the server returns.
      const { access_token } = await authApi.changePassword(currentPassword, newPassword);
      setToken(access_token);
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      addNotification({
        type: 'success',
        title: 'Password changed',
        message: 'We signed you out on your other devices.',
      });
    } catch (error) {
      let message = "Couldn't change the password.";
      if (axios.isAxiosError(error)) {
        const detail = error.response?.data?.detail;
        if (typeof detail === 'string') message = detail;
      }
      setErrors({ current: message });
    } finally {
      setSaving(false);
    }
  };

  const type = showPasswords ? 'text' : 'password';

  return (
    <div className="flex flex-col gap-6">
      <Card aria-labelledby="password-h">
        <CardHeader
          id="password-h"
          title="Password"
          subtitle="Changing it signs you out on every other device."
          action={
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowPasswords((v) => !v)}
              aria-pressed={showPasswords}
              icon={showPasswords ? <EyeOff size={14} /> : <Eye size={14} />}
            >
              {showPasswords ? 'Hide' : 'Show'}
            </Button>
          }
        />
        <CardBody className="grid gap-4 sm:grid-cols-2">
          <Field id="pw-current" label="Current password" error={errors.current} className="sm:col-span-2 sm:max-w-[calc(50%-8px)]">
            <input
              type={type}
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              autoComplete="current-password"
              disabled={!!lock}
              className="input disabled:opacity-60"
            />
          </Field>
          <Field id="pw-new" label="New password" help="At least 10 characters." error={errors.next}>
            <input
              type={type}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              autoComplete="new-password"
              disabled={!!lock}
              className="input disabled:opacity-60"
            />
          </Field>
          <Field id="pw-confirm" label="Confirm new password" error={errors.confirm}>
            <input
              type={type}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              autoComplete="new-password"
              disabled={!!lock}
              className="input disabled:opacity-60"
            />
          </Field>
        </CardBody>
        <CardActions note={lock ?? undefined}>
          <Button
            variant="primary"
            onClick={handleChangePassword}
            disabled={!!lock || saving || !currentPassword || !newPassword || !confirmPassword}
            title={lock ?? undefined}
          >
            {saving ? 'Changing...' : 'Change password'}
          </Button>
        </CardActions>
      </Card>

      <MfaCard />

      <ApiKeysCard />
    </div>
  );
}
