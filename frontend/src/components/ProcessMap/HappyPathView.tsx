import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AlertTriangle, ArrowLeft, ArrowRight, GitBranch, X } from 'lucide-react';
import clsx from 'clsx';
import { mining } from '@/api/client';
import { formatDuration, formatNumber } from '@/utils/format';
import type { VariantResponse, Variant, ProcessFilter } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import { EmptyState, ScrollFade, useScrollEdges } from '@/components/ui';
import { Callout, calloutButtonClass } from '@/components/patterns';
import ChipSelect from '@/components/MapViz/ChipSelect';
import { InSlot, type ViewSlots } from '@/components/MapViz/ViewSlots';

interface HappyPathViewProps {
  eventLogId: string;
  /** The active chips: the paths come from the matching cases. */
  filters?: ProcessFilter;
  /** Toolbar and side column of the process page's view frame. */
  slots?: ViewSlots;
}

/** Most columns drawn per variant row. Longer variants end in "+N more". */
const MAX_STEPS = 12;
const COMPARE = ['1', '3', '5', '7'] as const;
type Compare = (typeof COMPARE)[number];

const storageKey = (id: string) => `flowminer-happy-path::${id}`;

function loadCustom(id: string): string[] | null {
  try {
    const raw = localStorage.getItem(storageKey(id));
    const v = raw ? JSON.parse(raw) : null;
    return Array.isArray(v) && v.every((x) => typeof x === 'string') ? v : null;
  } catch {
    return null;
  }
}

/**
 * Draft a reference path from the steps most cases share: every activity
 * that occurs in at least half of the cases, in its average position.
 */
function draftPath(variants: Variant[], totalCases: number): string[] {
  const stats = new Map<string, { cases: number; pos: number }>();
  for (const v of variants) {
    const seen = new Set<string>();
    v.activities.forEach((a, i) => {
      const s = stats.get(a) ?? { cases: 0, pos: 0 };
      if (!seen.has(a)) {
        s.cases += v.frequency;
        s.pos += (i / Math.max(1, v.activities.length - 1)) * v.frequency;
        seen.add(a);
      }
      stats.set(a, s);
    });
  }
  const total = totalCases || variants.reduce((n, v) => n + v.frequency, 0);
  return [...stats.entries()]
    .filter(([, s]) => s.cases >= total * 0.5)
    .sort((a, b) => a[1].pos / a[1].cases - b[1].pos / b[1].cases)
    .map(([a]) => a);
}

/** A sideways scroller with fades on the cut-off sides, for the variant
 *  rows, which are wider than a phone. */
