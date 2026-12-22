// What the connection flow shows for each source: chooser groups, the
// "coming next" list, letter marks, and the connect form for each type.
// Field keys follow the backend config models (backend/app/services/
// connectors/config_schemas.py), so what the form sends is what the
// connector reads.

import type { ConnectorGroup, ConnectorRegistryEntry, ConnectorTypeId } from '@/types';

// ─── Chooser groups ──────────────────────────────────────────────────────────

export interface GroupCopy {
  title: string;
  tag?: string;
  tagTone?: 'success' | 'warning' | 'neutral';
  note: string;
}

export const GROUP_ORDER: ConnectorGroup[] = ['process_history', 'business_system', 'database', 'generic'];

export const GROUP_COPY: Record<ConnectorGroup, GroupCopy> = {
  process_history: {
    title: 'Process history',
    tag: 'Full history',
    tagTone: 'success',
    note: 'Every status change, so maps are complete.',
  },
  business_system: {
    title: 'Business systems',
    tag: 'Current status only',
    tagTone: 'warning',
    note: 'Today we read each record as it is now; full history is on the way.',
  },
  database: { title: 'Databases and warehouses', note: 'Pick a table or write a query, then map the columns.' },
  generic: { title: 'Anything else', note: 'For systems not listed.' },
};

/** Sources with no backend type yet. Shown greyed out in the chooser. */
export const COMING_NEXT = [
  'Azure DevOps',
  'GitLab',
  'S3, Azure or GCS files',
  'Webhook receiver',
  'HubSpot',
  'Dynamics 365',
  'NetSuite',
];

// ─── Letter marks ────────────────────────────────────────────────────────────
// The design draws each source as a coloured square with its first letter.
// Colours come from the token palette so both themes keep contrast.

export type MarkTone = 'info' | 'ink' | 'success' | 'accent' | 'warning' | 'muted';

const MARK_TONE: Partial<Record<ConnectorTypeId, MarkTone>> = {
  jira: 'info',
  github: 'ink',
  zendesk: 'success',
  shopify: 'success',
  odoo: 'info',
  sap: 'info',
  servicenow: 'muted',
  salesforce: 'info',
  workday: 'accent',
  coupa: 'info',
  ariba: 'warning',
  oracle_fusion: 'accent',
  postgresql: 'info',
  mysql: 'success',
  sqlserver: 'accent',
  oracle: 'accent',
  snowflake: 'info',
  bigquery: 'info',
  api_endpoint: 'muted',
  csv_watch: 'muted',
};

export function markTone(type: string): MarkTone {
  return MARK_TONE[type as ConnectorTypeId] ?? 'muted';
}

export const MARK_CLASS: Record<MarkTone, string> = {
  info: 'bg-info text-white dark:text-surface-0',
  ink: 'bg-ink text-ink-fg',
  success: 'bg-success text-white dark:text-surface-0',
  accent: 'bg-accent-strong text-white dark:bg-accent dark:text-surface-0',
  warning: 'bg-warning text-white dark:text-surface-0',
  muted: 'bg-fg-secondary text-surface-2',
};

// Fallback labels for when the registry hasn't loaded or for old rows.
export const TYPE_LABEL: Record<ConnectorTypeId, string> = {
  jira: 'Jira',
  github: 'GitHub',
  zendesk: 'Zendesk',
  shopify: 'Shopify',
  odoo: 'Odoo',
  sap: 'SAP',
  servicenow: 'ServiceNow',
  salesforce: 'Salesforce',
  workday: 'Workday',
  coupa: 'Coupa',
  ariba: 'Ariba',
  oracle_fusion: 'Oracle Fusion',
  postgresql: 'PostgreSQL',
  mysql: 'MySQL',
  sqlserver: 'SQL Server',
  oracle: 'Oracle',
  snowflake: 'Snowflake',
  bigquery: 'BigQuery',
  api_endpoint: 'REST API',
  csv_watch: 'CSV in a server folder',
};

export function typeLabel(type: string, registry?: ConnectorRegistryEntry[]): string {
  return registry?.find((r) => r.id === type)?.label ?? TYPE_LABEL[type as ConnectorTypeId] ?? type;
}

