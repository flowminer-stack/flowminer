// ─── Connector ───────────────────────────────────────────────────────────────
// Shapes for the connectors API v2 (docs/api/connectors-v2.md).

// Connector type ids. The runtime source of truth is the backend registry
// (GET /connectors/registry); this union mirrors the backend ConnectorType enum.
export type ConnectorTypeId =
  | 'postgresql'
  | 'mysql'
  | 'sqlserver'
  | 'oracle'
  | 'csv_watch'
  | 'api_endpoint'
  | 'jira'
  | 'github'
  | 'odoo'
  | 'zendesk'
  | 'sap'
  | 'salesforce'
  | 'servicenow'
  | 'snowflake'
  | 'bigquery'
  | 'workday'
  | 'oracle_fusion'
  | 'coupa'
  | 'ariba'
  | 'shopify';

export type ConnectorGroup = 'process_history' | 'business_system' | 'database' | 'generic';

export interface ColumnMappingKeys {
  case_id_column?: string;
  activity_column?: string;
  timestamp_column?: string;
  resource_column?: string;
  cost_column?: string;
}

export interface ConnectorTemplate {
  id: string;
  label: string;
  description: string;
  preset_config: Record<string, unknown>;
  preset_mapping: ColumnMappingKeys | null;
}

// One entry per pickable connector type, served by GET /connectors/registry.
export interface ConnectorRegistryEntry {
  id: ConnectorTypeId;
  label: string;
  description?: string;
  category: string;
  group?: ConnectorGroup;
  group_label?: string;
  /** `full` keeps every status change, `current` reads one row per record. */
  history?: 'full' | 'current' | null;
  /** True for databases, warehouses and REST: they have a "pick the data" step. */
  needs_pick?: boolean;
  /** Config key the pick step saves a picked table or object under, or null
   *  when the type has nothing to pick (the REST connector only previews). */
  object_field?: string | null;
  auth_fields?: string[];
  template?: ConnectorTemplate | null;
  default_mapping?: ColumnMappingKeys | null;
  mapping_mode: 'auto' | 'manual' | 'none';
  supports_incremental: boolean;
  /** The discovery agent can look through all its tables. */
  supports_discovery?: boolean;
  /** The connector makes the events itself, so its log needs no search. */
  known_plan?: boolean;
  config_schema: Record<string, unknown>;
  // Write-back (close-the-loop): whether this connector type can create a
  // ticket/issue/case in the external system, and a human label for it.
  supports_write_back?: boolean;
  write_back_label?: string | null;
}

export type SyncStatus = 'healthy' | 'failing' | 'syncing' | 'never_synced';
export type SyncRunStatus = 'queued' | 'running' | 'succeeded' | 'failed';
export type SyncStage = 'connecting' | 'fetching' | 'building_log' | 'computing_stats' | 'done';

export interface SyncRun {
  run_id: string;
  connector_id: string;
  status: SyncRunStatus;
  stage: SyncStage | null;
  rows: number;
  event_log_id: string | null;
  message: string | null;
  error: string | null;
  trigger: string;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface ConnectorEventLogSummary {
  id: string;
  name: string;
  total_cases: number | null;
  total_events: number | null;
  total_activities: number | null;
}

export interface Connector {
  id: string;
  project_id: string;
  name: string;
  connector_type: ConnectorTypeId;
  config: Record<string, unknown>;
  column_mapping: ColumnMappingKeys & Record<string, unknown>;
  schedule: string | null;
  last_sync: string | null;
  /** Old status field, kept as it was: active, inactive or error. */
  status: 'active' | 'inactive' | 'error';
  error_message: string | null;
  created_by: string;
  created_at: string;
  // Sources list (v2)
  sync_status?: SyncStatus;
  last_sync_at?: string | null;
  next_sync_at?: string | null;
  last_error?: string | null;
  event_log_id?: string | null;
  event_log?: ConnectorEventLogSummary | null;
  current_run?: SyncRun | null;
}

export interface ConnectorCreate {
  project_id: string;
  name: string;
  connector_type: ConnectorTypeId;
  config: Record<string, unknown>;
  column_mapping?: ColumnMappingKeys;
  schedule?: string | null;
}

export interface ConnectorUpdate {
  name?: string;
  config?: Record<string, unknown>;
  column_mapping?: ColumnMappingKeys;
  schedule?: string | null;
  status?: 'active' | 'inactive' | 'error';
}

// ─── Setup flow on an unsaved config ─────────────────────────────────────────

export interface UnsavedConfig {
  project_id: string;
  connector_type: ConnectorTypeId;
  config: Record<string, unknown>;
  /** With it, a secret left out or sent masked comes from this saved connector. */
  connector_id?: string | null;
}

export type SetupCheckStatus = 'passed' | 'failed' | 'skipped' | 'pending';

export interface SetupCheck {
  id: string;
  label: string;
  status: SetupCheckStatus;
  message: string | null;
  hint: string | null;
}

export interface TestConfigResult {
  success: boolean;
  message: string;
  checks: SetupCheck[];
}

export interface DiscoveredTable {
  name: string;
  row_count: number | null;
  looks_like_event_log: boolean;
  columns: { name: string; type: string }[];
}

export interface DiscoverResult {
  connector_type: string;
  error: string | null;
  tables: DiscoveredTable[];
}

export type RoleKey = 'case' | 'activity' | 'timestamp' | 'resource' | 'cost';

export interface RoleGuess {
  column: string | null;
  confidence: number;
  level: 'high' | 'review' | 'low' | 'none';
  reason: string;
}

export interface PreviewResult {
  connector_type?: string;
  table?: string | null;
  query?: string | null;
  columns: { name: string; type: string }[];
  rows: unknown[][];
  row_count: number;
  roles: Partial<Record<RoleKey, RoleGuess>>;
  suggested_mapping: ColumnMappingKeys;
  error: string | null;
}

// Schema introspection for a saved connector. `tables` is the v2 shape;
// `columns` is the flat list it always had.
export interface ConnectorSchemaResponse {
  connector_id: string;
  connector_type: string;
  columns: string[];
  tables?: DiscoveredTable[];
  schema: Record<string, unknown>;
  error: string | null;
}
