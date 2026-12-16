import api from './http';
import type { LogComparisonResponse } from '@/types/logComparison';

// ─── Compare two logs (U-015) ────────────────────────────────────────────────

export const logComparison = {
  /** KPIs, variants and a directly-follows diff of two logs the user can open. */
  compare: async (eventLogIdA: string, eventLogIdB: string): Promise<LogComparisonResponse> => {
    const r = await api.post<LogComparisonResponse>('/mining/compare-logs', {
      event_log_id_a: eventLogIdA,
      event_log_id_b: eventLogIdB,
    });
    return r.data;
  },
};
