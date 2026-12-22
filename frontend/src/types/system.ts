// ─── Log Builder (multi-table) ────────────────────────────────────────────────

// A single join applied while assembling a wide table from multiple
// staging sources. `right_source` is either a 0-based index into the
// build request's `additional_sources` array or an explicit staging
// path string. Keys must exist on both sides; if `right_on` is omitted
// the join uses `left_on` for both sides.
export interface LogBuilderJoin {
  right_source: number | string;
  left_on: string[];
  right_on?: string[];
  how?: 'left' | 'inner' | 'right' | 'outer';
  suffixes?: [string, string];
}

export interface LogBuilderEventSpec {
  /** A fixed name for the event. */
  activity_name?: string;
  /** Or the column that names it, for a table with a row per event. */
  activity_column?: string;
  timestamp_column: string;
  /** The time of day, when the table keeps it apart from the date. */
  time_column?: string;
}

/** One table with events, plus what joins onto it. */
export interface LogBuilderTable {
  staging_path: string;
  case_id_column?: string;
  events: LogBuilderEventSpec[];
  resource_column?: string | null;
  passthrough_columns?: string[];
  additional_sources?: string[];
  joins?: LogBuilderJoin[];
  object_type_columns?: string[];
  /** The object type of a column, where it isn't the column's own name. */
  object_type_names?: Record<string, string>;
}

export interface LogBuilderBuildRequest {
  project_id: string;
  name: string;
  staging_path: string;
  case_id_column: string;
  events: LogBuilderEventSpec[];
  resource_column?: string | null;
  passthrough_columns?: string[];
  // Multi-table assembly (additive, optional). Upload each extra table
  // via uploadRaw, collect the staging paths into `additional_sources`,
  // and reference them by index from each join's `right_source`.
  additional_sources?: string[];
  joins?: LogBuilderJoin[];
  /** Uploaded databases the tables came from; deleted after the build. */
  databases?: string[];
  /** Further tables with events of their own for the same log. */
  more_tables?: LogBuilderTable[];
}

export interface LogBuilderColumn {
  name: string;
  dtype: string;
  kind: 'text' | 'numeric' | 'datetime' | 'datetime_like' | 'clock';
  nunique: number;
  null_ratio: number;
  /** The kind of id, for a column unpacked from a list of ids in one cell. */
  list_of?: string | null;
}

export interface LogBuilderUploadResponse {
  staging_path: string;
  columns: LogBuilderColumn[];
  sample_rows: Record<string, unknown>[];
  total_rows: number;
}

/** One table of an uploaded SQLite database. */
export interface LogBuilderDatabaseTable {
  name: string;
  columns: { name: string; type: string }[];
  row_count: number;
  foreign_keys: { column: string; ref_table: string; ref_column: string }[];
  looks_like_event_log: boolean;
}

/** What uploading a SQLite database returns: its tables, to pick from. */
export interface LogBuilderDatabase {
  database: string;
  file_name: string;
  tables: LogBuilderDatabaseTable[];
}

export interface LogBuilderBuildResponse {
  event_log_id: string;
  total_events: number;
  total_cases: number;
  activities: string[];
}

// ─── System settings (admin-only) ─────────────────────────────────────────

export interface LLMConfigResponse {
  provider: string;
  provider_source: 'db' | 'env' | 'unset';
  model: string;
  model_source: 'db' | 'env' | 'unset';
  has_api_key: boolean;
  api_key_source: 'db' | 'env' | 'unset';
  api_key_preview: string | null;
  is_configured: boolean;
}

export interface LLMConfigUpdate {
  provider?: string;
  model?: string;
  /** Empty string clears the stored key; omit to leave alone. */
  api_key?: string;
}

export interface ComponentStatus {
  ok: boolean;
  detail: string;
}

export interface SystemHealthResponse {
  database: ComponentStatus;
  redis: ComponentStatus;
  encryption: ComponentStatus;
  llm_provider: ComponentStatus;
  smtp: ComponentStatus;
  upload_dir: ComponentStatus;
}
