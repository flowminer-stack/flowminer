import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { Pencil, Plus, Trash2, UserMinus, UsersRound } from 'lucide-react';
import clsx from 'clsx';
import { Button, ButtonLink, Card, CardHeader, EmptyState, Input, Page, PageHeader, Pill, Select, LockNote } from '@/components/ui';
import { useWriteLock } from '@/store/authStore';
import { admin as adminApi, teams as teamsApi } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import type { Team, TeamMember, User } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { apiErrorMessage } from '@/utils/apiError';

const ROLES = ['admin', 'analyst', 'viewer'] as const;
const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * Settings > Teams. A person is in at most one team, and team members open
 * every project shared with their team. Roles belong to the person, so
 * changing a role here changes it everywhere.
 */
export default function TeamsPage({ embedded = false }: { embedded?: boolean } = {}) {
  const currentUser = useAuthStore((s) => s.user);
  const addNotification = useUIStore((s) => s.addNotification);
  const lock = useWriteLock();

  const [teams, setTeams] = useState<Team[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [loading, setLoading] = useState(true);
  const [membersLoading, setMembersLoading] = useState(false);
  const [newName, setNewName] = useState('');
  const [renaming, setRenaming] = useState<string | null>(null);
  const [addEmail, setAddEmail] = useState('');
  const [busy, setBusy] = useState(false);

  const fail = (title: string) => (err: unknown) =>
    addNotification({ type: 'error', title, message: apiErrorMessage(err, '') });

  const loadTeams = useCallback(async () => {
    const list = await teamsApi.list();
    setTeams(list);
    return list;
  }, []);

  useEffect(() => {
    Promise.all([loadTeams(), adminApi.listUsers().then(setUsers)])
      .then(([list]) => setSelectedId((id) => id ?? list[0]?.id ?? null))
      .catch(fail('Could not load teams'))
      .finally(() => setLoading(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!selectedId) {
      setMembers([]);
      return;
    }
    setMembersLoading(true);
    teamsApi
      .members(selectedId)
      .then(setMembers)
      .catch(fail('Could not load the members'))
      .finally(() => setMembersLoading(false));
  }, [selectedId]); // eslint-disable-line react-hooks/exhaustive-deps

  const selected = teams.find((t) => t.id === selectedId) ?? null;
  const teamName = useMemo(() => new Map(teams.map((t) => [t.id, t.name])), [teams]);
  const candidates = users.filter((u) => u.team_id !== selectedId);
  const chosen = users.find((u) => u.email === addEmail) ?? null;

  const refreshAll = async () => {
    await loadTeams();
    setUsers(await adminApi.listUsers());
    if (selectedId) setMembers(await teamsApi.members(selectedId));
  };

  const createTeam = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const team = await teamsApi.create(newName.trim());
      setNewName('');
      await loadTeams();
      setSelectedId(team.id);
      addNotification({ type: 'success', title: `Team ${team.name} created`, message: 'Add people to it below.' });
    } catch (err) {
      fail('Could not create the team')(err);
    } finally {
      setBusy(false);
    }
  };

  const renameTeam = async (e: FormEvent) => {
    e.preventDefault();
    if (!selected || renaming === null) return;
    setBusy(true);
    try {
      await teamsApi.rename(selected.id, renaming.trim());
      setRenaming(null);
      await loadTeams();
    } catch (err) {
      fail('Could not rename the team')(err);
    } finally {
      setBusy(false);
    }
  };

  const deleteTeam = async () => {
    if (!selected) return;
    const ok = await confirmDialog({
      title: `Delete the team ${selected.name}?`,
      message:
        `Its ${selected.member_count} member(s) stay, without a team. Its ${selected.project_count ?? 0} project(s) ` +
        'stay with the people who created them and are no longer shared.',
      confirmLabel: 'Delete team',
      danger: true,
    });
    if (!ok) return;
    try {
      await teamsApi.delete(selected.id);
      const list = await loadTeams();
      setUsers(await adminApi.listUsers());
      setSelectedId(list[0]?.id ?? null);
      addNotification({ type: 'success', title: 'Team deleted' });
    } catch (err) {
      fail('Could not delete the team')(err);
    }
  };

  const addMember = async (e: FormEvent) => {
    e.preventDefault();
    if (!selected || !chosen) return;
    if (chosen.team_id) {
      const ok = await confirmDialog({
        title: `Move ${chosen.full_name} to ${selected.name}?`,
        message: `A person is in one team at a time, so ${chosen.full_name} leaves ${
          teamName.get(chosen.team_id) ?? 'their current team'
        } and loses access to its projects.`,
        confirmLabel: 'Move',
      });
      if (!ok) return;
    }
    setBusy(true);
    try {
      await teamsApi.addMember(selected.id, chosen.email);
      setAddEmail('');
      await refreshAll();
      addNotification({ type: 'success', title: `${chosen.full_name} added to ${selected.name}` });
    } catch (err) {
      fail('Could not add the member')(err);
    } finally {
      setBusy(false);
    }
  };

  const removeMember = async (m: TeamMember) => {
    if (!selected) return;
    const ok = await confirmDialog({
      title: `Remove ${m.full_name} from ${selected.name}?`,
      message: "They keep their account and their own projects, but can no longer open the team's projects.",
      confirmLabel: 'Remove',
      danger: true,
    });
    if (!ok) return;
    try {
      await teamsApi.removeMember(selected.id, m.id);
      await refreshAll();
    } catch (err) {
      fail('Could not remove the member')(err);
    }
  };

  const changeRole = async (m: TeamMember, role: string) => {
    try {
      await adminApi.updateRole(m.id, role);
      setMembers((prev) => prev.map((x) => (x.id === m.id ? { ...x, role: role as TeamMember['role'] } : x)));
      addNotification({ type: 'success', title: `${m.full_name} is now ${capitalize(role)}` });
    } catch (err) {
      fail('Could not change the role')(err);
    }
  };

  if (loading) return <LoadingSpinner size="lg" text="Loading teams..." fullPage={!embedded} />;

  const lockTitle = lock ?? undefined;

  const intro = 'Members of a team open every project shared with it. A person is in one team at a time.';

  const content = (
    <>
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="m-0 text-[14px] text-fg-secondary">{intro}</p>
          <ButtonLink to="/settings?tab=users&invite=1">Invite someone new</ButtonLink>
        </div>
      ) : (
        <PageHeader
          breadcrumb={[{ label: 'Settings', to: '/settings?tab=users' }, { label: 'Users', to: '/settings?tab=users' }, { label: 'Teams' }]}
          title="Teams"
          subtitle={intro}
          actions={
            <ButtonLink to="/settings?tab=users&invite=1" size="lg">
              Invite someone new
            </ButtonLink>
          }
        />
      )}

      <div className="flex flex-wrap items-start gap-5">
        <Card className="flex-[1_1_280px]" aria-labelledby="teams-h">
          <CardHeader id="teams-h" title="All teams" subtitle={<span className="font-mono">{teams.length}</span>} />
          {teams.length === 0 ? (
            <p className="px-5 py-6 text-center text-[13px] text-fg-muted">No teams yet. Create the first one below.</p>
          ) : (
            <ul className="divide-y divide-line-divider">
              {teams.map((t) => (
                <li key={t.id}>
                  <button
                    onClick={() => {
                      setSelectedId(t.id);
                      setRenaming(null);
                    }}
                    className={clsx(
                      'flex w-full items-center justify-between gap-3 px-5 py-3 text-left transition-colors',
                      t.id === selectedId ? 'bg-tint' : 'hover:bg-row-hover',
                    )}
                    aria-current={t.id === selectedId}
                  >
                    <span className="text-[14px] font-medium text-fg">{t.name}</span>
                    <span className="font-mono text-[12px] text-fg-muted">
                      {t.member_count} {t.member_count === 1 ? 'person' : 'people'}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <form onSubmit={createTeam} className="flex gap-2 border-t border-line-divider bg-surface-1 px-5 py-3.5">
            <Input
              size="sm"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="New team name"
              maxLength={120}
              aria-label="New team name"
              disabled={!!lock}
              controlClassName="flex-1"
            />
            <Button type="submit" size="sm" lockReason={lock} disabled={busy || !newName.trim()} icon={<Plus size={14} />}>
              Create
            </Button>
          </form>
          {lock && (
            <div className="bg-surface-1 px-5 pb-3.5">
              <LockNote reason={lock} />
            </div>
          )}
        </Card>

        {selected ? (
          <Card className="flex-[2_1_520px]" aria-labelledby="team-h">
            {renaming !== null ? (
              <form onSubmit={renameTeam} className="flex flex-wrap gap-2 border-b border-line-divider px-5 py-4">
                <Input
                  value={renaming}
                  onChange={(e) => setRenaming(e.target.value)}
                  autoFocus
                  maxLength={120}
                  aria-label="Team name"
                  controlClassName="flex-1"
                />
                <Button type="submit" variant="primary" disabled={busy || !renaming.trim()}>Save</Button>
                <Button variant="ghost" onClick={() => setRenaming(null)}>Cancel</Button>
              </form>
            ) : (
              <CardHeader
                id="team-h"
                title={selected.name}
                subtitle={
                  <>
                    <span className="font-mono">{selected.member_count}</span> {selected.member_count === 1 ? 'member' : 'members'},{' '}
                    <span className="font-mono">{selected.project_count ?? 0}</span> shared{' '}
                    {selected.project_count === 1 ? 'project' : 'projects'}
                  </>
                }
                action={
                  <>
                    <Button variant="ghost" size="sm" onClick={() => setRenaming(selected.name)} lockReason={lock} icon={<Pencil size={13} />}>
                      Rename
                    </Button>
                    <Button variant="ghost" size="sm" onClick={deleteTeam} lockReason={lock} icon={<Trash2 size={13} />} className="text-danger hover:text-danger">
                      Delete
                    </Button>
                  </>
                }
              />
            )}

            {membersLoading ? (
              <div className="px-5 py-6">
                <LoadingSpinner size="sm" text="Loading members..." />
              </div>
            ) : members.length === 0 ? (
              <EmptyState variant="inline" title="Nobody in this team yet" description="Add a person below." />
            ) : (
              <ul className="divide-y divide-line-divider">
                {members.map((m) => (
                  <li key={m.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-2 text-[14px] font-medium text-fg">
                        {m.full_name}
                        {m.invite_pending && <Pill tone="warning">Invited</Pill>}
                        {!m.is_active && !m.invite_pending && <Pill>Inactive</Pill>}
                      </p>
                      <p className="text-[12px] text-fg-muted">{m.email}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Select
                        size="sm"
                        className="w-32"
                        value={m.role}
                        onChange={(e) => changeRole(m, e.target.value)}
                        disabled={m.id === currentUser?.id || !!lock}
                        title={lockTitle}
                        aria-label={`Role of ${m.full_name}`}
                      >
                        {ROLES.map((r) => <option key={r} value={r}>{capitalize(r)}</option>)}
                      </Select>
                      <Button
                        variant="ghost"
                        size="sm"
                        iconOnly
                        icon={<UserMinus size={14} />}
                        onClick={() => removeMember(m)}
                        lockReason={lock}
                        aria-label={`Remove ${m.full_name} from the team`}
                        title="Remove from team"
                      />
                    </div>
                  </li>
                ))}
              </ul>
            )}

            <form onSubmit={addMember} className="flex flex-wrap items-end gap-2 border-t border-line-divider bg-surface-1 px-5 py-4">
              <Select
                id="add-member"
                label="Add a person"
                help="Someone already in a team moves to this one."
                className="min-w-[16rem] flex-1"
                value={addEmail}
                onChange={(e) => setAddEmail(e.target.value)}
                disabled={!!lock}
              >
                <option value="">Choose someone</option>
                {candidates.map((u) => (
                  <option key={u.id} value={u.email}>
                    {u.full_name} ({u.email}){u.team_id ? `, now in ${teamName.get(u.team_id) ?? 'another team'}` : ''}
                  </option>
                ))}
              </Select>
              <Button type="submit" variant="primary" lockReason={lock} disabled={busy || !chosen} icon={<Plus size={14} />} className="mb-[26px] h-[38px]">
                Add to team
              </Button>
            </form>
          </Card>
        ) : (
          <EmptyState
            className="flex-[2_1_520px]"
            icon={UsersRound}
            title="No team picked"
            description="Create a team to start sharing projects with a group of people."
          />
        )}
      </div>
    </>
  );

  return embedded ? <div className="flex w-full flex-col gap-6">{content}</div> : <Page gap="lg">{content}</Page>;
}
