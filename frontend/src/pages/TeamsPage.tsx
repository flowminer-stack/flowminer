import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowLeft, Pencil, Plus, Trash2, UserMinus, UsersRound } from 'lucide-react';
import clsx from 'clsx';
import { admin as adminApi, teams as teamsApi } from '@/api/client';
import { useAuthStore, useUIStore } from '@/store';
import type { Team, TeamMember, User } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { apiErrorMessage } from '@/utils/apiError';

const ROLES = ['admin', 'analyst', 'viewer'] as const;
const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * Admin > Teams. A person is in at most one team, and team members open
 * every project shared with their team. Roles belong to the person, so
 * changing a role here changes it everywhere.
 */
export default function TeamsPage() {
  const navigate = useNavigate();
  const currentUser = useAuthStore((s) => s.user);
  const addNotification = useUIStore((s) => s.addNotification);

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

  if (loading) return <LoadingSpinner size="lg" text="Loading teams..." fullPage />;

  return (
    <div>
      <button onClick={() => navigate('/admin/users')} className="btn-ghost mb-4 -ml-3">
        <ArrowLeft size={16} />
        Back to Users
      </button>
      <h1 className="flex items-center gap-2 text-lg font-bold tracking-tight text-fg">
        <UsersRound size={20} />
        Teams
      </h1>
      <p className="mt-0.5 max-w-2xl text-[12px] text-fg-muted">
        Members of a team open every project shared with it. A person is in one team at a time.
        A project's creator shares it from the project page.
      </p>

      <div className="mt-5 grid gap-5 lg:grid-cols-[18rem,1fr]">
        <div>
          <div className="overflow-hidden rounded-lg border border-line">
            {teams.length === 0 && (
              <p className="px-4 py-6 text-center text-[12px] text-fg-muted">No teams yet. Create the first one below.</p>
            )}
            {teams.map((t) => (
              <button
                key={t.id}
                onClick={() => { setSelectedId(t.id); setRenaming(null); }}
                className={clsx(
                  'flex w-full items-center justify-between border-b border-line/60 px-4 py-3 text-left last:border-b-0 transition-colors',
                  t.id === selectedId ? 'bg-accent/10' : 'hover:bg-tint',
                )}
                aria-current={t.id === selectedId}
              >
                <span className="text-[13px] font-medium text-fg">{t.name}</span>
                <span className="text-[11px] text-fg-faint">
                  {t.member_count} {t.member_count === 1 ? 'person' : 'people'}
                </span>
              </button>
            ))}
          </div>
          <form onSubmit={createTeam} className="mt-3 flex gap-2">
            <input
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="New team name"
              maxLength={120}
              aria-label="New team name"
              className="input flex-1 text-[12px]"
            />
            <button type="submit" disabled={busy || !newName.trim()} className="btn-primary">
              <Plus size={14} />
              Create
            </button>
          </form>
        </div>

        {selected ? (
          <div className="card p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              {renaming !== null ? (
                <form onSubmit={renameTeam} className="flex gap-2">
                  <input
                    value={renaming}
                    onChange={(e) => setRenaming(e.target.value)}
                    autoFocus
                    maxLength={120}
                    aria-label="Team name"
                    className="input text-[13px]"
                  />
                  <button type="submit" disabled={busy || !renaming.trim()} className="btn-primary">Save</button>
                  <button type="button" onClick={() => setRenaming(null)} className="btn-ghost">Cancel</button>
                </form>
              ) : (
                <div>
                  <h2 className="text-[15px] font-semibold text-fg">{selected.name}</h2>
                  <p className="mt-0.5 text-[12px] text-fg-muted">
                    {selected.member_count} {selected.member_count === 1 ? 'member' : 'members'},{' '}
                    {selected.project_count ?? 0} shared {selected.project_count === 1 ? 'project' : 'projects'}
                  </p>
                </div>
              )}
              {renaming === null && (
                <div className="flex gap-1">
                  <button onClick={() => setRenaming(selected.name)} className="btn-ghost px-2 py-1 text-[12px]">
                    <Pencil size={12} />
                    Rename
                  </button>
                  <button onClick={deleteTeam} className="btn-ghost px-2 py-1 text-[12px] text-danger hover:bg-danger/10 hover:text-danger">
                    <Trash2 size={12} />
                    Delete
                  </button>
                </div>
              )}
            </div>

            <div className="mt-5">
              {membersLoading ? (
                <LoadingSpinner size="sm" text="Loading members..." />
              ) : members.length === 0 ? (
                <p className="rounded-lg border border-dashed border-line px-4 py-6 text-center text-[12px] text-fg-muted">
                  Nobody is in this team yet.
                </p>
              ) : (
                <div className="divide-y divide-line/60 rounded-lg border border-line">
                  {members.map((m) => (
                    <div key={m.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
                      <div className="min-w-0">
                        <p className="text-[12px] font-medium text-fg">
                          {m.full_name}
                          {m.invite_pending && <span className="badge badge-amber ml-2">Invited</span>}
                          {!m.is_active && !m.invite_pending && <span className="badge badge-slate ml-2">Inactive</span>}
                        </p>
                        <p className="text-[11px] text-fg-faint">{m.email}</p>
                      </div>
                      <div className="flex items-center gap-2">
                        <select
                          value={m.role}
                          onChange={(e) => changeRole(m, e.target.value)}
                          disabled={m.id === currentUser?.id}
                          aria-label={`Role of ${m.full_name}`}
                          className="input w-auto py-1 text-[12px]"
                        >
                          {ROLES.map((r) => <option key={r} value={r}>{capitalize(r)}</option>)}
                        </select>
                        <button
                          onClick={() => removeMember(m)}
                          aria-label={`Remove ${m.full_name} from the team`}
                          title="Remove from team"
                          className="rounded p-1.5 text-fg-faint transition-colors hover:bg-danger/10 hover:text-danger"
                        >
                          <UserMinus size={14} />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <form onSubmit={addMember} className="mt-4 flex flex-wrap items-end gap-2 border-t border-line pt-4">
              <div className="min-w-[16rem] flex-1">
                <label htmlFor="add-member" className="block text-[12px] font-medium text-fg-muted">Add a person</label>
                <select
                  id="add-member"
                  value={addEmail}
                  onChange={(e) => setAddEmail(e.target.value)}
                  className="input mt-1.5 text-[12px]"
                >
                  <option value="">Choose someone</option>
                  {candidates.map((u) => (
                    <option key={u.id} value={u.email}>
                      {u.full_name} ({u.email}){u.team_id ? `, now in ${teamName.get(u.team_id) ?? 'another team'}` : ''}
                    </option>
                  ))}
                </select>
              </div>
              <button type="submit" disabled={busy || !chosen} className="btn-primary">
                <Plus size={14} />
                Add to team
              </button>
              <button type="button" onClick={() => navigate('/admin/users')} className="btn-ghost text-[12px]">
                Invite someone new
              </button>
            </form>
          </div>
        ) : (
          <div className="card flex items-center justify-center p-10 text-[13px] text-fg-muted">
            Create a team to start sharing projects.
          </div>
        )}
      </div>
    </div>
  );
}
