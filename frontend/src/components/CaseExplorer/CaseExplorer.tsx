import React, { useState, useEffect, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import { X, Search, Inbox, Loader2, AlertCircle } from 'lucide-react';
import clsx from 'clsx';
import { format, parseISO } from 'date-fns';
import type { ProcessFilter, CaseInfo, CaseDetailResponse } from '@/types';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { mining, isFilteredToZero } from '@/api/client';
import { formatDuration } from '@/utils/format';
import { useFilterStore } from '@/store/filterStore';
import { Button, ButtonLink, Pill, Table } from '@/components/ui';
import {
  RankedListDetail,
  RowSelectButton,
  rankedRowClass,
  DetailHeader,
  DetailFacts,
  DetailActions,
} from '@/components/patterns';
import { buildPathColors, hasRepeat, repeatedSteps, splitPath, OTHER_COLOR, type PathColors } from './pathColors';
import { useWriteLock } from '@/store/authStore';

// ─── Helpers ─────────────────────────────────────────────────────────────────

const THIRTY_DAYS = 30 * 86400;
/** Ticks drawn per row before the rest collapse into "+N". */
const MAX_TICKS = 36;
/** Rows rendered at a time; "Show more" adds another page. */
const PAGE = 50;

function formatTimestamp(ts: string): string {
  try {
    // The year is always shown. A log can span several years.
    return format(parseISO(ts), 'MMM d, yyyy, HH:mm');
  } catch {
    return ts;
  }
}

function dur(v: number | null | undefined): string {
  return v == null ? '-' : formatDuration(v);
}

type QuickFilter = 'all' | 'end' | 'long' | 'repeat';
type SortKey = 'case' | 'events' | 'duration';

interface Row {
  info: CaseInfo;
  path: string[];
}

/**
 * The end activity worth calling out: the most common end that isn't the
 * usual one, when at least 5% of cases end there. Null when the log has a
 * single dominant ending.
 */
function calloutEnd(rows: Row[]): string | null {
  const counts = new Map<string, number>();
  for (const r of rows) counts.set(r.info.end_activity, (counts.get(r.info.end_activity) ?? 0) + 1);
  const ranked = [...counts.entries()].sort((a, b) => b[1] - a[1]);
  if (ranked.length < 2) return null;
  const [name, n] = ranked[1];
  return n / rows.length >= 0.05 ? name : null;
}

// ─── Path ticks ──────────────────────────────────────────────────────────────

function PathTicks({ path, colors }: { path: string[]; colors: PathColors }) {
  const shown = path.slice(0, MAX_TICKS);
  const rest = path.length - shown.length;
  return (
    <span
      role="img"
      aria-label={`${path.length} events: ${path.join(', ')}`}
      className="flex max-w-[320px] flex-wrap items-center gap-0.5"
    >
      {shown.map((a, i) => (
        <span key={i} className={clsx('h-4 w-2 rounded-[2px]', colors.colorOf(a))} />
      ))}
      {rest > 0 && <span className="ml-1 font-mono text-[11px] text-fg-muted">+{rest}</span>}
    </span>
  );
}

// ─── Case detail ─────────────────────────────────────────────────────────────

function CaseDetail({
  eventLogId,
  row,
  colors,
  callout,
  onClose,
}: {
  eventLogId: string;
  row: Row;
  colors: PathColors;
  callout: string | null;
  onClose?: () => void;
}) {
  const navigate = useNavigate();
  const writeLock = useWriteLock();
  const addChip = useFilterStore((s) => s.addChip);
  const caseId = row.info.case_id;
  const [detail, setDetail] = useState<CaseDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setDetail(null);
    mining
      .getCaseDetail(eventLogId, caseId)
      .then((d) => {
        if (!cancelled) setDetail(d);
      })
      .catch(() => {
        if (!cancelled) setError('The steps of this case could not be loaded.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, caseId]);

  const reps = repeatedSteps(row.path);
  const note = [
    callout && row.info.end_activity === callout ? `Ended at ${callout}.` : '',
    reps.length ? `Repeated: ${reps.join(', ')}.` : 'No repeated steps.',
  ]
    .filter(Boolean)
    .join(' ');

  const findSimilar = () => {
    addChip({
      type: 'variant',
      label: `variant: ${row.path[0] ?? '?'} → … (${row.path.length} steps)`,
      payload: { activities: row.path },
    });
  };

  const replay = () => {
    addChip({ type: 'case', label: `case ${caseId}`, payload: { case_ids: [caseId] } });
    navigate(`/animation/${eventLogId}`);
  };

  return (
    <>
      <div className="flex items-start justify-between gap-2">
        <DetailHeader eyebrow="Case" title={caseId} mono />
        {onClose && (
          <Button variant="ghost" size="sm" iconOnly aria-label="Close case" icon={<X size={14} />} onClick={onClose} />
        )}
      </div>
      <DetailFacts
        facts={[
          { label: 'Duration', value: dur(detail?.total_duration ?? row.info.duration_seconds) },
          { label: 'Events', value: (detail?.events.length ?? row.info.event_count).toLocaleString() },
        ]}
      />
      <span className="text-[13px] leading-[1.45] text-fg-secondary">{note}</span>

      {loading && (
        <div role="status" className="flex items-center gap-2 py-4 text-[13px] text-fg-muted">
          <Loader2 size={14} className="animate-spin" aria-hidden /> Loading steps
        </div>
      )}
      {error && (
        <p role="alert" className="flex items-center gap-2 text-[13px] text-danger">
          <AlertCircle size={14} aria-hidden /> {error}
        </p>
      )}
      {detail && (
        <ol className="m-0 flex max-h-[330px] list-none flex-col overflow-y-auto p-0 pr-1">
          {detail.events.map((evt, i) => (
            <li key={i} className="flex gap-2.5 py-1 text-[13px]">
              <span className="w-5 shrink-0 pt-px text-right font-mono text-[11px] text-fg-muted">{i + 1}</span>
              <span aria-hidden className={clsx('mt-[5px] h-2 w-2 shrink-0 rounded-[2px]', colors.colorOf(evt.activity))} />
              <span className="flex min-w-0 flex-col">
                <span className="text-fg">{evt.activity}</span>
                <span className="font-mono text-[11px] text-fg-muted">
                  {formatTimestamp(evt.timestamp)}
                  {evt.resource ? ` · ${evt.resource}` : ''}
                  {i < detail.events.length - 1 && evt.duration_to_next != null
                    ? ` · +${formatDuration(evt.duration_to_next)}`
                    : ''}
                </span>
              </span>
            </li>
          ))}
        </ol>
      )}

      <DetailActions
        primary={
          <Button variant="primary" size="lg" onClick={findSimilar} title="Scope the log to cases with exactly this path">
            Find similar cases
          </Button>
        }
        secondary={[
          <Button key="replay" size="lg" onClick={replay} title="Scope to this case and replay it">
            Replay on map
          </Button>,
          writeLock ? (
            <Button key="tag" size="lg" disabled title={writeLock}>
              Tag case
            </Button>
          ) : (
            <ButtonLink key="tag" size="lg" to={`/process/${eventLogId}?tab=analysis&analysis=case-tags`}>
              Tag case
            </ButtonLink>
          ),
        ]}
      />
    </>
  );
}

// ─── Main component ──────────────────────────────────────────────────────────

interface CaseExplorerProps {
  eventLogId: string;
  isOpen: boolean;
  onClose: () => void;
  embedded?: boolean;
  /** Case to open once the list has loaded (e.g. a dashboard drill-down). */
  initialCaseId?: string;
  /** The active chips: the list holds the matching cases only (U-006). */
  filters?: ProcessFilter;
  /** The log's case count, to show "N of M" under a filter. */
  totalCases?: number;
}

const CaseExplorer: React.FC<CaseExplorerProps> = ({
  eventLogId,
  isOpen,
  onClose,
  embedded = false,
  initialCaseId,
  filters,
  totalCases: logCases,
}) => {
  const fKey = filters ? JSON.stringify(filters) : '';
  const [cases, setCases] = useState<CaseInfo[]>([]);
  const [totalCases, setTotalCases] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(initialCaseId ?? null);
  const [quick, setQuick] = useState<QuickFilter>('all');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'duration', desc: true });
  const [limit, setLimit] = useState(PAGE);
  const [reload, setReload] = useState(0);

  useEscapeKey(onClose, isOpen && !embedded);

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    mining
      .getCases(eventLogId, filters)
      .then((data) => {
        if (cancelled) return;
        setCases(data.cases);
        setTotalCases(data.total_cases);
      })
      .catch((err) => {
        if (cancelled) return;
        if (isFilteredToZero(err)) {
          setCases([]);
          setTotalCases(0);
        } else {
          setError('The cases could not be loaded.');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, isOpen, fKey, reload]);

  const rows = useMemo<Row[]>(() => cases.map((info) => ({ info, path: splitPath(info.variant) })), [cases]);
  const callout = useMemo(() => calloutEnd(rows), [rows]);
  const colors = useMemo(() => buildPathColors(rows.map((r) => r.path), callout), [rows, callout]);

  const chips = useMemo(() => {
    const list: { id: QuickFilter; label: string }[] = [{ id: 'all', label: 'All' }];
    if (callout) list.push({ id: 'end', label: `Ended at ${callout}` });
    if (rows.some((r) => (r.info.duration_seconds ?? 0) > THIRTY_DAYS)) list.push({ id: 'long', label: 'Over 30 days' });
    if (rows.some((r) => hasRepeat(r.path))) list.push({ id: 'repeat', label: 'With repeated steps' });
    return list;
  }, [rows, callout]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    const kept = rows.filter((r) => {
      if (quick === 'end' && r.info.end_activity !== callout) return false;
      if (quick === 'long' && !((r.info.duration_seconds ?? 0) > THIRTY_DAYS)) return false;
      if (quick === 'repeat' && !hasRepeat(r.path)) return false;
      if (q && !r.info.case_id.toLowerCase().includes(q) && !r.info.variant.toLowerCase().includes(q)) return false;
      return true;
    });
    const dir = sort.desc ? -1 : 1;
    kept.sort((a, b) => {
      if (sort.key === 'case') return dir * a.info.case_id.localeCompare(b.info.case_id, undefined, { numeric: true });
      if (sort.key === 'events') return dir * (a.info.event_count - b.info.event_count);
      return dir * ((a.info.duration_seconds ?? -1) - (b.info.duration_seconds ?? -1));
    });
    return kept;
  }, [rows, quick, query, callout, sort]);

  // Reset paging when the list changes shape.
  useEffect(() => setLimit(PAGE), [quick, query, sort, cases]);

  // Keep a selection: the requested case, else the first visible row.
  const selected =
    visible.find((r) => r.info.case_id === selectedId) ??
    rows.find((r) => r.info.case_id === selectedId) ??
    visible[0] ??
    null;

  if (!isOpen) return null;

  const sortHeader = (key: SortKey, label: string, align: 'left' | 'right') => {
    const active = sort.key === key;
    return (
      <th
        scope="col"
        aria-sort={active ? (sort.desc ? 'descending' : 'ascending') : 'none'}
        className={clsx(align === 'right' && 'text-right')}
      >
        <button
          type="button"
          onClick={() => setSort(active ? { key, desc: !sort.desc } : { key, desc: key !== 'case' })}
          className={clsx('font-medium hover:text-fg', active && 'text-fg')}
        >
          {label}
          {active ? (sort.desc ? ' ↓' : ' ↑') : ''}
        </button>
      </th>
    );
  };

  const truncated = cases.length < totalCases;
  const heading = loading ? 'Cases' : `${totalCases.toLocaleString()} ${totalCases === 1 ? 'case' : 'cases'}`;

  let body: React.ReactNode;
  if (error) {
    body = (
      <div role="alert" className="m-4 flex flex-wrap items-center gap-3 rounded-[10px] border border-danger/30 bg-danger/5 px-4 py-3">
        <p className="flex-1 text-[13px] text-fg-secondary">{error}</p>
        <Button size="sm" onClick={() => setReload((n) => n + 1)}>
          Try again
        </Button>
      </div>
    );
  } else if (loading) {
    body = (
      <div role="status" className="flex items-center justify-center gap-2 py-16 text-[13px] text-fg-muted">
        <Loader2 size={18} className="animate-spin" aria-hidden /> Loading cases
      </div>
    );
  } else if (visible.length === 0) {
    body = (
      <div className="flex flex-col items-center gap-2 px-6 py-14 text-center">
        <Inbox size={20} className="text-fg-muted" aria-hidden />
        <p className="text-[14px] font-medium text-fg">
          {rows.length === 0 ? (filters ? 'No cases match the active filters' : 'No cases in this log') : 'No cases match'}
        </p>
        {rows.length > 0 && (
          <p className="text-[13px] text-fg-secondary">Try another quick filter or clear the search.</p>
        )}
      </div>
    );
  } else {
    body = (
      <div>
        <Table minWidth={640}>
          <thead>
            <tr>
              {sortHeader('case', 'Case', 'left')}
              <th scope="col">Path</th>
              {sortHeader('events', 'Events', 'right')}
              {sortHeader('duration', 'Duration', 'right')}
              <th scope="col">Ended at</th>
            </tr>
          </thead>
          <tbody>
            {visible.slice(0, limit).map((r) => {
              const isSel = selected?.info.case_id === r.info.case_id;
              return (
                <tr key={r.info.case_id} className={rankedRowClass(isSel)}>
                  <td className="w-[12%] !py-1.5 !pl-2.5">
                    <RowSelectButton mono selected={isSel} onSelect={() => setSelectedId(r.info.case_id)}>
                      {r.info.case_id}
                    </RowSelectButton>
                  </td>
                  <td className="w-[42%] !py-2">
                    <PathTicks path={r.path} colors={colors} />
                  </td>
                  <td className="w-[10%] text-right font-mono tabular-nums text-fg-secondary">
                    {r.info.event_count.toLocaleString()}
                  </td>
                  <td className="w-[14%] whitespace-nowrap text-right font-mono font-medium tabular-nums text-fg">
                    {dur(r.info.duration_seconds)}
                  </td>
                  <td className="w-[22%]">
                    <Pill shape="tag" tone={r.info.end_activity === callout ? 'critical' : 'neutral'} className="!text-[12px] !font-medium">
                      {r.info.end_activity}
                    </Pill>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      </div>
    );
  }

  const list = (
    <section aria-labelledby="cs-h" className="min-w-0 overflow-hidden rounded-xl border border-line bg-surface-2">
      <div className="flex flex-wrap items-center gap-2.5 border-b border-line-divider px-3.5 py-3">
        <h2 id="cs-h" className="m-0 ml-1 mr-1.5 text-[15px] font-semibold text-fg">
          {heading}
          {!loading && filters && logCases != null && (
            <span className="ml-1.5 text-[13px] font-normal text-fg-muted">of {logCases.toLocaleString()}, filtered</span>
          )}
        </h2>
        {rows.length > 0 && (
          <div role="group" aria-label="Quick filters" className="flex flex-wrap gap-1.5">
            {chips.map((c) => (
              <button
                key={c.id}
                type="button"
                aria-pressed={quick === c.id}
                onClick={() => setQuick(c.id)}
                className={clsx(
                  'h-[30px] rounded-full border px-2.5 text-[12.5px] transition-colors',
                  quick === c.id
                    ? 'border-ink bg-ink font-medium text-ink-fg'
                    : 'border-line-strong bg-surface-2 text-fg-secondary hover:text-fg',
                )}
              >
                {c.label}
              </button>
            ))}
          </div>
        )}
        <label className="ml-auto flex h-[34px] items-center gap-2 rounded-lg border border-line-strong px-2.5 text-[13px] text-fg-muted focus-within:border-fg-muted">
          <Search size={14} aria-hidden />
          <input
            type="text"
            aria-label="Search cases"
            placeholder="Case ID or activity…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="w-[140px] border-0 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-muted"
          />
        </label>
      </div>
      {body}
      {!loading && !error && rows.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-line-divider px-4 py-2.5 text-[12px] text-fg-secondary">
          <span className="flex flex-wrap gap-x-3.5 gap-y-1">
            {colors.legend.map((l) => (
              <span key={l.activity} className="flex items-center gap-[5px]">
                <span aria-hidden className={clsx('h-2 w-2 rounded-[2px]', l.color)} />
                {l.activity}
              </span>
            ))}
            {colors.hasOther && (
              <span className="flex items-center gap-[5px]">
                <span aria-hidden className={clsx('h-2 w-2 rounded-[2px]', OTHER_COLOR)} />
                Other
              </span>
            )}
          </span>
          <span className="ml-auto flex items-center gap-3">
            <span>
              Showing {Math.min(limit, visible.length).toLocaleString()} of {totalCases.toLocaleString()}
              {truncated && <> · the list holds the first {cases.length.toLocaleString()}</>}
            </span>
            {visible.length > limit && (
              <Button size="sm" onClick={() => setLimit((n) => n + PAGE)}>
                Show more
              </Button>
            )}
          </span>
        </div>
      )}
    </section>
  );

  const content = (
    <RankedListDetail
      list={list}
      detailLabel="Selected case"
      detailWidth={320}
      detail={
        selected && !loading && !error ? (
          <CaseDetail
            key={selected.info.case_id}
            eventLogId={eventLogId}
            row={selected}
            colors={colors}
            callout={callout}
          />
        ) : undefined
      }
    />
  );

  if (embedded) {
    return <div className="h-full overflow-y-auto pb-6">{content}</div>;
  }

  // Slide-over mode.
  return (
    <div className="fixed inset-0 z-40 flex items-stretch justify-end">
      <div className="absolute inset-0 bg-black/20 backdrop-blur-[1px]" onClick={onClose} />
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Cases"
        className="relative z-50 flex h-full w-full max-w-6xl flex-col bg-surface-0 shadow-2xl"
      >
        <div className="flex shrink-0 items-center justify-between border-b border-line px-5 py-3.5">
          <h2 className="text-[16px] font-semibold text-fg">Cases</h2>
          <Button variant="ghost" size="sm" iconOnly aria-label="Close cases" icon={<X size={16} />} onClick={onClose} />
        </div>
        <div className="flex-1 overflow-y-auto p-4">{content}</div>
      </div>
    </div>
  );
};

export default CaseExplorer;
