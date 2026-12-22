import api from './http';
import { installDashboardMock } from '@/components/Dashboard/devMock';
import type { Dashboard, ProcessFilter } from '@/types';
import { filterParams } from './mining';
import type {
  DashboardFilterOptions,
  DashboardTemplate,
  DataSourceLog,
  LogHealthResponse,
  OverviewMetricsResponse,
  WidgetDataEnvelope,
  WidgetDataRequest,
} from '@/types/dashboardData';

// ─── Dashboard widget data ───────────────────────────────────────────────────

export const dashboardData = {
  // Data for one widget. Filters are the dashboard-wide filters.
  // Pass a signal so a superseded request is cancelled instead of
  // finishing in the background.
  getWidget: async <T>(
    req: WidgetDataRequest,
    signal?: AbortSignal,
  ): Promise<WidgetDataEnvelope<T>> => {
    const response = await api.post<WidgetDataEnvelope<T>>('/dashboard-data/widget', req, {
      signal,
    });
    return response.data;
  },

  // Public variant for shared dashboards. The server takes the log, kind,
  // params and filters from the stored dashboard, never from the caller.
  getSharedWidget: async <T>(
    shareToken: string,
    widgetId: string,
    signal?: AbortSignal,
  ): Promise<WidgetDataEnvelope<T>> => {
    const response = await api.post<WidgetDataEnvelope<T>>(
      `/dashboard-data/shared/${encodeURIComponent(shareToken)}/widgets/${encodeURIComponent(widgetId)}`,
      {},
      { signal },
    );
    return response.data;
  },

  // Every event log the user can read, across projects.
  listSources: async (): Promise<DataSourceLog[]> => {
    const response = await api.get<DataSourceLog[]>('/dashboard-data/sources');
    return response.data;
  },

  getFilterOptions: async (eventLogIds: string[]): Promise<DashboardFilterOptions> => {
    const response = await api.get<DashboardFilterOptions>('/dashboard-data/filter-options', {
      params: { event_log_ids: eventLogIds.join(',') },
    });
    return response.data;
  },

  listTemplates: async (): Promise<DashboardTemplate[]> => {
    const response = await api.get<DashboardTemplate[]>('/dashboards/templates');
    return response.data;
  },

  createFromTemplate: async (body: {
    template_id: string;
    name?: string;
    project_id: string | null;
    event_log_id: string;
  }): Promise<Dashboard> => {
    const response = await api.post<Dashboard>('/dashboards/from-template', body);
    return response.data;
  },
};

// ─── Overview metrics ────────────────────────────────────────────────────────

export const overviewMetrics = {
  /**
   * `slaDays` null measures each log against its own target: the one saved
   * in the log's settings, else the target the server derives from the
   * log's typical duration.
   */
  get: async (slaDays: number | null = null): Promise<OverviewMetricsResponse> => {
    const params = new URLSearchParams();
    if (slaDays !== null) params.set('sla_days', String(slaDays));
    const response = await api.get<OverviewMetricsResponse>('/overview/metrics', { params });
    return response.data;
  },
  /**
   * One log's health against its own target: the same score the Overview
   * and the project page show, with its parts. Process health reads this.
   */
  log: async (eventLogId: string, filters?: ProcessFilter | null): Promise<LogHealthResponse> => {
    const response = await api.get<LogHealthResponse>(`/overview/metrics/logs/${eventLogId}`, {
      params: filterParams(filters),
    });
    return response.data;
  },
};

// Development only: `VITE_DASHBOARD_MOCK=1 npm run dev` answers the dashboard
// endpoints with generated data so the pages work without a backend. Vite
// sets `import.meta.env.DEV` to false in production builds, which removes
// this branch and the mock module from the bundle.
if (import.meta.env.DEV && import.meta.env.VITE_DASHBOARD_MOCK === '1') {
  installDashboardMock(api);
}