export const SQL_TYPES: ConnectorTypeId[] = ['postgresql', 'mysql', 'sqlserver', 'oracle', 'snowflake', 'bigquery'];
export const DB_DIALECTS: ConnectorTypeId[] = ['postgresql', 'mysql', 'sqlserver', 'oracle'];

/** What a template tile says the user needs to sign in. */
export const TEMPLATE_NEEDS: Partial<Record<ConnectorTypeId, string>> = {
  jira: 'Needs: URL, email and API token',
  github: 'Needs: an access token and the repository',
  zendesk: 'Needs: subdomain, email and API token',
  shopify: 'Needs: shop domain and an access token',
};

// ─── Connect form ────────────────────────────────────────────────────────────

export type FieldKind = 'text' | 'password' | 'number' | 'select' | 'textarea' | 'headers';

export interface FieldSpec {
  key: string;
  label: string;
  kind?: FieldKind;
  help?: string;
  placeholder?: string;
  options?: { value: string; label: string }[];
  /** Sits next to the following field on wide screens. */
  half?: 'wide' | 'narrow';
  required?: boolean;
  default?: string | number;
  /** Under "More settings". */
  advanced?: boolean;
  mono?: boolean;
}

export interface FormSpec {
  title?: string;
  /** Line under the "Connect X" heading. */
  lead: string;
  fields: FieldSpec[];
  /** Database forms offer "Paste a connection string instead". */
  connectionString?: boolean;
}

const READ_ONLY_DB = 'FlowMiner only reads. It never changes anything in your database.';
const SECRET_HELP = 'Stored encrypted. Never shown again after saving.';

const DEFAULT_PORT: Partial<Record<ConnectorTypeId, number>> = {
  postgresql: 5432,
  mysql: 3306,
  sqlserver: 1433,
  oracle: 1521,
};

function databaseSpec(type: ConnectorTypeId): FormSpec {
  const port = DEFAULT_PORT[type];
  const fields: FieldSpec[] = [
    {
      key: 'host',
      label: 'Server address',
      required: true,
      placeholder: 'db.example.com',
      help: 'Also called host.',
      half: 'wide',
    },
    { key: 'port', label: 'Port', kind: 'number', default: port, help: port ? `Usually ${port}.` : undefined, half: 'narrow' },
    { key: 'database', label: 'Database name', required: true },
    { key: 'user', label: 'Username', required: true, help: 'A read-only user is best.', half: 'wide' },
    { key: 'password', label: 'Password', kind: 'password', help: SECRET_HELP, half: 'wide' },
    { key: 'schema', label: 'Schema', advanced: true, help: 'Leave empty for the default schema.' },
    {
      key: 'incremental_column',
      label: 'Changed-at column',
      advanced: true,
      mono: true,
      help: 'A column that says when a row changed. With it, each sync after the first reads only new rows.',
    },
  ];
  if (type === 'sqlserver') {
    fields.push({ key: 'driver', label: 'ODBC driver', advanced: true, placeholder: 'ODBC Driver 18 for SQL Server' });
  }
  return { lead: READ_ONLY_DB, fields, connectionString: true };
}

