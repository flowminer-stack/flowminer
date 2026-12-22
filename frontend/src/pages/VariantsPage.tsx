import { useEffect, useMemo, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, ChevronRight, Search, TrendingUp, X } from 'lucide-react';
import clsx from 'clsx';
import { useMiningStore } from '@/store';
import { useEventLogData } from '@/hooks/useProcessMining';
import { useFilterUrlSync } from '@/hooks/useFilterUrlSync';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import RelatedAnalyses from '@/components/common/RelatedAnalyses';
import VariantExplainDrawer from '@/components/Variants/VariantExplainDrawer';
import VariantEvolution from '@/components/Variants/VariantEvolution';
import VariantFlow from '@/components/Variants/VariantFlow';
import VariantDNA from '@/components/Variants/VariantDNA';
import LogScopeBar from '@/components/Filters/LogScopeBar';
import LogExportShare from '@/components/Filters/LogExportShare';
import { useLogHeaderActions } from '@/components/Layout/LogFrame';
import { Button, EmptyState, SegmentedControl } from '@/components/ui';
import { useFilterStore, useActiveProcessFilter } from '@/store/filterStore';
import { formatDuration, plural } from '@/utils/format';
import type { Variant } from '@/types';

type VariantTab = 'list' | 'flow' | 'sequence';

const PAGE = 7;
// Ink shades for the top-variant share bar, darkest first.
const SHADES = [1, 0.85, 0.72, 0.6, 0.5, 0.4, 0.3];
// Long paths show this many steps, then "+N more".
const MAX_STEPS = 12;

const pct = (n: number) => `${n < 10 ? n.toFixed(1) : n.toFixed(0)}%`;
const dur = (s: number | null) => (s == null ? '–' : formatDuration(s));

function StepChips({ steps }: { steps: string[] }) {
  const shown = steps.slice(0, MAX_STEPS);
  return (
    <>
      {shown.map((s, i) => (
        <span
          key={i}
          className="inline-flex items-center whitespace-nowrap rounded-[5px] bg-surface-3 px-[7px] py-0.5 text-[12px] text-fg"
        >
          {s}
        </span>
      ))}
      {steps.length > MAX_STEPS && (
        <span className="whitespace-nowrap px-1 text-[12px] text-fg-muted">+{steps.length - MAX_STEPS} more</span>
      )}
    </>
  );
}

