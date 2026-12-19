import { useEffect, useMemo, useState } from 'react';
import clsx from 'clsx';
import { Check, Loader2, Plus } from 'lucide-react';
import { projects as projectsApi } from '@/api/projects';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import type { EventLog } from '@/types';
import { useLockProps } from '@/components/ui';

/** One log the benchmark can use, with the project it belongs to. */
export interface PickableLog {
  id: string;
  name: string;
  projectId: string;
  projectName: string;
  /** Object types, for an object-centric log. Empty for a case-based log. */
  objectTypes: string[];
}

/**
 * Every ready log the user can open, across projects. The given project
 * comes first so its logs lead the picker.
 */
export function useWorkspaceLogs(firstProjectId?: string) {
  const [logs, setLogs] = useState<PickableLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const all = await projectsApi.list();
        const ordered = [...all].sort((a, b) => Number(b.id === firstProjectId) - Number(a.id === firstProjectId));
        const lists = await Promise.allSettled(ordered.map((p) => eventLogsApi.list(p.id)));
        const out: PickableLog[] = [];
        lists.forEach((res, i) => {
          if (res.status !== 'fulfilled') return;
          res.value
            .filter((l: EventLog) => !l.status || l.status === 'ready')
            .forEach((l: EventLog) => {
              const objectTypes = Array.isArray(l.object_types) ? (l.object_types as string[]) : [];
              if (!l.case_id_column && objectTypes.length === 0) return;
              out.push({
                id: l.id,
                name: l.name,
                projectId: ordered[i].id,
                projectName: ordered[i].name,
                objectTypes: l.case_id_column ? [] : objectTypes,
              });
            });
        });
        if (!cancelled) setLogs(out);
      } catch {
        if (!cancelled) setError('Could not load your event logs.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [firstProjectId]);

  return { logs, loading, error };
}

function Chip({
  selected,
  busy,
  disabled,
  lockReason,
  title,
  onClick,
  children,
}: {
  selected: boolean;
  busy?: boolean;
  disabled?: boolean;
  /** Why the chip is off for this user. It stays focusable and explains itself. */
  lockReason?: string | null;
  title?: string;
  onClick: () => void;
  children: React.ReactNode;
}) {
  const locked = useLockProps(lockReason);
  return (
    <button
      type="button"
      aria-pressed={selected}
      disabled={disabled || busy}
      title={title}
      {...locked.props}
      onClick={onClick}
      className={clsx(
        'inline-flex h-8 max-w-full items-center gap-1.5 rounded-full px-3 text-[13px] transition-colors disabled:cursor-not-allowed aria-disabled:cursor-not-allowed',
        selected
          ? 'bg-ink font-medium text-ink-fg'
          : 'border border-line-strong bg-surface-2 text-fg-secondary hover:text-fg',
        (disabled || lockReason) && !selected && 'opacity-50',
      )}
    >
      <span aria-hidden className="flex shrink-0">
        {busy ? <Loader2 size={13} className="animate-spin" /> : selected ? <Check size={13} /> : <Plus size={13} />}
      </span>
      <span className="truncate font-mono text-[12.5px]">{children}</span>
      {locked.description}
    </button>
  );
}

export interface ObjectSlice {
  /** The OCEL log and object type this chip stands for. */
  key: string;
  logId: string;
  objectType: string;
  /** The flat log made from it, once flattened. */
  flatId?: string;
  busy: boolean;
}

/**
 * Logs as toggle chips, grouped by project. Case-based logs toggle straight
 * away. An object-centric log shows one chip per object type; picking one
 * turns the log into a case-based view with that object as the case.
 */
export function LogChipPicker({
  logs,
  selected,
  onToggle,
  slices,
  onToggleSlice,
  sliceLock,
}: {
  logs: PickableLog[];
  selected: string[];
  onToggle: (id: string) => void;
  /** Object type chips. Leave out to hide object-centric logs. */
  slices?: Record<string, ObjectSlice>;
  onToggleSlice?: (log: PickableLog, objectType: string) => void;
  /** Reason a new object type can't be flattened (demo, viewer). */
  sliceLock?: string | null;
}) {
  const groups = useMemo(() => {
    const m = new Map<string, PickableLog[]>();
    for (const l of logs) {
      if (l.objectTypes.length > 0 && !onToggleSlice) continue;
      m.set(l.projectName, [...(m.get(l.projectName) ?? []), l]);
    }
    return [...m.entries()];
  }, [logs, onToggleSlice]);

  return (
    <div className="flex flex-col gap-3">
      {groups.map(([project, items]) => (
        <div key={project} className="flex flex-col gap-1.5 sm:flex-row sm:items-start sm:gap-4">
          <span className="shrink-0 pt-1.5 text-[12px] text-fg-muted sm:w-48 sm:truncate" title={project}>
            {project}
          </span>
          <div className="flex min-w-0 flex-wrap gap-1.5">
            {items.map((l) =>
              l.objectTypes.length === 0 ? (
                <Chip key={l.id} selected={selected.includes(l.id)} onClick={() => onToggle(l.id)} title={l.name}>
                  {l.name}
                </Chip>
              ) : (
                l.objectTypes.map((ot) => {
                  const slice = slices?.[`${l.id}:${ot}`];
                  const isSel = !!slice?.flatId && selected.includes(slice.flatId);
                  const locked = !slice?.flatId && !!sliceLock;
                  return (
                    <Chip
                      key={`${l.id}:${ot}`}
                      selected={isSel}
                      busy={slice?.busy}
                      lockReason={locked ? sliceLock : null}
                      title={`${l.name} with ${ot} as the case${slice?.flatId ? '' : '. Builds a case view on first use.'}`}
                      onClick={() => onToggleSlice?.(l, ot)}
                    >
                      {ot}
                    </Chip>
                  )
                })
              ),
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