const SPECS: Partial<Record<ConnectorTypeId, FormSpec>> = {
  snowflake: {
    lead: READ_ONLY_DB,
    fields: [
      { key: 'account', label: 'Account', required: true, placeholder: 'xy12345.eu-central-1', help: 'The part before .snowflakecomputing.com.' },
      { key: 'user', label: 'Username', required: true, half: 'wide' },
      { key: 'password', label: 'Password', kind: 'password', required: true, help: SECRET_HELP, half: 'wide' },
      { key: 'warehouse', label: 'Warehouse', required: true, half: 'wide' },
      { key: 'database', label: 'Database', required: true, half: 'wide' },
      { key: 'schema', label: 'Schema', default: 'PUBLIC' },
    ],
  },
  bigquery: {
    lead: 'FlowMiner only reads. It never changes anything in your project.',
    fields: [
      { key: 'project_id', label: 'Project ID', required: true, placeholder: 'my-gcp-project' },
      {
        key: 'credentials_json',
        label: 'Service account key',
        kind: 'textarea',
        required: true,
        mono: true,
        placeholder: '{ "type": "service_account", ... }',
        help: 'Paste the JSON key file. Stored encrypted. Never shown again after saving.',
      },
      { key: 'dataset', label: 'Default dataset', advanced: true },
    ],
  },
  jira: {
    lead: 'FlowMiner reads issues and their status history. It never changes anything in Jira.',
    fields: [
      { key: 'url', label: 'Jira address', required: true, placeholder: 'https://yourteam.atlassian.net' },
      { key: 'email', label: 'Email', required: true, help: 'The account the API token belongs to.', half: 'wide' },
      {
        key: 'api_token',
        label: 'API token',
        kind: 'password',
        required: true,
        help: 'Create one at id.atlassian.com under Security, API tokens.',
        half: 'wide',
      },
      { key: 'project_key', label: 'Project key', required: true, placeholder: 'SD', help: 'The letters before each issue number.' },
      { key: 'max_results', label: 'Most issues to read', kind: 'number', default: 1000, advanced: true },
    ],
  },
  github: {
    lead: 'FlowMiner reads pull requests or issues and their events. It never changes anything on GitHub.',
    fields: [
      { key: 'owner', label: 'Owner or organisation', required: true, half: 'wide' },
      { key: 'repo', label: 'Repository', required: true, half: 'wide' },
      {
        key: 'token',
        label: 'Access token',
        kind: 'password',
        required: true,
        help: 'A fine-grained token with read access to the repository.',
      },
      {
        key: 'event_type',
        label: 'Read',
        kind: 'select',
        default: 'pull_requests',
        options: [
          { value: 'pull_requests', label: 'Pull requests' },
          { value: 'issues', label: 'Issues' },
        ],
      },
      { key: 'max_items', label: 'Most items to read', kind: 'number', default: 500, advanced: true },
    ],
  },
  zendesk: {
    lead: 'FlowMiner reads tickets and their updates. It never changes anything in Zendesk.',
    fields: [
      { key: 'subdomain', label: 'Subdomain', required: true, placeholder: 'yourcompany', help: 'The part before .zendesk.com.' },
      { key: 'email', label: 'Email', required: true, half: 'wide' },
      {
        key: 'api_token',
        label: 'API token',
        kind: 'password',
        required: true,
        help: 'Admin Center, Apps and integrations, APIs.',
        half: 'wide',
      },
      { key: 'max_tickets', label: 'Most tickets to read', kind: 'number', default: 1000, advanced: true },
    ],
  },
  shopify: {
    lead: 'FlowMiner reads orders and their fulfilment. It never changes anything in your shop.',
    fields: [
      { key: 'shop_domain', label: 'Shop domain', required: true, placeholder: 'acme.myshopify.com' },
      {
        key: 'access_token',
        label: 'Admin API access token',
        kind: 'password',
        required: true,
        placeholder: 'shpat_...',
        help: SECRET_HELP,
      },
      { key: 'lookback_days', label: 'Days of history on the first sync', kind: 'number', default: 90, advanced: true },
      { key: 'max_orders', label: 'Most orders to read', kind: 'number', default: 5000, advanced: true },
      { key: 'webhook_secret', label: 'Webhook signing secret', kind: 'password', advanced: true },
    ],
  },
  servicenow: {
    lead: 'FlowMiner reads records and their change history. It never changes anything in ServiceNow.',
    fields: [
      { key: 'instance_url', label: 'Instance address', required: true, placeholder: 'https://yourinstance.service-now.com' },
      { key: 'username', label: 'Username', required: true, half: 'wide' },
      { key: 'password', label: 'Password', kind: 'password', required: true, help: SECRET_HELP, half: 'wide' },
      { key: 'table', label: 'Table', default: 'incident', mono: true, advanced: true },
      { key: 'limit', label: 'Most records to read', kind: 'number', default: 10000, advanced: true },
      { key: 'query', label: 'Encoded query', advanced: true, mono: true, placeholder: 'active=true' },
    ],
  },
  salesforce: {
    lead: 'FlowMiner reads records as they are now. It never changes anything in Salesforce.',
    fields: [
      { key: 'instance_url', label: 'Instance address', required: true, placeholder: 'https://yourorg.my.salesforce.com' },
      {
        key: 'object_type',
        label: 'Object',
        kind: 'select',
        advanced: true,
        default: 'Opportunity',
        options: [
          { value: 'Opportunity', label: 'Opportunities' },
          { value: 'Case', label: 'Cases' },
          { value: 'Lead', label: 'Leads' },
        ],
      },
      { key: 'username', label: 'Username', half: 'wide', help: 'Sign in with a username and password, plus the connected app below.' },
      { key: 'password', label: 'Password', kind: 'password', half: 'wide' },
      { key: 'security_token', label: 'Security token', kind: 'password', help: 'Only if your org asks for one.' },
      { key: 'client_id', label: 'Connected app client ID', half: 'wide' },
      { key: 'client_secret', label: 'Connected app client secret', kind: 'password', half: 'wide' },
      { key: 'access_token', label: 'Access token', kind: 'password', advanced: true, help: 'Instead of a username and password.' },
      { key: 'refresh_token', label: 'Refresh token', kind: 'password', advanced: true },
      { key: 'soql_query', label: 'SOQL query', kind: 'textarea', mono: true, advanced: true },
    ],
  },
  odoo: {
    lead: 'FlowMiner reads sales and purchase history from the Odoo database. It never changes anything.',
    fields: [
      { key: 'host', label: 'Server address', required: true, placeholder: 'odoo-db.example.com', half: 'wide' },
      { key: 'port', label: 'Port', kind: 'number', default: 5432, half: 'narrow' },
      { key: 'database', label: 'Database name', required: true },
      { key: 'user', label: 'Username', default: 'odoo', half: 'wide' },
      { key: 'password', label: 'Password', kind: 'password', required: true, help: SECRET_HELP, half: 'wide' },
      { key: 'model', label: 'Odoo model', default: 'sale.order', mono: true, advanced: true },
    ],
  },
  sap: {
    lead: 'FlowMiner reads through OData or RFC. It never changes anything in SAP.',
    fields: [
      {
        key: 'mode',
        label: 'Read',
        kind: 'select',
        advanced: true,
        default: 'odata',
        options: [
          { value: 'odata', label: 'An OData service' },
          { value: 'change_documents', label: 'Change documents (every field change)' },
          { value: 'rfc', label: 'An RFC function module' },
        ],
      },
      { key: 'base_url', label: 'OData address', placeholder: 'https://sap.example.com/sap/opu/odata/sap/...' },
      { key: 'username', label: 'Username', half: 'wide' },
      { key: 'password', label: 'Password', kind: 'password', half: 'wide' },
      { key: 'object_class', label: 'Object class', mono: true, placeholder: 'EINKBELEG', help: 'For change documents.', advanced: true },
      { key: 'entity_set', label: 'Entity set', mono: true, help: 'For OData. Leave empty to search all of them.', advanced: true },
      { key: 'query_filter', label: 'OData filter', mono: true, advanced: true },
      { key: 'limit', label: 'Most records to read', kind: 'number', default: 10000, advanced: true },
      { key: 'ashost', label: 'RFC app server', advanced: true },
      { key: 'sysnr', label: 'RFC system number', advanced: true },
      { key: 'client', label: 'RFC client', advanced: true },
      { key: 'function_module', label: 'RFC function module', advanced: true },
    ],
  },
  workday: {
    lead: 'FlowMiner reads records as they are now. It never changes anything in Workday.',
    fields: [
      { key: 'base_url', label: 'Base address', required: true, placeholder: 'https://wd1-impl-services1.workday.com' },
      { key: 'tenant', label: 'Tenant', required: true },
      { key: 'client_id', label: 'Client ID', required: true, half: 'wide' },
      { key: 'client_secret', label: 'Client secret', kind: 'password', required: true, half: 'wide' },
      { key: 'endpoint', label: 'Endpoint', default: 'common/v1/workers', mono: true, advanced: true },
      { key: 'limit', label: 'Most rows to read', kind: 'number', default: 10000, advanced: true },
    ],
  },
  coupa: {
    lead: 'FlowMiner reads records as they are now. It never changes anything in Coupa.',
    fields: [
      { key: 'instance_url', label: 'Instance address', required: true, placeholder: 'https://your-company.coupahost.com' },
      { key: 'api_key', label: 'API key', kind: 'password', required: true, help: SECRET_HELP },
      {
        key: 'resource',
        label: 'Read',
        kind: 'select',
        default: 'purchase_orders',
        advanced: true,
        options: [
          { value: 'purchase_orders', label: 'Purchase orders' },
          { value: 'requisitions', label: 'Requisitions' },
          { value: 'invoices', label: 'Invoices' },
          { value: 'approvals', label: 'Approvals' },
        ],
      },
      { key: 'limit', label: 'Most rows to read', kind: 'number', default: 10000, advanced: true },
    ],
  },
  ariba: {
    lead: 'FlowMiner reads records as they are now. It never changes anything in Ariba.',
    fields: [
      { key: 'base_url', label: 'API address', default: 'https://openapi.ariba.com' },
      { key: 'realm', label: 'Realm', required: true },
      { key: 'client_id', label: 'Client ID', required: true, half: 'wide' },
      { key: 'client_secret', label: 'Client secret', kind: 'password', required: true, half: 'wide' },
      { key: 'api_key', label: 'Application key', kind: 'password', required: true },
      { key: 'view', label: 'View', mono: true, placeholder: 'PurchaseOrderHeader', advanced: true },
      { key: 'limit', label: 'Most rows to read', kind: 'number', default: 10000, advanced: true },
    ],
  },
  oracle_fusion: {
    lead: 'FlowMiner reads records as they are now. It never changes anything in Oracle Fusion.',
    fields: [
      { key: 'base_url', label: 'Base address', required: true, placeholder: 'https://abc-prod.oraclecloud.com' },
      { key: 'username', label: 'Username', required: true, half: 'wide' },
      { key: 'password', label: 'Password', kind: 'password', required: true, half: 'wide' },
      { key: 'resource', label: 'Resource', default: 'purchaseOrders', mono: true, advanced: true },
      { key: 'query', label: 'Filter', mono: true, advanced: true },
      { key: 'limit', label: 'Most rows to read', kind: 'number', default: 10000, advanced: true },
    ],
  },
  api_endpoint: {
    lead: 'FlowMiner only sends the request you set up here. It reads the records from the answer.',
    fields: [
      { key: 'url', label: 'Address', required: true, placeholder: 'https://api.example.com/v1/events' },
      {
        key: 'method',
        label: 'Method',
        kind: 'select',
        default: 'GET',
        options: [
          { value: 'GET', label: 'GET' },
          { value: 'POST', label: 'POST' },
        ],
        half: 'narrow',
      },
      {
        key: 'data_path',
        label: 'Records path',
        mono: true,
        placeholder: 'data.items',
        help: 'Where the list of records sits in the answer. Leave empty if the answer is the list.',
        half: 'wide',
      },
      {
        key: 'headers',
        label: 'Headers',
        kind: 'headers',
        help: 'One per line, as Name: value. Sign-in headers are stored encrypted.',
        placeholder: 'Authorization: Bearer ...',
      },
    ],
  },
  csv_watch: {
    lead: 'FlowMiner reads a CSV file from this project\'s upload folder on the server.',
    fields: [
      {
        key: 'file_path',
        label: 'File',
        required: true,
        mono: true,
        placeholder: 'events.csv',
        help: 'A file name in the project\'s upload folder on the server.',
      },
      { key: 'delimiter', label: 'Delimiter', default: ',', half: 'narrow' },
      { key: 'encoding', label: 'Encoding', default: 'utf-8', half: 'narrow' },
    ],
  },
};

