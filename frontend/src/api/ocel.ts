import api from './http';
import type {
  OCELSummary,
  OCELUploadResponse,
  OCELConvertResponse,
  OCDFGResponse,
  ObjectInteractionsResponse,
  ObjectLifecycleResponse,
  ActivityObjectTypesResponse,
  FlattenResponse,
  OCPetriNetResponse,
  ObjectsGraphResponse,
  OCELFeaturesResponse,
  OCELTemporalResponse,
  ConnectedComponentsResponse,
  OPeraPerformanceResponse,
  ObjectAttributesResponse,
  StateAwareResponse,
  OCPMImprovementReport,
  OCPMImprovementReportJob,
  OCPMImprovementFinding,
} from '@/types';

// Re-export the OCPM improvement-report domain types so the historical
// '@/api/client' surface keeps resolving unchanged.
export type {
  OCPMImprovementFinding,
  OCPMObjectTypeSection,
  OCPMImprovementReport,
  OCPMImprovementReportJob,
} from '@/types';

// ─── OCEL ────────────────────────────────────────────────────────────────────

export const ocel = {
  // The OCEL is saved as an event log of `projectId`, so it survives
  // restarts and can be flattened. The API refuses an upload without one.
  upload: async (file: File, projectId: string): Promise<OCELUploadResponse> => {
    const formData = new FormData();
    formData.append('file', file);
    formData.append('project_id', projectId);
    const r = await api.post<OCELUploadResponse>('/ocel/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return r.data;
  },

  // Saves the OCEL in the source log's project. Converting again with the
  // same columns updates that OCEL log.
  convert: async (eventLogId: string, objectTypeColumns: string[]): Promise<OCELConvertResponse> => {
    const r = await api.post<OCELConvertResponse>(`/ocel/convert/${eventLogId}`, {
      object_type_columns: objectTypeColumns,
    });
    return r.data;
  },

  getSummary: async (ocelId: string): Promise<OCELSummary> => {
    const r = await api.get<OCELSummary>(`/ocel/${ocelId}/summary`);
    return r.data;
  },

  discover: async (ocelId: string): Promise<OCDFGResponse> => {
    const r = await api.get<OCDFGResponse>(`/ocel/${ocelId}/discover`);
    return r.data;
  },

  /** Flattened logs that already exist for this OCEL log, one per object type. */
  listFlattened: async (ocelId: string): Promise<FlattenResponse[]> => {
    const r = await api.get<FlattenResponse[]>(`/ocel/${ocelId}/flattened`);
    return r.data;
  },

  flatten: async (ocelId: string, objectType: string): Promise<FlattenResponse> => {
    const r = await api.post<FlattenResponse>(`/ocel/${ocelId}/flatten/${encodeURIComponent(objectType)}`);
    return r.data;
  },

  getObjectInteractions: async (ocelId: string): Promise<ObjectInteractionsResponse> => {
    const r = await api.get<ObjectInteractionsResponse>(`/ocel/${ocelId}/object-interactions`);
    return r.data;
  },

  getObjectLifecycle: async (ocelId: string): Promise<ObjectLifecycleResponse> => {
    const r = await api.get<ObjectLifecycleResponse>(`/ocel/${ocelId}/object-lifecycle`);
    return r.data;
  },

  getActivityObjectTypes: async (ocelId: string): Promise<ActivityObjectTypesResponse> => {
    const r = await api.get<ActivityObjectTypesResponse>(`/ocel/${ocelId}/activity-object-types`);
    return r.data;
  },

  getOCPetriNet: async (ocelId: string): Promise<OCPetriNetResponse> =>
    (await api.get<OCPetriNetResponse>(`/ocel/${ocelId}/oc-petri-net`)).data,

  getObjectsGraph: async (ocelId: string, graphType: string): Promise<ObjectsGraphResponse> =>
    (await api.get<ObjectsGraphResponse>(`/ocel/${ocelId}/objects-graph`, { params: { graph_type: graphType } })).data,

  getOCELFeatures: async (ocelId: string, objectType: string): Promise<OCELFeaturesResponse> =>
    (await api.get<OCELFeaturesResponse>(`/ocel/${ocelId}/features/${encodeURIComponent(objectType)}`)).data,

  getTemporalSummary: async (ocelId: string): Promise<OCELTemporalResponse> =>
    (await api.get<OCELTemporalResponse>(`/ocel/${ocelId}/temporal-summary`)).data,

  getConnectedComponents: async (ocelId: string): Promise<ConnectedComponentsResponse> =>
    (await api.get<ConnectedComponentsResponse>(`/ocel/${ocelId}/connected-components`)).data,

  getInsights: async (ocelId: string) =>
    (await api.get(`/ocel/${ocelId}/insights`)).data as { insights: Array<{ severity: string; title: string; description: string; recommendation: string | null }>; summary: string },

  getImprovementReport: async (ocelId: string) =>
    (await api.get(`/ocel/${ocelId}/improvement-report`)).data as OCPMImprovementReport,

  /** State of the background report job, with the report once it is done. */
  getImprovementReportJob: async (ocelId: string) =>
    (await api.get<OCPMImprovementReportJob>(`/ocel/${ocelId}/improvement-report/job`)).data,

  /** Start the report in the background worker, or join the running job. */
  startImprovementReportJob: async (ocelId: string) =>
    (await api.post<OCPMImprovementReportJob>(`/ocel/${ocelId}/improvement-report/job`)).data,

  narrateImprovementReport: async (ocelId: string) =>
    (await api.post(`/ocel/${ocelId}/improvement-report/narrate`)).data as {
      narrative: string;
      llm_configured: boolean;
      /** False when no model wrote the text (none configured, or the call failed). */
      available?: boolean;
    },

  explainImprovementFinding: async (
    ocelId: string,
    finding: OCPMImprovementFinding,
    ocelContext = true,
  ) =>
    (
      await api.post(`/ocel/${ocelId}/improvement-report/explain`, {
        finding,
        ocel_context: ocelContext,
      })
    ).data as { explanation: string; llm_configured: boolean },

  getReport: async (ocelId: string) =>
    (await api.get(`/ocel/${ocelId}/report`)).data as {
      html: string;
      event_log_name: string | null;
    },

  // OPerA object-centric performance metrics per activity, in seconds:
  // waiting, service, sojourn, synchronization, pooling, lagging and flow time.
  getObjectAttributes: async (ocelId: string, objectType?: string): Promise<ObjectAttributesResponse> =>
    (await api.get<ObjectAttributesResponse>(`/ocel/${ocelId}/object-attributes`, {
      params: objectType ? { object_type: objectType } : undefined,
    })).data,

  getOPeraPerformance: async (ocelId: string): Promise<OPeraPerformanceResponse> =>
    (await api.get<OPeraPerformanceResponse>(`/ocel/${ocelId}/opera-performance`)).data,

  // State-Aware OCPM: materialize object-state transitions into synthetic
  // events and annotate existing events with current object state.
  // `stateColumn` is the object attribute carrying the state label;
  // `objectType` optionally restricts enrichment to one object type.
  // Without `persist` it only computes. With `persist: true` the enriched
  // log is saved as a new OCEL log in the same project (derived_ocel_id);
  // the source log is never changed. Saving needs the analyst role.
  getStateAware: async (
    ocelId: string,
    stateColumn: string,
    objectType?: string,
    persist = false,
  ): Promise<StateAwareResponse> =>
    (
      await api.post<StateAwareResponse>(`/ocel/${ocelId}/state-aware`, null, {
        params: { state_column: stateColumn, object_type: objectType, persist },
      })
    ).data,
};
