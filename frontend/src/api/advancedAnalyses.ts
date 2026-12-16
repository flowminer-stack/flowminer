import api from './http';
import { filterParams } from './mining';
import type { ProcessFilter, SimulationModification } from '@/types';

// Clients for analyses that had a backend and no page until R-006:
// predictions, counterfactuals, Monte Carlo ranges, LTL rule checks, staff
// assignment, DBSCAN clusters, log export, simulation inputs and case tags.
// The response types mirror the service return values in
// backend/app/services (predictive.py, counterfactual.py,
// mining/simulation.py, mining/formal_methods.py, mining/org_mining.py,
// mining/advanced_discovery.py).

// ─── Predictions (/mining/predict/*) ───────────────────────────────────────

/** Training facts every prediction endpoint returns. Absent keys mean the
 *  model wasn't trained; ``reason`` then says why. */
export interface PredictionModelInfo {
  method?: string;
  reason?: string;
  training_samples?: number;
  cv_splits?: number;
  /** Each case was scored by a fold model that never saw it. */
  oof?: boolean;
  validation_accuracy?: number;
  validation_mae_seconds?: number;
  validation_auc?: number;
  num_classes?: number;
  end_label?: string;
  sink_activities?: string[];
  max_suffix_length?: number;
  remaining_time_model?: string | null;
  training_cases?: number;
  log_cases?: number;
  training_sampled?: boolean;
}

export interface ActivityProbability {
  activity: string;
  probability: number;
}

export interface NextActivityPrediction {
  case_id: string;
  prefix_length: number;
  current_activity: string;
  top_predictions: ActivityProbability[];
}

export interface NextActivityResponse {
  predictions: NextActivityPrediction[];
  model_info: PredictionModelInfo;
}

export interface SuffixStep {
  step: number;
  activity: string;
  probability: number;
  remaining_seconds_estimate: number | null;
}

export interface SuffixPrediction {
  case_id: string;
  prefix_length: number;
  current_activity: string;
  predicted_suffix: SuffixStep[];
  suffix_length: number;
  reached_sink: boolean;
}

export interface SuffixResponse {
  predictions: SuffixPrediction[];
  model_info: PredictionModelInfo;
}

export interface RemainingTimePrediction {
  case_id: string;
  prefix_length: number;
  elapsed_seconds: number;
  predicted_remaining_seconds: number;
  confidence_low: number;
  confidence_high: number;
  last_activity: string;
}

export interface RemainingTimeResponse {
  predictions: RemainingTimePrediction[];
  model_info: PredictionModelInfo;
}

export interface OutcomePrediction {
  case_id: string;
  duration_seconds: number;
  is_slow: boolean;
  risk_score: number;
  risk_label: 'high' | 'medium' | 'low';
  last_activity: string;
  prefix_length: number;
}

export interface OutcomeResponse {
  predictions: OutcomePrediction[];
  threshold_seconds?: number;
  /** Percent (0-100) of training cases slower than the threshold. */
  overall_slow_rate?: number | null;
  model_info: PredictionModelInfo;
}

// ─── Counterfactual ────────────────────────────────────────────────────────

export interface CounterfactualResponse {
  /** Set instead of the other fields when the case can't be searched. */
  error?: string;
  case_id?: string;
  original_trace?: string[];
  counterfactual_trace?: string[];
  edits?: string[];
  initial_fitness?: number;
  final_fitness?: number;
  edit_distance?: number;
  constraints_used?: string[];
  reference_model?: { kind: string; noise_threshold?: number; description?: string };
  note?: string;
}

// ─── Monte Carlo ───────────────────────────────────────────────────────────

export interface MonteCarloBand {
  mean: number;
  p05: number;
  p50: number;
  p95: number;
  stdev: number;
  n: number;
}

