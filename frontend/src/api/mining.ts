import api from './http';
/** A node of an inductive-miner process tree. A leaf with no label is a silent step. */
export interface PTNode {
  operator: 'sequence' | 'xor' | 'parallel' | 'loop' | 'or' | 'interleaving' | null;
  label: string | null;
  children: PTNode[];
}

export interface ProcessTreeResponse {
  event_log_id: string;
  algorithm: string;
  noise_threshold: number;
  tree: PTNode;
  /** Set when a large log was mined on a random sample of this many cases. */
  sampled_cases: number | null;
  total_cases: number;
}
import type {
  CausalDagResponse,
  DiscoveryRequest,
  DiscoveryResponse,
  VariantResponse,
  VariantCountResponse,
  BottleneckResponse,
  AlignmentJobStatus,
  ConformanceResponse,
  RootCauseResponse,
  ProcessStatistics,
  ProcessSummary,
  CaseListResponse,
  CaseDetailResponse,
  TimelineResponse,
  EdgeStatsResponse,
  OverviewResponse,
  DottedChartResponse,
  SocialNetworkResponse,
  ComparisonResponse,
  ReworkResponse,
  ActivityDetailResponse,
  SimulationModification,
  SimulationResponse,
  DataQualityResponse,
  InsightsResponse,
  FilterOptions,
  DriftResponse,
  QueueMiningResponse,
  DESParameters,
  DESScenario,
  DESSimulationResult,
  ProcessFilter,
  ConformanceModelChoice,
  ReferenceModelInfo,
} from '@/types';

/** Which model a conformance call uses, and the cases it covers. */
export interface ConformanceScope {
  model?: ConformanceModelChoice;
  filters?: ProcessFilter | null;
}

function scopeParams(scope?: ConformanceScope, extra?: Record<string, string>) {
  const model = scope?.model && scope.model !== 'auto' ? { model: scope.model } : {};
  return filterParams(scope?.filters, { ...model, ...(extra ?? {}) });
}

/**
 * Query params carrying the active filter. Analysis GETs take the same
 * ProcessFilter the map's POST body takes, as JSON in ``filters`` (A-007).
 * Empty filters send nothing, so unfiltered calls keep their cache keys.
 */
export function filterParams(
  filters?: ProcessFilter | null,
  extra?: Record<string, unknown>,
): Record<string, unknown> | undefined {
  const has = !!filters && Object.keys(filters).length > 0;
  if (!has && !extra) return undefined;
  return { ...(extra ?? {}), ...(has ? { filters: JSON.stringify(filters) } : {}) };
}

/** True when an analysis request failed because the filters match no case. */
export function isFilteredToZero(err: unknown): boolean {
  const e = err as { response?: { status?: number; data?: { detail?: unknown } } };
  return (
    e?.response?.status === 422 &&
    typeof e.response.data?.detail === 'string' &&
    e.response.data.detail.startsWith('No cases match the active filters')
  );
}

// ─── Mining ──────────────────────────────────────────────────────────────────

