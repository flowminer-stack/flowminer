// The process discovery agent: what it suggests and what a trial showed.
// Mirrors backend/app/services/process_finder/plan.py and trial.py.

export interface PlanEvent {
  name?: string | null;
  name_column?: string | null;
  time_column: string;
  clock_column?: string | null;
  where_column?: string | null;
  where_values?: string[] | null;
}

export interface PlanTable {
  table: string;
  case_id_column: string;
  joins: { table: string; left_on: string[]; right_on: string[] }[];
  events: PlanEvent[];
  resource_column?: string | null;
  keep_columns: string[];
  why?: string | null;
}

export interface DiscoveryPlan {
  name: string;
  summary: string;
  case_label: string;
  tables: PlanTable[];
  /** Names to show in place of the source's own. */
  labels: Record<string, string>;
  /** Codes whose name is a guess of the AI, and the value in their rows it
   *  is based on. */
  guessed?: Record<string, { column: string; value: string }>;
  /** Steps left out, by the source's name. */
  hidden_steps: string[];
}

export interface DiscoveryProposal {
  plan: DiscoveryPlan;
  questions?: { question: string; options: string[] }[];
  other_processes?: { name: string; description: string }[];
}

export interface DiscoveryReport {
  cases_tried: number;
  cases_found: number;
  events: number;
  events_per_case: number;
  step_count: number;
  steps: { step: string; label: string; events: number; cases: number; tables: string[] }[];
  tables: { table: string; cases_found: number; events: number; joins: { table: string; matched: number }[] }[];
  examples: {
    case_id: string;
    total: number;
    events: { time: string; step: string; label: string; table: string; resource: string | null }[];
  }[];
  warnings: string[];
}

export type DiscoveryStatus = 'queued' | 'running' | 'ready' | 'failed' | 'cancelled';

export interface DiscoveryRun {
  id: string;
  project_id: string;
  connector_id: string | null;
  status: DiscoveryStatus;
  goal: string | null;
  share_values: boolean;
  source_names: string[];
  steps: { at: string; text: string; by?: 'user' }[];
  proposal: DiscoveryProposal | null;
  report: DiscoveryReport | null;
  error: string | null;
  event_log_id: string | null;
  created_at: string | null;
}

export interface DiscoveryStart {
  project_id: string;
  connector_id?: string;
  files?: { path: string; name: string }[];
  goal?: string;
  /** What the company does. Kept on the project. */
  business?: string;
  share_values?: boolean;
}

export interface DiscoveryBuilt {
  event_log_id: string | null;
  connector_id: string | null;
  connector_type?: string;
  total_events?: number;
  total_cases?: number;
}
