import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { Users, ShieldCheck, ArrowLeft, UserPlus, Link2, KeyRound, X, UsersRound } from 'lucide-react';
import clsx from 'clsx';
import { admin as adminApi, absoluteAppLink, auth as authApi, teams as teamsApi } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import type { InviteResult, RegistrationState, Team, User } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import CopyField from '@/components/common/CopyField';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { apiErrorMessage } from '@/utils/apiError';

const ROLES = ['admin', 'analyst', 'viewer'] as const;
type Role = (typeof ROLES)[number];

const roleColors: Record<Role, string> = {
  admin: 'bg-danger/10 text-danger border border-danger/20',
  analyst: 'bg-accent/10 text-accent border border-accent/20',
  viewer: 'bg-surface-3 text-fg-muted border border-line',
};

const ROLE_HELP: Record<Role, string> = {
  admin: 'Everything, including users, teams and server settings',
  analyst: 'Creates projects, uploads logs and edits dashboards',
  viewer: 'Opens the projects shared with them, changes nothing',
};

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** What the link dialog shows after an invitation or a reset link. */
interface LinkNotice {
  title: string;
  body: string;
  link: string;
}

function RegistrationCard({ state, onChange }: { state: RegistrationState; onChange: (s: RegistrationState) => void }) {
  const addNotification = useUIStore((s) => s.addNotification);
  const [saving, setSaving] = useState(false);

  const save = async (patch: Partial<Pick<RegistrationState, 'registration_open' | 'default_role'>>) => {
    setSaving(true);
    try {
      onChange(await authApi.updateRegistration(patch));
    } catch (err) {
      addNotification({ type: 'error', title: 'Could not change registration', message: apiErrorMessage(err, '') });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="card mt-5 flex flex-wrap items-center justify-between gap-4 p-4">
      <div className="max-w-xl">
        <p className="text-[13px] font-semibold text-fg">Self-registration</p>
        <p className="mt-0.5 text-[12px] text-fg-muted">
          {state.registration_open
            ? 'Open. Anyone who can reach this server can create an account on the register page.'
            : 'Closed. People join when you invite them.'}
          {state.locked_by_env && ' The server setting ALLOW_REGISTRATION decides this, so it can only be changed there.'}
        </p>
      </div>
      <div className="flex items-center gap-3">
        <label className="flex items-center gap-2 text-[12px] text-fg-secondary">
          New accounts get
          <select
            value={state.default_role}
            disabled={saving}
            onChange={(e) => save({ default_role: e.target.value as RegistrationState['default_role'] })}
            className="input w-auto py-1 text-[12px]"
            aria-label="Role for self-registered accounts"
          >
            <option value="viewer">Viewer</option>
            <option value="analyst">Analyst</option>
          </select>
        </label>
        <button
          onClick={() => save({ registration_open: !state.registration_open })}
          disabled={saving || state.locked_by_env}
          className={state.registration_open ? 'btn-secondary' : 'btn-primary'}
        >
          {state.registration_open ? 'Close registration' : 'Open registration'}
        </button>
      </div>
    </div>
  );
}

function InviteForm({
  teams,
  onInvited,
  onCancel,
}: {
  teams: Team[];
  onInvited: (result: InviteResult) => void;
  onCancel: () => void;
}) {
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [role, setRole] = useState<Role>('analyst');
  const [teamId, setTeamId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      onInvited(await adminApi.invite({ email: email.trim(), full_name: fullName.trim(), role, team_id: teamId || null }));
    } catch (err) {
      setError(apiErrorMessage(err, 'Could not invite this person.'));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      {error && <p className="text-[12px] text-danger" role="alert">{error}</p>}
      <div>
        <label htmlFor="invite-email" className="block text-[12px] font-medium text-fg-muted">Email address</label>
        <input id="invite-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
          placeholder="colleague@company.com" className="input mt-1.5" />
      </div>
      <div>
        <label htmlFor="invite-name" className="block text-[12px] font-medium text-fg-muted">Name (optional)</label>
        <input id="invite-name" value={fullName} onChange={(e) => setFullName(e.target.value)}
          placeholder="They can change it later" className="input mt-1.5" />
      </div>
      <div>
        <label htmlFor="invite-role" className="block text-[12px] font-medium text-fg-muted">Role</label>
        <select id="invite-role" value={role} onChange={(e) => setRole(e.target.value as Role)} className="input mt-1.5">
          {ROLES.map((r) => <option key={r} value={r}>{capitalize(r)}</option>)}
        </select>
        <p className="mt-1 text-[11px] text-fg-faint">{ROLE_HELP[role]}</p>
      </div>
      <div>
        <label htmlFor="invite-team" className="block text-[12px] font-medium text-fg-muted">Team</label>
        <select id="invite-team" value={teamId} onChange={(e) => setTeamId(e.target.value)} className="input mt-1.5">
          <option value="">No team</option>
          {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
        <p className="mt-1 text-[11px] text-fg-faint">Team members can open every project shared with the team.</p>
      </div>
      <div className="flex justify-end gap-2 pt-1">
        <button type="button" onClick={onCancel} className="btn-ghost">Cancel</button>
        <button type="submit" disabled={busy || !email.trim()} className="btn-primary">
          {busy ? 'Inviting...' : 'Send invitation'}
        </button>
      </div>
    </form>
  );
}

export default function UserManagementPage() {
  const navigate = useNavigate();
  const currentUser = useAuthStore((s) => s.user);
  const addNotification = useUIStore((s) => s.addNotification);

  const [users, setUsers] = useState<User[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [registration, setRegistration] = useState<RegistrationState | null>(null);
  const [loading, setLoading] = useState(true);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [inviting, setInviting] = useState(false);
  const [notice, setNotice] = useState<LinkNotice | null>(null);

  // Guard: redirect non-admins
  useEffect(() => {
    if (currentUser && currentUser.role !== 'admin') {
      navigate('/projects');
    }
  }, [currentUser, navigate]);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      adminApi.listUsers().then(setUsers),
      teamsApi.list().then(setTeams).catch(() => setTeams([])),
      authApi.registration().then(setRegistration).catch(() => setRegistration(null)),
    ])
      .catch(() => addNotification({ type: 'error', title: 'Failed to load users' }))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const teamName = useMemo(() => new Map(teams.map((t) => [t.id, t.name])), [teams]);

  const replaceUser = (updated: User) =>
    setUsers((prev) => prev.map((u) => (u.id === updated.id ? updated : u)));

  const run = async (user: User, action: () => Promise<void>, failure: string) => {
    setUpdatingId(user.id);
    try {
      await action();
    } catch (err) {
      addNotification({ type: 'error', title: failure, message: apiErrorMessage(err, '') });
    } finally {
      setUpdatingId(null);
    }
  };

  const handleRoleChange = (user: User, role: string) =>
    run(user, async () => {
      replaceUser(await adminApi.updateRole(user.id, role));
      addNotification({ type: 'success', title: `${user.full_name} is now ${capitalize(role)}` });
    }, 'Could not change the role');

  const handleStatusToggle = (user: User) =>
    run(user, async () => {
      const updated = await adminApi.updateStatus(user.id, !user.is_active);
      replaceUser(updated);
      addNotification({
        type: 'success',
        title: updated.is_active ? `${user.full_name} can sign in again` : `${user.full_name} is deactivated`,
        message: updated.is_active ? undefined : 'Their sessions and API keys stop working.',
      });
    }, 'Could not change the status');

  const inviteNotice = (result: InviteResult, renewed: boolean): LinkNotice => ({
    title: renewed ? 'New invitation link' : 'Invitation created',
    body: result.email_sent
      ? `We emailed the link to ${result.user.email}. You can also send it yourself. It works once, for 7 days.`
      : `This server can't send email, so send this link to ${result.user.email} yourself. It works once, for 7 days.${renewed ? ' The previous link no longer works.' : ''}`,
    link: absoluteAppLink(result.invite_url),
  });

  const handleInvited = (result: InviteResult) => {
    setInviting(false);
    setUsers((prev) => [result.user, ...prev]);
    setNotice(inviteNotice(result, false));
  };

  const handleRenew = (user: User) =>
    run(user, async () => {
      const result = await adminApi.renewInvite(user.id);
      replaceUser(result.user);
      setNotice(inviteNotice(result, true));
    }, 'Could not make a new link');

  const handleResetLink = (user: User) =>
    run(user, async () => {
      const r = await adminApi.resetLink(user.id);
      setNotice({
        title: `Password reset link for ${user.full_name}`,
        body: `Send this link to ${user.email}. It works once, for ${r.expires_in_hours} hours, and signs them out of their other devices.`,
        link: absoluteAppLink(r.reset_url),
      });
    }, 'Could not make a reset link');

  const handleCancelInvite = async (user: User) => {
    const ok = await confirmDialog({
      title: `Cancel the invitation for ${user.email}?`,
      message: 'The link stops working and the account is removed.',
      confirmLabel: 'Cancel invitation',
      danger: true,
    });
    if (!ok) return;
    await run(user, async () => {
      await adminApi.deleteUserPermanently(user.id);
      setUsers((prev) => prev.filter((u) => u.id !== user.id));
      addNotification({ type: 'success', title: 'Invitation cancelled' });
    }, 'Could not cancel the invitation');
  };

  if (loading) {
    return <LoadingSpinner size="lg" text="Loading users..." fullPage />;
  }

  const pendingCount = users.filter((u) => u.invite_pending).length;

  return (
    <div>
      <button
        onClick={() => navigate('/settings')}
        className="btn-ghost mb-4 -ml-3"
      >
        <ArrowLeft size={16} />
        Back to Settings
      </button>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 text-lg font-bold tracking-tight text-fg">
            <Users size={20} />
            Users
          </h1>
          <p className="mt-0.5 text-[12px] text-fg-muted">
            {users.length} user{users.length !== 1 ? 's' : ''} on this server
            {pendingCount > 0 && `, ${pendingCount} invited and not signed up yet`}
          </p>
        </div>
        <div className="flex gap-2">
          <button onClick={() => navigate('/admin/teams')} className="btn-secondary">
            <UsersRound size={14} />
            Teams
          </button>
          <button onClick={() => setInviting(true)} className="btn-primary">
            <UserPlus size={14} />
            Invite user
          </button>
        </div>
      </div>

      {registration && <RegistrationCard state={registration} onChange={setRegistration} />}

      <div className="mt-5 overflow-x-auto rounded-lg border border-line">
        <table className="w-full">
          <thead>
            <tr className="border-b border-line bg-surface-2">
              {['Name', 'Email', 'Team', 'Role', 'Status'].map((h) => (
                <th key={h} className="px-4 py-2.5 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-faint">
                  {h}
                </th>
              ))}
              <th className="px-4 py-2.5 text-right text-[11px] font-semibold uppercase tracking-wider text-fg-faint">
                Actions
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line/60">
            {users.map((user) => {
              const isCurrentUser = user.id === currentUser?.id;
              const busy = updatingId === user.id;
              const pending = user.invite_pending === true;

              return (
                <tr key={user.id} className={clsx('transition-colors hover:bg-tint/50', busy && 'opacity-60')}>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2.5">
                      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-tint text-[10px] font-bold text-fg-secondary">
                        {user.full_name
                          .split(' ')
                          .map((n) => n[0])
                          .join('')
                          .toUpperCase()
                          .slice(0, 2)}
                      </div>
                      <p className="text-[12px] font-medium text-fg">
                        {user.full_name}
                        {isCurrentUser && <span className="ml-1.5 text-[10px] text-fg-faint">(you)</span>}
                        {user.mfa_enabled && (
                          <ShieldCheck size={12} className="ml-1.5 inline text-success" aria-label="Two-step sign-in on" />
                        )}
                      </p>
                    </div>
                  </td>

                  <td className="px-4 py-3 text-[12px] text-fg-muted">{user.email}</td>

                  <td className="px-4 py-3 text-[12px] text-fg-muted">
                    {user.team_id ? teamName.get(user.team_id) ?? 'Unknown team' : <span className="text-fg-faint">None</span>}
                  </td>

                  <td className="px-4 py-3">
                    <select
                      value={user.role}
                      onChange={(e) => handleRoleChange(user, e.target.value)}
                      disabled={busy || isCurrentUser}
                      aria-label={`Role of ${user.full_name}`}
                      title={ROLE_HELP[user.role as Role]}
                      className={clsx(
                        'rounded px-2 py-1 text-[11px] font-semibold outline-none transition-colors',
                        roleColors[user.role as Role] ?? roleColors.viewer,
                        'cursor-pointer disabled:cursor-not-allowed disabled:opacity-50',
                      )}
                    >
                      {ROLES.map((r) => <option key={r} value={r}>{capitalize(r)}</option>)}
                    </select>
                  </td>

                  <td className="px-4 py-3">
                    {pending ? (
                      <span className="badge badge-amber">Invited</span>
                    ) : (
                      <button
                        onClick={() => handleStatusToggle(user)}
                        disabled={busy || isCurrentUser}
                        title={user.is_active ? 'Deactivate' : 'Activate'}
                        className={clsx(
                          'flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors',
                          user.is_active
                            ? 'bg-success/10 text-success hover:bg-success/20'
                            : 'bg-surface-3 text-fg-faint hover:bg-tint',
                          'disabled:cursor-not-allowed disabled:opacity-50',
                        )}
                      >
                        <span className={clsx('h-1.5 w-1.5 rounded-full', user.is_active ? 'bg-success' : 'bg-fg-faint')} />
                        {user.is_active ? 'Active' : 'Inactive'}
                      </button>
                    )}
                  </td>

                  <td className="px-4 py-3">
                    <div className="flex justify-end gap-1">
                      {pending ? (
                        <>
                          <button onClick={() => handleRenew(user)} disabled={busy} className="btn-ghost px-2 py-1 text-[11px]">
                            <Link2 size={12} />
                            New link
                          </button>
                          <button
                            onClick={() => handleCancelInvite(user)}
                            disabled={busy}
                            aria-label={`Cancel the invitation for ${user.email}`}
                            title="Cancel invitation"
                            className="rounded p-1.5 text-fg-faint transition-colors hover:bg-danger/10 hover:text-danger"
                          >
                            <X size={13} />
                          </button>
                        </>
                      ) : (
                        user.is_active && !isCurrentUser && (
                          <button onClick={() => handleResetLink(user)} disabled={busy} className="btn-ghost px-2 py-1 text-[11px]">
                            <KeyRound size={12} />
                            Reset link
                          </button>
                        )
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>

        {users.length === 0 && (
          <div className="flex flex-col items-center py-12 text-center">
            <ShieldCheck size={24} className="text-fg-ghost" />
            <p className="mt-3 text-[13px] text-fg-muted">No users found.</p>
          </div>
        )}
      </div>

      <Modal isOpen={inviting} onClose={() => setInviting(false)} title="Invite a user" disableBackdropClose>
        <InviteForm teams={teams} onInvited={handleInvited} onCancel={() => setInviting(false)} />
      </Modal>

      <Modal isOpen={notice !== null} onClose={() => setNotice(null)} title={notice?.title}>
        {notice && (
          <div className="space-y-3">
            <p className="text-[13px] text-fg-secondary">{notice.body}</p>
            <CopyField value={notice.link} label="link" />
            <div className="flex justify-end">
              <button onClick={() => setNotice(null)} className="btn-primary">Done</button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