export interface MonteCarloResponse {
  iterations_attempted: number;
  iterations_succeeded: number;
  bands: {
    avg_case_duration_seconds: MonteCarloBand;
    avg_duration_change_pct: MonteCarloBand;
    /** A share 0-1 of cases that repeat an activity. */
    rework_rate: MonteCarloBand;
    variant_count: MonteCarloBand;
    case_count: MonteCarloBand;
  };
}

// ─── LTL rule check ────────────────────────────────────────────────────────

export interface LtlCheckResponse {
  formula: string;
  total_cases: number;
  compliant_cases: number;
  compliance_rate: number;
  /** The first 200 failing cases, with their activities in order. */
  sample_violations: Array<{ case_id: string; activities: string[] }>;
  unknown_activities: string[];
}

// ─── Staff assignment ──────────────────────────────────────────────────────

export interface StaffAssignment {
  activity: string;
  resource: string;
  event_count: number;
  /** Share 0-1 of the activity's events this resource did. */
  confidence: number;
  activity_total: number;
}

export interface ResourceProfile {
  resource: string;
  activities_handled: number;
  /** The activity where this resource does the largest share of the events. */
  primary_activity: string | null;
  primary_confidence: number;
  events: number;
}

export interface StaffAssignmentResponse {
  assignments: StaffAssignment[];
  resource_profiles?: ResourceProfile[];
  reason?: string;
}

// ─── DBSCAN clusters ───────────────────────────────────────────────────────

export interface DensityCluster {
  cluster_id: number;
  case_count: number;
  sample_cases: string[];
}

export interface DensityClusterResponse {
  clusters: DensityCluster[];
  noise_cases: number;
  total_cases?: number;
  clustered_cases?: number;
  distinct_profiles?: number;
  sampled?: boolean;
  parameters?: { eps: number; min_samples: number };
}

// ─── Case tags (/case-tags) ────────────────────────────────────────────────

export interface CaseTag {
  id: string;
  event_log_id: string;
  case_id: string;
  tag: string;
  color: string;
  note: string | null;
  created_by: string;
  created_at: string;
}

// ─── Downloads ─────────────────────────────────────────────────────────────

/** A failed blob request carries its JSON error body as a Blob. Read it so
 *  the caller can show the server's message. */
async function blobError(err: unknown): Promise<never> {
  const e = err as { response?: { data?: unknown } };
  const data = e?.response?.data;
  if (data instanceof Blob) {
    try {
      const parsed = JSON.parse(await data.text());
      if (e.response) e.response.data = parsed;
    } catch {
      // Not JSON; keep the original error.
    }
  }
  throw err;
}

