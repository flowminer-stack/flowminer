import { useState } from 'react';
import clsx from 'clsx';
import { Boxes, ChevronRight, Loader2 } from 'lucide-react';
import { ocel as ocelApi } from '@/api/client';
import { useUIStore } from '@/store';
import type { EventLog } from '@/types';
import type { DataSourceLog } from '@/types/dashboardData';
import { useWriteLock } from '@/store/authStore';
import { LockNote, Pill, useLockProps } from '@/components/ui';
import { plural } from '@/utils/format';

type FlattenKey = string; // `${ocelId}:${objectType}`

interface EventLogPickerProps {
  logs: EventLog[];
  value: string;
  /** Called with the real (possibly flattened) event_log_id plus a display label. */
  onChange: (eventLogId: string, displayLabel: string) => void;
  /** Optional placeholder when no logs exist. */
  emptyHint?: string;
  /**
   * Cross-project mode: every log the user can read, grouped by project.
   * When set, `logs` is ignored. OCEL logs are left out here because
   * flattening needs the object types, which only the project list carries.
   */
  sources?: DataSourceLog[];
  /** Extra classes for the scroll container, e.g. a max height. */
  className?: string;
}

/** Radio indicator: an empty ring when off, a ring with a dot when on. */
function RadioDot({ on }: { on: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={clsx(
        'flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full border-2 transition-colors',
        on ? 'border-ink' : 'border-line-strong bg-surface-1',
      )}
    >
      {on && <span className="h-1.5 w-1.5 rounded-full bg-ink" />}
    </span>
  );
}

function LogRow({
  selected,
  label,
  meta,
  onClick,
}: {
  selected: boolean;
  label: string;
  meta?: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onClick}
      className={clsx(
        'flex w-full items-center gap-2.5 rounded-lg border px-3 py-2 text-left text-[13px] transition-colors',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/30',
        selected
          ? 'border-ink bg-tint font-medium text-fg'
          : 'border-line bg-surface-2 text-fg-secondary hover:border-line-strong hover:bg-surface-3',
      )}
    >
      <RadioDot on={selected} />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {meta && <span className="shrink-0 text-[11px] text-fg-faint">{meta}</span>}
    </button>
  );
}

/**
 * Unified event-log source picker that understands OCEL logs.
 *
 * Standard logs render as radio rows. OCEL logs render as expandable
 * cards with one chip per object_type; clicking a chip lazily flattens
 * the OCEL via POST /ocel/{id}/flatten/{type} and selects the resulting
 * (hidden) standard EventLog. Backend + client-side caching mean repeat
 * picks of the same slice are free.
 */
// Case count, plus the upload date when another log has the same name, so
// two uploads of one file can be told apart (P2-2).
function logMeta(log: { name: string; total_cases: number; created_at?: string | null }, all: { name: string }[]): string {
  const cases = plural(log.total_cases, 'case');
  if (!log.created_at || all.filter((x) => x.name === log.name).length < 2) return cases;
  const d = new Date(log.created_at.includes('T') ? log.created_at : log.created_at.replace(' ', 'T'));
  if (Number.isNaN(d.getTime())) return cases;
  return `${cases} · uploaded ${d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })}`;
}

