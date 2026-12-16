// ─── Predictive (Close-the-Loop) Types ──────────────────────────────────────
// Mirrors the backend contract mounted at /api/v1/mining/predict/*.

/** A single predicted-next-activity suggestion for an open case. */
export interface NextActivityPrediction {
  activity: string;
  probability: number;
}

/** One open case flagged as at risk of breaching its SLA. */
export interface CaseAtRisk {
  case_id: string;
  prefix_length: number;
  last_activity: string;
  /** Seconds from the case's first event to the cutoff (`as_of`). */
  elapsed_seconds: number;
  /** Seconds from the case's last event before the cutoff to the cutoff. */
  waiting_since_last_event_seconds?: number | null;
  breach_probability: number;
  risk_label: string;
  predicted_remaining_seconds?: number | null;
  predicted_total_seconds?: number | null;
  predicted_finish_over_sla?: boolean | null;
  top_next_activities: NextActivityPrediction[];
}

/** Response for GET /predict/cases-at-risk/{event_log_id}. */
export interface CasesAtRiskResponse {
  event_log_id: string;
  sla_hours: number;
  sla_seconds: number;
  risk_threshold: number;
  /** The cutoff used as "now": the cases open at this moment were scored. */
  as_of?: string | null;
  /** 'request' when the page chose the cutoff, 'default' when the server did. */
  as_of_source?: 'request' | 'default';
  log_start?: string | null;
  log_end?: string | null;
  /** Cases open at the cutoff (all scored; only those over the threshold are listed). */
  open_cases?: number;
  /** Why nothing was scored, when nothing was. */
  reason?: string | null;
  count: number;
  cases_at_risk: CaseAtRisk[];
}

/** A single SHAP-style feature contribution toward the predicted outcome. */
export interface FeatureContribution {
  feature: string;
  value: number | string | boolean | null;
  contribution: number;
}

/** Response for GET /predict/explain/{event_log_id}/{case_id}. */
export interface ExplainResponse {
  available: boolean;
  reason?: string;
  case_id?: string;
  kind?: string;
  /** The cutoff the case was taken at. */
  as_of?: string | null;
  prefix_length?: number;
  current_activity?: string;
  /** Model expected value — the waterfall's starting point. */
  base_value?: number | null;
  /** This case's prediction — the waterfall's end point. */
  predicted_value?: number | null;
  top_contributions: FeatureContribution[];
  model_info?: Record<string, unknown>;
}

/** Per-kind model metrics — shape varies by model kind, kept open. */
export interface ModelMetrics {
  /** The backend sends both the validation_* names and these short ones. */
  validation_auc?: number;
  validation_mae_seconds?: number;
  validation_accuracy?: number;
  auc?: number;
  mae?: number;
  accuracy?: number;
  f1?: number;
  rmse?: number;
  [key: string]: number | undefined;
}

/** Health/metadata for one trained predictive model. */
export interface ModelHealthEntry {
  kind: string;
  trained: boolean;
  trained_at?: string | null;
  n_cases?: number | null;
  metrics: ModelMetrics;
  content_hash?: string | null;
  serializer?: string | null;
}

/** Response for GET /predict/model-health/{event_log_id}. */
export interface ModelHealthResponse {
  event_log_id: string;
  models: ModelHealthEntry[];
}

// ─── Request option shapes ───────────────────────────────────────────────────

export interface CasesAtRiskParams {
  slaHours: number;
  riskThreshold?: number;
  /** ISO datetime; omit to let the server pick (and return) a cutoff. */
  asOf?: string;
}

export interface ExplainParams {
  kind?: string;
  topN?: number;
  slaThreshold?: number;
  /** ISO datetime: explain the case as it was at this cutoff. */
  asOf?: string;
}
