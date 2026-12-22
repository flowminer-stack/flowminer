import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import clsx from 'clsx';
import { MoreHorizontal } from 'lucide-react';
import { connectors as connectorsApi } from '@/api/client';
import type { Connector, ConnectorRegistryEntry, SyncRun } from '@/types';
import { Pill, useLockProps } from '@/components/ui';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { useCanWrite, useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import { formatDistanceToNow } from 'date-fns';
import { scheduleLabel, serverTime, stepsFor, typeLabel } from './catalog';
import { SourceMark } from './WizardShell';
import { ScheduleChooser } from './ScheduleChooser';
import { stepPath } from './flow/useFlowData';
import { useWriteLock } from '@/store/authStore';

// One source in the project's data page (ConnSources): status, last and next
// sync, the log it keeps up to date, and its actions.

const STAGE_LABEL: Record<string, string> = {
  connecting: 'Connecting',
  fetching: 'Fetching rows',
  building_log: 'Building the event log',
  computing_stats: 'Finding the process',
  done: 'Finishing',
};

const ACTION =
  'inline-flex h-[34px] items-center rounded-lg border border-line bg-surface-2 px-2.5 text-[13px] text-fg no-underline hover:bg-tint disabled:opacity-50 aria-disabled:opacity-50 aria-disabled:cursor-not-allowed';

function shortDate(iso: string) {
  const d = serverTime(iso);
  return d.toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
}

function sourceDetail(c: Connector, entry: ConnectorRegistryEntry | undefined) {
  const label = typeLabel(c.connector_type, entry ? [entry] : undefined);
  const table = typeof c.config?.table === 'string' ? c.config.table : null;
  const query = typeof c.config?.query === 'string' && c.config.query ? c.config.query : null;
  if (query && !table) return `${label} · a query`;
  if (table) return `${label} · table ${table}`;
  if (entry?.template) return `${label} · ${entry.template.label.replace(new RegExp(`^${label}\\s+`, 'i'), '')} template`;
  return label;
}

export function SourceCard({
  connector,
  entry,
  onChange,
  onDeleted,
  showProject,
}: {
  connector: Connector;
  entry: ConnectorRegistryEntry | undefined;
  onChange: (c: Connector) => void;
  onDeleted: (id: string) => void;
  /** On the all-connectors page, name the project. */
  showProject?: string;
}) {
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const syncLock = useLockProps(writeLock);
  const testLock = useLockProps(writeLock);
  const deleteLock = useLockProps(writeLock);
  const retryLock = useLockProps(writeLock);
  const addNotification = useUIStore((s) => s.addNotification);
  const [run, setRun] = useState<SyncRun | null>(connector.current_run ?? null);
  const [schedOpen, setSchedOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const c = connector;
  const label = typeLabel(c.connector_type, entry ? [entry] : undefined);
  const steps = stepsFor(entry, c.connector_type);

  useEffect(() => {
    if (c.current_run) setRun(c.current_run);
  }, [c.current_run]);

  const refresh = useCallback(async () => {
    try {
      onChange(await connectorsApi.get(c.id));
    } catch {
      /* keep what we have */
    }
  }, [c.id, onChange]);

  // Follow a sync in progress, then reload the source.
  const active = run && (run.status === 'queued' || run.status === 'running');
  useEffect(() => {
    if (!active || !run) return;
    const t = window.setTimeout(async () => {
      try {
        const r = await connectorsApi.getRun(c.id, run.run_id);
        setRun(r);
        if (r.status === 'succeeded' || r.status === 'failed') {
          setRun(null);
          addNotification(
            r.status === 'succeeded'
              ? { type: 'success', title: `${c.name} synced`, message: r.message ?? undefined }
              : { type: 'error', title: `${c.name} sync failed`, message: r.message ?? r.error ?? undefined },
          );
          void refresh();
        }
      } catch {
        setRun(null);
      }
    }, 1500);
    return () => window.clearTimeout(t);
  }, [active, run, c.id, c.name, addNotification, refresh]);

  useEffect(() => {
    if (!menuOpen) return;
    const close = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setMenuOpen(false);
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', esc);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', esc);
    };
  }, [menuOpen]);

  const syncNow = async () => {
    setBusy(true);
    try {
      const r = await connectorsApi.sync(c.id);
      if (r.status === 'succeeded' || r.status === 'failed') {
        // Ran inline (no worker): it is already finished.
        addNotification(
          r.status === 'succeeded'
            ? { type: 'success', title: `${c.name} synced`, message: r.message ?? undefined }
            : { type: 'error', title: `${c.name} sync failed`, message: r.message ?? r.error ?? undefined },
        );
        await refresh();
      } else {
        setRun(r);
      }
    } catch (e) {
      addNotification({ type: 'error', title: 'Sync failed', message: apiErrorMessage(e, 'The sync could not start.') });
      await refresh();
    } finally {
      setBusy(false);
    }
  };

  const testNow = async () => {
    setMenuOpen(false);
    try {
      const r = await connectorsApi.test(c.id);
      const failed = r.checks?.find((x) => x.status === 'failed');
      addNotification(
        r.success
          ? { type: 'success', title: 'Connection works', message: 'All four checks passed.' }
          : { type: 'error', title: failed ? `${failed.label} failed` : 'Connection test failed', message: failed?.hint ?? r.message },
      );
      await refresh();
    } catch (e) {
      addNotification({ type: 'error', title: 'Test failed', message: apiErrorMessage(e, 'The test could not run.') });
    }
  };

  const remove = async () => {
    setMenuOpen(false);
    const ok = await confirmDialog({
      title: `Delete ${c.name}?`,
      message: 'The source and its sync history are removed. Its event log stays in the project.',
      confirmLabel: 'Delete source',
      danger: true,
    });
    if (!ok) return;
    try {
      await connectorsApi.delete(c.id);
      onDeleted(c.id);
    } catch (e) {
      addNotification({ type: 'error', title: 'Could not delete', message: apiErrorMessage(e, 'The source was not deleted.') });
    }
  };

  const syncing = !!active || c.sync_status === 'syncing';
  const failing = !syncing && c.sync_status === 'failing';
  const status = syncing
    ? { label: 'Syncing', tone: 'info' as const }
    : failing
      ? { label: 'Failing', tone: 'critical' as const }
      : c.sync_status === 'healthy'
        ? { label: 'Healthy', tone: 'success' as const }
        : { label: 'Not synced yet', tone: 'neutral' as const };
  const last = c.last_sync_at ?? c.last_sync;
  const next = failing
    ? 'Paused until fixed'
    : !c.schedule || c.schedule === 'off'
      ? 'Off'
      : c.next_sync_at
        ? `${scheduleLabel(c.schedule)} · ${shortDate(c.next_sync_at)}`
        : scheduleLabel(c.schedule);
  const log = c.event_log;
  const editTo = stepPath(c.project_id, c.connector_type, c.id, 'connect');

  return (
    <article className={clsx('rounded-[14px] border bg-surface-2', failing ? 'border-accent/40' : 'border-line')}>
      <div className="flex flex-wrap items-center gap-x-[18px] gap-y-3 px-[18px] py-4">
        <SourceMark type={c.connector_type} label={label} size={36} />
        <div className="flex min-w-0 flex-[1_1_240px] flex-col gap-[3px]">
          <span className="flex flex-wrap items-center gap-2">
            <h3 className="m-0 text-[15px] font-semibold">{c.name}</h3>
            <Pill tone={status.tone} className="!px-2 !py-px !text-[11.5px] !font-semibold">
              {status.label}
            </Pill>
          </span>
          <span className="text-[12.5px] text-fg-secondary">
            {showProject && <>{showProject} · </>}
            {sourceDetail(c, entry)}
            {log && (
              <>
                {' '}
                · updates log{' '}
                <Link to={`/process/${log.id}`} className="font-mono text-fg-secondary underline underline-offset-2 hover:text-accent-strong">
                  {log.name}
                </Link>
              </>
            )}
          </span>
        </div>
        <dl className="m-0 grid grid-cols-[repeat(3,minmax(0,auto))] gap-x-[22px] gap-y-0.5 text-[12.5px]">
          <dt className="text-fg-muted">Last sync</dt>
          <dt className="text-fg-muted">Next</dt>
          <dt className="text-fg-muted">Data</dt>
          <dd className="m-0 font-medium">{last ? formatDistanceToNow(serverTime(last), { addSuffix: true }) : 'Never'}</dd>
          <dd className="m-0 font-medium">{next}</dd>
          <dd className="m-0 font-mono">
            {log ? `${(log.total_cases ?? 0).toLocaleString()} cases · ${(log.total_events ?? 0).toLocaleString()} events` : 'No data yet'}
          </dd>
        </dl>
        <div className="flex gap-1">
          <button type="button" className={ACTION} onClick={syncNow} disabled={syncing || busy} {...syncLock.props}>
            {syncing || busy ? 'Syncing…' : 'Sync now'}
            {syncLock.description}
          </button>
          {canWrite && (
            <Link className={ACTION} to={editTo}>
              Edit
            </Link>
          )}
          <button type="button" className={ACTION} aria-expanded={schedOpen} onClick={() => setSchedOpen((o) => !o)}>
            Schedule
          </button>
          <div className="relative" ref={menuRef}>
            <button
              type="button"
              className={clsx(ACTION, 'w-[34px] justify-center px-0')}
              aria-label={`More actions for ${c.name}`}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((o) => !o)}
            >
              <MoreHorizontal size={16} aria-hidden />
            </button>
            {menuOpen && (
              <div role="menu" className="absolute right-0 top-[38px] z-20 flex w-52 flex-col rounded-[10px] border border-line bg-surface-2 p-1 shadow-lg">
                <button
                  role="menuitem"
                  type="button"
                  className="rounded-md px-2.5 py-2 text-left text-[13px] hover:bg-tint aria-disabled:cursor-not-allowed aria-disabled:opacity-50 aria-disabled:hover:bg-transparent"
                  onClick={testNow}
                  {...testLock.props}
                >
                  Test connection
                  {testLock.description}
                </button>
                {canWrite && entry?.supports_discovery && (
                  <Link role="menuitem" to={`/projects/${c.project_id}/discover?connector=${c.id}`} className="rounded-md px-2.5 py-2 text-[13px] text-fg no-underline hover:bg-tint">
                    Find my process
                  </Link>
                )}
                {canWrite && steps.includes('data') && (
                  <Link role="menuitem" to={stepPath(c.project_id, c.connector_type, c.id, 'data')} className="rounded-md px-2.5 py-2 text-[13px] text-fg no-underline hover:bg-tint">
                    Change the data
                  </Link>
                )}
                {canWrite && (
                  <Link role="menuitem" to={stepPath(c.project_id, c.connector_type, c.id, 'map')} className="rounded-md px-2.5 py-2 text-[13px] text-fg no-underline hover:bg-tint">
                    Check the columns
                  </Link>
                )}
                {(canWrite || writeLock) && (
                  <button
                    role="menuitem"
                    type="button"
                    className="rounded-md px-2.5 py-2 text-left text-[13px] text-accent-strong hover:bg-tint aria-disabled:cursor-not-allowed aria-disabled:opacity-50 aria-disabled:hover:bg-transparent"
                    onClick={remove}
                    {...deleteLock.props}
                  >
                    Delete source
                    {deleteLock.description}
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {syncing && (
        <div className="flex items-center gap-3 px-[18px] pb-4" aria-live="polite">
          <span aria-hidden className="h-1.5 flex-1 overflow-hidden rounded-full bg-tint">
            <span className="block h-1.5 w-2/5 animate-pulse rounded-full bg-info" />
          </span>
          <span className="text-[12.5px] text-fg-secondary">
            {STAGE_LABEL[run?.stage ?? ''] ?? (run?.status === 'queued' ? 'Waiting for a worker' : 'Syncing')}
            {run && run.rows > 0 && <> · {run.rows.toLocaleString()} so far</>}
          </span>
        </div>
      )}

      {failing && (
        <div className="mx-[18px] mb-4 flex flex-wrap items-center gap-x-4 gap-y-2.5 rounded-[10px] bg-accent-soft px-3.5 py-3 text-accent-strong">
          <span className="flex-[1_1_380px] text-[13px] leading-normal">
            <b className="font-semibold">The last sync failed.</b> {(c.last_error ?? c.error_message ?? 'The source could not be read.').replace(/^Sync (failed|refused):\s*/i, '')}
            {log && ' The last good data is still in the log.'}
          </span>
          {canWrite && (
            <Link to={editTo} className="inline-flex h-8 items-center rounded-lg bg-ink px-3 text-[13px] font-medium text-ink-fg no-underline hover:bg-ink/85">
              Fix connection
            </Link>
          )}
          <button
            type="button"
            onClick={syncNow}
            disabled={busy}
            {...retryLock.props}
            className="h-8 rounded-lg border border-accent/40 bg-surface-2 px-3 text-[13px] text-accent-strong hover:bg-surface-1 disabled:opacity-50 aria-disabled:opacity-50"
          >
            Retry
            {retryLock.description}
          </button>
        </div>
      )}

      {schedOpen && (
        <div className="px-[18px] pb-4">
          <ScheduleChooser connector={c} onSaved={onChange} variant="inline" />
        </div>
      )}
    </article>
  );
}
