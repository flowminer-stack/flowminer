import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ShieldCheck, UserPlus, Link2, KeyRound, X, UsersRound, Users } from 'lucide-react';
import clsx from 'clsx';
import { Button, ButtonLink, Card, EmptyState, Input, Page, PageHeader, Pill, Select, Table, LockNote, useLockProps } from '@/components/ui';
import { useWriteLock } from '@/store/authStore';
import { admin as adminApi, absoluteAppLink, auth as authApi, teams as teamsApi } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import type { InviteResult, RegistrationState, Team, User } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import CopyField from '@/components/common/CopyField';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { apiErrorMessage } from '@/utils/apiError';
import { plural } from '@/utils/format';

const ROLES = ['admin', 'analyst', 'viewer'] as const;
type Role = (typeof ROLES)[number];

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

  const lock = useWriteLock();
  return (
    <Card id="sign-up" padding="md" className="flex scroll-mt-6 flex-wrap items-center justify-between gap-4" aria-label="Sign-up">
      <div className="max-w-xl">
        <p className="flex items-center gap-2 text-[14px] font-semibold text-fg">
          Sign-up
          <Pill tone={state.registration_open ? 'success' : 'neutral'} dot>
            {state.registration_open ? 'Open' : 'Invitation only'}
          </Pill>
        </p>
        <p className="mt-1 text-[13px] text-fg-muted">
          {state.registration_open
            ? 'Anyone who can reach this server can create an account.'
            : 'People join when you invite them.'}
          {state.locked_by_env && ' The ALLOW_REGISTRATION server setting decides this, so change it there.'}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
          New accounts get
          <Select
            size="sm"
            value={state.default_role}
            disabled={saving || !!lock}
            title={lock ?? undefined}
            onChange={(e) => save({ default_role: e.target.value as RegistrationState['default_role'] })}
            className="w-32"
            aria-label="Role for new sign-ups"
          >
            <option value="viewer">Viewer</option>
            <option value="analyst">Analyst</option>
          </Select>
        </label>
        <Button
          size="sm"
          onClick={() => save({ registration_open: !state.registration_open })}
          lockReason={lock}
          disabled={saving || state.locked_by_env}
        >
          {state.registration_open ? 'Close sign-up' : 'Open sign-up'}
        </Button>
      </div>
    </Card>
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
    <form onSubmit={submit} className="flex flex-col gap-4">
      {error && <p className="text-[13px] text-danger" role="alert">{error}</p>}
      <Input
        id="invite-email"
        label="Email address"
        type="email"
        required
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        placeholder="colleague@company.com"
      />
      <Input
        id="invite-name"
        label="Name"
        help="Optional. They can change it later."
        value={fullName}
        onChange={(e) => setFullName(e.target.value)}
      />
      <Select id="invite-role" label="Role" help={ROLE_HELP[role]} value={role} onChange={(e) => setRole(e.target.value as Role)}>
        {ROLES.map((r) => <option key={r} value={r}>{capitalize(r)}</option>)}
      </Select>
      <Select
        id="invite-team"
        label="Team"
        help="Team members can open every project shared with the team."
        value={teamId}
        onChange={(e) => setTeamId(e.target.value)}
      >
        <option value="">No team</option>
        {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
      </Select>
      <div className="flex justify-end gap-2 pt-1">
        <Button variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button type="submit" variant="primary" disabled={busy || !email.trim()}>
          {busy ? 'Inviting...' : 'Send invitation'}
        </Button>
      </div>
    </form>
  );
}