export default function VariantsPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const navigate = useNavigate();
  useFilterUrlSync(eventLogId);

  const { eventLog } = useEventLogData(eventLogId);
  const { variants, variantsLoading, error, fetchVariants } = useMiningStore();
  const [activeTab, setActiveTab] = useState<VariantTab>('list');
  const [search, setSearch] = useState('');
  const [shown, setShown] = useState(PAGE);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [explainTarget, setExplainTarget] = useState<{ activities: string[]; label: string } | null>(null);
  const addChip = useFilterStore((s) => s.addChip);
  const setFilterLog = useFilterStore((s) => s.setEventLog);
  // The filter chips scope this page (A-007).
  const filters = useActiveProcessFilter(eventLogId);

  useLogHeaderActions(
    eventLogId ? <LogExportShare eventLogId={eventLogId} analysis="variants" filters={filters} /> : null,
    [eventLogId, filters],
  );

  useEffect(() => {
    if (eventLogId) fetchVariants(eventLogId, filters);
  }, [eventLogId, fetchVariants, filters]);

  const all = useMemo(() => variants?.variants ?? [], [variants]);
  const rankOf = useMemo(() => new Map(all.map((v, i) => [v.id, i + 1])), [all]);
  const filtered = useMemo(() => {
    if (!search) return all;
    const q = search.toLowerCase();
    return all.filter((v) => v.activities.some((a) => a.toLowerCase().includes(q)));
  }, [all, search]);

  useEffect(() => setShown(PAGE), [search, variants]);

  const selected: Variant | undefined =
    all.find((v) => v.id === selectedId) ?? filtered[0] ?? all[0];
  const selectedRank = selected ? rankOf.get(selected.id) ?? 1 : 1;

  // Summary numbers. The API may return only the most common variants, so
  // the share of one-off paths is a lower bound ("at least").
  const summary = useMemo(() => {
    if (!variants || all.length === 0) return null;
    const total = variants.total_cases || 1;
    const top = all.slice(0, 7);
    const topShare = top.reduce((s, v) => s + v.percentage, 0);
    const unseen = Math.max(0, variants.total_variants - all.length);
    const minShown = Math.min(...all.map((v) => v.frequency));
    const singletonCases = all.filter((v) => v.frequency === 1).length + (minShown === 1 ? unseen : 0);
    return {
      top,
      topShare,
      singletonPct: (singletonCases / total) * 100,
      maxTop: top[0]?.percentage ?? 1,
    };
  }, [variants, all]);

  const scopeVariant = (v: Variant, thenMap: boolean) => {
    if (!eventLogId) return;
    // Bind the chips to this log first: binding from another log clears them.
    setFilterLog(eventLogId);
    addChip({
      type: 'variant',
      label: `variant #${rankOf.get(v.id) ?? v.id}: ${v.activities[0] ?? '?'} → … (${plural(v.frequency, 'case')})`,
      payload: { activities: v.activities },
    });
    if (thenMap) navigate(`/process/${eventLogId}?tab=map`);
  };

  const n = variants?.total_variants ?? 0;
  const cases = variants?.total_cases ?? 0;

  return (
    <div className="flex flex-col gap-3.5">
      {eventLogId && (
        <LogScopeBar
          eventLogId={eventLogId}
          totalCases={eventLog?.total_cases}
          attributeColumns={eventLog?.additional_columns ?? []}
          variantCount={variants ? variants.total_variants : null}
          variantError={error && !variantsLoading ? error : null}
          onRetryVariants={() => eventLogId && fetchVariants(eventLogId, filters)}
        />
      )}

      {error && !variantsLoading ? (
        <EmptyState
          title="Variants could not be loaded"
          description={error}
          action={<Button onClick={() => eventLogId && fetchVariants(eventLogId, filters)}>Try again</Button>}
        />
      ) : (
        <>
          {/* Summary */}
          <section
            aria-label="Variant summary"
            className="flex flex-wrap items-center gap-x-8 gap-y-4 rounded-xl border border-line bg-surface-2 px-5 py-[18px]"
          >
            <div className="flex min-w-0 flex-[1_1_340px] flex-col gap-1.5">
              {variantsLoading || !variants ? (
                <>
                  <div className="skeleton h-6 w-64" />
                  <div className="skeleton h-4 w-full max-w-md" />
                </>
              ) : (
                <>
                  <h2 className="text-[20px] font-semibold tabular-nums tracking-[-0.02em] text-fg">
                    {n.toLocaleString()} path{n === 1 ? '' : 's'} through {cases.toLocaleString()} case
                    {cases === 1 ? '' : 's'}
                  </h2>
                  {summary && (
                    <p className="text-[14px] leading-[1.5] text-fg-secondary">
                      {summary.singletonPct >= 1 &&
                        `At least ${summary.singletonPct.toFixed(0)}% of cases follow a path no other case takes. `}
                      The {summary.top.length === 1 ? 'most common path covers' : `${summary.top.length} most common paths cover`}{' '}
                      {pct(summary.topShare)}
                      {summary.topShare < 50
                        ? ', so look for shared steps rather than one standard route.'
                        : ', so the main routes give a fair picture of the process.'}
                    </p>
                  )}
                </>
              )}
            </div>
            {summary && (
              <div className="flex min-w-0 flex-[1_1_360px] flex-col gap-2">
                <div className="flex justify-between gap-3 text-[12px] text-fg-secondary">
                  <span>Top {plural(summary.top.length, 'variant')}</span>
                  <span>Everything else · {pct(Math.max(0, 100 - summary.topShare))}</span>
                </div>
                <div aria-hidden className="flex h-3.5 gap-0.5 overflow-hidden rounded bg-surface-4">
                  {summary.top.map((v, i) => (
                    <span
                      key={v.id}
                      className="block h-full bg-ink"
                      style={{ width: `${v.percentage}%`, opacity: SHADES[i] }}
                      title={`Variant ${i + 1}: ${pct(v.percentage)}`}
                    />
                  ))}
                </div>
                <p className="sr-only">
                  The top {plural(summary.top.length, 'variant')} {summary.top.length === 1 ? 'covers' : 'cover'} {pct(summary.topShare)} of cases.
                </p>
              </div>
            )}
          </section>

          <div className="flex flex-wrap items-start gap-3.5">
            {/* Paths */}
            <section
              aria-labelledby="vl-h"
              className="min-w-0 flex-[1_1_560px] overflow-hidden rounded-xl border border-line bg-surface-2"
            >
              <div className="flex flex-wrap items-center gap-2.5 border-b border-line-divider px-3.5 py-3">
                <h2 id="vl-h" className="ml-1 mr-2 text-[15px] font-semibold text-fg">
                  Most common paths
                </h2>
                <SegmentedControl
                  label="View"
                  variant="muted"
                  size="sm"
                  value={activeTab}
                  onChange={setActiveTab}
                  options={[
                    { value: 'list', label: 'List' },
                    { value: 'flow', label: 'Flow' },
                    { value: 'sequence', label: 'Sequence' },
                  ]}
                />
                {activeTab === 'list' && (
                  <label className="ml-auto flex h-[34px] items-center gap-2 rounded-lg border border-line-strong px-2.5 text-[13px] text-fg-muted focus-within:border-fg-faint">
                    <Search size={14} aria-hidden />
                    <span className="sr-only">Filter by activity</span>
                    <input
                      type="text"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Contains activity…"
                      className="w-[150px] min-w-0 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-muted"
                    />
                    {search && (
                      <button type="button" onClick={() => setSearch('')} aria-label="Clear search" className="hover:text-fg">
                        <X size={13} aria-hidden />
                      </button>
                    )}
                  </label>
                )}
              </div>

              {activeTab === 'list' && (
                <>
                  {variantsLoading ? (
                    <div className="flex flex-col gap-2 p-4" aria-label="Loading variants">
                      {Array.from({ length: 6 }).map((_, i) => (
                        <div key={i} className="skeleton h-10" />
                      ))}
                    </div>
                  ) : all.length === 0 ? (
                    <EmptyState
                      variant="inline"
                      title="No variants found"
                      description="The log needs case and activity data to show the paths cases take."
                    />
                  ) : filtered.length === 0 ? (
                    <EmptyState
                      variant="inline"
                      title={`No path contains "${search}"`}
                      description="Try another activity name."
                      action={<Button onClick={() => setSearch('')}>Clear search</Button>}
                    />
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="fm-table min-w-[620px] table-fixed">
                        <colgroup>
                          <col className="w-[6%]" />
                          <col className="w-[54%]" />
                          <col className="w-[10%]" />
                          <col className="w-[15%]" />
                          <col className="w-[15%]" />
                        </colgroup>
                        <thead>
                          <tr>
                            <th scope="col">#</th>
                            <th scope="col">Path</th>
                            <th scope="col" className="!text-right">
                              Cases
                            </th>
                            <th scope="col">Share</th>
                            <th scope="col" className="!text-right">
                              Avg time
                            </th>
                          </tr>
                        </thead>
                        <tbody>
                          {filtered.slice(0, shown).map((v) => {
                            const rank = rankOf.get(v.id) ?? 0;
                            const on = selected?.id === v.id;
                            return (
                              <tr key={v.id} className={clsx(on && 'bg-accent-soft hover:bg-accent-soft')}>
                                <td className="font-mono text-fg-secondary">{rank}</td>
                                <td className="!py-1.5">
                                  <button
                                    type="button"
                                    onClick={() => setSelectedId(v.id)}
                                    aria-pressed={on}
                                    aria-label={`Variant ${rank}: ${v.activities.join(', then ')}`}
                                    className="flex w-full flex-wrap items-center gap-1 rounded-md p-1 text-left"
                                  >
                                    <StepChips steps={v.activities} />
                                  </button>
                                </td>
                                <td className="text-right font-mono">{v.frequency.toLocaleString()}</td>
                                <td>
                                  <div className="flex items-center gap-2">
                                    <span className="min-w-[34px] font-mono">{pct(v.percentage)}</span>
                                    <span aria-hidden className="h-1 flex-1 overflow-hidden rounded-full bg-tint">
                                      <span
                                        className={clsx('block h-1', on ? 'bg-accent' : 'bg-ink')}
                                        style={{ width: `${Math.max(2, (v.percentage / (summary?.maxTop || 1)) * 100)}%` }}
                                      />
                                    </span>
                                  </div>
                                </td>
                                <td className="text-right font-mono">{dur(v.avg_duration)}</td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                  {filtered.length > 0 && (
                    <div className="flex items-center justify-between border-t border-line-divider px-4 py-2.5 text-[12px] text-fg-muted">
                      <span>
                        Showing <span className="font-mono">{Math.min(shown, filtered.length)}</span> of{' '}
                        <span className="font-mono">{(search ? filtered.length : n).toLocaleString()}</span>
                        {!search && all.length < n && ` (the ${all.length.toLocaleString()} most common are listed)`}
                      </span>
                      {shown < filtered.length && (
                        <Button size="sm" className="h-[30px] text-[12px]" onClick={() => setShown((s) => s + 20)}>
                          Show more
                        </Button>
                      )}
                    </div>
                  )}
                </>
              )}

              {activeTab === 'flow' && (
                <div className="p-4">
                  <VariantFlow variants={all} totalCases={cases} />
                </div>
              )}
              {activeTab === 'sequence' && (
                <div className="p-4">
                  <VariantDNA variants={all} totalCases={cases} />
                </div>
              )}
            </section>

            {/* Selected variant */}
            {selected && !variantsLoading && (
              <aside
                aria-label="Selected variant"
                className="flex min-w-[280px] flex-[0_1_320px] flex-col gap-4 rounded-xl border border-line bg-surface-2 p-[18px] max-sm:min-w-0 max-sm:flex-[1_1_100%]"
              >
                <div className="flex flex-col gap-1">
                  <span className="text-[12px] text-fg-muted">Variant {selectedRank}</span>
                  <h2 className="text-[18px] font-semibold tracking-[-0.01em] text-fg">
                    {selected.frequency.toLocaleString()} case{selected.frequency === 1 ? '' : 's'} ·{' '}
                    {pct(selected.percentage)}
                  </h2>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div className="flex min-w-0 flex-col gap-0.5 rounded-lg bg-surface-0 p-2.5">
                    <span className="text-[11px] text-fg-muted">Avg time</span>
                    <span className="font-mono text-[14px] font-medium">{dur(selected.avg_duration)}</span>
                  </div>
                  <div className="flex min-w-0 flex-col gap-0.5 rounded-lg bg-surface-0 p-2.5">
                    <span className="text-[11px] text-fg-muted">Range</span>
                    <span className="truncate font-mono text-[13px] font-medium">
                      {selected.min_duration == null
                        ? '–'
                        : `${formatDuration(selected.min_duration)} – ${dur(selected.max_duration)}`}
                    </span>
                  </div>
                </div>
                <ol className="m-0 flex max-h-[420px] list-none flex-col overflow-y-auto p-0">
                  {selected.activities.map((a, j) => (
                    <li key={j} className="flex min-h-[34px] items-center gap-3">
                      <span
                        aria-hidden
                        className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-ink font-mono text-[11px] font-medium text-ink-fg"
                      >
                        {j + 1}
                      </span>
                      <span className="text-[14px] text-fg">{a}</span>
                    </li>
                  ))}
                </ol>
                <div className="mt-auto flex flex-col gap-2">
                  <Button
                    variant="primary"
                    size="lg"
                    className="w-full text-[13px]"
                    data-tour="variant-focus"
                    onClick={() => scopeVariant(selected, false)}
                  >
                    Scope to {selected.frequency === 1 ? 'this case' : `these ${plural(selected.frequency, 'case')}`}
                  </Button>
                  <div className="flex gap-2">
                    <Button size="lg" className="flex-1 text-[13px]" onClick={() => scopeVariant(selected, true)}>
                      Show on map
                    </Button>
                    <Button
                      size="lg"
                      className="flex-1 text-[13px]"
                      onClick={() =>
                        setExplainTarget({
                          activities: selected.activities,
                          label: `Variant #${selectedRank} - ${pct(selected.percentage)} - ${dur(selected.avg_duration)}`,
                        })
                      }
                    >
                      Why this path?
                    </Button>
                  </div>
                </div>
              </aside>
            )}
          </div>
        </>
      )}

      {/* Not in the redesign's main view: the path mix over time and the
          related analyses sit in a closed disclosure at the bottom. */}
      {eventLogId && (
        <details
          data-tour="variant-evolution"
          className="group rounded-xl border border-line bg-surface-2"
          onToggle={(e) => setMoreOpen((e.currentTarget as HTMLDetailsElement).open)}
        >
          <summary className="flex cursor-pointer list-none items-center gap-2 rounded-xl px-5 py-3.5 text-[14px] font-medium text-fg hover:bg-surface-3 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40 [&::-webkit-details-marker]:hidden">
            <ChevronRight size={15} aria-hidden className="text-fg-muted transition-transform group-open:rotate-90" />
            More
            <span className="text-[13px] font-normal text-fg-muted">Path mix over time, where to look next</span>
          </summary>
          <div className="flex flex-col gap-5 border-t border-line-divider p-5">
            {moreOpen && !error && (
              <section aria-labelledby="ve-h">
                <h2 id="ve-h" className="text-[15px] font-semibold text-fg">How the path mix changes</h2>
                <p className="mt-0.5 text-[12px] text-fg-muted">How the most common variants change over time.</p>
                {/* Evolution reads the full log; say so under a filter. */}
                <FilterScopeNotice eventLogId={eventLogId} subject="Variant evolution" className="mb-3 mt-3" />
                <div className="mt-3">
                  <VariantEvolution eventLogId={eventLogId} />
                </div>
              </section>
            )}
            <RelatedAnalyses
              items={[
                {
                  label: 'Conformance',
                  hint: 'See which of these paths break your reference model',
                  icon: CheckCircle2,
                  to: `/conformance/${eventLogId}`,
                },
                {
                  label: 'Concept drift',
                  hint: 'Check whether the path mix is shifting over time',
                  icon: TrendingUp,
                  to: `/drift/${eventLogId}`,
                },
                {
                  label: 'Bottlenecks',
                  hint: 'Find the slowest steps inside these variants',
                  icon: AlertTriangle,
                  to: `/bottlenecks/${eventLogId}`,
                },
              ]}
            />
          </div>
        </details>
      )}

      {explainTarget && eventLogId && (
        <VariantExplainDrawer
          eventLogId={eventLogId}
          variantActivities={explainTarget.activities}
          variantLabel={explainTarget.label}
          onClose={() => setExplainTarget(null)}
        />
      )}
    </div>
  );
}