/** The file name from a Content-Disposition header, or ``fallback``. */
export function filenameFrom(disposition: unknown, fallback: string): string {
  if (typeof disposition !== 'string') return fallback;
  const star = /filename\*=(?:UTF-8'')?([^;]+)/i.exec(disposition);
  if (star) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ''));
    } catch {
      // fall through to the plain form
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(disposition);
  return plain ? plain[1].trim() : fallback;
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

async function downloadFile(path: string, fallbackName: string): Promise<void> {
  try {
    const r = await api.get(path, { responseType: 'blob', timeout: 600000 });
    saveBlob(r.data as Blob, filenameFrom(r.headers?.['content-disposition'], fallbackName));
  } catch (err) {
    await blobError(err);
  }
}

// ─── Client ────────────────────────────────────────────────────────────────

export const advancedAnalyses = {
  predictNextActivity: async (eventLogId: string): Promise<NextActivityResponse> =>
    (await api.get<NextActivityResponse>(`/mining/predict/next-activity/${eventLogId}`)).data,

  predictSuffix: async (eventLogId: string, maxSuffixLength = 20): Promise<SuffixResponse> =>
    (await api.get<SuffixResponse>(`/mining/predict/suffix/${eventLogId}`, {
      params: { max_suffix_length: maxSuffixLength },
    })).data,

  predictRemainingTime: async (eventLogId: string): Promise<RemainingTimeResponse> =>
    (await api.get<RemainingTimeResponse>(`/mining/predict/remaining-time/${eventLogId}`)).data,

  /** ``slaSeconds`` null means "slower than the median case". */
  predictOutcome: async (eventLogId: string, slaSeconds: number | null): Promise<OutcomeResponse> =>
    (await api.get<OutcomeResponse>(`/mining/predict/outcome/${eventLogId}`, {
      params: slaSeconds != null ? { sla_threshold: slaSeconds } : {},
    })).data,

  counterfactual: async (
    eventLogId: string,
    caseId: string,
    noiseThreshold: number,
    filters?: ProcessFilter,
  ): Promise<CounterfactualResponse> =>
    (await api.get<CounterfactualResponse>(`/mining/counterfactual/${eventLogId}`, {
      params: filterParams(filters, { case_id: caseId, noise_threshold: noiseThreshold }),
      timeout: 300000,
    })).data,

  monteCarlo: async (
    eventLogId: string,
    modifications: SimulationModification[],
    numTraces: number,
    iterations: number,
  ): Promise<MonteCarloResponse> =>
    (await api.post<MonteCarloResponse>(
      '/mining/simulate/monte-carlo',
      { event_log_id: eventLogId, num_traces: numTraces, modifications },
      { params: { iterations }, timeout: 300000 },
    )).data,

  ltlCheck: async (eventLogId: string, formula: string, filters?: ProcessFilter): Promise<LtlCheckResponse> =>
    (await api.post<LtlCheckResponse>(`/mining/ltl-check/${eventLogId}`, null, {
      params: filterParams(filters, { formula }),
    })).data,

  staffAssignment: async (eventLogId: string, filters?: ProcessFilter): Promise<StaffAssignmentResponse> =>
    (await api.get<StaffAssignmentResponse>(`/mining/staff-assignment/${eventLogId}`, {
      params: filterParams(filters),
    })).data,

  densityClusters: async (
    eventLogId: string,
    eps: number,
    minSamples: number,
    filters?: ProcessFilter,
  ): Promise<DensityClusterResponse> =>
    (await api.post<DensityClusterResponse>(`/mining/cluster-dbscan/${eventLogId}`, null, {
      params: filterParams(filters, { eps, min_samples: minSamples }),
    })).data,

  /** The file as it was uploaded, byte for byte. */
  downloadOriginal: (eventLogId: string, name: string) =>
    downloadFile(`/event-logs/${eventLogId}/download`, name || 'event-log'),

  /** IEEE XES built from the mapped case, activity, timestamp and resource columns. */
  downloadXes: (eventLogId: string, name: string) =>
    downloadFile(`/event-logs/${eventLogId}/export/xes`, `${(name || 'event-log').replace(/\.[^.]+$/, '')}.xes`),

  /** The digital-twin parameter bundle as a JSON file. */
  downloadSimulationInputs: async (eventLogId: string, name: string): Promise<void> => {
    const r = await api.get(`/mining/digital-twin/${eventLogId}`, { timeout: 300000 });
    const blob = new Blob([JSON.stringify(r.data, null, 2)], { type: 'application/json' });
    saveBlob(blob, `${(name || 'event-log').replace(/\.[^.]+$/, '')}_simulation_inputs.json`);
  },

  listCaseTags: async (eventLogId: string): Promise<CaseTag[]> =>
    (await api.get<CaseTag[]>('/case-tags', { params: { event_log_id: eventLogId, limit: 500 } })).data,

  createCaseTag: async (eventLogId: string, caseId: string, tag: string, note: string | null): Promise<CaseTag> =>
    (await api.post<CaseTag>('/case-tags', { event_log_id: eventLogId, case_id: caseId, tag, note })).data,

  deleteCaseTag: async (tagId: string): Promise<void> => {
    await api.delete(`/case-tags/${tagId}`);
  },
};

export default advancedAnalyses;
