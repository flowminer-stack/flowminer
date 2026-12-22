import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import clsx from 'clsx';
import { Lock, Search, Sparkles } from 'lucide-react';
import { connectors as connectorsApi } from '@/api/client';
import type { ConnectorTypeId, DiscoverResult, PreviewResult } from '@/types';
import { Button, ButtonLink } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { useCanWrite } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import { SQL_TYPES } from '../catalog';
import { FOOT_BTN, StepList, WizardFooter, WizardShell } from '../WizardShell';
import { dataPath, nextStep, prevStep, stepPath, useFlowData } from './useFlowData';
import { FlowError } from './FlowError';
import { Callout } from '@/components/patterns';
import { ReplaceLogNotice, type SourceChange } from './ReplaceLogNotice';
import { useWriteLock } from '@/store/authStore';
import { plural } from '@/utils/format';

// Step 3, ConnPick (databases, warehouses and REST): pick a table or write a
// read-only query, and see its first 20 rows.

type Mode = 'table' | 'sql';

function tableMeta(cols: number, rows: number | null) {
  const c = `${cols} ${cols === 1 ? 'column' : 'columns'}`;
  return rows == null ? c : `${c} · about ${plural(rows, 'row')}`;
}

export function PreviewTable({ preview }: { preview: PreviewResult }) {
  return (
    <div className="max-h-[520px] overflow-auto">
      <table className="fm-table">
        <thead>
          <tr>
            {preview.columns.map((c) => (
              <th key={c.name} scope="col" className="sticky top-0 z-10 whitespace-nowrap bg-surface-2">
                <span className="flex flex-col gap-px">
                  <span className="font-mono">{c.name}</span>
                  <span className="text-[11px] font-normal text-fg-muted">{c.type}</span>
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.rows.map((r, i) => (
            <tr key={i}>
              {r.map((v, j) => (
                <td key={j} className="whitespace-nowrap font-mono">
                  {v === null || v === undefined || v === '' ? '' : String(v)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function PickStep() {
  const { projectId = '', type = '', connectorId = '' } = useParams();
  const navigate = useNavigate();
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const flow = useFlowData(projectId, type, connectorId);
  const { project, connector, steps, entry } = flow;
  const ctype = type as ConnectorTypeId;
  const isSql = SQL_TYPES.includes(ctype);
  // The config key a picked table is saved under. Types without one (the
  // REST connector) have no table list: SQL types get the query box, the
  // rest just preview what the connection reads.
  const objectField: string | null = entry ? (entry.object_field ?? null) : isSql ? 'table' : null;
  const hasTables = objectField !== null;

  const [discover, setDiscover] = useState<DiscoverResult | null>(null);
  const [mode, setMode] = useState<Mode>('table');
  const [table, setTable] = useState<string | null>(null);
  const [filter, setFilter] = useState('');
  const [sql, setSql] = useState('');
  const [preview, setPreview] = useState<PreviewResult | null>(null);
  const [previewFor, setPreviewFor] = useState<string | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const inited = useRef(false);

  const base = { project_id: projectId, connector_type: ctype, config: {}, connector_id: connectorId };

  // List the tables once the connector and registry are loaded, and start
  // where the source left off (its stored table or query).
  useEffect(() => {
    if (!connector || !flow.registry || inited.current) return;
    inited.current = true;
    // Listing tables and previewing rows reach the source system, which a
    // locked visitor can't do. The note above the page says why.
    if (writeLock) return;
    const stored = objectField ? connector.config[objectField] : null;
    const storedTable = typeof stored === 'string' && stored ? stored : null;
    const storedQuery = isSql && typeof connector.config.query === 'string' ? connector.config.query : '';
    if (storedQuery) {
      setSql(storedQuery);
      if (!storedTable) setMode('sql');
    }
    if (!hasTables) {
      setDiscover({ connector_type: ctype, tables: [], error: null });
      if (isSql) setMode('sql');
      if (!isSql || storedQuery) void runPreview(null, storedQuery || null);
      return;
    }
    connectorsApi
      .discover(base)
      .then((d) => {
        setDiscover(d);
        if (storedQuery && !storedTable) return;
        const pick = storedTable ?? d.tables.find((t) => t.looks_like_event_log)?.name ?? d.tables[0]?.name ?? null;
        if (pick) setTable(pick);
        else if (!isSql) void runPreview(null, null);
        else if (!d.tables.length) setMode('sql');
      })
      .catch((e) => setError(apiErrorMessage(e, 'Could not list the tables.')));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connector, flow.registry]);

  const runPreview = async (t: string | null, q: string | null) => {
    if (writeLock) return;
    setLoadingPreview(true);
    setError(null);
    try {
      const p = await connectorsApi.preview({ ...base, table: t, query: q, limit: 20 });
      setPreview(p);
      setPreviewFor(q ? 'query' : t ?? 'all');
    } catch (e) {
      setPreview(null);
      setPreviewFor(null);
      setError(apiErrorMessage(e, 'Could not read the preview.'));
    } finally {
      setLoadingPreview(false);
    }
  };

  useEffect(() => {
    if (mode === 'table' && table) void runPreview(table, null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [table, mode]);

  const tables = useMemo(
    () => (discover?.tables ?? []).filter((t) => !filter || t.name.toLowerCase().includes(filter.toLowerCase())),
    [discover, filter],
  );
  const current = discover?.tables.find((t) => t.name === table);
  const usable = !!preview && !preview.error && preview.columns.length > 0;
  const readyFor = mode === 'sql' ? 'query' : table ?? 'all';
  const canUse = canWrite && usable && previewFor === readyFor && !saving && !loadingPreview;

  // A source that already filled a log starts over when it reads other
  // data (the backend drops the append state), so say so before it happens.
  const hasLog = (connector?.event_log?.total_cases ?? 0) > 0;
  const pendingChange: SourceChange | null = (() => {
    if (!connector || !hasLog) return null;
    const cfg = connector.config;
    const savedQuery = typeof cfg.query === 'string' ? cfg.query.trim() : '';
    if (mode === 'sql') return sql.trim() && sql.trim() !== savedQuery ? 'query' : null;
    if (table && objectField) {
      const savedTable = typeof cfg[objectField] === 'string' ? cfg[objectField] : null;
      if (table !== savedTable || (isSql && savedQuery)) return isSql ? 'table' : 'object';
    }
    return null;
  })();

  const useData = async () => {
    if (!canUse || !connector) return;
    setSaving(true);
    try {
      // Saved under the key this type reads. Only SQL types share "query"
      // with the pick; for ServiceNow or Oracle Fusion it is a filter the
      // pick must leave alone.
      let patch: Record<string, unknown> = {};
      if (mode === 'sql') patch = objectField ? { query: sql.trim(), [objectField]: null } : { query: sql.trim() };
      else if (table && objectField) patch = isSql ? { [objectField]: table, query: null } : { [objectField]: table };
      // A picked table replaces a log put together from several.
      if (connector.config.log_plan) patch = { ...patch, log_plan: null };
      if (Object.keys(patch).length) await connectorsApi.update(connector.id, { config: patch });
      navigate(stepPath(projectId, ctype, connector.id, nextStep(steps, 'data')), { state: { preview, change: pendingChange } });
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not save the choice.'));
      setSaving(false);
    }
  };

  const seg = (on: boolean) =>
    clsx(
      'h-[30px] rounded-[7px] px-3 text-[13px] transition-colors',
      on ? 'bg-surface-2 font-medium text-fg shadow-sm' : 'bg-transparent text-fg-secondary hover:text-fg',
    );

  const title = mode === 'sql' ? 'Your query' : table ?? 'Your endpoint';
  const sub =
    mode === 'sql'
      ? preview && previewFor === 'query'
        ? `${plural(preview.columns.length, 'column')}`
        : ''
      : current
        ? tableMeta(current.columns.length || preview?.columns.length || 0, current.row_count)
        : preview
          ? `${plural(preview.columns.length, 'column')}`
          : '';

  return (
    <WizardShell
      projectName={project?.name}
      closeTo={dataPath(projectId)}
      stepList={<StepList steps={steps} current="data" />}
      footer={
        <WizardFooter
          back={
            <Link
              to={stepPath(projectId, ctype, connectorId, prevStep(steps, 'data'))}
              className={clsx('inline-flex items-center border border-line-strong bg-surface-2 text-fg no-underline hover:bg-surface-3', FOOT_BTN)}
            >
              Back
            </Link>
          }
          note="Next: tell us which columns are the case, activity and time."
        >
          <Button variant="primary" className={FOOT_BTN} lockReason={writeLock} disabled={!canUse} onClick={useData}>
            {saving ? 'Saving…' : 'Use this data'}
          </Button>
        </WizardFooter>
      }
    >
      <div className="mx-auto flex max-w-[1160px] flex-col gap-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-col gap-1">
            <h1 className="m-0 text-[24px] font-semibold tracking-[-0.02em]">Which data holds the process?</h1>
            <span className="text-[14px] text-fg-secondary">
              {isSql ? 'Pick a table, or write a query if the history is spread over several.' : 'Pick what to read, then check the first rows.'}
            </span>
          </div>
          {isSql && hasTables && (
            <div role="tablist" aria-label="How to pick data" className="flex gap-0.5 rounded-[9px] bg-surface-4 p-[3px]">
              <button type="button" role="tab" aria-selected={mode === 'table'} onClick={() => setMode('table')} className={seg(mode === 'table')}>
                Pick a table
              </button>
              <button type="button" role="tab" aria-selected={mode === 'sql'} onClick={() => setMode('sql')} className={seg(mode === 'sql')}>
                Write a query
              </button>
            </div>
          )}
        </div>

        {connector && pendingChange && <ReplaceLogNotice connector={connector} change={pendingChange} when="later" />}
        {entry?.supports_discovery && canWrite && (
          <Callout
            icon={<Sparkles size={15} />}
            action={<ButtonLink size="sm" variant="primary" to={`/projects/${projectId}/discover?connector=${connectorId}`}>Find my process</ButtonLink>}
          >
            Not sure where the process is? AI can look through all the tables and suggest the whole log.
          </Callout>
        )}
        {writeLock && <Callout icon={<Lock size={15} />}>{writeLock}</Callout>}
        {flow.error && <FlowError message={flow.error} />}
        {discover?.error && <FlowError title="Couldn't list the tables." message={discover.error} />}
        {error && <FlowError message={error} />}

        <div className="flex flex-wrap items-stretch gap-3.5">
          {mode === 'table' && (discover?.tables.length ?? 0) > 0 && (
            <nav aria-label="Tables" className="box-border flex min-w-0 flex-[1_1_240px] flex-col gap-2 rounded-[14px] border border-line bg-surface-2 p-3 md:max-w-[280px]">
              <label className="flex h-9 items-center gap-2 rounded-lg border border-line-strong px-2.5 text-[13px] text-fg-muted focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent">
                <Search size={14} aria-hidden />
                <input
                  type="text"
                  aria-label="Search tables"
                  placeholder="Search tables"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                  className="min-w-0 flex-1 border-0 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-muted"
                />
              </label>
              <span className="px-1.5 pt-1 text-[12px] font-medium text-fg-muted">
                {typeof connector?.config.schema === 'string' && connector.config.schema ? connector.config.schema : 'Tables'}
              </span>
              <div className="flex max-h-[460px] flex-col gap-0.5 overflow-y-auto">
                {tables.map((t) => (
                  <button
                    key={t.name}
                    type="button"
                    aria-pressed={t.name === table}
                    onClick={() => setTable(t.name)}
                    className={clsx(
                      'flex flex-col items-start gap-[3px] rounded-lg border-0 p-2.5 text-left text-fg',
                      t.name === table ? 'bg-tint' : 'bg-transparent hover:bg-surface-3',
                    )}
                  >
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[13px] font-medium">{t.name}</span>
                      {t.looks_like_event_log && (
                        <span className="rounded-full bg-success/10 px-1.5 py-px text-[10.5px] font-semibold text-success">Looks like an event log</span>
                      )}
                    </span>
                    <span className="text-[12px] text-fg-muted">{tableMeta(t.columns.length, t.row_count)}</span>
                  </button>
                ))}
                {!tables.length && <span className="px-1.5 py-2 text-[12.5px] text-fg-muted">No table matches.</span>}
              </div>
            </nav>
          )}

          {mode === 'sql' && (
            <section aria-label="Query" className="box-border flex min-w-0 flex-[1_1_300px] flex-col gap-2.5 rounded-[14px] border border-line bg-surface-2 p-3.5 md:max-w-[420px]">
              <label htmlFor="sql" className="text-[13.5px] font-medium">
                SQL query
              </label>
              <textarea
                id="sql"
                rows={9}
                value={sql}
                onChange={(e) => setSql(e.target.value)}
                placeholder={'SELECT order_id, status, changed_at\nFROM order_events\nWHERE changed_at > :since'}
                className="resize-y rounded-[9px] border border-line-strong bg-surface-1 p-3 font-mono text-[12.5px] leading-[1.6] text-fg placeholder:text-fg-faint focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              />
              <span className="text-[12.5px] text-fg-muted">
                Read-only: only one SELECT or WITH query runs. Write <code className="font-mono">:since</code> where the last sync time goes, for
                example <code className="font-mono">WHERE changed_at &gt; :since</code>. The preview uses the first 20 rows.
              </span>
              <button
                type="button"
                disabled={!sql.trim() || loadingPreview}
                onClick={() => runPreview(null, sql.trim())}
                className="h-9 self-start rounded-lg border border-fg bg-surface-2 px-3.5 text-[13.5px] font-medium text-fg hover:bg-surface-3 disabled:opacity-50"
              >
                Run preview
              </button>
            </section>
          )}

          <section aria-label="Preview" className="flex min-w-0 flex-[1_1_560px] flex-col overflow-hidden rounded-[14px] border border-line bg-surface-2">
            <div className="flex flex-wrap items-baseline gap-x-3.5 gap-y-2 border-b border-line-divider px-4 py-3.5">
              <h2 className={clsx('m-0 text-[15px] font-medium', mode === 'table' && table && 'font-mono')}>{title}</h2>
              {sub && <span className="text-[13px] text-fg-secondary">{sub}</span>}
              <span className="ml-auto text-[12px] text-fg-muted">Preview · first 20 rows</span>
            </div>
            {loadingPreview || (!discover && !error && !flow.error) ? (
              <div className="py-10">
                <LoadingSpinner text={discover ? 'Reading the first rows…' : 'Listing tables…'} />
              </div>
            ) : preview?.error ? (
              <div className="px-5 py-7 text-[14px] leading-normal text-accent-strong">{preview.error}</div>
            ) : preview && previewFor === readyFor ? (
              preview.rows.length ? (
                <PreviewTable preview={preview} />
              ) : (
                <div className="px-5 py-7 text-[14px] text-fg-muted">This returned no rows.</div>
              )
            ) : (
              <div className="px-5 py-7 text-[14px] text-fg-muted">
                {mode === 'sql' ? 'Write a query and run the preview.' : 'Pick a table to see its first rows.'}
              </div>
            )}
          </section>
        </div>
      </div>
    </WizardShell>
  );
}
