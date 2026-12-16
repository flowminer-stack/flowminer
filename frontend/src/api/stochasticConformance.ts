// Stochastic conformance API — thin wrapper around the existing backend
// endpoint GET /mining/conformance/{event_log_id}/stochastic.
// Do NOT import from '@/api/mining' (hub file, not owned by this bundle).
// Import the shared Axios instance from './http' instead.

import api from './http';
import type { StochasticConformanceResult } from '@/types/stochastic';
import type { ConformanceModelChoice, ProcessFilter } from '@/types';

/**
 * Fetch EMD-based stochastic conformance for an event log.
 *
 * @param eventLogId  UUID of the event log.
 * @param scope  Which model (the stored reference model by default) and
 *               which cases (the active filters) to compare.
 */
export async function getStochasticConformance(
  eventLogId: string,
  scope?: { model?: ConformanceModelChoice; filters?: ProcessFilter | null },
): Promise<StochasticConformanceResult> {
  const params: Record<string, string> = {};
  if (scope?.model && scope.model !== 'auto') params.model = scope.model;
  if (scope?.filters && Object.keys(scope.filters).length > 0) {
    params.filters = JSON.stringify(scope.filters);
  }
  const response = await api.get<StochasticConformanceResult>(
    `/mining/conformance/${eventLogId}/stochastic`,
    { params },
  );
  return response.data;
}

export const stochasticConformance = { getStochasticConformance };
