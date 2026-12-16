import { useState } from 'react';
import { User, Mail, Save, Key } from 'lucide-react';
import { auth as authApi } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';

export default function ProfileTab() {
  const user = useAuthStore((s) => s.user);
  const setUser = useAuthStore((s) => s.setUser);
  const addNotification = useUIStore((s) => s.addNotification);

  const [fullName, setFullName] = useState(user?.full_name ?? '');
  const [email, setEmail] = useState(user?.email ?? '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [saving, setSaving] = useState(false);

  const emailChanged = email.trim().toLowerCase() !== (user?.email ?? '').toLowerCase();

  const initials = user?.full_name
    ? user.full_name
        .split(' ')
        .map((n) => n[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : '??';

  const handleSaveProfile = async () => {
    if (!fullName.trim()) {
      addNotification({
        type: 'error',
        title: 'Validation error',
        message: 'Full name cannot be empty.',
      });
      return;
    }
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      addNotification({
        type: 'error',
        title: 'Validation error',
        message: 'Please enter a valid email address.',
      });
      return;
    }

    if (emailChanged && !currentPassword) {
      addNotification({
        type: 'error',
        title: 'Enter your current password',
        message: 'Changing your email needs your current password.',
      });
      return;
    }

    setSaving(true);
    try {
      const body: { full_name?: string; email?: string; current_password?: string } = {};
      if (fullName !== user?.full_name) body.full_name = fullName;
      if (emailChanged) {
        body.email = email.trim();
        body.current_password = currentPassword;
      }

      if (Object.keys(body).length === 0) {
        addNotification({
          type: 'info',
          title: 'No changes',
          message: 'Your profile is already up to date.',
        });
        return;
      }

      const updated = await authApi.updateMe(body);
      setUser(updated);
      setEmail(updated.email);
      setCurrentPassword('');
      addNotification({
        type: 'success',
        title: 'Profile updated',
        message: emailChanged
          ? `We sent a confirmation link to ${updated.email}.`
          : 'Your profile has been saved.',
      });
    } catch (error) {
      addNotification({
        type: 'error',
        title: 'Update failed',
        message: apiErrorMessage(error, 'Failed to update profile.'),
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="mt-6">
      <div className="card p-6">
        {/* Avatar */}
        <div className="flex items-center gap-4">
          <div className="flex h-16 w-16 items-center justify-center rounded-full bg-tint text-xl font-bold text-fg-secondary">
            {initials}
          </div>
          <div>
            <p className="text-[14px] font-semibold text-fg">
              {user?.full_name}
            </p>
            <p className="text-[12px] text-fg-muted">{user?.email}</p>
            <span className="badge badge-accent mt-1">
              {user?.role
                ? user.role.charAt(0).toUpperCase() + user.role.slice(1)
                : 'User'}
            </span>
          </div>
        </div>

        <div className="mt-8 space-y-5">
          <div>
            <label htmlFor="profile-full-name" className="block text-[12px] font-medium text-fg-muted">
              Full name
            </label>
            <div className="relative mt-1.5">
              <User
                size={16}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-fg-faint"
              />
              <input
                id="profile-full-name"
                type="text"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                className="input pl-9"
              />
            </div>
          </div>

          <div>
            <label htmlFor="profile-email" className="block text-[12px] font-medium text-fg-muted">
              Email address
            </label>
            <div className="relative mt-1.5">
              <Mail
                size={16}
                className="absolute left-3 top-1/2 -translate-y-1/2 text-fg-faint"
              />
              <input
                id="profile-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="input pl-9"
              />
            </div>
          </div>

          {emailChanged && (
            <div>
              <label htmlFor="profile-current-password" className="block text-[12px] font-medium text-fg-muted">
                Current password
              </label>
              <div className="relative mt-1.5">
                <Key
                  size={16}
                  className="absolute left-3 top-1/2 -translate-y-1/2 text-fg-faint"
                />
                <input
                  id="profile-current-password"
                  type="password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  autoComplete="current-password"
                  className="input pl-9"
                />
              </div>
              <p className="mt-1 text-[11px] text-fg-faint">
                Needed to change your email. We send a confirmation link to the new address.
              </p>
            </div>
          )}

          <div className="flex justify-end pt-2">
            <button
              onClick={handleSaveProfile}
              disabled={saving}
              className="btn-primary"
            >
              {saving ? (
                <div className="flex items-center gap-2">
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                  Saving...
                </div>
              ) : (
                <>
                  <Save size={16} />
                  Save changes
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