export const mining = {
  discover: async (data: DiscoveryRequest): Promise<DiscoveryResponse> => {
    const response = await api.post<DiscoveryResponse>(
      '/mining/discover',
      data,
    );
    return response.data;
  },

  getFilterOptions: async (eventLogId: string): Promise<FilterOptions> => {
    const response = await api.get<FilterOptions>(`/mining/filter-options/${eventLogId}`);
    return response.data;
  },

  exportCsv: async (eventLogId: string, analysis: string, filters?: ProcessFilter): Promise<void> => {
    const response = await api.get(`/mining/export/${eventLogId}/csv`, {
      params: filterParams(filters, { analysis }),
      responseType: 'blob',
    });
    const url = URL.createObjectURL(response.data);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${analysis}_${eventLogId}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  },

  exportExcel: async (eventLogId: string, analysis: string, filters?: ProcessFilter): Promise<void> => {
    const response = await api.get(`/mining/export/${eventLogId}/excel`, {
      params: filterParams(filters, { analysis }),
      responseType: 'blob',
    });
    const url = URL.createObjectURL(response.data);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${analysis}_${eventLogId}.xlsx`;
    a.click();
    URL.revokeObjectURL(url);
  },

  getVariants: async (eventLogId: string, filters?: ProcessFilter): Promise<VariantResponse> => {
    const response = await api.get<VariantResponse>(
      `/mining/variants/${eventLogId}`,
      { params: filterParams(filters) },
    );
    return response.data;
  },

  /** Cases and variants in scope, without the variant list. For header numbers. */
  getVariantCount: async (eventLogId: string, filters?: ProcessFilter): Promise<VariantCountResponse> => {
    const response = await api.get<VariantCountResponse>(
      `/mining/variant-count/${eventLogId}`,
      { params: filterParams(filters) },
    );
    return response.data;
  },

  getBottlenecks: async (eventLogId: string, filters?: ProcessFilter): Promise<BottleneckResponse> => {
    const response = await api.get<BottleneckResponse>(
      `/mining/bottlenecks/${eventLogId}`,
      { params: filterParams(filters) },
    );
    return response.data;
  },

  getQueueAnalysis: async (eventLogId: string, filters?: ProcessFilter): Promise<QueueMiningResponse> => {
    const response = await api.get<QueueMiningResponse>(
      `/mining/queue-mining/${eventLogId}`,
      { params: filterParams(filters) },
    );
    return response.data;
  },

  getConformance: async (
    eventLogId: string,
    scope?: ConformanceScope,
  ): Promise<ConformanceResponse> => {
    const response = await api.get<ConformanceResponse>(
      `/mining/conformance/${eventLogId}`,
      { params: scopeParams(scope) },
    );
    return response.data;
  },

  /** State of the background alignment job, with its result once done. */
  getAlignmentJob: async (eventLogId: string, scope?: ConformanceScope): Promise<AlignmentJobStatus> => {
    const response = await api.get<AlignmentJobStatus>(
      `/mining/conformance/${eventLogId}/alignment`,
      { params: scopeParams(scope) },
    );
    return response.data;
  },

  /** Start alignment in the background worker, or join the running job. */
  startAlignmentJob: async (eventLogId: string, scope?: ConformanceScope): Promise<AlignmentJobStatus> => {
    const response = await api.post<AlignmentJobStatus>(
      `/mining/conformance/${eventLogId}/alignment`,
      undefined,
      { params: scopeParams(scope) },
    );
    return response.data;
  },

  /** The reference model stored with a log, if any. */
  getReferenceModel: async (eventLogId: string): Promise<ReferenceModelInfo> => {
    const r = await api.get<ReferenceModelInfo>(`/mining/reference-model/${eventLogId}`);
    return r.data;
  },

  /** Store a BPMN or PNML file as the log's reference model. */
  uploadReferenceModel: async (eventLogId: string, file: File): Promise<ReferenceModelInfo> => {
    const form = new FormData();
    form.append('file', file);
    const r = await api.put<ReferenceModelInfo>(`/mining/reference-model/${eventLogId}`, form);
    return r.data;
  },

  deleteReferenceModel: async (eventLogId: string): Promise<ReferenceModelInfo> => {
    const r = await api.delete<ReferenceModelInfo>(`/mining/reference-model/${eventLogId}`);
    return r.data;
  },

  downloadConformancePdf: async (
    eventLogId: string,
    method: 'auto' | 'token_replay' | 'alignment' | 'footprints' = 'auto',
    scope?: ConformanceScope,
  ): Promise<void> => {
    const response = await api.get(`/mining/conformance/${eventLogId}/pdf`, {
      params: scopeParams(scope, { method }),
      responseType: 'blob',
    });
    const url = URL.createObjectURL(response.data);
    const a = document.createElement('a');
    a.href = url;
    a.download = `conformance_${eventLogId}_${method}.pdf`;
    a.click();
    URL.revokeObjectURL(url);
  },

  downloadDecisionRulesDmn: async (eventLogId: string): Promise<void> => {
    const response = await api.get(`/mining/decision-rules/${eventLogId}/dmn`, {
      responseType: 'blob',
    });
    const url = URL.createObjectURL(response.data);
    const a = document.createElement('a');
    a.href = url;
    // Backend sets a Content-Disposition filename; this is the fallback.
    a.download = `decisions_${eventLogId}.dmn`;
    a.click();
    URL.revokeObjectURL(url);
  },

  getRootCause: async (eventLogId: string, filters?: ProcessFilter): Promise<RootCauseResponse> => {
    const response = await api.get<RootCauseResponse>(
      `/mining/root-cause/${eventLogId}`,
      { params: filterParams(filters) },
    );
    return response.data;
  },

  getStatistics: async (eventLogId: string, filters?: ProcessFilter): Promise<ProcessStatistics> => {
    const response = await api.get<ProcessStatistics>(
      `/mining/statistics/${eventLogId}`,
      { params: filterParams(filters) },
    );
    return response.data;
  },

  getSummary: async (eventLogId: string, filters?: ProcessFilter): Promise<ProcessSummary> => {
    const response = await api.get<ProcessSummary>(
      `/mining/summary/${eventLogId}`,
      { params: filterParams(filters) },
    );
    return response.data;
  },

  getCases: async (eventLogId: string, filters?: ProcessFilter): Promise<CaseListResponse> => {
    const response = await api.get<CaseListResponse>(`/mining/cases/${eventLogId}`, {
      params: filterParams(filters),
    });
    return response.data;
  },

  getCaseDetail: async (eventLogId: string, caseId: string): Promise<CaseDetailResponse> => {
    const response = await api.get<CaseDetailResponse>(`/mining/cases/${eventLogId}/${encodeURIComponent(caseId)}`);
    return response.data;
  },

  /** `whole`: complete cases spread over the log's whole period, instead of
   *  the first events. */
  getTimeline: async (eventLogId: string, filters?: ProcessFilter, whole = false): Promise<TimelineResponse> => {
    const response = await api.get<TimelineResponse>(`/mining/timeline/${eventLogId}`, {
      params: whole ? { ...filterParams(filters), whole: true } : filterParams(filters),
    });
    return response.data;
  },

  getEdgeStats: async (
    eventLogId: string,
    source: string,
    target: string,
    filters?: ProcessFilter,
  ): Promise<EdgeStatsResponse> => {
    const response = await api.get<EdgeStatsResponse>(
      `/mining/edges/${eventLogId}`,
      { params: filterParams(filters, { source, target }) },
    );
    return response.data;
  },

  getOverview: async (): Promise<OverviewResponse> => {
    const response = await api.get<OverviewResponse>('/overview');
    return response.data;
  },

  exportBpmn: async (
    eventLogId: string,
    filters?: ProcessFilter,
  ): Promise<{ event_log_id: string; bpmn_xml: string; algorithm: string }> => {
    const response = await api.get(`/mining/export-bpmn/${eventLogId}`, { params: filterParams(filters) });
    return response.data;
  },

  /** Inductive-miner process tree, drawn by the BPMN model view. */
  getProcessTree: async (
    eventLogId: string,
    noiseThreshold: number,
    filters?: ProcessFilter,
  ): Promise<ProcessTreeResponse> => {
    const response = await api.get(`/mining/process-tree/${eventLogId}`, {
      params: filterParams(filters, { noise_threshold: noiseThreshold }),
    });
    return response.data;
  },

  /** The same model as a PNML Petri net. */
  exportPnml: async (
    eventLogId: string,
    noiseThreshold: number,
    filters?: ProcessFilter,
  ): Promise<{ pnml: string; noise_threshold: number; sampled_cases: number | null }> => {
    const response = await api.get(`/mining/export-pnml/${eventLogId}`, {
      params: filterParams(filters, { noise_threshold: noiseThreshold }),
    });
    return response.data;
  },

  getDottedChart: async (eventLogId: string, filters?: ProcessFilter): Promise<DottedChartResponse> => {
    const r = await api.get<DottedChartResponse>(`/mining/dotted-chart/${eventLogId}`, {
      params: filterParams(filters),
    });
    return r.data;
  },

  getSocialNetwork: async (eventLogId: string, filters?: ProcessFilter): Promise<SocialNetworkResponse> => {
    const r = await api.get<SocialNetworkResponse>(`/mining/social-network/${eventLogId}`, {
      params: filterParams(filters),
    });
    return r.data;
  },

  compare: async (data: {
    event_log_id: string;
    split_attribute: string;
    split_value_a: string;
    split_value_b: string;
  }, filters?: ProcessFilter): Promise<ComparisonResponse> => {
    const r = await api.post<ComparisonResponse>('/mining/compare', data, { params: filterParams(filters) });
    return r.data;
  },

  getRework: async (eventLogId: string, filters?: ProcessFilter, includeRoutine = false): Promise<ReworkResponse> => {
    const params = { ...filterParams(filters), ...(includeRoutine ? { include_routine_repeats: true } : {}) };
    const r = await api.get<ReworkResponse>(`/mining/rework/${eventLogId}`, { params });
    return r.data;
  },

  getActivityDetail: async (
    eventLogId: string,
    activityName: string,
    filters?: ProcessFilter,
  ): Promise<ActivityDetailResponse> => {
    const r = await api.get<ActivityDetailResponse>(
      `/mining/activity-detail/${eventLogId}/${encodeURIComponent(activityName)}`,
      { params: filterParams(filters) },
    );
    return r.data;
  },

  simulate: async (data: {
    event_log_id: string;
    num_traces?: number;
    modifications: SimulationModification[];
  }): Promise<SimulationResponse> => {
    const r = await api.post<SimulationResponse>('/mining/simulate', data);
    return r.data;
  },

  getDESParams: async (eventLogId: string): Promise<DESParameters> => {
    const r = await api.get<DESParameters>(`/mining/simulate/des-params/${eventLogId}`);
    return r.data;
  },

  runDESSimulation: async (
    eventLogId: string,
    scenario: DESScenario,
    runs = 5,
    maxCases = 500,
  ): Promise<DESSimulationResult> => {
    const r = await api.post<DESSimulationResult>(
      `/mining/simulate/des/${eventLogId}`,
      scenario,
      { params: { runs, max_cases: maxCases } },
    );
    return r.data;
  },

  getQuality: async (eventLogId: string, filters?: ProcessFilter): Promise<DataQualityResponse> => {
    const r = await api.get<DataQualityResponse>(`/mining/quality/${eventLogId}`, {
      params: filterParams(filters),
    });
    return r.data;
  },

  getReport: async (eventLogId: string): Promise<{ html: string; event_log_name: string }> => {
    const r = await api.get(`/mining/report/${eventLogId}`);
    return r.data;
  },

  getInsights: async (eventLogId: string, filters?: ProcessFilter): Promise<InsightsResponse> => {
    const r = await api.get(`/mining/insights/${eventLogId}`, { params: filterParams(filters) });
    return r.data;
  },

  getPerformanceDFG: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/performance-dfg/${id}`, { params: filterParams(filters) })).data,
  getEFG: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/efg/${id}`, { params: filterParams(filters) })).data,
  getTemporalProfile: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/temporal-profile/${id}`, { params: filterParams(filters) })).data,
  getBatches: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/batches/${id}`, { params: filterParams(filters) })).data,
  getCaseOverlap: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/case-overlap/${id}`, { params: filterParams(filters) })).data,
  getOrgRoles: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/org-roles/${id}`, { params: filterParams(filters) })).data,
  getSNA: async (id: string, type: string, filters?: ProcessFilter) => (await api.get(`/mining/sna/${id}`, { params: filterParams(filters, { network_type: type }) })).data,
  clusterCases: async (id: string, nClusters: number, filters?: ProcessFilter) => (await api.post(`/mining/cluster/${id}`, { n_clusters: nClusters }, { params: filterParams(filters) })).data,
  getLogSkeleton: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/log-skeleton/${id}`, { params: filterParams(filters) })).data,
  getDeclare: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/declare/${id}`, { params: filterParams(filters) })).data,
  checkFourEyes: async (id: string, act1: string, act2: string, filters?: ProcessFilter) => (await api.post(`/mining/four-eyes/${id}`, { activity1: act1, activity2: act2 }, { params: filterParams(filters) })).data,
  getPerformanceSpectrum: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/performance-spectrum/${id}`, { params: filterParams(filters) })).data,
  getFeatures: async (id: string, filters?: ProcessFilter) => (await api.get(`/mining/features/${id}`, { params: filterParams(filters) })).data,
  getCausalDag: async (
    id: string,
    topK = 20,
    threshold = 0.1,
    filters?: ProcessFilter,
  ): Promise<CausalDagResponse> =>
    (await api.get(`/mining/causal-dag/${id}`, { params: filterParams(filters, { top_k: topK, threshold }) })).data,

  getDrift: async (
    eventLogId: string,
    params?: { window?: string; sensitivity?: number },
    filters?: ProcessFilter,
  ): Promise<DriftResponse> => {
    const response = await api.get<DriftResponse>(
      `/mining/drift/${eventLogId}`,
      { params: filterParams(filters, params ?? {}) },
    );
    return response.data;
  },
};
