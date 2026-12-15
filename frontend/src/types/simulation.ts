// ─── Simulation ──────────────────────────────────────────────────────────────

export interface SimulationModification {
  type: 'duration_scale' | 'remove_activity' | 'adjust_frequency';
  activity: string;
  value: number;
}

export interface SimulationActivityStats {
  name: string;
  frequency: number;
  /** Mean seconds from this activity's event to the next event in the case. */
  avg_duration: number;
}

export interface SimulationStats {
  total_cases: number;
  total_events: number;
  avg_case_duration: number;
  median_case_duration: number;
  avg_events_per_case: number;
  activities: SimulationActivityStats[];
}

export interface SimulationResponse {
  /** The replayed cases without modifications (the baseline). */
  original: SimulationStats;
  /** The same cases with the modifications applied. */
  simulated: SimulationStats;
  improvement: {
    avg_duration_change_pct: number;
    /** 90% bootstrap interval for the change, over the replayed cases. */
    avg_duration_change_pct_low?: number;
    avg_duration_change_pct_high?: number;
    case_count_change: number;
    activities_removed: string[];
  };
  /** Cases in the whole log. */
  log_cases?: number;
  /** Cases replayed (a random sample when `sampled`). */
  simulated_cases?: number;
  sampled?: boolean;
}

// ─── Discrete-Event Simulation (DES) ─────────────────────────────────────────

export interface DESActivityDuration {
  mean: number;
  std: number;
  samples: number[];
  count: number;
}

export interface DESResourcePool {
  /** Defaults to the most steps the pool held at once in the log. */
  capacity: number;
  cases_handled: number;
  observed_concurrency?: number;
}

export interface DESParameters {
  arrival_distribution: {
    kind: 'exponential' | 'empirical';
    lambda: number;
    mean_inter_arrival_s: number;
    samples?: number[];
  };
  activity_durations: Record<string, DESActivityDuration>;
  gateway_probabilities: Record<string, Record<string, number>>;
  resource_pools: Record<string, DESResourcePool>;
  hourly_calendar: Record<string, number>;
  act_resource_map: Record<string, string | null>;
  start_activities: string[];
  sink_activities: string[];
  start_distribution?: Record<string, number>;
  end_probabilities?: Record<string, number>;
  edge_durations?: Record<string, Record<string, number[]>>;
  observed?: DESObserved;
  total_cases_observed: number;
}

export interface DESScenario {
  arrival_rate_multiplier?: number;
  activity_duration_overrides?: Record<string, number>;
  activity_automation?: Record<string, boolean>;
  resource_pool_overrides?: Record<string, number>;
  new_resources?: Array<{ name: string; capacity: number }>;
}

export interface DESSummary {
  avg_case_duration_s: number;
  p50: number;
  p90: number;
  p95: number;
  throughput_cases_per_day: number;
  max_concurrent_cases: number;
  resource_utilization: Record<string, number>;
}

/** The log's own outcome, in the units of DESSummary. */
export interface DESObserved {
  avg_case_duration_s: number;
  p50: number;
  p90: number;
  p95: number;
  throughput_cases_per_day: number;
}

export interface DESSimulationResult {
  summary: DESSummary;
  /** No changes, with the same random draws as the scenario. */
  baseline: DESSummary;
  delta: Record<string, number>;
  /** Lowest and highest per-replication delta, in percent. */
  delta_range?: Record<string, [number, number]>;
  observed?: DESObserved | null;
  runs: number;
}
