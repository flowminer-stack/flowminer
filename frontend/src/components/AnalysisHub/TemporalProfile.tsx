import { useMemo, useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { TemporalProfileResponse } from '@/types';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { useProcessMap } from '@/hooks/useProcessMining';
import { Button, Input, Pill, SegmentedControl } from '@/components/ui';
import { typicalRanks } from '@/components/BPMNViewer/bpmnStages';
import { RequestProgress } from './analysisKit';
import { AnalysisHeaderActions } from './analysisHeader';
import { VizCard, fmtInt, infoTint, logTimeScale, shortDuration, vizColor } from '@/components/viz/vizKit';
import { pluralWord } from '@/utils/format';

// Timing variability (Temporal.dc.html): the usual time between two steps,
// and the cases that fall far outside it.

interface Props {
  eventLogId: string;
}

const KEY_PAIRS = 10;
const PAGE_CASES = 12;

type Dir = 'all' | 'slow' | 'fast';

/** The API sends the pair as [source, target]; older builds sent "a -> b". */
function pairText(p: unknown): string {
  if (Array.isArray(p)) return p.map(String).join(' → ');
  return String(p ?? '').replace(/\s*->\s*/g, ' → ');
}

export default function TemporalProfile({ eventLogId }: Props) {
  const { data, loading, error, retry, elapsedSec, filters } = useAnalysisData<TemporalProfileResponse>(
    eventLogId,
    'temporal_profile',
    miningApi.getTemporalProfile,
    'Failed to load the timing profile',
    { applyFilters: true },
  );
  const [query, setQuery] = useState('');
  const [showAll, setShowAll] = useState(false);
  const [dir, setDir] = useState<Dir>('all');
  const [cases, setCases] = useState(PAGE_CASES);
  // The directly-follows map gives the process order and which hand-offs
  // are common. It is usually cached already; until it arrives the pairs
  // are ordered by their average.
  const { discovery } = useProcessMap(eventLogId, 'dfg', filters);

  const model = useMemo(() => {
    if (!data) return null;
    const profiles = data.profiles.filter((p) => Number.isFinite(p.mean) && p.mean >= 0);
    // Node ids are escaped; the profile uses the activity names (labels).
    const name = new Map(discovery?.nodes.map((n) => [n.id, n.label]) ?? []);
    const rank = discovery
      ? new Map([...typicalRanks(discovery.nodes, discovery.edges)].map(([id, r]) => [name.get(id) ?? id, r]))
      : null;
    const pos = (a: string) => rank?.get(a) ?? 1e9;
    const inOrder = (list: typeof profiles) =>
      rank
        ? [...list].sort((a, b) => pos(a.source) - pos(b.source) || pos(a.target) - pos(b.target) || a.mean - b.mean)
        : [...list].sort((a, b) => a.mean - b.mean);
    // Key pairs: common direct hand-offs that vary at all (a pair with no
    // spread has nothing to show on a range chart), picked across the range
    // of averages so short and long steps sit side by side. Without the map
    // the pick is across all varied pairs.
    const varied = profiles.filter((p) => p.stdev > 0 && p.source !== p.target);
    let pool = varied;
    if (discovery) {
      const freq = new Map(
        discovery.edges.map((e) => [`${name.get(e.source) ?? e.source}||${name.get(e.target) ?? e.target}`, e.frequency]),
      );
      const direct = varied
        .filter((p) => freq.has(`${p.source}||${p.target}`))
        .sort((a, b) => (freq.get(`${b.source}||${b.target}`) ?? 0) - (freq.get(`${a.source}||${a.target}`) ?? 0))
        .slice(0, KEY_PAIRS * 3);
      if (direct.length >= KEY_PAIRS) pool = direct;
    }
    const byMean = [...pool].sort((a, b) => a.mean - b.mean);
    const n = Math.min(KEY_PAIRS, byMean.length);
    let key =
      byMean.length <= KEY_PAIRS
        ? byMean
        : Array.from({ length: n }, (_, i) => byMean[Math.round((i * (byMean.length - 1)) / (n - 1))]);
    key = inOrder(key);
    const wide = profiles.filter((p) => p.stdev >= p.mean).length;

    // One row per case: its worst deviation, with the others listed under it.
    const perCase = new Map<string, { pair: string; expected: number; actual: number; ratio: number }[]>();
    for (const d of data.deviations) {
      if (!d.is_deviation) continue;
      const ratio = d.expected > 0 ? d.actual / d.expected : d.actual > 0 ? Infinity : 1;
      const list = perCase.get(d.case_id) ?? [];
      list.push({ pair: pairText(d.activity_pair), expected: d.expected, actual: d.actual, ratio });
      perCase.set(d.case_id, list);
    }
    const outliers = [...perCase.entries()]
      .map(([id, list]) => {
        const worst = list.reduce((a, b) => (Math.abs(Math.log(b.ratio || 1e-9)) > Math.abs(Math.log(a.ratio || 1e-9)) ? b : a));
        return { id, worst, others: list.filter((x) => x !== worst) };
      })
      .sort((a, b) => Math.abs(Math.log(b.worst.ratio || 1e-9)) - Math.abs(Math.log(a.worst.ratio || 1e-9)));
    const maxT = Math.max(3600, ...profiles.map((p) => p.mean + p.stdev), ...outliers.map((o) => o.worst.actual));
    return { profiles: inOrder(profiles), key, wide, outliers, maxT, worst: outliers.find((o) => o.worst.ratio > 1) ?? null };
  }, [data, discovery]);

  if (loading) return <RequestProgress label="Measuring the time between steps" elapsedSec={elapsedSec} />;
  if (error) return <ErrorState message={error} onRetry={retry} />;
  if (!model || model.profiles.length === 0)
    return <p className="py-10 text-center text-[13px] text-fg-muted">No step pairs with timing in this log.</p>;

  const scale = logTimeScale(60, model.maxT);
  const q = query.trim().toLowerCase();
  const rows = q
    ? model.profiles.filter((p) => `${p.source} ${p.target}`.toLowerCase().includes(q))
    : showAll
      ? model.profiles
      : model.key;
  const outs = model.outliers.filter((o) => dir === 'all' || (dir === 'slow' ? o.worst.ratio > 1 : o.worst.ratio < 1));
  const gridLines = scale.ticks.map((t) => (
    <span key={t.label} aria-hidden className="absolute inset-y-0 w-px bg-tint" style={{ left: `${t.x}%` }} />
  ));
  // On a phone the step names sit on their own line above the bar, so the
  // bar gets the full width of the card.
  const rangeGrid = 'grid grid-cols-[minmax(0,1fr)_88px] gap-x-3 sm:grid-cols-[minmax(150px,260px)_minmax(0,1fr)_104px]';

  return (
    <div className="flex flex-col gap-4">
      <AnalysisHeaderActions>
        <Input
          id="tp-search"
          label="Find a hand-off"
          hideLabel
          size="sm"
          type="search"
          placeholder="Find a hand-off"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          className="w-44"
        />
        {!q && model.profiles.length > model.key.length && (
          <Button variant="secondary" size="sm" aria-pressed={showAll} onClick={() => setShowAll((v) => !v)}>
            {showAll ? 'Key hand-offs' : `Show all ${fmtInt(model.profiles.length)}`}
          </Button>
        )}
      </AnalysisHeaderActions>

      <VizCard labelledBy="rng-h" className="px-4 py-[18px] sm:px-5">
        <div className="mb-3.5 flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="rng-h" className="m-0 text-[15px] font-semibold text-fg">
            {q ? 'Matching hand-offs' : showAll ? 'Every hand-off' : 'Usual range for key hand-offs'}
          </h2>
          <span className="text-[12px] text-fg-muted">
            Dot = average · bar = typical spread (±1 standard deviation) · log scale
          </span>
        </div>
        <div className={showAll || q ? 'max-h-[560px] overflow-y-auto' : undefined}>
          <div className={`${rangeGrid} h-5 items-end`} aria-hidden>
            <span className="hidden sm:block" />
            <div className="relative h-5">
              {scale.ticks.map((t, i) => (
                <span
                  key={t.label}
                  className={`absolute bottom-0.5 whitespace-nowrap text-[11px] text-fg-muted ${i % 2 ? 'hidden sm:inline' : ''}`}
                  style={{
                    left: `${t.x}%`,
                    transform: i === 0 && t.x < 3 ? 'none' : t.x > 90 ? 'translateX(-100%)' : 'translateX(-50%)',
                  }}
                >
                  {t.label}
                </span>
              ))}
            </div>
            <span className="text-right text-[11px] text-fg-muted">Average</span>
          </div>
          {rows.length === 0 && <p className="py-6 text-center text-[13px] text-fg-muted">No hand-off matches.</p>}
          <ul className="m-0 list-none p-0">
            {rows.map((p) => {
              const a = scale.x(Math.max(1, p.mean - p.stdev));
              const b = scale.x(p.mean + p.stdev);
              return (
                <li
                  key={`${p.source}|${p.target}`}
                  className={`${rangeGrid} items-center border-t border-tint pb-1.5 pt-2 sm:h-9 sm:py-0`}
                >
                  <span
                    className="col-span-2 break-words text-[13px] leading-snug text-fg sm:col-span-1 sm:truncate"
                    title={`${p.source} → ${p.target}`}
                  >
                    {p.source} → {p.target}
                  </span>
                  <div className="relative h-6 sm:h-9" aria-hidden>
                    {gridLines}
                    <span
                      className="absolute top-1/2 h-2 -translate-y-1/2 rounded"
                      style={{ left: `${Math.max(0, a)}%`, width: `${Math.max(0.6, Math.min(100, b) - Math.max(0, a))}%`, background: infoTint(28) }}
                    />
                    <span
                      className="absolute top-1/2 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full"
                      style={{ left: `${Math.max(0, scale.x(p.mean))}%`, background: vizColor.info, boxShadow: `0 0 0 2px ${vizColor.surface}` }}
                    />
                  </div>
                  <span className="whitespace-nowrap text-right font-mono text-[12px] text-fg">
                    {shortDuration(p.mean)} <span className="text-fg-muted">± {shortDuration(p.stdev)}</span>
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
        <p className="m-0 mt-3 text-[13px] leading-normal text-fg-secondary">
          For <span className="font-mono text-fg">{fmtInt(model.wide)}</span> of{' '}
          <span className="font-mono text-fg">{fmtInt(model.profiles.length)}</span> hand-offs the spread is as large as the
          average itself, so a single average hides a lot. Use the outliers below rather than the averages to find problems.
          {!q && !showAll && model.profiles.some((p) => p.stdev === 0 || p.source === p.target) && (
            <> Repeats of the same step and hand-offs that always take the same time are left out here. Show all lists them.</>
          )}
        </p>
      </VizCard>

      <VizCard labelledBy="out-h" className="overflow-hidden">
        <div className="flex flex-wrap items-center gap-2.5 px-4 pb-3 pt-4 sm:px-5">
          <div className="flex flex-col gap-0.5">
            <h2 id="out-h" className="m-0 text-[15px] font-semibold text-fg">
              Cases far outside the usual
            </h2>
            <span className="text-[12px] text-fg-muted">
              One row per case instead of one per step pair, so the same case isn&apos;t listed many times.
            </span>
          </div>
          <SegmentedControl
            className="sm:ml-auto"
            label="Filter"
            variant="muted"
            value={dir}
            onChange={(v) => {
              setDir(v);
              setCases(PAGE_CASES);
            }}
            options={[
              { value: 'all', label: 'All' },
              { value: 'slow', label: 'Slower' },
              { value: 'fast', label: 'Faster' },
            ]}
          />
        </div>
        {outs.length === 0 ? (
          <p className="m-0 border-t border-line-divider px-5 py-6 text-center text-[13px] text-fg-muted">
            No case is far outside the usual here.
          </p>
        ) : (
          <ul className="m-0 list-none p-0">
            {outs.slice(0, cases).map((o) => {
              const r = o.worst.ratio;
              const slow = r >= 1;
              const mult = slow ? (Number.isFinite(r) ? `${r >= 10 ? Math.round(r) : r.toFixed(1)}× usual` : 'far above usual') : `${(1 / Math.max(r, 1e-6)).toFixed(r < 0.1 ? 0 : 1)}× faster`;
              return (
                <li key={o.id} className="border-t border-line-divider px-4 py-2.5 text-[13px] sm:px-5">
                  <div className="grid grid-cols-[56px_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 sm:grid-cols-[minmax(64px,120px)_minmax(0,1fr)_minmax(180px,260px)_96px]">
                    <span className="truncate font-mono font-medium text-fg" title={o.id}>
                      {o.id}
                    </span>
                    <span className="break-words leading-snug text-fg sm:truncate" title={o.worst.pair}>
                      {o.worst.pair}
                    </span>
                    <span className="order-last col-span-3 flex items-center gap-2 sm:order-none sm:col-span-1">
                      <span aria-hidden className="relative h-1.5 flex-1 rounded-[3px] bg-tint">
                        <span
                          className="absolute inset-y-0 left-0 rounded-[3px]"
                          style={{ width: `${scale.x(o.worst.expected)}%`, background: infoTint(45) }}
                        />
                        <span
                          className="absolute -top-0.5 h-2.5 w-[3px] bg-accent"
                          style={{ left: `${Math.min(99, scale.x(o.worst.actual))}%` }}
                        />
                      </span>
                      <span className="whitespace-nowrap font-mono text-[12px] text-fg">
                        {shortDuration(o.worst.actual)} vs {shortDuration(o.worst.expected)}
                      </span>
                    </span>
                    <span className="justify-self-end">
                      <Pill tone={o === model.worst ? 'critical' : slow ? 'accent' : 'neutral'} shape="tag">
                        {mult}
                      </Pill>
                    </span>
                  </div>
                  {o.others.length > 0 && (
                    <details className="mt-1 text-[12px] text-fg-muted sm:pl-[calc(min(120px,20%)+12px)]">
                      <summary className="cursor-pointer select-none hover:text-fg">
                        {o.others.length} more step {o.others.length === 1 ? 'pair' : 'pairs'} off in this case
                      </summary>
                      <ul className="m-0 mt-1 list-none p-0">
                        {o.others.slice(0, 20).map((x, i) => (
                          <li key={i} className="flex gap-3 py-0.5">
                            <span className="min-w-0 flex-1 truncate">{x.pair}</span>
                            <span className="whitespace-nowrap font-mono">
                              {shortDuration(x.actual)} vs {shortDuration(x.expected)}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        {outs.length > cases && (
          <div className="border-t border-line-divider px-5 py-2.5">
            <Button variant="secondary" size="sm" onClick={() => setCases((c) => c + PAGE_CASES)}>
              Show {Math.min(PAGE_CASES, outs.length - cases)} more {pluralWord(Math.min(PAGE_CASES, outs.length - cases), 'case')}
            </Button>
            <span className="ml-3 text-[12px] text-fg-muted">
              {fmtInt(outs.length)} {pluralWord(outs.length, 'case')} in all
            </span>
          </div>
        )}
      </VizCard>
    </div>
  );
}