function FadeScroller({ className, children }: { className?: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const edges = useScrollEdges(ref);
  return (
    <div className="relative">
      <ScrollFade left={edges.left} right={edges.right} />
      <div ref={ref} className={clsx('overflow-x-auto', className)}>
        {children}
      </div>
    </div>
  );
}

/**
 * Happy path: the route cases should take (the most common variant, or a path
 * the user sets), and where the top variants leave it. Steps line up by
 * position; a step that matches the reference at that position is dark, a
 * detour is outlined.
 */
export default function HappyPathView({ eventLogId, filters, slots }: HappyPathViewProps) {
  const fKey = filters ? JSON.stringify(filters) : '';
  const [data, setData] = useState<VariantResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [compare, setCompare] = useState<Compare>('3');
  const [custom, setCustom] = useState<string[] | null>(() => loadCustom(eventLogId));
  const [useCustom, setUseCustom] = useState(() => loadCustom(eventLogId) !== null);
  const [adding, setAdding] = useState(false);

  useEffect(() => {
    if (!eventLogId) return;
    setLoading(true);
    setError(null);
    mining
      .getVariants(eventLogId, filters)
      .then(setData)
      .catch((e) => setError(e?.response?.data?.detail ?? (e instanceof Error ? e.message : 'Failed to load variants')))
      .finally(() => setLoading(false));
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, fKey]);

  useEffect(() => {
    const saved = loadCustom(eventLogId);
    setCustom(saved);
    setUseCustom(saved !== null);
  }, [eventLogId]);

  const variants = useMemo(() => data?.variants ?? [], [data]);
  const totalCases = data?.total_cases ?? variants.reduce((n, v) => n + v.frequency, 0);
  const activities = useMemo(() => {
    const s = new Set<string>();
    variants.forEach((v) => v.activities.forEach((a) => s.add(a)));
    return [...s].sort((a, b) => a.localeCompare(b));
  }, [variants]);

  const saveCustom = (path: string[]) => {
    setCustom(path);
    try {
      localStorage.setItem(storageKey(eventLogId), JSON.stringify(path));
    } catch {
      /* storage full or blocked: keep it for this session */
    }
  };

  const chooseCustom = () => {
    setUseCustom(true);
    if (!custom) saveCustom(draftPath(variants, totalCases));
  };

  if (loading)
    return (
      <div className="flex h-full min-h-[300px] items-center justify-center">
        <LoadingSpinner size="lg" text="Finding the happy path…" />
      </div>
    );
  if (error)
    return (
      <div className="flex h-full min-h-[300px] items-center justify-center">
        <ErrorState message={error} />
      </div>
    );
  if (variants.length === 0) {
    return (
      <EmptyState
        icon={GitBranch}
        title="No variants found"
        description="This log has no cases with activities yet, so there is no path to compare."
      />
    );
  }

  const top = variants[0];
  const reference = useCustom && custom ? custom : top.activities;
  const n = Number(compare);
  const shown = variants.slice(0, n);
  const coveredCases = shown.reduce((s, v) => s + v.frequency, 0);
  const coverage = totalCases > 0 ? (coveredCases / totalCases) * 100 : 0;
  const steps = Math.min(MAX_STEPS, Math.max(...shown.map((v) => v.activities.length), reference.length));

  // A short top variant is a poor yardstick: warn when it has well under the
  // case-weighted average number of steps.
  const avgLen = variants.reduce((s, v) => s + v.activities.length * v.frequency, 0) / Math.max(1, variants.reduce((s, v) => s + v.frequency, 0));
  const shortTop = top.activities.length < avgLen * 0.6;

  const move = (i: number, d: -1 | 1) => {
    if (!custom) return;
    const j = i + d;
    if (j < 0 || j >= custom.length) return;
    const next = [...custom];
    [next[i], next[j]] = [next[j], next[i]];
    saveCustom(next);
  };

  return (
    <>
      <InSlot slots={slots} name="toolbar">
        <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
          Compare top
          <ChipSelect
            label="Number of variants to compare"
            value={compare}
            onChange={setCompare}
            options={COMPARE.map((c) => ({ value: c, label: c }))}
          />
        </label>
        <span className="text-[13px] text-fg-muted">The route cases should take, and where the common variants leave it.</span>
      </InSlot>
    <div className="flex flex-col gap-4 p-4">
      {shortTop && !useCustom && (
        <Callout
          tone="warning"
          icon={<AlertTriangle size={16} />}
          action={
            <button type="button" onClick={chooseCustom} className={calloutButtonClass('warning')}>
              Set your own path
            </button>
          }
        >
          The most common variant stops after {top.activities[top.activities.length - 1]}:{' '}
          {top.activities.length} {top.activities.length === 1 ? 'step' : 'steps'}, {formatNumber(top.frequency)} cases.
          A typical case has about {Math.round(avgLen)} steps, so set the path you expect instead.
        </Callout>
      )}

      <section aria-labelledby="dv-h" className="overflow-hidden rounded-xl border border-line-divider">
        <div className="flex flex-wrap items-center justify-between gap-2.5 px-5 pb-3 pt-4">
          <div className="flex flex-col gap-0.5">
            <h3 id="dv-h" className="text-[15px] font-semibold text-fg">
              Where variants leave it
            </h3>
            <span className="text-[12px] text-fg-muted">
              Steps line up by position. Dark = on the reference path, outlined = a detour.
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2.5 text-[13px]">
            <span className="text-fg-secondary">Covered</span>
            <span aria-hidden className="h-2 w-[140px] overflow-hidden rounded-[3px] bg-tint">
              <span className="block h-2 bg-ink" style={{ width: `${Math.max(2, Math.min(100, coverage))}%` }} />
            </span>
            <span className="font-mono font-medium text-fg">{coverage.toFixed(1)}%</span>
            <span className="text-fg-muted">of {formatNumber(totalCases)} cases</span>
          </div>
        </div>
        <FadeScroller className="px-5 pb-4">
          <div className="flex flex-col" style={{ minWidth: 200 + steps * 92 }}>
            {shown.map((v, idx) => {
              const extra = v.activities.length - steps;
              return (
                <div
                  key={v.id ?? idx}
                  className="grid items-center gap-1.5 border-t border-line-divider py-2.5"
                  style={{ gridTemplateColumns: `110px repeat(${steps}, minmax(0, 1fr)) 90px` }}
                >
                  <span className="flex flex-col gap-0.5">
                    <span className="text-[13px] font-semibold text-fg">Variant {idx + 1}</span>
                    <span className="text-[12px] text-fg-muted">{formatNumber(v.frequency)} cases</span>
                  </span>
                  {Array.from({ length: steps }, (_, j) => {
                    const a = v.activities[j];
                    if (!a) return <span key={j} className="h-[30px]" />;
                    if (j === steps - 1 && extra > 0)
                      return (
                        <span key={j} className="flex h-[30px] items-center justify-center rounded-[7px] bg-tint px-1.5 text-[12px] text-fg-secondary">
                          +{extra + 1} more
                        </span>
                      );
                    const on = reference[j] === a;
                    return (
                      <span
                        key={j}
                        title={on ? `${a}, on the reference path` : `${a}, a detour`}
                        className={clsx(
                          'flex h-[30px] items-center justify-center truncate rounded-[7px] px-1.5 text-[12px]',
                          on
                            ? 'bg-ink font-medium text-ink-fg'
                            : 'border-[1.5px] border-accent/50 bg-surface-2 text-accent-strong',
                        )}
                      >
                        <span className="truncate">{a}</span>
                      </span>
                    );
                  })}
                  <span className="text-right font-mono text-[12px] text-fg-secondary">
                    {v.avg_duration != null ? formatDuration(v.avg_duration) : 'n/a'}
                  </span>
                </div>
              );
            })}
          </div>
        </FadeScroller>
      </section>
    </div>
      <InSlot slots={slots} name="aside">
      <section aria-labelledby="ref-h" className="flex flex-col gap-3.5 rounded-xl border border-line bg-surface-2 p-[18px]">
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <h3 id="ref-h" className="text-[15px] font-semibold text-fg">
            Reference path
          </h3>
          <div role="radiogroup" aria-label="Reference path" className="inline-flex gap-0.5 rounded-[9px] bg-tint p-[3px]">
            {[
              { on: !useCustom, label: 'Most common variant', pick: () => setUseCustom(false) },
              { on: useCustom, label: 'Your own', pick: chooseCustom },
            ].map((o) => (
              <button
                key={o.label}
                type="button"
                role="radio"
                aria-checked={o.on}
                onClick={o.pick}
                className={clsx(
                  'h-[30px] rounded-[7px] px-3 text-[13px]',
                  o.on ? 'bg-surface-2 font-medium text-fg shadow-card' : 'text-fg-secondary hover:text-fg',
                )}
              >
                {o.label}
              </button>
            ))}
          </div>
        </div>

        <ol className="flex flex-wrap items-center gap-1.5" aria-label="Reference steps">
          {reference.map((a, i) => (
            <li key={`${a}-${i}`} className="flex items-center gap-1.5">
              <span className="flex h-[34px] items-center gap-1 rounded-lg bg-ink pl-3 pr-1.5 text-[13px] font-medium text-ink-fg">
                <span className={useCustom ? '' : 'pr-1.5'}>{a}</span>
                {useCustom && (
                  <span className="flex items-center">
                    <button type="button" aria-label={`Move ${a} earlier`} disabled={i === 0} onClick={() => move(i, -1)} className="rounded p-0.5 opacity-70 hover:opacity-100 disabled:opacity-25">
                      <ArrowLeft size={12} aria-hidden />
                    </button>
                    <button type="button" aria-label={`Move ${a} later`} disabled={i === reference.length - 1} onClick={() => move(i, 1)} className="rounded p-0.5 opacity-70 hover:opacity-100 disabled:opacity-25">
                      <ArrowRight size={12} aria-hidden />
                    </button>
                    <button type="button" aria-label={`Remove ${a}`} onClick={() => saveCustom(reference.filter((_, k) => k !== i))} className="rounded p-0.5 opacity-70 hover:opacity-100">
                      <X size={12} aria-hidden />
                    </button>
                  </span>
                )}
              </span>
              {i < reference.length - 1 && (
                <span aria-hidden className="text-[14px] text-fg-faint">
                  →
                </span>
              )}
            </li>
          ))}
          {useCustom &&
            (adding ? (
              <li>
                <select
                  autoFocus
                  aria-label="Add a step"
                  defaultValue=""
                  onBlur={() => setAdding(false)}
                  onChange={(e) => {
                    if (e.target.value) saveCustom([...reference, e.target.value]);
                    setAdding(false);
                  }}
                  className="input h-[34px] text-[13px]"
                >
                  <option value="" disabled>
                    Pick an activity
                  </option>
                  {activities.map((a) => (
                    <option key={a} value={a}>
                      {a}
                    </option>
                  ))}
                </select>
              </li>
            ) : (
              <li>
                <button
                  type="button"
                  onClick={() => setAdding(true)}
                  className="h-[34px] rounded-lg border border-dashed border-fg-faint/60 px-3 text-[13px] text-fg-secondary hover:text-fg"
                >
                  + Step
                </button>
              </li>
            ))}
        </ol>
        <span className="text-[12px] text-fg-muted">
          {useCustom
            ? 'Your path, drafted from the steps most cases share. Reorder or remove steps with the arrows; it is saved in this browser.'
            : 'Picked automatically: variant 1, the single most frequent path.'}
        </span>
      </section>

      </InSlot>
    </>
  );
}
