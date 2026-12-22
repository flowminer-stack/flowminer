import { useEffect, useMemo, useRef, useState, type ReactElement } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import clsx from 'clsx';
import { Check, Lock, Minus, Plug, X } from 'lucide-react';
import { connectors as connectorsApi } from '@/api/client';
import type { Connector, ConnectorTypeId, SetupCheck, TestConfigResult } from '@/types';
import { Button, ButtonLink, EmptyState, Select, useLockProps } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { useAuthStore, useCanWrite, useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import {
  DB_DIALECTS,
  fieldsFromSchema,
  formSpec,
  presetMapping,
  type FieldSpec,
} from '../catalog';
import { FOOT_BTN, SourceMark, StepList, WizardFooter, WizardShell } from '../WizardShell';
import { dataPath, nextStep, stepPath, useFlowData, useRegistry } from './useFlowData';
import { FlowError } from './FlowError';
import { useWriteLock } from '@/store/authStore';
import { Callout } from '@/components/patterns';

// Step 2, ConnConnect: the form on the left, the four setup checks on the
// right. Nothing is saved until every check passes. The same screen edits a
// saved source: secrets stay stored unless typed again.

const ALLOWLIST_VAR = 'FLOWMINER_CONNECTOR_ALLOWED_NETWORKS';
const ALLOWLIST_DOCS = 'https://github.com/flowminer-stack/flowminer/blob/main/docs/api/connectors-v2.md#private-networks';

/**
 * The address a private-network refusal names ("Host 10.0.0.5 resolves to a
 * non-public address", "Hostname db resolves to non-public address
 * 10.0.0.5"), as the one-address network an admin can allow.
 */
function allowlistEntry(text: string): { address: string; cidr: string; loopback: boolean } | null {
  const m =
    /non-public address ([0-9A-Fa-f:.]+)/.exec(text) ?? /Host ([0-9A-Fa-f:.]+) resolves to a non-public/.exec(text);
  if (!m) return null;
  const address = m[1].replace(/[.:]+$/, '');
  const v6 = address.includes(':');
  if (!v6 && !/^\d{1,3}(\.\d{1,3}){3}$/.test(address)) return null;
  return {
    address,
    cidr: `${address}/${v6 ? 128 : 32}`,
    loopback: v6 ? address === '::1' : address.startsWith('127.'),
  };
}
const CHECK_NAMES: [string, string][] = [
  ['reach', 'Reach the server'],
  ['sign_in', 'Sign in'],
  ['read', 'Read permission'],
  ['sample', 'Sample rows'],
];

type Values = Record<string, string>;

const INPUT =
  'h-10 w-full rounded-[9px] border bg-surface-2 px-3 text-[14px] text-fg placeholder:text-fg-faint focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent';

function isMasked(v: unknown) {
  return typeof v === 'string' && v.startsWith('***');
}

/** "Name: value" lines to a headers object (the REST connector wants an object). */
export function parseHeaders(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split('\n')) {
    const i = line.indexOf(':');
    if (i <= 0) continue;
    const k = line.slice(0, i).trim();
    const v = line.slice(i + 1).trim();
    if (k) out[k] = v;
  }
  return out;
}

function headersText(v: unknown): string {
  let obj = v;
  if (typeof v === 'string') {
    try {
      obj = JSON.parse(v);
    } catch {
      return '';
    }
  }
  if (!obj || typeof obj !== 'object') return '';
  return Object.entries(obj as Record<string, unknown>)
    .map(([k, val]) => `${k}: ${String(val)}`)
    .join('\n');
}

function initialValues(fields: FieldSpec[], saved: Connector | null): Values {
  const out: Values = {};
  for (const f of fields) {
    const raw = saved?.config?.[f.key];
    if (saved) {
      if (f.kind === 'password' || isMasked(raw)) out[f.key] = '';
      else if (f.kind === 'headers') out[f.key] = isMasked(raw) ? '' : headersText(raw);
      else out[f.key] = raw == null ? '' : String(raw);
    } else {
      out[f.key] = f.default == null ? '' : String(f.default);
    }
  }
  return out;
}

/** The config to send. A secret left empty on an edit is left out, so the
 *  backend keeps the stored one; a plain field emptied on an edit is removed. */
