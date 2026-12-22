import type { DiscoveryBuilt, DiscoveryPlan, DiscoveryRun, DiscoveryStart } from '@/types';
import api from './http';

export const discovery = {
  /** Whether a model is set up, whether it runs on the server itself, and what
   *  the user said about their company before. */
  status: async (projectId?: string) =>
    (await api.get<{ configured: boolean; local: boolean; business: string | null }>('/discovery/status', {
      params: { project_id: projectId },
    })).data,
  start: async (body: DiscoveryStart) => (await api.post<DiscoveryRun>('/discovery/runs', body)).data,
  list: async (projectId: string) =>
    (await api.get<DiscoveryRun[]>('/discovery/runs', { params: { project_id: projectId } })).data,
  get: async (id: string) => (await api.get<DiscoveryRun>(`/discovery/runs/${id}`)).data,
  cancel: async (id: string) => (await api.post<DiscoveryRun>(`/discovery/runs/${id}/cancel`)).data,
  refine: async (id: string, message: string, plan?: DiscoveryPlan) =>
    (await api.post<DiscoveryRun>(`/discovery/runs/${id}/refine`, { message, plan })).data,
  /** The same source, another process. */
  again: async (id: string, goal: string) =>
    (await api.post<DiscoveryRun>(`/discovery/runs/${id}/again`, { message: goal })).data,
  build: async (id: string, plan: DiscoveryPlan) =>
    (await api.post<DiscoveryBuilt>(`/discovery/runs/${id}/build`, { plan }, { timeout: 0 })).data,
};
