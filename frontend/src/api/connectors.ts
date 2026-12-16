import api from './http';
import type {
  Connector,
  ConnectorCreate,
  ConnectorRegistryEntry,
  ConnectorSchemaResponse,
  ConnectorUpdate,
  DiscoverResult,
  PreviewResult,
  SyncRun,
  TestConfigResult,
  UnsavedConfig,
} from '@/types';

// ─── Connectors ──────────────────────────────────────────────────────────────
// See docs/api/connectors-v2.md for the shapes.

// A sync runs inside the request when there is no worker, so it gets more
// time than the default.
const SYNC_TIMEOUT_MS = 10 * 60 * 1000;

export const connectors = {
  list: async (projectId?: string): Promise<Connector[]> => {
    const response = await api.get<Connector[]>('/connectors', {
      params: projectId ? { project_id: projectId } : undefined,
    });
    return response.data;
  },

  // The API refuses a config it cannot accept with a 422 whose `detail`
  // explains why (see apiErrorMessage). The schedule is off unless sent.
  create: async (data: ConnectorCreate): Promise<Connector> => {
    const response = await api.post<Connector>('/connectors', data);
    return response.data;
  },

  get: async (id: string): Promise<Connector> => {
    const response = await api.get<Connector>(`/connectors/${id}`);
    return response.data;
  },

  /** PATCH: only the fields sent change. Config is merged into the stored
   *  one, and a secret left out or sent masked keeps its stored value. */
  update: async (id: string, data: ConnectorUpdate): Promise<Connector> => {
    const response = await api.patch<Connector>(`/connectors/${id}`, data);
    return response.data;
  },

  delete: async (id: string): Promise<void> => {
    await api.delete(`/connectors/${id}`);
  },

  /** Runs the setup checks on a saved connector and sets its status. */
  test: async (id: string): Promise<TestConfigResult> => {
    const response = await api.post<TestConfigResult>(`/connectors/${id}/test`);
    return response.data;
  },

  /** Runs the setup checks on a config without saving it. */
  testConfig: async (body: UnsavedConfig): Promise<TestConfigResult> => {
    const response = await api.post<TestConfigResult>('/connectors/test-config', body);
    return response.data;
  },

  /** Lists tables. A source that can't be read answers 200 with `error` set. */
  discover: async (body: UnsavedConfig): Promise<DiscoverResult> => {
    const response = await api.post<DiscoverResult>('/connectors/discover', body);
    return response.data;
  },

  /** Up to 20 rows of a table or query, plus guessed column roles. */
  preview: async (
    body: UnsavedConfig & { table?: string | null; query?: string | null; limit?: number },
  ): Promise<PreviewResult> => {
    const response = await api.post<PreviewResult>('/connectors/preview', body, {
      timeout: SYNC_TIMEOUT_MS,
    });
    return response.data;
  },

  /** Starts a sync and returns the run: queued (202) with a worker, or
   *  finished (200) when it ran in the request. */
  sync: async (id: string): Promise<SyncRun> => {
    const response = await api.post<SyncRun>(`/connectors/${id}/sync`, undefined, {
      timeout: SYNC_TIMEOUT_MS,
    });
    return response.data;
  },

  getRun: async (id: string, runId: string): Promise<SyncRun> => {
    const response = await api.get<SyncRun>(`/connectors/${id}/sync-runs/${runId}`);
    return response.data;
  },

  listRuns: async (id: string, limit = 10): Promise<SyncRun[]> => {
    const response = await api.get<SyncRun[]>(`/connectors/${id}/sync-runs`, { params: { limit } });
    return response.data;
  },

  getSchema: async (id: string): Promise<ConnectorSchemaResponse> => {
    const response = await api.get<ConnectorSchemaResponse>(`/connectors/${id}/schema`);
    return response.data;
  },

  // Catalogue of connector types, their groups, templates and config schema.
  getRegistry: async (): Promise<ConnectorRegistryEntry[]> => {
    const response = await api.get<ConnectorRegistryEntry[]>('/connectors/registry');
    return response.data;
  },
};