function buildConfig(fields: FieldSpec[], values: Values, type: ConnectorTypeId, saved: Connector | null, preset?: Record<string, unknown>) {
  const config: Record<string, unknown> = { ...(preset ?? {}) };
  for (const f of fields) {
    const v = (values[f.key] ?? '').trim();
    const secret = f.kind === 'password' || (f.kind === 'headers' && isMasked(saved?.config?.[f.key]));
    if (!v) {
      if (saved && !secret && saved.config?.[f.key] != null) config[f.key] = null;
      continue;
    }
    if (f.kind === 'number') config[f.key] = Number(v);
    else if (f.kind === 'headers') config[f.key] = parseHeaders(v);
    else config[f.key] = v;
  }
  if (DB_DIALECTS.includes(type)) config.dialect = type;
  return config;
}

function CheckRow({ check }: { check: SetupCheck | { id: string; label: string; status: 'pending'; message: null; hint: null } }) {
  const st = check.status;
  return (
    <li className="flex flex-col gap-1.5 border-t border-line-divider py-2.5">
      <span className="flex items-center gap-2.5">
        <span
          aria-hidden
          className={clsx(
            'box-border flex h-[22px] w-[22px] shrink-0 items-center justify-center rounded-full text-[12px] font-bold',
            st === 'passed' && 'bg-success text-white dark:text-surface-0',
            st === 'failed' && 'bg-accent-strong text-white dark:bg-accent dark:text-surface-0',
            st === 'skipped' && 'bg-surface-4 text-fg-muted',
            st === 'pending' && 'border-[1.5px] border-line-strong text-fg-faint',
          )}
        >
          {st === 'passed' ? <Check size={13} strokeWidth={3} /> : st === 'failed' ? <X size={13} strokeWidth={3} /> : st === 'skipped' ? <Minus size={12} strokeWidth={3} /> : null}
        </span>
        <span className="flex-1 text-[14px] font-medium">{check.label}</span>
        <span
          className={clsx(
            'text-[12.5px]',
            st === 'passed' && 'text-success',
            st === 'failed' && 'font-semibold text-accent-strong',
            (st === 'skipped' || st === 'pending') && 'text-fg-muted',
          )}
        >
          {st === 'passed' ? 'Passed' : st === 'failed' ? 'Failed' : st === 'skipped' ? 'Skipped' : 'Not run'}
        </span>
      </span>
      {check.message && st !== 'skipped' && (
        <span className={clsx('pl-8 text-[12.5px] leading-[1.45]', st === 'failed' ? 'text-accent-strong' : 'text-fg-secondary')}>{check.message}</span>
      )}
      {st === 'skipped' && check.id === 'sign_in' && (
        <span className="pl-8 text-[12.5px] leading-[1.45] text-fg-secondary">Skipped until the step above passes.</span>
      )}
    </li>
  );
}

// Names people type for a source that the app files under another id.
const TYPE_ALIASES: Record<string, ConnectorTypeId> = {
  postgres: 'postgresql',
  pg: 'postgresql',
  psql: 'postgresql',
  mssql: 'sqlserver',
  sql_server: 'sqlserver',
  azure_sql: 'sqlserver',
  mariadb: 'mysql',
  csv: 'csv_watch',
  rest: 'api_endpoint',
  api: 'api_endpoint',
  http: 'api_endpoint',
  sfdc: 'salesforce',
};

/** The id a typed source name stands for, or null when it is already an id. */
export function connectorAlias(type: string): string | null {
  const norm = type.trim().toLowerCase().replace(/[\s-]+/g, '_');
  const id = TYPE_ALIASES[norm] ?? norm;
  return id === type ? null : id;
}

