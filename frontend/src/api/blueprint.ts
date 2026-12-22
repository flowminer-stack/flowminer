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
  /** True for a wait that starts after the case had ended (only when return visits are included). */
  return_visit?: boolean;
  /** True for a long wait into the step that ends the case (only when those are included). */
  case_ending?: boolean;
  /** "Based on 3 cases of 1,050." when the item rests on too few cases to be sure. */
  sample_label?: string | null;
}

/** A wait that starts after the case had ended: time between visits, not a queue. */
export interface BlueprintReturnVisit {
  id: string;
  source_activity: string;
  activity: string;
  label: string;
  why: string;
  reason: string | null;
  cases_affected: number;
  case_share: number;
  avg_gap_seconds: number;
  median_gap_seconds: number;
  hours_per_year: number;
  included: boolean;
}

/** A long wait into the step that ends most cases: time until the case ends. */
export interface BlueprintCaseEnding {
  id: string;
  source_activity: string;
  activity: string;
  label: string;
  why: string;
  reason: string | null;
  cases_affected: number;
  case_share: number;
  avg_gap_seconds: number;
  median_gap_seconds: number;
  hours_per_year: number;
  included: boolean;
}

/** A step repeated by design, like a regular lab test: not rework. */
export interface BlueprintRoutineRepeat {
  id: string;
  activity: string;
  label: string;
  why: string;
  reason: string | null;
  cases_affected: number;
  case_share: number;
  repeats: number;
  hours_per_year: number;
  included: boolean;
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
  /** Left out of items and totals unless include_return_visits was set. */
  return_visits?: BlueprintReturnVisit[];
  return_visit_note?: string | null;
  include_return_visits?: boolean;
  /** Left out of items, totals and the rework rate unless include_routine_repeats was set. */
  routine_repeats?: BlueprintRoutineRepeat[];
  routine_repeat_note?: string | null;
  include_routine_repeats?: boolean;
  /** Left out of items and totals unless include_case_endings was set. */
  case_endings?: BlueprintCaseEnding[];
  /** "Time until discharge" or "Time until the case ends". */
  case_ending_label?: string | null;
  case_ending_note?: string | null;
  include_case_endings?: boolean;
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
  /** Rank time between visits like other waits. Off by default. */
  include_return_visits?: boolean;
  /** Rank steps repeated by design as rework. Off by default. */
  include_routine_repeats?: boolean;
  /** Rank the long waits into the step that ends the case. Off by default. */
  include_case_endings?: boolean;
}

function inputParams(inputs: BlueprintInputs): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  if (inputs.hourly_cost != null && inputs.hourly_cost > 0) out.hourly_cost = inputs.hourly_cost;
  if (inputs.delay_cost_per_day != null && inputs.delay_cost_per_day > 0) out.delay_cost_per_day = inputs.delay_cost_per_day;
  if (inputs.minutes_per_run != null && inputs.minutes_per_run > 0) out.minutes_per_run = inputs.minutes_per_run;
  if (inputs.currency) out.currency = inputs.currency;
  if (inputs.include_return_visits) out.include_return_visits = true;
  if (inputs.include_routine_repeats) out.include_routine_repeats = true;
  if (inputs.include_case_endings) out.include_case_endings = true;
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
