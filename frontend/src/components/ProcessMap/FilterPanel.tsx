import { useEffect, useState } from 'react';
import { Filter, ChevronDown, Clock, Activity, Users, BarChart3, ArrowRight, X, Ban } from 'lucide-react';
import clsx from 'clsx';
import { mining as miningApi } from '@/api/client';
import { Input, Select, controlClasses } from '@/components/ui';
import type { ProcessFilter, FilterOptions, TimeMode } from '@/types';

const DEFAULT_TIME_MODE: TimeMode = 'intersecting';

const TIME_MODES: { value: TimeMode; label: string; help: string }[] = [
  { value: 'intersecting', label: 'Cases active in the range', help: 'Whole cases with any event in the range.' },
  { value: 'started', label: 'Cases that started in it', help: 'Whole cases whose first event is in the range.' },
  { value: 'completed', label: 'Cases that ended in it', help: 'Whole cases whose last event is in the range.' },
  { value: 'contained', label: 'Cases fully inside it', help: 'Whole cases that start and end in the range.' },
  {
    value: 'trim',
    label: 'Only events in the range',
    help: 'Drops events outside the range, so cases that cross a bound are cut short and their durations shrink.',
  },
];
import { getCached, setCached } from '@/store/analysisCache';

interface FilterPanelProps {
  eventLogId: string;
  filters: ProcessFilter;
  onChange: (filters: ProcessFilter) => void;
}

function formatDur(s: number): string {
  if (s < 60) return `${s.toFixed(0)}s`;
  if (s < 3600) return `${(s / 60).toFixed(1)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(1)}h`;
  return `${(s / 86400).toFixed(1)}d`;
}

function Section({ label, icon: Icon, children, defaultOpen = false }: {
  label: string;
  icon: React.ElementType;
  children: React.ReactNode;
  defaultOpen?: boolean;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="border-b border-line last:border-b-0">
      <button
        onClick={() => setOpen(!open)}
        className="flex w-full items-center justify-between px-3 py-2.5 text-left text-[13px] font-medium text-fg hover:bg-tint transition-colors"
        aria-expanded={open}
      >
        <span className="flex items-center gap-1.5">
          <Icon size={13} className="text-fg-muted" aria-hidden />
          {label}
        </span>
        <ChevronDown size={13} className={clsx('text-fg-muted transition-transform', open && 'rotate-180')} aria-hidden />
      </button>
      {open && <div className="px-3 pb-3 space-y-2">{children}</div>}
    </div>
  );
}