// A source the registry doesn't list (a typo or an old link) gets a plain
// "we don't know it" screen instead of a form with nothing to fill in. An
// obvious alias (postgres, mssql) goes to the real source.
export default function ConnectStep() {
  const { projectId = '', type = '', connectorId } = useParams();
  const location = useLocation();
  const { registry } = useRegistry();
  const alias = connectorAlias(type);
  if (alias) {
    const parts = location.pathname.split('/');
    parts[parts.indexOf('connect') + 1] = alias;
    return <Navigate replace to={parts.join('/') + location.search} />;
  }
  if (!connectorId && registry && !registry.some((r) => r.id === type)) {
    return (
      <WizardShell closeTo={dataPath(projectId)} stepList={<span />}>
        <div className="mx-auto max-w-[640px]">
          <EmptyState
            icon={Plug}
            title="We don't know that source"
            description={
              <>
                There is no source called <span className="font-mono">{type}</span>. Pick one from the list of
                systems, databases and files you can connect.
              </>
            }
            action={
              <ButtonLink to={`/projects/${projectId}/connect`} variant="primary">
                See all sources
              </ButtonLink>
            }
          />
        </div>
      </WizardShell>
    );
  }
  return <ConnectForm />;
}

function ConnectForm() {
  const { projectId = '', type = '', connectorId } = useParams();
  const [search] = useSearchParams();
  const navigate = useNavigate();
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const testLock = useLockProps(writeLock);
  const addNotification = useUIStore((s) => s.addNotification);
  const flow = useFlowData(projectId, type, connectorId);
  const { project, entry, connector, steps } = flow;
  const ctype = type as ConnectorTypeId;
  const editing = !!connectorId;
  const fromTemplate = search.get('template');

  const spec = useMemo(() => formSpec(ctype), [ctype]);
  const fields = useMemo(() => (spec.fields.length ? spec.fields : fieldsFromSchema(entry)), [spec, entry]);
  const label = entry?.label ?? type;

  const [name, setName] = useState('');
  const [values, setValues] = useState<Values>({});
  const [showSecret, setShowSecret] = useState<Record<string, boolean>>({});
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [connString, setConnString] = useState<string | null>(null);
  const [missing, setMissing] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<TestConfigResult | null>(null);
  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [copiedLine, setCopiedLine] = useState(false);
  const isAdmin = useAuthStore((s) => s.user?.role === 'admin');
  const [configDirty, setConfigDirty] = useState(false);
  const inited = useRef(false);

  // Fill the form once: defaults for a new source, stored values for an edit.
  useEffect(() => {
    if (inited.current) return;
    if (editing && !connector) return;
    // Wait for the registry so the default name is the type's label.
    if (!flow.registry) return;
    inited.current = true;
    setValues(initialValues(fields, connector));
    setName(connector?.name ?? (fromTemplate && entry?.template ? entry.template.label : label));
  }, [editing, connector, fields, entry, label, fromTemplate, flow.registry]);

  const set = (key: string, v: string) => {
    setValues((prev) => ({ ...prev, [key]: v }));
    setConfigDirty(true);
    setMissing((m) => {
      if (!m.has(key)) return m;
      const n = new Set(m);
      n.delete(key);
      return n;
    });
    // A changed value needs a new test.
    if (result) setResult(null);
  };

  const applyConnString = (raw: string) => {
    setConnString(raw);
    try {
      const u = new URL(raw.trim());
      setValues((prev) => ({
        ...prev,
        ...(u.hostname && { host: u.hostname }),
        ...(u.port && { port: u.port }),
        ...(u.pathname.length > 1 && { database: decodeURIComponent(u.pathname.slice(1)) }),
        ...(u.username && { user: decodeURIComponent(u.username) }),
        ...(u.password && { password: decodeURIComponent(u.password) }),
      }));
      setConfigDirty(true);
      setResult(null);
    } catch {
      /* not a whole URI yet */
    }
  };

  const config = () => buildConfig(fields, values, ctype, connector, fromTemplate ? entry?.template?.preset_config : undefined);

  const requiredMissing = () => {
    const out = new Set<string>();
    for (const f of fields) {
      if (!f.required) continue;
      if ((values[f.key] ?? '').trim()) continue;
      // A stored secret counts as filled on an edit.
      if (editing && (f.kind === 'password' || isMasked(connector?.config?.[f.key]))) continue;
      out.add(f.key);
    }
    return out;
  };

  const runTest = async () => {
    const miss = requiredMissing();
    setMissing(miss);
    if (miss.size) {
      setError(`Fill in ${fields.filter((f) => miss.has(f.key)).map((f) => f.label.toLowerCase()).join(', ')} first.`);
      return;
    }
    setError(null);
    setTesting(true);
    setCopied(false);
    try {
      const r = await connectorsApi.testConfig({
        project_id: projectId,
        connector_type: ctype,
        config: config(),
        connector_id: connectorId ?? null,
      });
      setResult(r);
    } catch (e) {
      setError(apiErrorMessage(e, 'The test could not run.'));
    } finally {
      setTesting(false);
    }
  };

  const passed = !!result?.success;
  const failed = result && !result.success;
  const failedCheck = result?.checks.find((c) => c.status === 'failed');
  const failText = failedCheck ? `${failedCheck.hint ?? ''} ${failedCheck.message ?? ''} ${result?.message ?? ''}` : '';
  const allowlist = !!failedCheck && failText.includes(ALLOWLIST_VAR);
  const allowEntry = allowlist ? allowlistEntry(failText) : null;
  const envLine = `${ALLOWLIST_VAR}=${allowEntry?.cidr ?? '<address or network>'}`;
  const checks = result?.checks?.length
    ? result.checks
    : CHECK_NAMES.map(([id, l]) => ({ id, label: l, status: 'pending' as const, message: null, hint: null }));

  const next = nextStep(steps, 'connect');
  // A new source goes to the AI first. Picking and mapping by hand is a link
  // on that page.
  const toDiscover = !editing && !!entry?.supports_discovery;
  const nextLabel = toDiscover ? (entry?.known_plan ? 'Save and show my process' : 'Save and find my process') : next === 'data' ? 'Save and pick data' : next === 'map' ? 'Save and map columns' : 'Save and start first sync';
  // On an edit, a name-only change needs no test.
  const needsTest = !editing || configDirty;
  const canSave = canWrite && !!name.trim() && (!needsTest || passed) && !saving;

  const save = async (goNext: boolean) => {
    if (!canSave) return;
    setSaving(true);
    setError(null);
    try {
      let saved: Connector;
      if (editing && connector) {
        saved = await connectorsApi.update(connector.id, {
          name: name.trim(),
          ...(configDirty && { config: config() }),
        });
      } else {
        const preset = presetMapping(entry);
        saved = await connectorsApi.create({
          project_id: projectId,
          name: name.trim(),
          connector_type: ctype,
          config: config(),
          ...(preset && { column_mapping: preset }),
        });
      }
      if (!goNext) {
        addNotification({ type: 'success', title: 'Source saved', message: `${saved.name} is up to date.` });
        navigate(dataPath(projectId));
        return;
      }
      navigate(toDiscover ? `/projects/${projectId}/discover?connector=${saved.id}&new=1` : stepPath(projectId, ctype, saved.id, next));
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not save this source.'));
      setSaving(false);
    }
  };

  const copyEnvLine = async () => {
    try {
      await navigator.clipboard.writeText(envLine);
      setCopiedLine(true);
    } catch {
      setCopiedLine(false);
    }
  };

  const copyForAdmin = async () => {
    const host = values.host || values.url || values.instance_url || values.base_url || 'the server';
    const text = allowEntry
      ? `Please allow FlowMiner to reach ${host}. Add ${allowEntry.cidr} to ${ALLOWLIST_VAR} in the FlowMiner server's .env (after a comma if it already has a value), then restart the backend.`
      : `Please allow FlowMiner to reach ${host}. Add its address or network to ${ALLOWLIST_VAR} on the FlowMiner server and restart it.`;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  const hostFailed = failedCheck?.id === 'reach';
  const main = fields.filter((f) => !f.advanced);
  const advanced = fields.filter((f) => f.advanced);

  const renderField = (f: FieldSpec) => {
    const id = `cf-${f.key}`;
    const v = values[f.key] ?? '';
    const bad = missing.has(f.key) || (hostFailed && ['host', 'url', 'instance_url', 'base_url', 'subdomain', 'shop_domain', 'account'].includes(f.key));
    const stored = editing && (f.kind === 'password' || isMasked(connector?.config?.[f.key]));
    const help = stored ? 'Saved. Leave empty to keep it, or type a new one.' : f.help;
    const border = bad ? 'border-accent' : 'border-line-strong';
    return (
      <div key={f.key} className="flex min-w-0 flex-col gap-1.5">
        <label htmlFor={id} className="text-[13.5px] font-medium">
          {f.label}
          {f.required && !stored && <span className="sr-only"> (required)</span>}
        </label>
        {f.kind === 'password' ? (
          <div className={clsx('flex h-10 items-center overflow-hidden rounded-[9px] border bg-surface-2 focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent', border)}>
            <input
              id={id}
              type={showSecret[f.key] ? 'text' : 'password'}
              value={v}
              autoComplete="new-password"
              placeholder={stored ? '••••••••' : f.placeholder}
              onChange={(e) => set(f.key, e.target.value)}
              aria-invalid={bad || undefined}
              className="h-[38px] min-w-0 flex-1 border-0 bg-transparent px-3 text-[14px] text-fg outline-none placeholder:text-fg-faint"
            />
            <button
              type="button"
              onClick={() => setShowSecret((s) => ({ ...s, [f.key]: !s[f.key] }))}
              className="h-[38px] border-0 border-l border-line-divider bg-surface-1 px-3 text-[12.5px] text-fg hover:bg-surface-3"
              aria-label={`${showSecret[f.key] ? 'Hide' : 'Show'} ${f.label.toLowerCase()}`}
            >
              {showSecret[f.key] ? 'Hide' : 'Show'}
            </button>
          </div>
        ) : f.kind === 'select' ? (
          <Select
            id={id}
            aria-label={f.label}
            value={v}
            onChange={(e) => set(f.key, e.target.value)}
            controlClassName={bad ? 'border-accent' : undefined}
            options={f.options?.map((o) => ({ value: o.value, label: o.label }))}
          />
        ) : f.kind === 'textarea' || f.kind === 'headers' ? (
          <textarea
            id={id}
            rows={f.kind === 'headers' ? 3 : 5}
            value={v}
            placeholder={stored ? 'Saved. Leave empty to keep them.' : f.placeholder}
            onChange={(e) => set(f.key, e.target.value)}
            aria-invalid={bad || undefined}
            className={clsx(INPUT, border, 'h-auto resize-y py-2 font-mono text-[13px]')}
          />
        ) : (
          <input
            id={id}
            type="text"
            inputMode={f.kind === 'number' ? 'numeric' : undefined}
            value={v}
            placeholder={f.placeholder}
            onChange={(e) => set(f.key, e.target.value)}
            aria-invalid={bad || undefined}
            className={clsx(INPUT, border, (f.mono || f.kind === 'number') && 'font-mono')}
          />
        )}
        {help && <span className="text-[12.5px] text-fg-muted">{help}</span>}
      </div>
    );
  };

  // Pair half-width fields into rows, the way the artboard lays them out.
  const renderFields = (list: FieldSpec[]) => {
    const rows: ReactElement[] = [];
    for (let i = 0; i < list.length; i++) {
      const f = list[i];
      const n = list[i + 1];
      if (f.half && n?.half) {
        const cols =
          f.half === 'wide' && n.half === 'narrow'
            ? 'sm:grid-cols-[minmax(0,3fr)_minmax(0,1fr)]'
            : f.half === 'narrow' && n.half === 'wide'
              ? 'sm:grid-cols-[minmax(0,1fr)_minmax(0,3fr)]'
              : 'sm:grid-cols-2';
        rows.push(
          <div key={f.key} className={clsx('grid grid-cols-1 items-start gap-3', cols)}>
            {renderField(f)}
            {renderField(n)}
          </div>,
        );
        i++;
      } else {
        rows.push(renderField(f));
      }
    }
    return rows;
  };

  if (flow.error && !project) {
    return (
      <WizardShell closeTo={dataPath(projectId)} stepList={<span />}>
        <div className="mx-auto max-w-[1040px]">
          <FlowError message={flow.error} />
        </div>
      </WizardShell>
    );
  }

  const backTo = editing ? dataPath(projectId) : `/projects/${projectId}/connect`;

  return (
    <WizardShell
      projectName={project?.name}
      closeTo={dataPath(projectId)}
      stepList={<StepList steps={steps} current="connect" />}
      footer={
        <WizardFooter
          back={
            <Link to={backTo} className={clsx('inline-flex items-center border border-line-strong bg-surface-2 text-fg no-underline hover:bg-surface-3', FOOT_BTN)}>
              Back
            </Link>
          }
          note={!needsTest ? 'Name changes save without a test.' : passed ? 'All checks passed.' : 'Run the test to continue.'}
        >
          {editing && (
            <Button variant={steps.length > 3 ? 'secondary' : 'primary'} className={FOOT_BTN} lockReason={writeLock} disabled={!canSave} onClick={() => save(false)}>
              Save changes
            </Button>
          )}
          {(!editing || steps.length > 3) && (
            <Button variant="primary" className={FOOT_BTN} lockReason={writeLock} disabled={!canSave} onClick={() => save(true)}>
              {saving ? 'Saving…' : editing ? (next === 'data' ? 'Save and pick data' : next === 'map' ? 'Save and check columns' : 'Save and sync') : nextLabel}
            </Button>
          )}
        </WizardFooter>
      }
    >
      {flow.loading && !project ? (
        <LoadingSpinner text="Loading…" />
      ) : (
        <div className="mx-auto flex max-w-[1040px] flex-col gap-[18px]">
          <div className="flex flex-wrap items-center gap-3">
            <SourceMark type={type} label={label} size={40} />
            <div className="flex min-w-0 flex-col gap-0.5">
              <h1 className="m-0 text-[24px] font-semibold tracking-[-0.02em]">{editing ? `Edit ${connector?.name ?? label}` : `Connect ${label}`}</h1>
              <span className="text-[14px] text-fg-secondary">{spec.lead}</span>
            </div>
            {!editing && (
              <Link to={`/projects/${projectId}/connect`} className="ml-auto text-[13px] text-fg-secondary no-underline hover:text-accent-strong">
                Change source
              </Link>
            )}
          </div>

          {!canWrite && writeLock && <Callout icon={<Lock size={15} />}>{writeLock}</Callout>}
          {error && <FlowError message={error} />}

          <div className="flex flex-wrap items-start gap-4">
            <section aria-label="Connection details" className="flex min-w-0 flex-[1_1_520px] flex-col gap-[18px] rounded-[14px] border border-line bg-surface-2 p-[22px] max-sm:p-4">
              <div className="flex flex-col gap-1.5">
                <label htmlFor="cf-name" className="text-[13.5px] font-medium">
                  Name for this source
                </label>
                <input id="cf-name" type="text" value={name} onChange={(e) => setName(e.target.value)} className={clsx(INPUT, 'border-line-strong')} />
                <span className="text-[12.5px] text-fg-muted">Only you and your team see this.</span>
              </div>
              {connString !== null && (
                <div className="flex flex-col gap-1.5">
                  <label htmlFor="cf-uri" className="text-[13.5px] font-medium">
                    Connection string
                  </label>
                  <input
                    id="cf-uri"
                    type="text"
                    value={connString}
                    onChange={(e) => applyConnString(e.target.value)}
                    placeholder={`${type}://user:password@host:port/database`}
                    className={clsx(INPUT, 'border-line-strong font-mono text-[13px]')}
                  />
                  <span className="text-[12.5px] text-fg-muted">We split it into the fields below. The string itself isn't saved.</span>
                </div>
              )}
              {renderFields(main)}
              {advanced.length > 0 && (
                <div className="flex flex-col gap-[18px]">
                  <button
                    type="button"
                    aria-expanded={showAdvanced}
                    onClick={() => setShowAdvanced((s) => !s)}
                    className="self-start border-0 bg-transparent p-0 text-[13px] text-info underline-offset-2 hover:underline"
                  >
                    {showAdvanced ? 'Hide more settings' : 'More settings'}
                  </button>
                  {showAdvanced && renderFields(advanced)}
                </div>
              )}
              {spec.connectionString && connString === null && (
                <button
                  type="button"
                  onClick={() => setConnString('')}
                  className="self-start border-0 bg-transparent p-0 text-[13px] text-info underline underline-offset-2"
                >
                  Paste a connection string instead
                </button>
              )}
            </section>

            <aside aria-label="Connection test" className="box-border flex min-w-0 flex-[1_1_300px] flex-col gap-3.5 rounded-[14px] border border-line bg-surface-2 p-5 md:max-w-[380px]">
              <div className="flex flex-col gap-0.5">
                <h2 className="m-0 text-[16px] font-semibold">Test before saving</h2>
                <span className="text-[13px] text-fg-secondary">
                  {editing ? 'Changed connection details are tested before they are saved.' : 'Nothing is saved until all four checks pass.'}
                </span>
              </div>
              <ul className="m-0 flex list-none flex-col gap-0.5 p-0" aria-live="polite">
                {checks.map((c) => (
                  <CheckRow key={c.id} check={c} />
                ))}
              </ul>
              {failed && (
                <>
                  <div className="flex flex-col gap-2 rounded-[10px] bg-accent-soft p-3 text-accent-strong">
                    {allowlist && isAdmin ? (
                      <>
                        <span className="text-[13px] leading-normal">
                          <b className="font-semibold">Allow this network first.</b>{' '}
                          {allowEntry ? `${allowEntry.address} is a private address. ` : 'The server is on a private address. '}
                          FlowMiner only connects to private addresses listed in {ALLOWLIST_VAR}. Add this line to your{' '}
                          <code className="font-mono text-[12px]">.env</code>, then restart the backend:
                        </span>
                        <code className="block overflow-x-auto whitespace-nowrap rounded-[7px] bg-surface-2 px-2.5 py-1.5 font-mono text-[12px] text-fg">
                          {envLine}
                        </code>
                        <span className="text-[12.5px] leading-normal">
                          {allowEntry
                            ? `If the variable already has a value, add ${allowEntry.cidr} to the end, after a comma.`
                            : 'If the variable already has a value, add the new entry to the end, after a comma.'}
                          {allowEntry?.loopback &&
                            ` ${allowEntry.address} is the FlowMiner server itself. If the database runs on the machine that hosts FlowMiner's containers, use host.docker.internal or that machine's network address as the host instead.`}
                        </span>
                        <span className="flex flex-wrap items-center gap-3">
                          <button
                            type="button"
                            onClick={copyEnvLine}
                            className="h-[30px] rounded-[7px] border border-accent/40 bg-surface-2 px-2.5 text-[12.5px] text-accent-strong hover:bg-surface-1"
                          >
                            {copiedLine ? 'Copied' : 'Copy the line'}
                          </button>
                          <a href={ALLOWLIST_DOCS} target="_blank" rel="noreferrer" className="text-[12.5px] text-accent-strong underline underline-offset-2">
                            How private networks work
                          </a>
                        </span>
                      </>
                    ) : allowlist ? (
                      <>
                        <span className="text-[13px] leading-normal">
                          <b className="font-semibold">Your admin needs to allow this network.</b> The server is on a private address FlowMiner
                          isn't allowed to reach yet. Ask them to add it to <code className="font-mono text-[12px]">{ALLOWLIST_VAR}</code>.
                        </span>
                        <button
                          type="button"
                          onClick={copyForAdmin}
                          className="h-[30px] self-start rounded-[7px] border border-accent/40 bg-surface-2 px-2.5 text-[12.5px] text-accent-strong hover:bg-surface-1"
                        >
                          {copied ? 'Copied' : 'Copy message for your admin'}
                        </button>
                      </>
                    ) : (
                      <span className="text-[13px] leading-normal">
                        <b className="font-semibold">{failedCheck ? `${failedCheck.label} failed.` : 'The test failed.'}</b>{' '}
                        {failedCheck?.hint ?? result?.message}
                      </span>
                    )}
                  </div>
                  <span className="text-[12.5px] text-fg-muted">Everything you typed is kept. Fix it and test again.</span>
                </>
              )}
              <button
                type="button"
                onClick={runTest}
                disabled={testing}
                {...testLock.props}
                className="h-10 rounded-[9px] border border-fg bg-surface-2 text-[14px] font-medium text-fg hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-surface-2 aria-disabled:cursor-not-allowed aria-disabled:opacity-50 aria-disabled:hover:bg-surface-2"
              >
                {testing ? 'Testing…' : !result ? 'Test connection' : failed ? 'Test again' : 'Run the test again'}
                {testLock.description}
              </button>
            </aside>
          </div>
        </div>
      )}
    </WizardShell>
  );
}
