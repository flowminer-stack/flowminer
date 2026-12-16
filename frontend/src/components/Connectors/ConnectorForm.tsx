import React, { useState, useEffect, useRef } from 'react';
import clsx from 'clsx';
import {
  Database,
  Loader2,
  CheckCircle,
  XCircle,
  Save,
  Zap,
  Clock,
  Columns,
  ArrowLeft,
  ArrowRight,
  Check,
  Pencil,
} from 'lucide-react';
import { parseCronToHuman } from '../../utils/format';
import { connectors as connectorsApi } from '@/api/client';
import type { Connector as SavedConnector, ConnectorRegistryEntry, Project } from '@/types';
import { apiErrorMessage } from '@/utils/apiError';
import { validateConfig, type ConfigProblem } from './validation';
import {
  Connector,
  ConnectorType,
  commonCrons,
  types as connectorTypes,
  AUTO_MAPPED_TYPES,
  MANUAL_MAPPED_TYPES,
  ColumnField,
  ConnectorTypeSelector,
  DatabaseConfig,
  CsvWatchConfig,
  ApiEndpointConfig,
  JiraConfig,
  GithubConfig,
  OdooConfig,
  ZendeskConfig,
  SapConfig,
  SalesforceConfig,
  ServiceNowConfig,
  SnowflakeConfig,
  BigQueryConfig,
  WorkdayConfig,
  CoupaConfig,
  AribaConfig,
  OracleFusionConfig,
  ShopifyConfig,
} from './panels';

interface ConnectorFormProps {
  connector?: Connector;
  /** Projects the user can add a connector to. */
  projects?: Project[];
  /** The project preselected for a new connector. */
  defaultProjectId?: string;
  /**
   * Save the connector. Resolve with the saved connector, or reject with the
   * API error so the form can show the server's message and stay open.
   */
  onSave: (data: any) => Promise<SavedConnector | void>;
  onCancel: () => void;
}