export default function UserManagementPage({ embedded = false }: { embedded?: boolean } = {}) {
  const navigate = useNavigate();
  const currentUser = useAuthStore((s) => s.user);
  const addNotification = useUIStore((s) => s.addNotification);
  const lock = useWriteLock();
  const statusLock = useLockProps(lock);

  const [users, setUsers] = useState<User[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [registration, setRegistration] = useState<RegistrationState | null>(null);
  const [loading, setLoading] = useState(true);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [inviting, setInviting] = useState(false);
  const [notice, setNotice] = useState<LinkNotice | null>(null);

  // "Invite a user" in the command palette opens this page with ?invite=1.
  const [searchParams, setSearchParams] = useSearchParams();
  useEffect(() => {
    if (searchParams.get('invite') !== '1') return;
    if (!lock) setInviting(true);
    const next = new URLSearchParams(searchParams);
    next.delete('invite');
    setSearchParams(next, { replace: true });
  }, [searchParams, setSearchParams, lock]);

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
        body: `Send this link to ${user.email}. It works once, for ${plural(r.expires_in_hours, 'hour')}, and signs them out of their other devices.`,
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
    return <LoadingSpinner size="lg" text="Loading users..." fullPage={!embedded} />;
  }

  const pendingCount = users.filter((u) => u.invite_pending).length;

  const summaryText = (
    <>
      <span className="font-mono">{users.length}</span> {users.length === 1 ? 'person' : 'people'} on this server
      {pendingCount > 0 && (
        <>
          , <span className="font-mono">{pendingCount}</span> invited and not signed up yet
        </>
      )}
    </>
  );

  const header = embedded ? (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <p className="m-0 text-[14px] text-fg-secondary">{summaryText}</p>
      <div className="flex flex-wrap items-center gap-2.5">
        <ButtonLink to="/settings?tab=teams" icon={<UsersRound size={15} />}>
          Teams
        </ButtonLink>
        <Button variant="primary" icon={<UserPlus size={15} />} onClick={() => setInviting(true)} lockReason={lock}>
          Invite user
        </Button>
      </div>
    </div>
  ) : (
    <PageHeader
      breadcrumb={[{ label: 'Settings', to: '/settings?tab=users' }, { label: 'Users' }]}
      title="Users"
      subtitle={summaryText}
      actions={
        <>
          <ButtonLink to="/settings?tab=teams" size="lg" icon={<UsersRound size={15} />}>
            Teams
          </ButtonLink>
          <Button
            variant="primary"
            size="lg"
            icon={<UserPlus size={15} />}
            onClick={() => setInviting(true)}
            lockReason={lock}
          >
            Invite user
          </Button>
        </>
      }
    />
  );

  const content = (
    <>
      {header}
      <LockNote reason={lock} />

      {registration && <RegistrationCard state={registration} onChange={setRegistration} />}

      {users.length === 0 ? (
        <EmptyState icon={Users} title="No users yet" description="Invite someone to give them an account." />
      ) : (
        <Card>
          {statusLock.description}
          <Table minWidth={820}>
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col">Email</th>
                <th scope="col">Team</th>
                <th scope="col">Role</th>
                <th scope="col">Status</th>
                <th scope="col" className="!text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => {
                const isCurrentUser = user.id === currentUser?.id;
                const busy = updatingId === user.id;
                const pending = user.invite_pending === true;

                return (
                  <tr key={user.id} className={clsx(busy && 'opacity-60')}>
                    <th scope="row">
                      <div className="flex items-center gap-2.5">
                        <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-tint text-[11px] font-semibold text-fg-secondary">
                          {user.full_name
                            .split(' ')
                            .map((n) => n[0])
                            .join('')
                            .toUpperCase()
                            .slice(0, 2)}
                        </div>
                        <span className="font-medium text-fg">
                          {user.full_name}
                          {isCurrentUser && <span className="ml-1.5 text-[12px] font-normal text-fg-muted">(you)</span>}
                          {user.mfa_enabled && (
                            <ShieldCheck size={13} className="ml-1.5 inline text-success" aria-label="Two-step sign-in on" />
                          )}
                        </span>
                      </div>
                    </th>

                    <td className="text-fg-secondary">{user.email}</td>

                    <td className="text-fg-secondary">
                      {user.team_id ? teamName.get(user.team_id) ?? 'Unknown team' : <span className="text-fg-muted">None</span>}
                    </td>

                    <td>
                      <Select
                        size="sm"
                        className="w-32"
                        aria-label={`Role for ${user.email}`}
                        value={user.role}
                        onChange={(e) => handleRoleChange(user, e.target.value)}
                        disabled={busy || isCurrentUser || !!lock}
                        title={lock ?? (isCurrentUser ? "You can't change your own role." : ROLE_HELP[user.role as Role])}
                      >
                        {ROLES.map((r) => <option key={r} value={r}>{capitalize(r)}</option>)}
                      </Select>
                    </td>

                    <td>
                      {pending ? (
                        <Pill tone="warning">Invited</Pill>
                      ) : (
                        <button
                          onClick={() => handleStatusToggle(user)}
                          disabled={busy || isCurrentUser}
                          title={user.is_active ? 'Deactivate' : 'Activate'}
                          {...statusLock.props}
                          className="rounded-full disabled:cursor-not-allowed aria-disabled:cursor-not-allowed"
                        >
                          <Pill tone={user.is_active ? 'success' : 'neutral'} dot className="hover:opacity-80">
                            {user.is_active ? 'Active' : 'Inactive'}
                          </Pill>
                        </button>
                      )}
                    </td>

                    <td>
                      <div className="flex justify-end gap-1">
                        {pending ? (
                          <>
                            <Button variant="ghost" size="sm" onClick={() => handleRenew(user)} lockReason={lock} disabled={busy}
                               icon={<Link2 size={13} />}>
                              New link
                            </Button>
                            <Button
                              variant="ghost"
                              size="sm"
                              iconOnly
                              icon={<X size={14} />}
                              onClick={() => handleCancelInvite(user)}
                              lockReason={lock}
                              disabled={busy}
                              aria-label={`Cancel the invitation for ${user.email}`}
                              title="Cancel invitation"
                            />
                          </>
                        ) : (
                          user.is_active && !isCurrentUser && (
                            <Button variant="ghost" size="sm" onClick={() => handleResetLink(user)} lockReason={lock} disabled={busy}
                               icon={<KeyRound size={13} />}>
                              Reset link
                            </Button>
                          )
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </Card>
      )}

      <Modal isOpen={inviting} onClose={() => setInviting(false)} title="Invite a user" disableBackdropClose>
        <InviteForm teams={teams} onInvited={handleInvited} onCancel={() => setInviting(false)} />
      </Modal>

      <Modal isOpen={notice !== null} onClose={() => setNotice(null)} title={notice?.title}>
        {notice && (
          <div className="space-y-3">
            <p className="text-[13px] text-fg-secondary">{notice.body}</p>
            <CopyField value={notice.link} label="link" />
            <div className="flex justify-end">
              <Button variant="primary" onClick={() => setNotice(null)}>Done</Button>
            </div>
          </div>
        )}
      </Modal>
    </>
  );

  return embedded ? <div className="flex w-full flex-col gap-6">{content}</div> : <Page gap="lg">{content}</Page>;
}
