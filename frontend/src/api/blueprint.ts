import api from './http';
import { filterParams } from './mining';
import { filenameFrom } from './advancedAnalyses';
import type { ProcessFilter } from '@/types';

// GET /mining/blueprint/{id}: what to fix or automate first, ranked by what
// it could save in a year. See backend/app/services/blueprint.py for the maths.

export type BlueprintItemType = 'process_fix' | 'automation' | 'policy_conformance';
export type BlueprintEffort = 'low' | 'medium' | 'high';

export interface BlueprintAssumption {
  label: string;
  value: string;
  /** "measured from the log", "default, editable", "your input" or "fixed rule". */
  source: string;
}

export interface BlueprintItem {
  id: string;
  rank: number;
  type: BlueprintItemType;
  kind: 'wait' | 'rework' | 'automation' | 'conformance';
  title: string;
  why: string;
  activity: string | null;
  source_activity: string | null;
  evidence: { label: string; route: string; query: Record<string, string> };
  cases_affected: number;
  /** 0 to 1. */
  case_share: number;
  /** case: elapsed time cases spend; staff: hands-on work. */
  hours_kind: 'case' | 'staff';
  hours_per_year: number;
  hours_formula: string;
  /** Null when no matching rate is set. */
  saving_per_year: number | null;
  saving_formula: string | null;
  saving_basis: 'staff_rate' | 'delay_rate' | 'logged_cost' | null;
  /** Which rate to set to see money, when saving_per_year is null. */
  saving_missing: string | null;
  effort: BlueprintEffort;
  effort_reason: string;
  assumptions: BlueprintAssumption[];
  initiative: { metric: string; unit: string; baseline_value: number; target_value: number };
}

export interface BlueprintFactor {
  key: BlueprintFactorKey;
  label: string;
  value: number;
  default: number;
  source: string;
}

export type BlueprintFactorKey = 'wait_reduction' | 'rework_reduction' | 'automation_share' | 'conformance_reduction';

export interface BlueprintResponse {
  event_log_id: string;
  total_cases: number;
  span: { start: string | null; end: string | null; days: number; annual_factor: number; note: string };
  rates: {
    hourly_cost: number | null;
    delay_cost_per_day: number | null;
    has_cost_column: boolean;
    currency: string | null;
    configured: boolean;
  };
  factors: BlueprintFactor[];
  minutes_per_run: number | null;
  work_time_source: string;
  baseline: { mean_case_duration_seconds: number | null; rework_rate_pct: number };
  summary: {
    items: number;
    ranked_by: 'money' | 'hours';
    total_hours_per_year: number;
    case_hours_per_year: number;
    staff_hours_per_year: number;
    total_saving_per_year: number | null;
    priced_items: number;
    top3_share: number | null;
  };
  items: BlueprintItem[];
  skipped: { type: string; reason: string }[];
  notes: string[];
  cases_at_risk: {
    sla_seconds: number;
    open_cases: number;
    at_risk: number;
    as_of: string;
    evidence: { label: string; route: string; query: Record<string, string> };
  } | null;
  filtered: boolean;
}

/** What the user sets: rates, a currency label and the improvement factors. */
export interface BlueprintInputs {
  hourly_cost?: number | null;
  delay_cost_per_day?: number | null;
  minutes_per_run?: number | null;
  currency?: string;
  factors?: Partial<Record<BlueprintFactorKey, number>>;
}

function inputParams(inputs: BlueprintInputs): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (inputs.hourly_cost != null && inputs.hourly_cost > 0) out.hourly_cost = inputs.hourly_cost;
  if (inputs.delay_cost_per_day != null && inputs.delay_cost_per_day > 0) out.delay_cost_per_day = inputs.delay_cost_per_day;
  if (inputs.minutes_per_run != null && inputs.minutes_per_run > 0) out.minutes_per_run = inputs.minutes_per_run;
  if (inputs.currency) out.currency = inputs.currency;
  for (const [k, v] of Object.entries(inputs.factors ?? {})) if (v != null) out[k] = v;
  return out;
}

export const blueprint = {
  get: async (eventLogId: string, inputs: BlueprintInputs, filters?: ProcessFilter): Promise<BlueprintResponse> => {
    const r = await api.get<BlueprintResponse>(`/mining/blueprint/${eventLogId}`, {
      params: filterParams(filters, inputParams(inputs)),
    });
    return r.data;
  },
  downloadPdf: async (eventLogId: string, inputs: BlueprintInputs, filters?: ProcessFilter): Promise<void> => {
    const r = await api.get(`/mining/blueprint/${eventLogId}/pdf`, {
      params: filterParams(filters, inputParams(inputs)),
      responseType: 'blob',
    });
    const url = URL.createObjectURL(r.data);
    const a = document.createElement('a');
    a.href = url;
    // The server names the file after the log; the id is only a fallback.
    a.download = filenameFrom(r.headers?.['content-disposition'], `blueprint_${eventLogId}.pdf`);
    a.click();
    URL.revokeObjectURL(url);
  },
};