export function formSpec(type: ConnectorTypeId): FormSpec {
  if (DB_DIALECTS.includes(type)) return databaseSpec(type);
  return SPECS[type] ?? { lead: 'FlowMiner only reads from this source.', fields: [] };
}

/** Fields built from the registry's JSON Schema, for a type with no spec here. */
export function fieldsFromSchema(entry: ConnectorRegistryEntry | undefined): FieldSpec[] {
  const schema = entry?.config_schema as
    | { properties?: Record<string, { title?: string; description?: string; format?: string; type?: string; default?: unknown }>; required?: string[] }
    | undefined;
  if (!schema?.properties) return [];
  const required = new Set(schema.required ?? []);
  return Object.entries(schema.properties).map(([key, p]) => ({
    key,
    label: p.title ?? key,
    help: p.description,
    kind: p.format === 'password' ? 'password' : p.type === 'integer' ? 'number' : 'text',
    required: required.has(key),
    default: typeof p.default === 'string' || typeof p.default === 'number' ? p.default : undefined,
    advanced: !required.has(key) && p.format !== 'password',
  }));
}

// ─── Steps ───────────────────────────────────────────────────────────────────

export type StepId = 'source' | 'connect' | 'data' | 'map' | 'sync';

export const STEP_LABEL: Record<StepId, string> = {
  source: 'Source',
  connect: 'Connect',
  data: 'Data',
  map: 'Map',
  sync: 'Sync',
};