const ConnectorForm: React.FC<ConnectorFormProps> = ({
  connector,
  projects = [],
  defaultProjectId,
  onSave,
  onCancel,
}) => {
  const [name, setName] = useState(connector?.name || '');
  const [type, setType] = useState<ConnectorType>(
    (connector?.type as ConnectorType) || 'postgresql'
  );

  // Backend-driven connector catalogue. Drives the type picker so a connector
  // registered on the backend appears here without a frontend edit. Best-effort
  // — the picker falls back to the static type list if this never resolves.
  const [registry, setRegistry] = useState<ConnectorRegistryEntry[]>([]);
  useEffect(() => {
    connectorsApi
      .getRegistry()
      .then(setRegistry)
      .catch(() => {
        /* fall back to the static type list */
      });
  }, []);

  // Database config
  const [host, setHost] = useState(connector?.config?.host || 'localhost');
  const [port, setPort] = useState(connector?.config?.port || '5432');
  const [database, setDatabase] = useState(connector?.config?.database || '');
  const [username, setUsername] = useState(connector?.config?.user || '');
  const [password, setPassword] = useState(connector?.config?.password || '');
  const [query, setQuery] = useState(connector?.config?.query || '');
  const [showPassword, setShowPassword] = useState(false);

  // CSV Watch config
  const [filePath, setFilePath] = useState(connector?.config?.file_path || '');
  const [delimiter, setDelimiter] = useState(connector?.config?.delimiter || ',');
  const [encoding, setEncoding] = useState(connector?.config?.encoding || 'utf-8');

  // API Endpoint config
  const [apiUrl, setApiUrl] = useState(connector?.config?.url || '');
  const [apiMethod, setApiMethod] = useState(connector?.config?.method || 'GET');
  const [apiHeaders, setApiHeaders] = useState(connector?.config?.headers || '');
  const [apiBody, setApiBody] = useState(connector?.config?.body || '');
  const [apiAuth, setApiAuth] = useState(connector?.config?.auth_type || 'none');
  const [apiToken, setApiToken] = useState(connector?.config?.token || '');
  const [apiDataPath, setApiDataPath] = useState(connector?.config?.data_path || '');
  const [apiPaginationType, setApiPaginationType] = useState(connector?.config?.pagination?.type || 'none');
  const [apiPageSize, setApiPageSize] = useState(connector?.config?.pagination?.page_size ?? 100);

  // Jira config
  const [jiraInstanceUrl, setJiraInstanceUrl] = useState(connector?.config?.url || '');
  const [jiraEmail, setJiraEmail] = useState(connector?.config?.email || '');
  const [jiraApiToken, setJiraApiToken] = useState(connector?.config?.api_token || '');
  const [jiraProjectKey, setJiraProjectKey] = useState(connector?.config?.project_key || '');
  const [jiraMaxResults, setJiraMaxResults] = useState(connector?.config?.max_results ?? 1000);

  // GitHub config
  const [githubToken, setGithubToken] = useState(connector?.config?.token || '');
  const [githubOwner, setGithubOwner] = useState(connector?.config?.owner || '');
  const [githubRepo, setGithubRepo] = useState(connector?.config?.repo || '');
  const [githubEventType, setGithubEventType] = useState(connector?.config?.event_type || 'pull_requests');
  const [githubMaxItems, setGithubMaxItems] = useState(connector?.config?.max_items ?? 500);

  // Odoo config
  const [odooHost, setOdooHost] = useState(connector?.config?.host || 'localhost');
  const [odooPort, setOdooPort] = useState(connector?.config?.port ?? 5432);
  const [odooDatabase, setOdooDatabase] = useState(connector?.config?.database || '');
  const [odooUser, setOdooUser] = useState(connector?.config?.user || 'odoo');
  const [odooPassword, setOdooPassword] = useState(connector?.config?.password || '');
  const [odooModel, setOdooModel] = useState(connector?.config?.model || 'sale.order');

  // Zendesk config
  const [zendeskSubdomain, setZendeskSubdomain] = useState(connector?.config?.subdomain || '');
  const [zendeskEmail, setZendeskEmail] = useState(connector?.config?.email || '');
  const [zendeskApiToken, setZendeskApiToken] = useState(connector?.config?.api_token || '');
  const [zendeskMaxTickets, setZendeskMaxTickets] = useState(connector?.config?.max_tickets ?? 1000);

  // Shopify config
  const [shopDomain, setShopDomain] = useState(
    (connector?.config?.shop_domain || '').replace(/\.myshopify\.com$/, ''),
  );
  const [shopifyAccessToken, setShopifyAccessToken] = useState(connector?.config?.access_token || '');
  const [shopifyWebhookSecret, setShopifyWebhookSecret] = useState(connector?.config?.webhook_secret || '');
  const [shopifyLookbackDays, setShopifyLookbackDays] = useState(connector?.config?.lookback_days ?? 90);
  const [shopifyMaxOrders, setShopifyMaxOrders] = useState(connector?.config?.max_orders ?? 5000);

  // ERP / SaaS connector configs (SAP, Salesforce, ServiceNow, Snowflake,
  // BigQuery, and the generic ones). Stored as free-form objects to avoid
  // proliferating individual state variables — each sub-component patches
  // into a typed key via the shared `erpConfig` updater.
  const [erpConfig, setErpConfig] = useState<Record<string, any>>(
    connector?.config ?? {}
  );

  const handleErpConfigChange = (key: string, value: any) => {
    setErpConfig((prev) => ({ ...prev, [key]: value }));
  };

  // Column mapping
  const [caseIdCol, setCaseIdCol] = useState(connector?.config?.case_id_column || '');
  const [activityCol, setActivityCol] = useState(connector?.config?.activity_column || '');
  const [timestampCol, setTimestampCol] = useState(connector?.config?.timestamp_column || '');

  // Discovered columns from schema endpoint (populated after a successful test)
  const [schemaColumns, setSchemaColumns] = useState<string[]>([]);
  const [schemaFetching, setSchemaFetching] = useState(false);

  // Schedule
  const [schedule, setSchedule] = useState(connector?.schedule || '0 * * * *');
  const [customCron, setCustomCron] = useState(false);

  // Which project a new connector belongs to. The API requires it, and the
  // CSV path and network checks are made against this project.
  const [projectId, setProjectId] = useState(defaultProjectId ?? '');
  useEffect(() => {
    // Projects can load after the form opens.
    if (!projectId && projects.length > 0) {
      setProjectId(defaultProjectId && projects.some((p) => p.id === defaultProjectId) ? defaultProjectId : projects[0].id);
    }
  }, [projects, defaultProjectId, projectId]);

  // Validation and save state
  const [submitted, setSubmitted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  // Set once a new connector is saved. The form then offers the connection
  // test, which only works on a saved connector, and stays open for it.
  const [created, setCreated] = useState<SavedConnector | null>(null);

  // Test state
  const [testStatus, setTestStatus] = useState<'idle' | 'testing' | 'success' | 'error'>('idle');
  const [testMessage, setTestMessage] = useState('');

  // Wizard step. Editing an existing connector jumps straight to the connect
  // step — the source is already chosen.
  const STEPS = [
    { id: 'source', label: 'Choose source' },
    { id: 'connect', label: 'Connect' },
    { id: 'finalize', label: 'Finish' },
  ] as const;
  const [step, setStep] = useState(connector ? 1 : 0);
  const [editingSchedule, setEditingSchedule] = useState(false);
  // A new step starts at the top of the dialog. Without this a step opens at
  // the scroll position of the one before it (the Next button sits low).
  const formRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    formRef.current?.closest('[data-modal-body]')?.scrollTo({ top: 0 });
  }, [step]);

  const typeLabel = (t: ConnectorType) =>
    connectorTypes.find((x) => x.value === t)?.label ?? t;

  const getDefaultPort = (t: ConnectorType) => {
    switch (t) {
      case 'postgresql': return '5432';
      case 'mysql': return '3306';
      case 'sqlserver': return '1433';
      case 'oracle': return '1521';
      default: return '';
    }
  };

  const handleTypeChange = (newType: ConnectorType) => {
    // Auto-suggest a friendly name when the field is empty or still holds the
    // previously-selected type's default — so most users never touch it.
    setName((prev) =>
      !prev.trim() || prev === typeLabel(type) ? typeLabel(newType) : prev,
    );
    setType(newType);
    setPort(getDefaultPort(newType));
    setTestStatus('idle');
    setSchemaColumns([]);
  };

  // Advance from the source step, filling a default name if the user left it
  // blank, so the wizard never blocks on a field they don't care about.
  const goToConnect = () => {
    if (!name.trim()) setName(typeLabel(type));
    setStep(1);
  };

  const buildConfig = () => {
    const config: Record<string, any> = {
      case_id_column: caseIdCol,
      activity_column: activityCol,
      timestamp_column: timestampCol,
    };

    if (['postgresql', 'mysql', 'sqlserver', 'oracle'].includes(type)) {
      // The DatabaseConfig backend model reads `dialect` (defaults to postgres)
      // and `user` — emit both so mysql/sqlserver/oracle pick the right driver.
      Object.assign(config, {
        dialect: type,
        host,
        port: Number(port),
        database,
        user: username,
        password,
        query,
      });
    } else if (type === 'csv_watch') {
      Object.assign(config, { file_path: filePath, delimiter, encoding });
    } else if (type === 'api_endpoint') {
      Object.assign(config, {
        url: apiUrl,
        method: apiMethod,
        headers: apiHeaders,
        ...(apiMethod === 'POST' ? { body: apiBody } : {}),
        auth_type: apiAuth,
        token: apiToken,
        data_path: apiDataPath,
        // ApiEndpointConfig reads a nested pagination object, not flat keys.
        pagination: { type: apiPaginationType, page_size: Number(apiPageSize) },
      });
    } else if (type === 'jira') {
      Object.assign(config, {
        url: jiraInstanceUrl,
        email: jiraEmail,
        api_token: jiraApiToken,
        project_key: jiraProjectKey,
        max_results: Number(jiraMaxResults),
      });
    } else if (type === 'github') {
      Object.assign(config, {
        token: githubToken,
        owner: githubOwner,
        repo: githubRepo,
        event_type: githubEventType,
        max_items: Number(githubMaxItems),
      });
    } else if (type === 'odoo') {
      Object.assign(config, {
        host: odooHost,
        port: Number(odooPort),
        database: odooDatabase,
        user: odooUser,
        password: odooPassword,
        model: odooModel,
      });
    } else if (type === 'zendesk') {
      Object.assign(config, {
        subdomain: zendeskSubdomain,
        email: zendeskEmail,
        api_token: zendeskApiToken,
        max_tickets: Number(zendeskMaxTickets),
      });
    } else if (type === 'shopify') {
      const domain = shopDomain.trim().replace(/\.myshopify\.com$/, '');
      Object.assign(config, {
        shop_domain: domain ? `${domain}.myshopify.com` : '',
        access_token: shopifyAccessToken,
        ...(shopifyWebhookSecret ? { webhook_secret: shopifyWebhookSecret } : {}),
        lookback_days: Number(shopifyLookbackDays),
        max_orders: Number(shopifyMaxOrders),
      });
    } else {
      // ERP / SaaS types managed by erpConfig (SAP, Salesforce, ServiceNow,
      // Snowflake, BigQuery, Workday, Coupa, Ariba, Oracle Fusion).
      Object.assign(config, erpConfig);
    }

    return config;
  };

  // The API tests a saved connector against its stored config. There is no
  // test for an unsaved form, so a new connector is tested right after it is
  // created (see the "created" screen).
  const handleTest = async () => {
    const id = created?.id ?? connector?.id;
    if (!id) return;
    setTestStatus('testing');
    setTestMessage('');
    setSchemaColumns([]);
    try {
      const result = await connectorsApi.test(id);
      if (!result.success) {
        setTestStatus('error');
        setTestMessage(result.message || 'Connection failed');
        return;
      }
      setTestStatus('success');
      setTestMessage(result.message || 'Connection successful');

      // After a successful test, fetch the schema so the column-mapping
      // dropdowns can be filled in when editing.
      if (connector?.id) {
        setSchemaFetching(true);
        try {
          const resp = await connectorsApi.getSchema(connector.id);
          if (resp.columns.length > 0) {
            setSchemaColumns(resp.columns);
          }
        } catch {
          // Schema fetch is best-effort; fall back to free-text silently.
        } finally {
          setSchemaFetching(false);
        }
      }
    } catch (err) {
      setTestStatus('error');
      setTestMessage(apiErrorMessage(err, 'Connection test failed.'));
    }
  };

  // Check the form against the registry schema before moving on, so a missing
  // field is caught on the step where it is typed.
  const connectProblems = (): ConfigProblem[] =>
    validateConfig(
      registry.find((r) => r.id === type),
      buildConfig(),
    );
  const checkConnectStep = (): boolean => {
    setSubmitted(true);
    return connectProblems().length === 0 && !!name.trim();
  };
  // Once the user has tried to continue, keep the list current as they type.
  const problems = submitted ? connectProblems() : [];
  const nameError = submitted && !name.trim();

  const goToFinish = () => {
    if (checkConnectStep()) setStep(2);
  };

  const handleSave = async () => {
    // Re-check: the user can edit the step-1 fields after reaching step 2.
    if (!checkConnectStep()) {
      setStep(1);
      return;
    }
    if (!projectId) {
      setSaveError('Pick the project this connector belongs to.');
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      const saved = await onSave({
        name,
        type,
        config: buildConfig(),
        schedule,
        project_id: projectId,
      });
      if (saved) {
        setCreated(saved);
        setTestStatus('idle');
        setTestMessage('');
      }
    } catch (err) {
      setSaveError(apiErrorMessage(err, 'Could not create the connector.'));
    } finally {
      setSaving(false);
    }
  };

  const isDatabase = ['postgresql', 'mysql', 'sqlserver', 'oracle'].includes(type);
  const isManualMapped = MANUAL_MAPPED_TYPES.includes(type);
  const isAutoMapped = AUTO_MAPPED_TYPES.includes(type);

  const togglePassword = () => setShowPassword(!showPassword);

  return (
    <div ref={formRef} className="bg-surface-2 rounded-xl border border-line overflow-hidden">
      {/* Header */}
      <div className="px-6 py-4 border-b border-line bg-surface-1/50">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-accent/10 flex items-center justify-center">
            <Database className="w-5 h-5 text-accent" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-fg">
              {connector ? 'Edit Connector' : 'New Connector'}
            </h2>
            <p className="text-[12px] text-fg-muted">
              {created
                ? 'Connector saved. Test the connection to make sure it works.'
                : step === 0
                ? 'Pick where your event data lives — we’ll guide you the rest of the way'
                : step === 1
                  ? `Connect to ${typeLabel(type)}`
                  : 'Review and finish — almost there'}
            </p>
          </div>
        </div>

        {/* Stepper — matches the upload flow's step indicator for consistency */}
        <div className="mt-4 flex items-center gap-2">
          {STEPS.map((s, index) => (
            <div key={s.id} className="flex items-center gap-2">
              <div
                className={clsx(
                  'flex h-8 w-8 items-center justify-center rounded-full text-sm font-semibold transition-colors',
                  index <= step ? 'bg-accent text-surface-0' : 'bg-tint text-fg-muted',
                )}
              >
                {index < step ? <Check size={16} /> : index + 1}
              </div>
              <span
                className={clsx(
                  'text-[12px] font-medium',
                  index <= step ? 'text-fg' : 'text-fg-faint',
                )}
              >
                {s.label}
              </span>
              {index < STEPS.length - 1 && (
                <div
                  className={clsx(
                    'mx-2 h-px w-8',
                    index < step ? 'bg-accent' : 'bg-tint',
                  )}
                />
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="p-6 space-y-6">
        {/* ───────────── CREATED · TEST IT ───────────── */}
        {created && (
          <div className="space-y-4">
            <div className="flex items-center gap-3 rounded-xl border border-line bg-surface-1 p-4">
              <CheckCircle className="h-5 w-5 shrink-0 text-success" />
              <div className="min-w-0">
                <p className="truncate text-[13px] font-semibold text-fg">
                  {created.name} is created
                </p>
                <p className="text-[12px] text-fg-muted">
                  Test the connection now. A failed test doesn't undo the save. You can fix the
                  details later and test again from the connector list.
                </p>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <button
                onClick={handleTest}
                disabled={testStatus === 'testing'}
                className={clsx(
                  'flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium border transition-all',
                  testStatus === 'testing'
                    ? 'bg-surface-1 text-fg-faint border-line cursor-wait'
                    : 'btn-primary',
                )}
              >
                {testStatus === 'testing' ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Zap className="w-4 h-4" />
                )}
                Test connection
              </button>
              <TestResult status={testStatus} message={testMessage} />
            </div>
          </div>
        )}

        {/* ───────────── STEP 0 · CHOOSE SOURCE ───────────── */}
        {!created && step === 0 && (
          <ConnectorTypeSelector value={type} onChange={handleTypeChange} registry={registry} />
        )}

        {/* ───────────── STEP 1 · CONNECT ───────────── */}
        {!created && step === 1 && (
          <>
        {/* Name */}
        <div>
          <label className="block text-[12px] font-medium text-fg-muted mb-1.5">
            Name this connection
          </label>
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g., Production Database"
            className={clsx('input w-full', nameError && 'border-danger')}
            aria-invalid={nameError || undefined}
          />
          {nameError && <p className="mt-1 text-[11px] text-danger">Give the connection a name.</p>}
        </div>

        {/* Database config */}
        {isDatabase && (
          <DatabaseConfig
            host={host}
            setHost={setHost}
            port={port}
            setPort={setPort}
            database={database}
            setDatabase={setDatabase}
            username={username}
            setUsername={setUsername}
            password={password}
            setPassword={setPassword}
            query={query}
            setQuery={setQuery}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
            getDefaultPort={getDefaultPort}
            type={type}
          />
        )}

        {/* Snowflake config */}
        {type === 'snowflake' && (
          <SnowflakeConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* BigQuery config */}
        {type === 'bigquery' && (
          <BigQueryConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
          />
        )}

        {/* SAP config */}
        {type === 'sap' && (
          <SapConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Salesforce config */}
        {type === 'salesforce' && (
          <SalesforceConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* ServiceNow config */}
        {type === 'servicenow' && (
          <ServiceNowConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Workday config */}
        {type === 'workday' && (
          <WorkdayConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Coupa config */}
        {type === 'coupa' && (
          <CoupaConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* SAP Ariba config */}
        {type === 'ariba' && (
          <AribaConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Oracle Fusion config */}
        {type === 'oracle_fusion' && (
          <OracleFusionConfig
            config={erpConfig}
            onChange={handleErpConfigChange}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* CSV Watch config */}
        {type === 'csv_watch' && (
          <CsvWatchConfig
            filePath={filePath}
            setFilePath={setFilePath}
            delimiter={delimiter}
            setDelimiter={setDelimiter}
            encoding={encoding}
            setEncoding={setEncoding}
          />
        )}

        {/* API Endpoint config */}
        {type === 'api_endpoint' && (
          <ApiEndpointConfig
            apiUrl={apiUrl}
            setApiUrl={setApiUrl}
            apiMethod={apiMethod}
            setApiMethod={setApiMethod}
            apiHeaders={apiHeaders}
            setApiHeaders={setApiHeaders}
            apiBody={apiBody}
            setApiBody={setApiBody}
            apiAuth={apiAuth}
            setApiAuth={setApiAuth}
            apiToken={apiToken}
            setApiToken={setApiToken}
            apiDataPath={apiDataPath}
            setApiDataPath={setApiDataPath}
            apiPaginationType={apiPaginationType}
            setApiPaginationType={setApiPaginationType}
            apiPageSize={apiPageSize}
            setApiPageSize={setApiPageSize}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Jira config */}
        {type === 'jira' && (
          <JiraConfig
            jiraInstanceUrl={jiraInstanceUrl}
            setJiraInstanceUrl={setJiraInstanceUrl}
            jiraEmail={jiraEmail}
            setJiraEmail={setJiraEmail}
            jiraApiToken={jiraApiToken}
            setJiraApiToken={setJiraApiToken}
            jiraProjectKey={jiraProjectKey}
            setJiraProjectKey={setJiraProjectKey}
            jiraMaxResults={jiraMaxResults}
            setJiraMaxResults={setJiraMaxResults}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* GitHub config */}
        {type === 'github' && (
          <GithubConfig
            githubToken={githubToken}
            setGithubToken={setGithubToken}
            githubOwner={githubOwner}
            setGithubOwner={setGithubOwner}
            githubRepo={githubRepo}
            setGithubRepo={setGithubRepo}
            githubEventType={githubEventType}
            setGithubEventType={setGithubEventType}
            githubMaxItems={githubMaxItems}
            setGithubMaxItems={setGithubMaxItems}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Odoo config */}
        {type === 'odoo' && (
          <OdooConfig
            odooHost={odooHost}
            setOdooHost={setOdooHost}
            odooPort={odooPort}
            setOdooPort={setOdooPort}
            odooDatabase={odooDatabase}
            setOdooDatabase={setOdooDatabase}
            odooUser={odooUser}
            setOdooUser={setOdooUser}
            odooPassword={odooPassword}
            setOdooPassword={setOdooPassword}
            odooModel={odooModel}
            setOdooModel={setOdooModel}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Zendesk config */}
        {type === 'zendesk' && (
          <ZendeskConfig
            zendeskSubdomain={zendeskSubdomain}
            setZendeskSubdomain={setZendeskSubdomain}
            zendeskEmail={zendeskEmail}
            setZendeskEmail={setZendeskEmail}
            zendeskApiToken={zendeskApiToken}
            setZendeskApiToken={setZendeskApiToken}
            zendeskMaxTickets={zendeskMaxTickets}
            setZendeskMaxTickets={setZendeskMaxTickets}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {/* Shopify config */}
        {type === 'shopify' && (
          <ShopifyConfig
            shopDomain={shopDomain}
            setShopDomain={setShopDomain}
            shopifyAccessToken={shopifyAccessToken}
            setShopifyAccessToken={setShopifyAccessToken}
            shopifyWebhookSecret={shopifyWebhookSecret}
            setShopifyWebhookSecret={setShopifyWebhookSecret}
            shopifyLookbackDays={shopifyLookbackDays}
            setShopifyLookbackDays={setShopifyLookbackDays}
            shopifyMaxOrders={shopifyMaxOrders}
            setShopifyMaxOrders={setShopifyMaxOrders}
            showPassword={showPassword}
            onTogglePassword={togglePassword}
          />
        )}

        {problems.length > 0 && (
          <div
            className="rounded-lg border border-danger/20 bg-danger/5 px-4 py-3 text-[12px] text-danger"
            role="alert"
          >
            <p className="font-medium">Fill in the missing details to continue.</p>
            <ul className="mt-1 list-disc pl-4">
              {problems.map((p) => (
                <li key={p.key}>{p.message}</li>
              ))}
            </ul>
          </div>
        )}

        {/* The API tests a saved connector only, so a new one is tested on
            the screen that follows "Create connector". */}
        {connector?.id ? (
          <div className="flex items-center gap-3">
            <button
              onClick={handleTest}
              disabled={testStatus === 'testing'}
              className={clsx(
                'flex items-center gap-2 px-4 py-2.5 rounded-lg text-sm font-medium border transition-all',
                testStatus === 'testing'
                  ? 'bg-surface-1 text-fg-faint border-line cursor-wait'
                  : 'btn-secondary',
              )}
            >
              {testStatus === 'testing' ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <Zap className="w-4 h-4" />
              )}
              Test Connection
            </button>
            <TestResult status={testStatus} message={testMessage} />
          </div>
        ) : (
          <p className="flex items-center gap-1.5 text-[11px] text-fg-faint">
            <Zap className="w-3 h-3" />
            FlowMiner tests the connection right after you create the connector.
          </p>
        )}
          </>
        )}

        {/* ───────────── STEP 2 · FINALIZE ───────────── */}
        {!created && step === 2 && (
          <>
        {/* Summary */}
        <div className="flex items-center gap-3 rounded-xl border border-line bg-surface-1 p-4">
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-accent/10 text-accent">
            <Database className="w-5 h-5" />
          </div>
          <div className="min-w-0">
            <p className="truncate text-[13px] font-semibold text-fg">
              {name || 'Untitled connection'}
            </p>
            <p className="text-[12px] text-fg-muted">
              {typeLabel(type)} · {parseCronToHuman(schedule)}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setStep(1)}
            className="btn-ghost ml-auto shrink-0 flex items-center gap-1.5 px-2.5 py-1.5 text-xs"
          >
            <Pencil className="w-3.5 h-3.5" />
            Edit
          </button>
        </div>

        {/* Project. The API needs it, and CSV paths and network targets are
            checked against it. */}
        {!connector && (
          <div>
            <label htmlFor="connector-project" className="block text-[12px] font-medium text-fg-muted mb-1.5">
              Project
            </label>
            {projects.length === 0 ? (
              <p className="text-[12px] text-fg-muted">
                You have no projects yet. Create a project first, then add the connector to it.
              </p>
            ) : (
              <select
                id="connector-project"
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                className="select w-full"
              >
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            )}
            <p className="mt-1 text-[11px] text-fg-faint">
              Imported event logs land in this project.
            </p>
          </div>
        )}

        {saveError && (
          <div
            className="rounded-lg border border-danger/20 bg-danger/5 px-4 py-3 text-[12px] text-danger"
            role="alert"
          >
            <p className="font-medium">The connector was not created.</p>
            <p className="mt-0.5">{saveError}</p>
            <p className="mt-1 text-fg-muted">
              Use Edit above to change the connection details, then try again.
            </p>
          </div>
        )}

        {/* Column mapping */}
        {isManualMapped && (
          <div className="space-y-3 p-4 bg-surface-1 rounded-xl border border-line">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-sm font-semibold text-fg-secondary">Column Mapping</h3>
                <p className="text-[12px] text-fg-faint mt-0.5">
                  {schemaColumns.length > 0
                    ? 'Columns discovered from connection — select from the dropdowns below'
                    : 'Specify the column names in your source data'}
                </p>
              </div>
              {schemaFetching && (
                <div className="flex items-center gap-1.5 text-xs text-fg-muted">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  Fetching columns…
                </div>
              )}
              {schemaColumns.length > 0 && !schemaFetching && (
                <div className="flex items-center gap-1.5 text-xs font-medium text-success bg-success/10 px-2 py-1 rounded-lg">
                  <Columns className="w-3.5 h-3.5" />
                  {schemaColumns.length} columns
                </div>
              )}
            </div>
            <div className="grid grid-cols-3 gap-4">
              <ColumnField
                label="Case ID Column"
                value={caseIdCol}
                onChange={setCaseIdCol}
                placeholder="case_id"
                columns={schemaColumns}
              />
              <ColumnField
                label="Activity Column"
                value={activityCol}
                onChange={setActivityCol}
                placeholder="activity"
                columns={schemaColumns}
              />
              <ColumnField
                label="Timestamp Column"
                value={timestampCol}
                onChange={setTimestampCol}
                placeholder="timestamp"
                columns={schemaColumns}
              />
            </div>
          </div>
        )}

        {isAutoMapped && (
          <div className="rounded-lg border border-line bg-success/5 px-4 py-3">
            <p className="text-[12px] text-success font-medium">Column mapping is automatic for this connector type — no configuration needed.</p>
          </div>
        )}

        {/* Schedule — collapsed to a friendly one-liner by default */}
        <div className="p-4 bg-surface-1 rounded-xl border border-line">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-fg-secondary flex items-center gap-2">
              <Clock className="w-4 h-4 text-fg-faint" />
              Syncs {parseCronToHuman(schedule).toLowerCase()}
            </h3>
            <button
              type="button"
              onClick={() => setEditingSchedule((v) => !v)}
              className="text-xs text-accent hover:text-accent-hover font-medium transition-colors"
            >
              {editingSchedule ? 'Done' : 'Change'}
            </button>
          </div>

          {editingSchedule && (
            <div className="mt-3 space-y-3">
              {!customCron ? (
                <div className="grid grid-cols-3 gap-2">
                  {commonCrons.map((cron) => (
                    <button
                      key={cron.value}
                      onClick={() => setSchedule(cron.value)}
                      className={clsx(
                        'px-3 py-2 rounded-lg text-xs font-medium border transition-all',
                        schedule === cron.value
                          ? 'bg-accent/10 text-accent border-line-strong'
                          : 'bg-surface-2 text-fg-muted border-line hover:border-line-strong'
                      )}
                    >
                      {cron.label}
                    </button>
                  ))}
                </div>
              ) : (
                <div>
                  <label className="block text-[11px] font-medium text-fg-faint mb-1">
                    Cron Expression
                  </label>
                  <input
                    type="text"
                    value={schedule}
                    onChange={(e) => setSchedule(e.target.value)}
                    placeholder="*/5 * * * *"
                    className="input w-full font-mono"
                  />
                </div>
              )}

              <button
                onClick={() => setCustomCron(!customCron)}
                className="text-xs text-accent hover:text-accent-hover font-medium transition-colors"
              >
                {customCron ? 'Use preset schedules' : 'Use custom cron expression'}
              </button>
            </div>
          )}
        </div>

          </>
        )}
      </div>

      {/* Footer · step-aware navigation */}
      <div className="px-6 py-4 border-t border-line bg-surface-1 flex items-center justify-between gap-3">
        {created ? (
          <>
            <span />
            <button
              onClick={onCancel}
              className="btn-primary flex items-center gap-1.5 px-5 py-2 text-sm font-semibold"
            >
              Done
            </button>
          </>
        ) : (
          <>
            <button
              onClick={step === 0 ? onCancel : () => setStep(step - 1)}
              disabled={saving}
              className="btn-ghost flex items-center gap-1.5 px-4 py-2 text-sm font-medium"
            >
              {step === 0 ? (
                'Cancel'
              ) : (
                <>
                  <ArrowLeft className="w-4 h-4" />
                  Back
                </>
              )}
            </button>

            {step < 2 ? (
              <button
                onClick={step === 0 ? goToConnect : goToFinish}
                className="btn-primary flex items-center gap-1.5 px-5 py-2 text-sm font-semibold"
              >
                Next
                <ArrowRight className="w-4 h-4" />
              </button>
            ) : (
              <button
                onClick={handleSave}
                disabled={!name.trim() || saving || (!connector && !projectId)}
                className={clsx(
                  'flex items-center gap-1.5 px-5 py-2 rounded-lg text-sm font-semibold transition-all',
                  name.trim() && !saving && (connector || projectId)
                    ? 'btn-primary'
                    : 'bg-tint text-fg-faint cursor-not-allowed'
                )}
              >
                {saving ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                {connector ? 'Update Connector' : saving ? 'Creating…' : 'Create Connector'}
              </button>
            )}
          </>
        )}
      </div>
    </div>
  );
};

function TestResult({
  status,
  message,
}: {
  status: 'idle' | 'testing' | 'success' | 'error';
  message: string;
}) {
  if (status === 'success') {
    return (
      <div className="flex items-center gap-1.5 text-xs font-medium text-success bg-success/10 px-3 py-1.5 rounded-lg" role="status">
        <CheckCircle className="w-4 h-4 shrink-0" />
        {message}
      </div>
    );
  }
  if (status === 'error') {
    return (
      <div className="flex items-center gap-1.5 text-xs font-medium text-danger bg-danger/10 px-3 py-1.5 rounded-lg" role="alert">
        <XCircle className="w-4 h-4 shrink-0" />
        {message}
      </div>
    );
  }
  return null;
}

export default ConnectorForm;
