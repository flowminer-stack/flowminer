import api from './http';
import type { InviteResult, Team, TeamMember, User } from '@/types';

// ─── Admin ───────────────────────────────────────────────────────────────────

export const admin = {
  listUsers: async (): Promise<User[]> => {
    const r = await api.get<User[]>('/users', { params: { limit: 500 } });
    return r.data;
  },

  updateRole: async (userId: string, role: string): Promise<User> => {
    const r = await api.put<User>(`/users/${userId}/role`, { role });
    return r.data;
  },

  updateStatus: async (userId: string, isActive: boolean): Promise<User> => {
    const r = await api.put<User>(`/users/${userId}/status`, { is_active: isActive });
    return r.data;
  },

  deleteUser: async (userId: string): Promise<void> => {
    await api.delete(`/users/${userId}`);
  },

  // Removes the account row. Used to cancel an invitation nobody accepted.
  deleteUserPermanently: async (userId: string): Promise<void> => {
    await api.delete(`/users/${userId}/permanent`);
  },

  // Creates the account and returns a single-use link. The server also
  // emails it when SMTP is configured (email_sent).
  invite: async (data: {
    email: string;
    full_name?: string;
    role: User['role'];
    team_id?: string | null;
  }): Promise<InviteResult> => {
    const r = await api.post<InviteResult>('/users/invite', {
      ...data,
      full_name: data.full_name || undefined,
      team_id: data.team_id || undefined,
    });
    return r.data;
  },

  // A new link for someone who hasn't accepted yet. The old link stops working.
  renewInvite: async (userId: string): Promise<InviteResult> => {
    const r = await api.post<InviteResult>(`/users/${userId}/invite`);
    return r.data;
  },

  // A single-use password reset link for the admin to pass on.
  resetLink: async (userId: string): Promise<{ reset_url: string; expires_in_hours: number }> => {
    const r = await api.post(`/users/${userId}/reset-link`);
    return r.data;
  },
};

// ─── Teams ───────────────────────────────────────────────────────────────────

export const teams = {
  list: async (): Promise<Team[]> => {
    const r = await api.get<Team[]>('/teams');
    return r.data;
  },

  create: async (name: string): Promise<Team> => {
    const r = await api.post<Team>('/teams', { name });
    return r.data;
  },

  rename: async (teamId: string, name: string): Promise<Team> => {
    const r = await api.put<Team>(`/teams/${teamId}`, { name });
    return r.data;
  },

  delete: async (teamId: string): Promise<void> => {
    await api.delete(`/teams/${teamId}`);
  },

  members: async (teamId: string): Promise<TeamMember[]> => {
    const r = await api.get<TeamMember[]>(`/teams/${teamId}/members`);
    return r.data;
  },

  addMember: async (
    teamId: string,
    email: string,
  ): Promise<{ user_id: string; previous_team_id: string | null }> => {
    const r = await api.post(`/teams/${teamId}/members`, { email });
    return r.data;
  },

  removeMember: async (teamId: string, userId: string): Promise<void> => {
    await api.delete(`/teams/${teamId}/members/${userId}`);
  },
};

/** Turn a link the API returns as a path into one a person can open. */
export function absoluteAppLink(link: string): string {
  return link.startsWith('/') ? `${window.location.origin}${link}` : link;
}