/**
 * The steps a source goes through. Databases and REST pick their data first.
 * A process template, or a type whose connector maps its own columns, goes
 * straight from connect to sync.
 */
export function stepsFor(entry: ConnectorRegistryEntry | undefined, type: ConnectorTypeId): StepId[] {
  const steps: StepId[] = ['source', 'connect'];
  const needsPick = entry?.needs_pick ?? (SQL_TYPES.includes(type) || type === 'api_endpoint');
  if (needsPick) steps.push('data');
  if (!presetMapping(entry)) steps.push('map');
  steps.push('sync');
  return steps;
}

/** The mapping a type brings with it: its template's, or its own default. */
export function presetMapping(entry: ConnectorRegistryEntry | undefined) {
  const m = entry?.template?.preset_mapping ?? entry?.default_mapping ?? null;
  if (!m || !m.case_id_column || !m.activity_column || !m.timestamp_column) return null;
  return m;
}

// ─── Schedules ───────────────────────────────────────────────────────────────

export type ScheduleChoice = 'off' | 'daily' | 'hourly' | 'custom';

export function scheduleChoice(schedule: string | null | undefined): ScheduleChoice {
  if (!schedule || schedule === 'off') return 'off';
  if (schedule === 'daily') return 'daily';
  if (schedule === 'hourly') return 'hourly';
  return 'custom';
}