export default function EventLogPicker({
  logs,
  value,
  onChange,
  emptyHint,
  sources,
  className,
}: EventLogPickerProps) {
  const addNotification = useUIStore((s) => s.addNotification);
  // Flattening stores a new log, so a locked visitor can only pick a view
  // that was flattened before.
  const writeLock = useWriteLock();
  const flattenLock = useLockProps(writeLock);

  const standardLogs = logs.filter((l) => l.case_id_column);
  const ocelLogs = logs.filter(
    (l) => !l.case_id_column && Array.isArray(l.object_types) && l.object_types.length > 0,
  );

  const [flattenCache, setFlattenCache] = useState<Record<FlattenKey, string>>({});
  const [flattening, setFlattening] = useState<Set<FlattenKey>>(new Set());

  const pickOcelSlice = async (ocelLog: EventLog, objectType: string) => {
    const key: FlattenKey = `${ocelLog.id}:${objectType}`;
    const cached = flattenCache[key];
    if (cached) {
      onChange(cached, `${ocelLog.name}, ${objectType}`);
      return;
    }
    setFlattening((f) => new Set(f).add(key));
    try {
      const r = await ocelApi.flatten(ocelLog.id, objectType);
      setFlattenCache((c) => ({ ...c, [key]: r.event_log_id }));
      onChange(r.event_log_id, `${ocelLog.name}, ${objectType}`);
    } catch (e: any) {
      addNotification({
        type: 'error',
        title: `Flattening "${objectType}" failed`,
        message: e?.response?.data?.detail || e?.message || `Could not flatten ${ocelLog.name}`,
      });
    } finally {
      setFlattening((f) => {
        const next = new Set(f);
        next.delete(key);
        return next;
      });
    }
  };

  // ── Cross-project mode ──────────────────────────────────────────────────
  if (sources) {
    const usable = sources.filter((s) => s.log_type !== 'ocel');
    const skipped = sources.length - usable.length;
    if (usable.length === 0) {
      return (
        <p className="rounded-lg border border-dashed border-line py-3 text-center text-[12px] text-fg-muted">
          {emptyHint || 'No event logs you can read yet.'}
        </p>
      );
    }
    const groups = new Map<string, DataSourceLog[]>();
    for (const s of usable) {
      const k = s.project_name || 'Untitled project';
      groups.set(k, [...(groups.get(k) ?? []), s]);
    }
    return (
      <div role="radiogroup" className={clsx('space-y-3', className)}>
        {Array.from(groups.entries()).map(([project, items]) => (
          <div key={project} className="space-y-1.5">
            <p className="m-0 text-[12px] font-medium text-fg-secondary">{project}</p>
            {items.map((s) => (
              <LogRow
                key={s.id}
                selected={value === s.id}
                label={s.name}
                meta={logMeta(s, usable)}
                onClick={() => onChange(s.id, s.name)}
              />
            ))}
          </div>
        ))}
        {skipped > 0 && (
          <p className="text-[11px] text-fg-faint">
            {skipped === 1
              ? '1 object-centric log is hidden here. Add it from a dashboard in its project, where you can pick the object type.'
              : `${skipped} object-centric logs are hidden here. Add them from a dashboard in their project, where you can pick the object type.`}
          </p>
        )}
      </div>
    );
  }

  if (logs.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-line py-3 text-center text-[12px] text-fg-muted">
        {emptyHint || 'No event logs in this project yet.'}
      </p>
    );
  }

  return (
    <div role="radiogroup" className={clsx('space-y-2', className)}>
      {/* Standard logs */}
      {standardLogs.map((l) => (
        <LogRow
          key={l.id}
          selected={value === l.id}
          label={l.name}
          meta={l.total_cases ? logMeta(l, standardLogs) : undefined}
          onClick={() => onChange(l.id, l.name)}
        />
      ))}

      {/* OCEL logs, which expand into object-type slices */}
      {ocelLogs.length > 0 && (
        <>
          <div className="flex items-center gap-1.5 pt-1.5 text-[12px] font-semibold text-fg-muted">
            <Boxes size={13} className="text-fg-muted" aria-hidden />
            OCEL logs: pick an object type to use as the case
          </div>
          <LockNote reason={writeLock} />
          {flattenLock.description}
          {ocelLogs.map((l) => (
            <div key={l.id} className="rounded-lg border border-line bg-surface-2 p-3">
              <div className="mb-2 flex items-center gap-2 text-[13px] font-semibold text-fg">
                <span className="truncate">{l.name}</span>
                <Pill tone="accent" shape="tag">OCEL</Pill>
              </div>
              <div className="flex flex-wrap gap-1.5">
                {l.object_types.map((ot: string) => {
                  const key: FlattenKey = `${l.id}:${ot}`;
                  const cached = flattenCache[key];
                  const isSel = !!cached && value === cached;
                  const busy = flattening.has(key);
                  return (
                    <button
                      key={ot}
                      type="button"
                      role="radio"
                      aria-checked={isSel}
                      disabled={busy}
                      {...(cached ? {} : flattenLock.props)}
                      onClick={() => pickOcelSlice(l, ot)}
                      className={clsx(
                        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] transition-colors',
                        isSel
                          ? 'border-ink bg-tint font-medium text-fg'
                          : 'border-line bg-surface-1 text-fg-muted hover:bg-tint/40',
                        busy && 'cursor-wait opacity-70',
                        !cached && writeLock && 'cursor-not-allowed opacity-50 hover:bg-surface-1',
                      )}
                      title={cached ? 'Select this flattened view' : writeLock ?? 'Flatten on first use (cached after)'}
                    >
                      {busy ? (
                        <Loader2 size={11} className="animate-spin" />
                      ) : isSel ? (
                        <RadioDot on />
                      ) : (
                        <ChevronRight size={11} />
                      )}
                      {ot}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
