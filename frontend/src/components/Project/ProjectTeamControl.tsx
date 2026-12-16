import { useEffect, useState } from 'react';
import { Lock, Users } from 'lucide-react';
import { projects as projectsApi, teams as teamsApi } from '@/api/client';
import type { Project, Team } from '@/types';
import { useAuthStore, useUIStore } from '@/store';
import Modal from '@/components/common/Modal';
import { apiErrorMessage } from '@/utils/apiError';

/**
 * Who can open a project: only its creator (and admins), or everyone in a
 * team. The creator or an admin moves it into a team; a non-admin only into
 * their own team. Teammates see where it is shared and can't change it.
 */
export default function ProjectTeamControl({
  project,
  onChange,
}: {
  project: Project;
  onChange: (project: Project) => void;
}) {
  const user = useAuthStore((s) => s.user);
  const demoMode = useAuthStore((s) => s.demoMode);
  const addNotification = useUIStore((s) => s.addNotification);
  const [teams, setTeams] = useState<Team[]>([]);
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useState<string>(project.team_id ?? '');
  const [saving, setSaving] = useState(false);

  const canChange =
    !demoMode && !!user && (user.role === 'admin' || (user.role === 'analyst' && project.created_by === user.id));

  useEffect(() => {
    teamsApi.list().then(setTeams).catch(() => setTeams([]));
  }, []);

  const currentTeam = teams.find((t) => t.id === project.team_id);
  const label = project.team_id ? `Shared with ${currentTeam?.name ?? 'a team'}` : 'Only you';

  const save = async () => {
    setSaving(true);
    try {
      const updated = await projectsApi.update(project.id, { team_id: choice || null });
      onChange(updated);
      setOpen(false);
      const team = teams.find((t) => t.id === updated.team_id);
      addNotification({
        type: 'success',
        title: team ? `Shared with ${team.name}` : 'No longer shared with a team',
        message: team ? 'Everyone in the team can open this project now.' : 'Only you and admins can open it.',
      });
    } catch (err) {
      addNotification({ type: 'error', title: 'Could not change sharing', message: apiErrorMessage(err, '') });
    } finally {
      setSaving(false);
    }
  };

  const Icon = project.team_id ? Users : Lock;

  if (!canChange) {
    return project.team_id ? (
      <span className="badge badge-slate inline-flex items-center gap-1" title="Everyone in this team can open the project">
        <Users size={11} />
        {label}
      </span>
    ) : null;
  }

  return (
    <>
      <button
        onClick={() => { setChoice(project.team_id ?? ''); setOpen(true); }}
        className="btn-secondary"
        title="Choose who can open this project"
      >
        <Icon size={14} />
        {label}
      </button>
      <Modal isOpen={open} onClose={() => setOpen(false)} title="Share this project" size="sm">
        <div className="space-y-4">
          <p className="text-[12px] text-fg-muted">
            Everyone in the team can open the project, its logs and its dashboards. Viewers can look but
            not change anything.
          </p>
          {teams.length === 0 ? (
            <p className="rounded-lg border border-line bg-tint px-3 py-2.5 text-[12px] text-fg-secondary">
              {user?.role === 'admin'
                ? 'There are no teams yet. Create one under Settings, Security, Teams.'
                : "You aren't in a team yet. Ask an admin to add you to one."}
            </p>
          ) : (
            <div>
              <label htmlFor="project-team" className="block text-[12px] font-medium text-fg-muted">
                Who can open it
              </label>
              <select
                id="project-team"
                value={choice}
                onChange={(e) => setChoice(e.target.value)}
                className="input mt-1.5"
              >
                <option value="">Only me (and admins)</option>
                {teams.map((t) => (
                  <option key={t.id} value={t.id}>Everyone in {t.name}</option>
                ))}
              </select>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button onClick={() => setOpen(false)} className="btn-ghost">Cancel</button>
            <button
              onClick={save}
              disabled={saving || teams.length === 0 || choice === (project.team_id ?? '')}
              className="btn-primary"
            >
              {saving ? 'Saving...' : 'Save'}
            </button>
          </div>
        </div>
      </Modal>
    </>
  );
}