export function scheduleLabel(schedule: string | null | undefined): string {
  const c = scheduleChoice(schedule);
  if (c === 'off') return 'Off';
  if (c === 'daily') return 'Daily';
  if (c === 'hourly') return 'Hourly';
  if (schedule === 'weekly') return 'Weekly';
  const every = /^(\d+)([mh])$/.exec(schedule ?? '');
  if (every) return `Every ${every[1]}${every[2] === 'm' ? ' min' : ' h'}`;
  return schedule ?? 'Custom';
}

export const SCHEDULE_NOTE: Record<ScheduleChoice, string> = {
  off: 'Off for now. You can sync by hand anytime from the project.',
  daily: 'Once a day, counted from the last sync. Times are in UTC.',
  hourly: 'Every hour, counted from the last sync.',
  custom: 'Every 30m or 2h, weekly, or a cron line such as 0 6 * * 1-5 (UTC).',
};

// ─── Times ───────────────────────────────────────────────────────────────────

/** The API sends UTC times; some databases drop the offset. Read a time with
 *  no offset as UTC rather than local time. */
export function serverTime(iso: string): Date {
  const hasZone = /([zZ]|[+-]\d{2}:?\d{2})$/.test(iso);
  return new Date(hasZone ? iso : `${iso}Z`);
}
