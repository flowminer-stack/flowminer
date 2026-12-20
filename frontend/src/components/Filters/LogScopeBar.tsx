import { useEffect, useRef, useState, type ReactNode } from 'react';
import { X } from 'lucide-react';
import clsx from 'clsx';
import { AddFilterButton, Button, FilterBar, Pill, Select, type FilterBarStat } from '@/components/ui';
import { governance, mining as miningApi, isFilteredToZero } from '@/api/client';
import { useFilterStore, useActiveProcessFilter } from '@/store/filterStore';
import { useProcessFilters } from '@/hooks/useProcessFilters';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { promptDialog } from '@/components/common/ConfirmDialog';
import { formatDuration } from '@/utils/format';
import { describeApiError } from '@/utils/apiError';
import FilterPanel from '@/components/ProcessMap/FilterPanel';
import FilterExpressionBar from './FilterExpressionBar';
import AttributeHistogramPopover from './AttributeHistogramPopover';
import type { ProcessStatistics } from '@/types';

export interface LogScopeBarProps {
  eventLogId: string;
  /** The log's case count, for "All 1,050 cases" and "12 of 1,050 cases". */
  totalCases?: number;
  /** Event-log columns the attribute filter can use. */
  attributeColumns?: string[];
  /** Number of variants in scope, when the page already knows it. Null
   *  while it loads. */
  variantCount?: number | null;
  /** Set when the variant count failed to load. Shows "Retry" in its place. */
  variantError?: string | null;
  /** Ask for the variant count again. */
  onRetryVariants?: () => void;
  /** Called after a view is saved, so a page can refresh its count. */
  onSaved?: () => void;
  className?: string;
  /** Extra controls before "Save view". */
  actions?: ReactNode;
}

/** In place of a number that failed to load: "Retry", with the reason on hover. */
function StatRetry({ what, error, onRetry }: { what: string; error: string; onRetry: () => void }) {
  return (
    <button
      type="button"
      onClick={onRetry}
      title={`Could not load ${what}. ${error}`}
      aria-label={`Could not load ${what}. Retry`}
      className="rounded font-sans text-accent-strong underline underline-offset-2 hover:text-fg"
    >
      Retry
    </button>
  );
}

/**
 * The scope bar under the log tabs. It shows what the page is looking at
 * (all cases, or the filter chips), the scope's median and average case
 * time, and "Save view". "+ Add filter" opens the filter panel and the
 * expression filter in a popover. The chips are the one filter state, so
 * the map, the variants and the performance pages all follow them.
 */
