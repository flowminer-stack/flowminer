// Dashboard-wide filters: a date range, activities to require or exclude,
// resources and case attributes. Every widget applies them.

import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import clsx from 'clsx';
import { format as fmtDate } from 'date-fns';
import { CalendarRange, ChevronDown, Filter, Search, Tag, UserRound, X } from 'lucide-react';
import type { AttributeFilter, ProcessFilter } from '@/types';
import type { DashboardFilterOptions } from '@/types/dashboardData';
import { Segmented } from './WidgetConfigFields';
import { normalizeFilters } from './runtime';

const RESOURCE_COL = 'org:resource';

// ── Popover ──────────────────────────────────────────────────────────────────

function Popover({
  label,
  icon,
  active,
  disabled,
  width = 'w-72',
  children,
}: {
  label: string;
  icon: ReactNode;
  active?: boolean;
  disabled?: boolean;
  width?: string;
  children: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);
  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className={clsx(
          'inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5 text-[12px] font-medium transition-colors',
          'disabled:cursor-not-allowed disabled:opacity-50',
          active
            ? 'border-accent/40 bg-accent/10 text-fg'
            : 'border-line bg-surface-2 text-fg-secondary hover:border-line-strong hover:bg-surface-3',
        )}
      >
        {icon}
        {label}
        <ChevronDown className="h-3 w-3 text-fg-faint" aria-hidden="true" />
      </button>
      {open && (
        <div
          className={clsx(
            'absolute left-0 top-full z-40 mt-1.5 rounded-xl border border-line bg-surface-2 p-3',
            width,
          )}
          style={{ boxShadow: 'var(--shadow-lg)' }}
          role="dialog"
          aria-label={label}
        >
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

function CheckList({
  options,
  selected,
  onChange,
  emptyText,
}: {
  options: string[];
  selected: string[];
  onChange: (next: string[]) => void;
  emptyText: string;
}) {
  const [q, setQ] = useState('');
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return needle ? options.filter((o) => o.toLowerCase().includes(needle)) : options;
  }, [options, q]);
  const sel = new Set(selected);
  if (options.length === 0) return <p className="py-2 text-[12px] text-fg-muted">{emptyText}</p>;
  return (
    <div>
      {options.length > 8 && (
        <div className="relative mb-2">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-fg-faint" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search"
            className="input h-8 py-1 pl-7 text-[12px]"
            aria-label="Search options"
          />
        </div>
      )}
      <ul className="max-h-56 space-y-0.5 overflow-y-auto pr-1">
        {shown.map((o) => (
          <li key={o}>
            <label className="flex cursor-pointer items-center gap-2 rounded-md px-1.5 py-1 text-[12px] text-fg-secondary hover:bg-tint">
              <input
                type="checkbox"
                checked={sel.has(o)}
                onChange={() => onChange(sel.has(o) ? selected.filter((s) => s !== o) : [...selected, o])}
                className="h-3.5 w-3.5 accent-[rgb(var(--c-accent))]"
              />
              <span className="min-w-0 truncate" title={o}>
                {o}
              </span>
            </label>
          </li>
        ))}
        {shown.length === 0 && <li className="px-1.5 py-1 text-[12px] text-fg-muted">No match</li>}
      </ul>
    </div>
  );
}

function PanelActions({ onApply, onClear }: { onApply: () => void; onClear?: () => void }) {
  return (
    <div className="mt-3 flex items-center justify-between border-t border-line/60 pt-2.5">
      {onClear ? (
        <button type="button" onClick={onClear} className="text-[12px] font-medium text-fg-muted hover:text-fg">
          Clear
        </button>
      ) : (
        <span />
      )}
      <button type="button" onClick={onApply} className="btn-primary px-3 py-1 text-[12px]">
        Apply
      </button>
    </div>
  );
}

// ── Date range ───────────────────────────────────────────────────────────────

function dayOf(iso: string | undefined): string {
  return iso ? iso.slice(0, 10) : '';
}

function addDays(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00`);
  d.setDate(d.getDate() + n);
  return fmtDate(d, 'yyyy-MM-dd');
}

function DatePanel({
  filters,
  range,
  onApply,
}: {
  filters: ProcessFilter;
  range: { start: string; end: string } | null;
  onApply: (start: string | undefined, end: string | undefined) => void;
}) {
  const [from, setFrom] = useState(dayOf(filters.time_start));
  const [to, setTo] = useState(dayOf(filters.time_end));
  const min = dayOf(range?.start);
  const max = dayOf(range?.end);
  const presets = max
    ? [
        { label: 'Last 7 days', days: 7 },
        { label: 'Last 30 days', days: 30 },
        { label: 'Last 90 days', days: 90 },
        { label: 'Last 12 months', days: 365 },
      ]
    : [];
  return (
    <div>
      {presets.length > 0 && (
        <>
          <p className="mb-1.5 text-[11px] text-fg-faint">Relative to the latest event ({max})</p>
          <div className="mb-3 flex flex-wrap gap-1.5">
            {presets.map((p) => (
              <button
                key={p.days}
                type="button"
                onClick={() => {
                  setFrom(addDays(max, -(p.days - 1)));
                  setTo(max);
                }}
                className="rounded-md border border-line px-2 py-1 text-[11px] text-fg-secondary hover:border-line-strong hover:bg-surface-3"
              >
                {p.label}
              </button>
            ))}
          </div>
        </>
      )}
      <div className="grid grid-cols-2 gap-2">
        <label className="text-[11px] text-fg-muted">
          From
          <input
            type="date"
            value={from}
            min={min || undefined}
            max={to || max || undefined}
            onChange={(e) => setFrom(e.target.value)}
            className="input mt-1 h-8 py-1 text-[12px]"
          />
        </label>
        <label className="text-[11px] text-fg-muted">
          To
          <input
            type="date"
            value={to}
            min={from || min || undefined}
            max={max || undefined}
            onChange={(e) => setTo(e.target.value)}
            className="input mt-1 h-8 py-1 text-[12px]"
          />
        </label>
      </div>
      <PanelActions
        onClear={() => onApply(undefined, undefined)}
        onApply={() => onApply(from ? `${from}T00:00:00` : undefined, to ? `${to}T23:59:59` : undefined)}
      />
    </div>
  );
}

// ── Bar ──────────────────────────────────────────────────────────────────────

function shortDay(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : fmtDate(d, 'd MMM yyyy');
}

function listText(values: string[], max = 2): string {
  if (values.length <= max) return values.join(', ');
  return `${values.slice(0, max).join(', ')} +${values.length - max}`;
}

interface Chip {
  key: string;
  label: string;
  title: string;
  remove: (f: ProcessFilter) => ProcessFilter;
}

function chipsFor(f: ProcessFilter): Chip[] {
  const chips: Chip[] = [];
  if (f.time_start || f.time_end) {
    // Dashboards send no time_mode, so the API keeps only the events in the
    // range (trim). Say "events" on the chip, not just a date (A-008).
    const label =
      f.time_start && f.time_end
        ? `Events ${shortDay(f.time_start)} to ${shortDay(f.time_end)}`
        : f.time_start
          ? `Events from ${shortDay(f.time_start)}`
          : `Events until ${shortDay(f.time_end!)}`;
    chips.push({
      key: 'time',
      label,
      title: 'Only the events in this date range count. A case that crosses a bound is cut short.',
      remove: (x) => ({ ...x, time_start: undefined, time_end: undefined }),
    });
  }
  if (f.activities_include?.length) {
    chips.push({
      key: 'inc',
      label: `Contains ${listText(f.activities_include)}`,
      title: `Cases that contain every one of: ${f.activities_include.join(', ')}`,
      remove: (x) => ({ ...x, activities_include: undefined }),
    });
  }
  if (f.activities_exclude?.length) {
    chips.push({
      key: 'exc',
      label: `Without ${listText(f.activities_exclude)}`,
      title: `Cases that contain none of: ${f.activities_exclude.join(', ')}`,
      remove: (x) => ({ ...x, activities_exclude: undefined }),
    });
  }
  (f.attributes ?? []).forEach((a, i) => {
    const name = a.column === RESOURCE_COL ? 'Resource' : a.column;
    chips.push({
      key: `attr-${a.column}-${i}`,
      label: `${name} ${a.exclude ? 'is not' : 'is'} ${listText(a.values)}`,
      title: `${name} ${a.exclude ? 'is none of' : 'is one of'}: ${a.values.join(', ')}`,
      remove: (x) => ({ ...x, attributes: (x.attributes ?? []).filter((_, j) => j !== i) }),
    });
  });
  const other =
    (f.variants?.length ? 1 : 0) +
    (f.duration_min != null || f.duration_max != null ? 1 : 0) +
    (f.start_activities?.length ? 1 : 0) +
    (f.end_activities?.length ? 1 : 0) +
    (f.required_edges?.length ? 1 : 0) +
    (f.forbidden_edges?.length ? 1 : 0);
  if (other > 0) {
    chips.push({
      key: 'other',
      label: `${other} more ${other === 1 ? 'filter' : 'filters'}`,
      title: 'Filters set outside this bar, such as variants, durations or paths',
      remove: (x) => ({
        ...x,
        variants: undefined,
        duration_min: undefined,
        duration_max: undefined,
        start_activities: undefined,
        end_activities: undefined,
        required_edges: undefined,
        forbidden_edges: undefined,
      }),
    });
  }
  return chips;
}

export interface CaseCounts {
  filtered: number;
  total: number;
  logs: number;
}

export default function FilterBar({
  filters,
  options,
  optionsLoading,
  onChange,
  counts,
  readOnly = false,
  trailing,
}: {
  filters: ProcessFilter | null;
  options: DashboardFilterOptions | null;
  optionsLoading?: boolean;
  onChange?: (next: ProcessFilter | null) => void;
  counts: CaseCounts | null;
  readOnly?: boolean;
  /** Controls shown at the right end of the bar. */
  trailing?: ReactNode;
}) {
  const f = filters ?? {};
  const chips = chipsFor(f);
  const commit = (next: ProcessFilter) => onChange?.(normalizeFilters(next));
  const attrs = f.attributes ?? [];
  const resourceFilter = attrs.find((a) => a.column === RESOURCE_COL);
  const caseAttrs = (options?.attributes ?? []).filter((a) => a.column !== RESOURCE_COL);

  const setAttribute = (next: AttributeFilter | null, column: string) => {
    const rest = attrs.filter((a) => a.column !== column);
    commit({ ...f, attributes: next && next.values.length ? [...rest, next] : rest });
  };

  const countText = counts
    ? chips.length > 0
      ? `Filtered to ${counts.filtered.toLocaleString('en-US')} of ${counts.total.toLocaleString('en-US')} cases`
      : `${counts.total.toLocaleString('en-US')} cases`
    : null;
  const countTitle = counts && counts.logs > 1 ? `Summed over ${counts.logs} event logs` : undefined;

  if (readOnly) {
    if (chips.length === 0 && !countText) return null;
    return (
      <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
        {chips.length > 0 && <Filter className="h-3.5 w-3.5 text-fg-faint" aria-hidden="true" />}
        {chips.map((c) => (
          <span key={c.key} className="rounded-md bg-tint px-2 py-0.5 text-fg-secondary" title={c.title}>
            {c.label}
          </span>
        ))}
        {countText && (
          <span className="ml-1 text-fg-muted" title={countTitle}>
            {countText}
          </span>
        )}
      </div>
    );
  }

  const disabled = !options && !optionsLoading;

  return (
    <div className="flex flex-wrap items-center gap-2" data-export-hide-controls>
      <div className="flex flex-wrap items-center gap-1.5" data-export-hide>
        <Popover
          label="Dates"
          icon={<CalendarRange className="h-3.5 w-3.5 text-fg-faint" />}
          active={!!(f.time_start || f.time_end)}
          disabled={disabled}
          width="w-80"
        >
          {(close) => (
            <DatePanel
              filters={f}
              range={options?.time_range ?? null}
              onApply={(start, end) => {
                commit({ ...f, time_start: start, time_end: end });
                close();
              }}
            />
          )}
        </Popover>
        <Popover
          label="Activities"
          icon={<Filter className="h-3.5 w-3.5 text-fg-faint" />}
          active={!!(f.activities_include?.length || f.activities_exclude?.length)}
          disabled={disabled}
        >
          {(close) => (
            <ActivityPanel
              options={options?.activities ?? []}
              include={f.activities_include ?? []}
              exclude={f.activities_exclude ?? []}
              onApply={(include, exclude) => {
                commit({ ...f, activities_include: include, activities_exclude: exclude });
                close();
              }}
            />
          )}
        </Popover>
        <Popover
          label="Resources"
          icon={<UserRound className="h-3.5 w-3.5 text-fg-faint" />}
          active={!!resourceFilter}
          disabled={disabled}
        >
          {(close) => (
            <ValuesPanel
              options={options?.resources ?? []}
              initial={resourceFilter}
              emptyText="These logs have no resource column."
              onApply={(values, exclude) => {
                setAttribute({ column: RESOURCE_COL, values, exclude: exclude || undefined }, RESOURCE_COL);
                close();
              }}
            />
          )}
        </Popover>
        <Popover
          label="Attributes"
          icon={<Tag className="h-3.5 w-3.5 text-fg-faint" />}
          active={attrs.some((a) => a.column !== RESOURCE_COL)}
          disabled={disabled}
        >
          {(close) => (
            <AttributePanel
              columns={caseAttrs}
              current={attrs}
              onApply={(column, values, exclude) => {
                setAttribute({ column, values, exclude: exclude || undefined }, column);
                close();
              }}
            />
          )}
        </Popover>
      </div>

      {chips.map((c) => (
        <span
          key={c.key}
          className="inline-flex h-7 max-w-[20rem] items-center gap-1 rounded-full border border-accent/25 bg-accent/10 pl-2.5 pr-1 text-[12px] text-fg"
          title={c.title}
        >
          <span className="truncate">{c.label}</span>
          <button
            type="button"
            onClick={() => commit(c.remove(f))}
            className="rounded-full p-0.5 text-fg-muted hover:bg-accent/15 hover:text-fg"
            aria-label={`Remove filter: ${c.label}`}
            data-export-hide
          >
            <X className="h-3 w-3" />
          </button>
        </span>
      ))}
      {chips.length > 1 && (
        <button
          type="button"
          onClick={() => onChange?.(null)}
          className="text-[12px] font-medium text-fg-muted hover:text-fg"
          data-export-hide
        >
          Clear all
        </button>
      )}
      <div className="ml-auto flex items-center gap-3">
        {countText && (
          <span
            className={clsx('text-[12px] tabular-nums', chips.length ? 'font-medium text-fg-secondary' : 'text-fg-muted')}
            title={countTitle}
            role="status"
          >
            {countText}
          </span>
        )}
        {trailing}
      </div>
    </div>
  );
}

function ActivityPanel({
  options,
  include,
  exclude,
  onApply,
}: {
  options: string[];
  include: string[];
  exclude: string[];
  onApply: (include: string[], exclude: string[]) => void;
}) {
  const [mode, setMode] = useState<'include' | 'exclude'>(exclude.length && !include.length ? 'exclude' : 'include');
  const [inc, setInc] = useState(include);
  const [exc, setExc] = useState(exclude);
  return (
    <div>
      <Segmented
        ariaLabel="Activity filter mode"
        value={mode}
        options={[
          { value: 'include', label: `Must contain${inc.length ? ` (${inc.length})` : ''}` },
          { value: 'exclude', label: `Exclude${exc.length ? ` (${exc.length})` : ''}` },
        ]}
        onChange={setMode}
      />
      <p className="my-2 text-[11px] text-fg-faint">
        {mode === 'include'
          ? 'Keep cases that contain every checked activity.'
          : 'Drop cases that contain any checked activity.'}
      </p>
      <CheckList
        options={options}
        selected={mode === 'include' ? inc : exc}
        onChange={(next) => (mode === 'include' ? setInc(next) : setExc(next))}
        emptyText="No activities found in these logs."
      />
      <PanelActions
        onClear={() => onApply([], [])}
        onApply={() => onApply(inc, exc.filter((a) => !inc.includes(a)))}
      />
    </div>
  );
}

function ValuesPanel({
  options,
  initial,
  emptyText,
  onApply,
}: {
  options: string[];
  initial?: AttributeFilter;
  emptyText: string;
  onApply: (values: string[], exclude: boolean) => void;
}) {
  const [values, setValues] = useState(initial?.values ?? []);
  const [exclude, setExclude] = useState(!!initial?.exclude);
  return (
    <div>
      {options.length > 0 && (
        <div className="mb-2">
          <Segmented
            ariaLabel="Match mode"
            value={exclude ? 'exclude' : 'include'}
            options={[
              { value: 'include', label: 'Is any of' },
              { value: 'exclude', label: 'Is none of' },
            ]}
            onChange={(v) => setExclude(v === 'exclude')}
          />
        </div>
      )}
      <CheckList options={options} selected={values} onChange={setValues} emptyText={emptyText} />
      {options.length > 0 && <PanelActions onClear={() => onApply([], false)} onApply={() => onApply(values, exclude)} />}
    </div>
  );
}

function AttributePanel({
  columns,
  current,
  onApply,
}: {
  columns: Array<{ column: string; values: string[] }>;
  current: AttributeFilter[];
  onApply: (column: string, values: string[], exclude: boolean) => void;
}) {
  const [column, setColumn] = useState(columns[0]?.column ?? '');
  const col = columns.find((c) => c.column === column);
  const existing = current.find((a) => a.column === column);
  if (columns.length === 0) {
    return <p className="py-2 text-[12px] text-fg-muted">These logs have no case attributes to filter on.</p>;
  }
  return (
    <div>
      <label className="mb-2 block text-[11px] text-fg-muted">
        Attribute
        <select value={column} onChange={(e) => setColumn(e.target.value)} className="select mt-1 h-8 py-1 text-[12px]">
          {columns.map((c) => (
            <option key={c.column} value={c.column}>
              {c.column}
            </option>
          ))}
        </select>
      </label>
      <ValuesPanel
        key={column}
        options={col?.values ?? []}
        initial={existing}
        emptyText="No values for this attribute."
        onApply={(values, exclude) => onApply(column, values, exclude)}
      />
    </div>
  );
}
