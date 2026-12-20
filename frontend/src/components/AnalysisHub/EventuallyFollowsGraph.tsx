import { useMemo, useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { EFGResponse } from '@/types';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { SegmentedControl } from '@/components/ui';
import { shortLabels } from '@/components/MapViz/shortLabels';
import { RequestProgress } from './analysisKit';
import { AnalysisHeaderActions } from './analysisHeader';
import { HeatLegend, VizCard, fmtInt, heatFill, heatText, vizColor } from '@/components/viz/vizKit';
import { pluralWord } from '@/utils/format';

// Eventually-follows (FollowsMatrix.dc.html): how often one step happens
// anywhere after another in the same case.

interface Props {
  eventLogId: string;
}

const short = (n: number) =>
  n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n);

export default function EventuallyFollowsGraph({ eventLogId }: Props) {
  const { data, loading, error, retry, elapsedSec } = useAnalysisData<EFGResponse>(
    eventLogId,
    'efg',
    miningApi.getEFG,
    'Failed to load the eventually-follows matrix',
    { applyFilters: true },
  );
  const [share, setShare] = useState(false);
  const [sel, setSel] = useState<[string, string] | null>(null);

  const model = useMemo(() => {
    if (!data || data.activities.length === 0) return null;
    const freq = new Map<string, number>();
    const out = new Map<string, number>();
    const inn = new Map<string, number>();
    let max = 0;
    for (const p of data.pairs) {
      freq.set(`${p.source}\u0000${p.target}`, p.frequency);
      out.set(p.source, (out.get(p.source) ?? 0) + p.frequency);
      inn.set(p.target, (inn.get(p.target) ?? 0) + p.frequency);
      if (p.frequency > max) max = p.frequency;
    }
    // Process order: activities with much more after them than before come
    // first.
    const score = (a: string) => {
      const o = out.get(a) ?? 0;
      const i = inn.get(a) ?? 0;
      return o + i === 0 ? 0.5 : o / (o + i);
    };
    const order = [...data.activities].sort((a, b) => score(b) - score(a));
    const get = (a: string, b: string) => freq.get(`${a}\u0000${b}`) ?? 0;

    // What stands out, worked out from the numbers.
    const notes: { lead: string; text: string }[] = [];
    let loop: [string, string, number] | null = null;
    for (const a of order)
      for (const b of order) {
        if (a >= b) continue;
        const m = Math.min(get(a, b), get(b, a));
        if (!loop || m > loop[2]) loop = [a, b, m];
      }
    if (loop && loop[2] > 0)
      notes.push({
        lead: `${loop[0]} and ${loop[1]} chase each other.`,
        text: `Each comes after the other at least ${fmtInt(loop[2])} ${pluralWord(loop[2], 'time')}, a sign of repeats or loops rather than one pass.`,
      });
    const ends = order.filter((a) => (out.get(a) ?? 0) <= Math.max(1, (inn.get(a) ?? 0) * 0.02) && (inn.get(a) ?? 0) > 0);
    if (ends.length)
      notes.push({
        lead: `${ends.length === 1 ? ends[0] : `${ends.length} steps`} ${ends.length === 1 ? 'is' : 'are'} close to a dead end.`,
        text: `Almost nothing happens after ${ends.length === 1 ? 'it' : ends.slice(0, 4).join(', ') + (ends.length > 4 ? ' and others' : '')}.`,
      });
    const selfLoops = order.filter((a) => get(a, a) > 0).sort((a, b) => get(b, b) - get(a, a));
    if (selfLoops.length)
      notes.push({
        lead: `${selfLoops[0]} repeats within a case.`,
        text: `It follows itself ${fmtInt(get(selfLoops[0], selfLoops[0]))} ${pluralWord(get(selfLoops[0], selfLoops[0]), 'time')}.`,
      });

    let best: [string, string] = [order[0], order[Math.min(1, order.length - 1)]];
    let bestV = -1;
    for (const a of order)
      for (const b of order)
        if (a !== b && get(a, b) > bestV) {
          bestV = get(a, b);
          best = [a, b];
        }
    return { order, get, out, max, notes, best, labels: shortLabels(order) };
  }, [data]);

  if (loading) return <RequestProgress label="Counting which steps come later in each case" elapsedSec={elapsedSec} />;
  if (error) return <ErrorState message={error} onRetry={retry} />;
  if (!model) return <p className="py-10 text-center text-[13px] text-fg-muted">No activities in this log.</p>;

  const { order, get, out, max } = model;
  const [sf, st] = sel ?? model.best;
  const sv = get(sf, st);
  const logMax = Math.log10(1 + max);

  return (
    <div className="flex flex-col gap-4">
      <AnalysisHeaderActions>
        <SegmentedControl
          label="Show"
          variant="muted"
          value={share ? 'share' : 'count'}
          onChange={(v) => setShare(v === 'share')}
          options={[
            { value: 'count', label: 'Count' },
            { value: 'share', label: 'Share of row' },
          ]}
        />
        <HeatLegend low="Rare" high="Common" width={110} />
      </AnalysisHeaderActions>

      <VizCard label="Eventually-follows matrix" className="py-3 pl-3 pr-2">
        <div className="max-h-[640px] overflow-auto">
          <table className="border-separate text-[11.5px]" style={{ borderSpacing: 3 }}>
            <thead>
              <tr>
                <th
                  scope="col"
                  className="sticky left-0 top-0 z-20 bg-surface-2 pb-1.5 pr-1.5 text-left text-[11px] font-medium text-fg-muted"
                >
                  First ↓ · Later →
                </th>
                {order.map((c) => (
                  <th
                    key={c}
                    scope="col"
                    title={c}
                    className="sticky top-0 z-10 whitespace-nowrap bg-surface-2 pb-1.5 text-center font-medium text-fg-secondary"
                  >
                    <abbr title={c} className="no-underline">
                      {model.labels.get(c) ?? c}
                    </abbr>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {order.map((r) => {
                const tot = out.get(r) || 1;
                return (
                  <tr key={r}>
                    <th
                      scope="row"
                      title={r}
                      className="sticky left-0 z-10 max-w-[200px] truncate whitespace-nowrap bg-surface-2 pr-2 text-left text-[12px] font-medium text-fg"
                    >
                      {r}
                    </th>
                    {order.map((c) => {
                      const n = get(r, c);
                      const on = r === sf && c === st;
                      if (!n)
                        return (
                          <td key={c} className="p-0">
                            <span
                              className="block h-[30px] w-14 rounded bg-surface-0"
                              role="img"
                              aria-label={`${r} then ${c}: never`}
                            />
                          </td>
                        );
                      const t = share ? Math.sqrt(n / tot) : Math.log10(1 + n) / logMax;
                      return (
                        <td key={c} className="p-0">
                          <button
                            type="button"
                            aria-pressed={on}
                            aria-label={`${r} then ${c}: ${fmtInt(n)} ${pluralWord(n, 'time')}`}
                            title={`${r} … then ${c}: ${fmtInt(n)}`}
                            onClick={() => setSel([r, c])}
                            className="block h-[30px] w-14 rounded border-0 font-mono text-[10.5px] hover:outline hover:outline-[1.5px] hover:-outline-offset-1 hover:outline-fg"
                            style={{
                              background: heatFill(Math.min(1, t)),
                              color: heatText(t),
                              boxShadow: on ? `0 0 0 2px ${vizColor.accent}` : undefined,
                            }}
                          >
                            {share ? `${Math.round((n / tot) * 100)}%` : short(n)}
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </VizCard>

      <div className="flex flex-wrap gap-3.5">
        <VizCard label="Selected pair" className="flex flex-[1_1_360px] flex-col gap-2 p-[18px]">
          <span className="text-[12px] text-fg-muted">Selected pair</span>
          <h2 className="m-0 text-[18px] font-semibold tracking-[-0.01em] text-fg" aria-live="polite">
            {sf} … then {st}
          </h2>
          <span className="font-mono text-[26px] font-semibold text-fg">{sv ? `${fmtInt(sv)} ${pluralWord(sv, 'time')}` : 'Never'}</span>
          <span className="text-[13px] text-fg-secondary">
            {sv
              ? `Counted across all cases, every time the second step appears anywhere later. ${Math.round((sv / (out.get(sf) || 1)) * 100)}% of what follows ${sf}.`
              : 'No case has this order.'}
          </span>
        </VizCard>
        <VizCard label="What stands out" className="flex flex-[1_1_420px] flex-col gap-2.5 p-[18px]">
          <h2 className="m-0 text-[15px] font-semibold text-fg">What stands out</h2>
          {model.notes.length === 0 && (
            <p className="m-0 text-[13px] text-fg-secondary">Nothing unusual in how the steps follow each other.</p>
          )}
          {model.notes.map((n) => (
            <p key={n.lead} className="m-0 text-[13px] leading-normal text-fg-secondary">
              <b className="font-semibold text-fg">{n.lead}</b> {n.text}
            </p>
          ))}
        </VizCard>
      </div>
    </div>
  );
}
