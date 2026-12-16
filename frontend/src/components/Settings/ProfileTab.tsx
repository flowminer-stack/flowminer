import { useState } from 'react';
import { auth as authApi } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import { Button, Card, CardBody, CardHeader, Pill } from '@/components/ui';
import { CardActions, Field, FactRow, useSelfServiceLock } from './fields';

export default function ProfileTab() {
  const user = useAuthStore((s) => s.user);
  const setUser = useAuthStore((s) => s.setUser);
  const addNotification = useUIStore((s) => s.addNotification);
  const lock = useSelfServiceLock();

  const [fullName, setFullName] = useState(user?.full_name ?? '');
  const [email, setEmail] = useState(user?.email ?? '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [errors, setErrors] = useState<{ name?: string; email?: string; password?: string }>({});

  const emailChanged = email.trim().toLowerCase() !== (user?.email ?? '').toLowerCase();
  const dirty = fullName !== (user?.full_name ?? '') || emailChanged;

  const initials = user?.full_name
    ? user.full_name
        .split(' ')
        .map((n) => n[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : '??';

  const handleSaveProfile = async () => {
    const next: typeof errors = {};
    if (!fullName.trim()) next.name = 'Enter your name.';
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) next.email = 'Enter a valid email address.';
    if (emailChanged && !currentPassword) next.password = 'Changing your email needs your current password.';
    setErrors(next);
    if (Object.keys(next).length) return;

    setSaving(true);
    try {
      const body: { full_name?: string; email?: string; current_password?: string } = {};
      if (fullName !== user?.full_name) body.full_name = fullName;
      if (emailChanged) {
        body.email = email.trim();
        body.current_password = currentPassword;
      }
      if (Object.keys(body).length === 0) return;

      const updated = await authApi.updateMe(body);
      setUser(updated);
      setEmail(updated.email);
      setCurrentPassword('');
      addNotification({
        type: 'success',
        title: 'Profile saved',
        message: emailChanged ? `We sent a confirmation link to ${updated.email}.` : undefined,
      });
    } catch (error) {
      addNotification({
        type: 'error',
        title: "Couldn't save your profile",
        message: apiErrorMessage(error, 'Try again in a moment.'),
      });
    } finally {
      setSaving(false);
    }
  };

  const role = user?.role ? user.role.charAt(0).toUpperCase() + user.role.slice(1) : 'User';

  return (
    <div className="flex flex-col gap-6">
      <Card aria-labelledby="profile-h">
        <CardHeader id="profile-h" title="Profile" subtitle="Your name and email show on comments, tasks and the audit log." />
        <CardBody className="flex flex-col gap-5">
          <div className="flex items-center gap-3.5">
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-ink text-[15px] font-semibold text-ink-fg">
              {initials}
            </div>
            <div className="min-w-0">
              <p className="truncate text-[15px] font-semibold text-fg">{user?.full_name}</p>
              <p className="truncate text-[13px] text-fg-muted">{user?.email}</p>
            </div>
            <Pill className="ml-auto">{role}</Pill>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field id="profile-full-name" label="Full name" error={errors.name}>
              <input
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                autoComplete="name"
                disabled={!!lock}
                className="input disabled:opacity-60"
              />
            </Field>
            <Field
              id="profile-email"
              label="Email address"
              help={emailChanged ? 'We send a confirmation link to the new address.' : undefined}
              error={errors.email}
            >
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                autoComplete="email"
                disabled={!!lock}
                className="input disabled:opacity-60"
              />
            </Field>
          </div>

          {emailChanged && (
            <Field
              id="profile-current-password"
              label="Current password"
              help="Needed to change your email."
              error={errors.password}
              className="sm:max-w-[calc(50%-8px)]"
            >
              <input
                type="password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                autoComplete="current-password"
                className="input"
              />
            </Field>
          )}
        </CardBody>
        <CardActions note={lock ?? undefined}>
          <Button
            variant="primary"
            onClick={handleSaveProfile}
            disabled={!!lock || saving || !dirty}
            title={lock ?? undefined}
          >
            {saving ? 'Saving...' : 'Save changes'}
          </Button>
        </CardActions>
      </Card>

      <Card aria-labelledby="account-h" id="account-info">
        <CardHeader id="account-h" title="Account" />
        <CardBody className="py-1.5">
          <dl className="m-0 divide-y divide-line-divider">
            <FactRow label="Role">{role}</FactRow>
            <FactRow label="Status">
              <Pill tone={user?.is_active ? 'success' : 'neutral'} dot>
                {user?.is_active ? 'Active' : 'Inactive'}
              </Pill>
            </FactRow>
            <FactRow label="Member since">
              {user?.created_at
                ? new Date(user.created_at).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' })
                : '-'}
            </FactRow>
            <FactRow label="Account id">
              <span className="break-all font-mono text-[12px] text-fg-secondary">{user?.id ?? '-'}</span>
            </FactRow>
          </dl>
        </CardBody>
      </Card>
    </div>
  );
}