export default function LogScopeBar({
  eventLogId,
  totalCases,
  attributeColumns,
  variantCount,
  variantError,
  onRetryVariants,
  onSaved,
  className,
  actions,
}: LogScopeBarProps) {
  const chips = useFilterStore((s) => s.chips);
  const disabled = useFilterStore((s) => s.disabled);
  const filterLogId = useFilterStore((s) => s.eventLogId);
  const setEventLog = useFilterStore((s) => s.setEventLog);
  const removeChip = useFilterStore((s) => s.removeChip);
  const toggleChip = useFilterStore((s) => s.toggleChip);
  const clearChips = useFilterStore((s) => s.clearChips);
  const serialise = useFilterStore((s) => s.serialise);
  const deserialise = useFilterStore((s) => s.deserialise);
  const addNotification = useUIStore((s) => s.addNotification);
  const stableFilters = useActiveProcessFilter(eventLogId);
  const { filters, setPanelFilters } = useProcessFilters(eventLogId);

  const [open, setOpen] = useState(false);
  const [attr, setAttr] = useState<string | null>(null);
  const [stats, setStats] = useState<ProcessStatistics | null>(null);
  const [statsError, setStatsError] = useState<string | null>(null);
  const [statsTry, setStatsTry] = useState(0);
  const [toZero, setToZero] = useState(false);
  const [saving, setSaving] = useState(false);
  const writeLock = useWriteLock();
  const fileInput = useRef<HTMLInputElement>(null);
  useEscapeKey(() => setOpen(false), open);

  // Bind the chips to this log. Opening another log clears them; the same
  // log keeps them.
  useEffect(() => {
    setEventLog(eventLogId);
  }, [eventLogId, setEventLog]);

  // The scope's numbers. getStatistics is the cheap call (no discovery).
  useEffect(() => {
    let cancelled = false;
    setStats(null);
    setStatsError(null);
    setToZero(false);
    miningApi
      .getStatistics(eventLogId, stableFilters)
      .then((s) => !cancelled && setStats(s))
      .catch((err) => {
        if (cancelled) return;
        if (isFilteredToZero(err)) setToZero(true);
        else setStatsError(describeApiError(err, 'Could not load the case times').message);
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, stableFilters, statsTry]);

  // The log's own case count, computed like the scope numbers. The count
  // stored at ingest can be off by one from what the analyses count, so the
  // stored figure is only a fallback.
  const [logCases, setLogCases] = useState<number | null>(null);
  useEffect(() => {
    let cancelled = false;
    setLogCases(null);
    miningApi
      .getStatistics(eventLogId)
      .then((s) => !cancelled && setLogCases(s.total_cases))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [eventLogId]);
  const allCases = logCases ?? totalCases;

  const ownChips = filterLogId === eventLogId || filterLogId == null ? chips : [];
  const activeCount = ownChips.filter((c) => !disabled[c.id]).length;
  const scopeCases = toZero ? 0 : stats?.total_cases;

  const retryStats = () => setStatsTry((n) => n + 1);
  const timeValue = (seconds: number | undefined, what: string): ReactNode => {
    if (toZero) return '–';
    if (stats && seconds !== undefined) return formatDuration(seconds);
    if (statsError) return <StatRetry what={what} error={statsError} onRetry={retryStats} />;
    return '…';
  };
  const statItems: FilterBarStat[] = [
    { label: 'Median', value: timeValue(stats?.median_case_duration, 'the median case time') },
    { label: 'Average', value: timeValue(stats?.avg_case_duration, 'the average case time') },
  ];
  if (variantCount !== undefined) {
    let value: ReactNode = '…';
    if (variantCount != null) value = variantCount.toLocaleString();
    else if (variantError) {
      value = onRetryVariants ? (
        <StatRetry what="the variant count" error={variantError} onRetry={onRetryVariants} />
      ) : (
        <span title={variantError}>–</span>
      );
    }
    statItems.push({ label: 'Variants', value });
  }

  const saveView = async () => {
    if (writeLock) return;
    const result = await promptDialog({
      title: 'Save view',
      message: 'Saves the current filters under a name, so you or a colleague can open the same scope later.',
      confirmLabel: 'Save view',
      fields: [
        { key: 'name', label: 'Name', required: true },
        { key: 'description', label: 'Description (optional)' },
      ],
    });
    if (!result) return;
    setSaving(true);
    try {
      await governance.createLogVersion({
        event_log_id: eventLogId,
        parent_id: null,
        name: result.name,
        description: result.description || undefined,
        filter_payload: JSON.parse(serialise()),
      });
      addNotification({ type: 'success', title: `Saved view "${result.name}"` });
      onSaved?.();
    } catch {
      addNotification({ type: 'error', title: 'Could not save the view' });
    } finally {
      setSaving(false);
    }
  };

  const exportFilters = () => {
    const blob = new Blob([serialise()], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `flowminer-filters-${Date.now()}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const importFilters = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    deserialise(await file.text());
    e.target.value = '';
  };

  return (
    <FilterBar
      className={className}
      stats={statItems}
      actions={
        <div className="flex items-center gap-2">
          {actions}
          <Button
            size="sm"
            onClick={saveView}
            lockReason={writeLock}
            disabled={saving}
            className="h-[30px] rounded-[7px] px-2.5"
          >
            {saving ? 'Saving…' : 'Save view'}
          </Button>
        </div>
      }
    >
      {activeCount === 0 ? (
        <Pill className="px-2.5 py-1 text-[13px] text-fg">
          All <span className="font-mono">{(stats?.total_cases ?? allCases ?? 0).toLocaleString()}</span> cases
        </Pill>
      ) : (
        <Pill tone="accent" className="px-2.5 py-1 text-[13px]">
          <span className="font-mono">{scopeCases == null ? '…' : scopeCases.toLocaleString()}</span>
          {allCases != null && (
            <>
              {' '}
              of <span className="font-mono">{allCases.toLocaleString()}</span>
            </>
          )}{' '}
          cases
        </Pill>
      )}

      {ownChips.map((c) => {
        const off = !!disabled[c.id];
        return (
          <span
            key={c.id}
            className={clsx(
              'inline-flex h-[30px] max-w-full items-center gap-1 rounded-full border pl-2.5 pr-1 text-[13px]',
              off ? 'border-dashed border-line-strong text-fg-muted line-through' : 'border-line-strong bg-surface-2 text-fg',
            )}
          >
            <button
              type="button"
              onClick={() => toggleChip(c.id)}
              aria-pressed={!off}
              title={off ? 'Turn this filter back on' : 'Turn this filter off without removing it'}
              className="min-w-0 truncate"
            >
              {c.label}
              {c.scope === 'cases' && <span className="ml-1 text-[12px] text-fg-muted">· Cases only</span>}
            </button>
            <button
              type="button"
              onClick={() => removeChip(c.id)}
              aria-label={`Remove filter ${c.label}`}
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-fg-muted hover:bg-tint hover:text-fg"
            >
              <X size={12} aria-hidden />
            </button>
          </span>
        );
      })}

      <div className="relative" data-tour="filter-chip-bar">
        <AddFilterButton onClick={() => setOpen((o) => !o)} />
        {open && (
          <>
            <div className="fixed inset-0 z-20" onClick={() => setOpen(false)} aria-hidden="true" />
            <div
              role="dialog"
              aria-label="Add filter"
              className="absolute left-0 top-full z-30 mt-1.5 flex max-h-[70vh] w-[340px] max-w-[calc(100vw-40px)] flex-col overflow-hidden rounded-xl border border-line bg-surface-2 shadow-lg max-sm:-left-24"
            >
              <div className="flex items-center justify-between border-b border-line-divider px-4 py-3">
                <h2 className="text-[14px] font-semibold text-fg">Add filter</h2>
                <button
                  type="button"
                  onClick={() => setOpen(false)}
                  aria-label="Close"
                  className="flex h-7 w-7 items-center justify-center rounded-md text-fg-muted hover:bg-tint hover:text-fg"
                >
                  <X size={14} aria-hidden />
                </button>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto">
                <div className="flex flex-col gap-2 border-b border-line-divider p-3">
                  <FilterExpressionBar eventLogId={eventLogId} />
                  {attributeColumns && attributeColumns.length > 0 && (
                    <div className="relative">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-[13px] text-fg-secondary">By attribute</span>
                        <Select
                          size="sm"
                          aria-label="By attribute"
                          value=""
                          onChange={(e) => e.target.value && setAttr(e.target.value)}
                          className="w-40"
                          placeholder="Pick a column…"
                          options={attributeColumns.map((col) => ({ value: col, label: col }))}
                        />
                      </div>
                      {attr && (
                        <div className="mt-2">
                          <AttributeHistogramPopover eventLogId={eventLogId} attribute={attr} onClose={() => setAttr(null)} />
                        </div>
                      )}
                    </div>
                  )}
                </div>
                <FilterPanel eventLogId={eventLogId} filters={filters} onChange={setPanelFilters} />
              </div>
              <div className="flex flex-wrap items-center gap-1 border-t border-line-divider px-2 py-2 text-[12.5px]">
                <button
                  type="button"
                  onClick={() => fileInput.current?.click()}
                  className="rounded-md px-2 py-1 text-fg-secondary hover:bg-tint hover:text-fg"
                >
                  Import
                </button>
                <button
                  type="button"
                  onClick={exportFilters}
                  disabled={ownChips.length === 0}
                  className="rounded-md px-2 py-1 text-fg-secondary hover:bg-tint hover:text-fg disabled:opacity-40"
                >
                  Export
                </button>
                <button
                  type="button"
                  onClick={clearChips}
                  disabled={ownChips.length === 0}
                  className="ml-auto rounded-md px-2 py-1 text-fg-secondary hover:bg-tint hover:text-fg disabled:opacity-40"
                >
                  Clear all
                </button>
                <input
                  ref={fileInput}
                  type="file"
                  accept=".json,application/json"
                  className="hidden"
                  onChange={importFilters}
                />
              </div>
            </div>
          </>
        )}
      </div>
    </FilterBar>
  );
}