function MultiSelect({ label, options, selected, onChange, placeholder }: {
  label: string;
  options: string[];
  selected: string[];
  onChange: (v: string[]) => void;
  placeholder: string;
}) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open]);
  const toggle = (v: string) => {
    onChange(selected.includes(v) ? selected.filter((s) => s !== v) : [...selected, v]);
  };
  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-label={label}
        aria-expanded={open}
        className={clsx(controlClasses({ size: 'sm' }), 'flex cursor-pointer items-center justify-between text-left text-fg-secondary')}
      >
        <span className="truncate">{selected.length ? `${selected.length} selected` : placeholder}</span>
        <ChevronDown size={14} className="ml-1 shrink-0 text-fg-muted" aria-hidden />
      </button>
      {open && (
        <div className="absolute left-0 right-0 top-full z-50 mt-1 max-h-40 overflow-y-auto rounded-xl border border-line bg-surface-2 py-1 shadow-lg">
          {options.map((opt) => (
            <label key={opt} className="flex cursor-pointer items-center gap-2 px-2.5 py-1.5 text-[13px] text-fg-secondary hover:bg-tint">
              <input
                type="checkbox"
                checked={selected.includes(opt)}
                onChange={() => toggle(opt)}
              />
              <span className="truncate">{opt}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  );
}

export default function FilterPanel({ eventLogId, filters, onChange }: FilterPanelProps) {
  const [options, setOptions] = useState<FilterOptions | null>(null);
  // The mode to use once a time is picked; a range already set keeps its own
  // (a range without one, e.g. from an older link, is the API default: trim).
  const [pendingMode, setPendingMode] = useState<TimeMode>(DEFAULT_TIME_MODE);
  const timeMode: TimeMode =
    filters.time_mode ?? (filters.time_start || filters.time_end ? 'trim' : pendingMode);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const cached = getCached<FilterOptions>(eventLogId, 'filter_options');
    if (cached) { setOptions(cached); setLoading(false); return; }
    setLoading(true);
    miningApi.getFilterOptions(eventLogId)
      .then((opts) => { setCached(eventLogId, 'filter_options', opts); setOptions(opts); })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [eventLogId]);

  const activeCount = [
    filters.time_start || filters.time_end,
    filters.duration_min != null || filters.duration_max != null,
    filters.activities_include?.length,
    filters.activities_exclude?.length,
    filters.start_activities?.length,
    filters.end_activities?.length,
    filters.attributes?.length,
    filters.required_edges?.length,
    filters.forbidden_edges?.length,
  ].filter(Boolean).length;

  const removeRequiredEdge = (idx: number) => {
    const next = (filters.required_edges ?? []).filter((_, i) => i !== idx);
    onChange({ ...filters, required_edges: next.length ? next : undefined });
  };
  const removeForbiddenEdge = (idx: number) => {
    const next = (filters.forbidden_edges ?? []).filter((_, i) => i !== idx);
    onChange({ ...filters, forbidden_edges: next.length ? next : undefined });
  };

  const clearAll = () => onChange({});

  if (loading) {
    return (
      <div className="flex items-center justify-center py-6 text-[12px] text-fg-muted">
        <div className="h-3 w-3 animate-spin rounded-full border-2 border-line border-t-accent mr-2" />
        Loading filters...
      </div>
    );
  }

  if (!options) return null;

  return (
    <div className="flex flex-col overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <span className="flex items-center gap-1.5 text-[13px] font-medium text-fg">
          <Filter size={13} className="text-fg-muted" aria-hidden />
          Filters
          {activeCount > 0 && (
            <span className="rounded-full bg-accent/10 px-1.5 py-0.5 text-[11px] font-semibold text-accent-strong">{activeCount}</span>
          )}
        </span>
        {activeCount > 0 && (
          <button type="button" onClick={clearAll} className="text-[12px] text-fg-secondary underline-offset-2 transition-colors hover:text-fg hover:underline">
            Clear all
          </button>
        )}
      </div>

      <div className="flex-1 overflow-y-auto">
        {/* Timeframe. The mode says what the range keeps (A-008); new ranges
            keep whole cases that were active in it. */}
        <Section label="Timeframe" icon={Clock}>
          <div className="space-y-1.5">
            <Input
              size="sm"
              type="datetime-local"
              label="From (UTC)"
              value={filters.time_start ?? ''}
              onChange={(e) =>
                onChange({
                  ...filters,
                  time_start: e.target.value || undefined,
                  time_mode: filters.time_mode ?? pendingMode,
                })
              }
            />
            <Input
              size="sm"
              type="datetime-local"
              label="To (UTC)"
              value={filters.time_end ?? ''}
              onChange={(e) =>
                onChange({
                  ...filters,
                  time_end: e.target.value || undefined,
                  time_mode: filters.time_mode ?? pendingMode,
                })
              }
            />
            <Select
              size="sm"
              label="Keep"
              value={timeMode}
              onChange={(e) => {
                const mode = e.target.value as TimeMode;
                setPendingMode(mode);
                if (filters.time_start || filters.time_end) onChange({ ...filters, time_mode: mode });
              }}
              options={TIME_MODES.map((m) => ({ value: m.value, label: m.label }))}
            />
            <p className="text-[12px] text-fg-muted">
              {TIME_MODES.find(
                (m) => m.value === timeMode,
              )?.help}
            </p>
          </div>
        </Section>

        {/* Case duration */}
        <Section label="Case duration" icon={BarChart3}>
          <div className="space-y-1.5">
            <div className="flex items-center gap-2">
              <div className="flex-1">
                <Input
                  size="sm"
                  label="Min"
                  type="number"
                  placeholder={formatDur(options.duration_min)}
                  value={filters.duration_min ?? ''}
                  onChange={(e) => onChange({ ...filters, duration_min: e.target.value ? Number(e.target.value) : undefined })}
                />
              </div>
              <div className="flex-1">
                <Input
                  size="sm"
                  label="Max"
                  type="number"
                  placeholder={formatDur(options.duration_max)}
                  value={filters.duration_max ?? ''}
                  onChange={(e) => onChange({ ...filters, duration_max: e.target.value ? Number(e.target.value) : undefined })}
                />
              </div>
            </div>
            <p className="text-[12px] text-fg-muted">Duration in seconds ({formatDur(options.duration_min)} – {formatDur(options.duration_max)})</p>
          </div>
        </Section>

        {/* Activities */}
        <Section label="Activities" icon={Activity} defaultOpen>
          <div className="space-y-2">
            <div>
              <span className="mb-1 block text-[12px] font-medium text-fg-secondary">Must include</span>
              <MultiSelect
                label="Must include"
                options={options.activities}
                selected={filters.activities_include ?? []}
                onChange={(v) => onChange({ ...filters, activities_include: v.length ? v : undefined })}
                placeholder="Any activity"
              />
            </div>
            <div>
              <span className="mb-1 block text-[12px] font-medium text-fg-secondary">Exclude</span>
              <MultiSelect
                label="Exclude"
                options={options.activities}
                selected={filters.activities_exclude ?? []}
                onChange={(v) => onChange({ ...filters, activities_exclude: v.length ? v : undefined })}
                placeholder="None excluded"
              />
            </div>
          </div>
        </Section>

        {/* Start and end activities */}
        <Section label="Endpoints" icon={Activity}>
          <div className="space-y-2">
            <div>
              <span className="mb-1 block text-[12px] font-medium text-fg-secondary">Starts with</span>
              <MultiSelect
                label="Starts with"
                options={options.start_activities}
                selected={filters.start_activities ?? []}
                onChange={(v) => onChange({ ...filters, start_activities: v.length ? v : undefined })}
                placeholder="Any start"
              />
            </div>
            <div>
              <span className="mb-1 block text-[12px] font-medium text-fg-secondary">Ends with</span>
              <MultiSelect
                label="Ends with"
                options={options.end_activities}
                selected={filters.end_activities ?? []}
                onChange={(v) => onChange({ ...filters, end_activities: v.length ? v : undefined })}
                placeholder="Any end"
              />
            </div>
          </div>
        </Section>

        {/* Edge filters, populated by clicking edges on the map. */}
        {((filters.required_edges && filters.required_edges.length > 0) ||
          (filters.forbidden_edges && filters.forbidden_edges.length > 0)) && (
          <Section label="Edges" icon={ArrowRight} defaultOpen>
            <div className="space-y-2">
              {filters.required_edges && filters.required_edges.length > 0 && (
                <div>
                  <span className="mb-1 block text-[12px] font-medium text-fg-secondary">Must traverse</span>
                  <div className="space-y-1">
                    {filters.required_edges.map(([s, t], i) => (
                      <div
                        key={`req-${i}`}
                        className="flex items-center gap-1 rounded border border-accent/30 bg-accent/5 px-1.5 py-1 text-[12px] text-fg-secondary"
                      >
                        <span className="truncate">{s}</span>
                        <ArrowRight size={9} className="shrink-0 text-fg-faint" />
                        <span className="truncate flex-1">{t}</span>
                        <button
                          onClick={() => removeRequiredEdge(i)}
                          className="shrink-0 text-fg-faint hover:text-fg"
                          aria-label="Remove required edge"
                        >
                          <X size={10} />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
              {filters.forbidden_edges && filters.forbidden_edges.length > 0 && (
                <div>
                  <span className="mb-1 block text-[12px] font-medium text-fg-secondary">Must not traverse</span>
                  <div className="space-y-1">
                    {filters.forbidden_edges.map(([s, t], i) => (
                      <div
                        key={`forb-${i}`}
                        className="flex items-center gap-1 rounded border border-danger/30 bg-danger/5 px-1.5 py-1 text-[12px] text-fg-secondary"
                      >
                        <Ban size={9} className="shrink-0 text-danger" />
                        <span className="truncate">{s}</span>
                        <ArrowRight size={9} className="shrink-0 text-fg-faint" />
                        <span className="truncate flex-1">{t}</span>
                        <button
                          onClick={() => removeForbiddenEdge(i)}
                          className="shrink-0 text-fg-faint hover:text-fg"
                          aria-label="Remove forbidden edge"
                        >
                          <X size={10} />
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          </Section>
        )}

        {/* Attribute filters */}
        {Object.keys(options.attributes).length > 0 && (
          <Section label="Attributes" icon={Users}>
            <div className="space-y-2">
              {Object.entries(options.attributes).map(([col, vals]) => (
                <div key={col}>
                  <span className="mb-1 block text-[12px] font-medium text-fg-secondary">{col}</span>
                  <MultiSelect
                    label={col}
                    options={vals}
                    selected={
                      filters.attributes?.find((a) => a.column === col)?.values ?? []
                    }
                    onChange={(v) => {
                      const existing = (filters.attributes ?? []).filter((a) => a.column !== col);
                      const next = v.length ? [...existing, { column: col, values: v }] : existing;
                      onChange({ ...filters, attributes: next.length ? next : undefined });
                    }}
                    placeholder={`All ${col}`}
                  />
                </div>
              ))}
            </div>
          </Section>
        )}
      </div>
    </div>
  );
}
