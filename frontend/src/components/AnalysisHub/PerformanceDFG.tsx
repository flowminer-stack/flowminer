import { useMemo, useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { PerformanceDFGResponse } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { useProcessMap } from '@/hooks/useProcessMining';
import { ButtonLink, EmptyState } from '@/components/ui';
import { heatColor, HEAT_GRADIENT } from '@/components/MapViz/vizColor';
import { typicalRanks } from '@/components/BPMNViewer/bpmnStages';
import { shortLabels } from '@/components/MapViz/shortLabels';
import { AnalysisHeaderActions } from './analysisHeader';

interface Props {
  eventLogId: string;
}

function fmtDuration(s: number): string {
  if (!Number.isFinite(s)) return 'n/a';
  if (s < 60) return `${s.toFixed(0)}s`;
  if (s < 3600) return `${(s / 60).toFixed(1)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(1)}h`;
  return `${(s / 86400).toFixed(1)}d`;
}

/**
 * Performance map as a hand-off matrix: the average time between every pair
 * of steps. Rows are where a case is, columns where it goes next. Colour is on
 * a log scale so minutes and months both read.
 */
export default function PerformanceDFG({ eventLogId }: Props) {
  const { data, loading, error, retry, filters } = useAnalysisData<PerformanceDFGResponse>(
    eventLogId,
    'performance_dfg',
    miningApi.getPerformanceDFG,
    'Failed to load the performance map',
    { applyFilters: true },
  );
  // Order rows and columns by where the steps typically happen. The
  // directly-follows map is usually cached already; until it arrives the
  // server's order is used.
  const { discovery } = useProcessMap(eventLogId, 'dfg', filters);
  const [sel, setSel] = useState<string | null>(null);

  const model = useMemo(() => {
    if (!data) return null;
    const lookup = new Map<string, number>();
    let max = 0;
    for (const e of data.edges) {
      lookup.set(`${e.source}||${e.target}`, e.avg_duration);
      if (e.avg_duration > max) max = e.avg_duration;
    }
    let order = [...data.activities];
    if (discovery) {
      // Node ids are escaped; the matrix uses the activity names (labels).
      const name = new Map(discovery.nodes.map((n) => [n.id, n.label]));
      const rank = new Map([...typicalRanks(discovery.nodes, discovery.edges)].map(([id, r]) => [name.get(id) ?? id, r]));
      order = order.sort((a, b) => (rank.get(a) ?? 1e9) - (rank.get(b) ?? 1e9));
    }
    const slowest = [...data.edges].sort((a, b) => b.avg_duration - a.avg_duration);
    return { lookup, maxLog: Math.log10(1 + max / 60), order, slowest, short: shortLabels(order) };
  }, [data, discovery]);

  if (loading)
    return (
      <div className="flex items-center justify-center py-16">
        <LoadingSpinner size="md" />
      </div>
    );
  if (error) return <ErrorState compact message={error} onRetry={retry} />;
  if (!data || !model || data.activities.length === 0)
    return <EmptyState variant="inline" title="No hand-offs to show" description="This log has no cases with two or more steps." />;

  const t = (seconds: number) => (model.maxLog > 0 ? Math.log10(1 + seconds / 60) / model.maxLog : 0);
  const selKey = sel && model.lookup.has(sel) ? sel : model.slowest[0] ? `${model.slowest[0].source}||${model.slowest[0].target}` : null;
  const [selFrom, selTo] = selKey ? selKey.split('||') : ['', ''];
  const selVal = selKey ? model.lookup.get(selKey) : undefined;
  const top = model.slowest[0];

  return (
    <div className="flex flex-col gap-4">
      <AnalysisHeaderActions>
        <span className="flex items-center gap-2 text-[12px] text-fg-secondary">
          Faster
          <span aria-hidden className="h-2.5 w-28 rounded-[3px]" style={{ background: HEAT_GRADIENT }} />
          Slower <span className="text-fg-muted">· log scale</span>
        </span>
      </AnalysisHeaderActions>
      <div className="flex flex-col gap-3.5">
      <section aria-label="Hand-off matrix" className="min-w-0 rounded-xl border border-line bg-surface-2">
        <div className="overflow-x-auto py-2.5 pl-3 pr-2">
        <table className="border-separate text-[11.5px]" style={{ borderSpacing: 3 }}>
          <thead>
            <tr>
              <th scope="col" className="w-[118px] pb-1.5 pr-1.5 text-left text-[11px] font-medium text-fg-muted">
                From ↓ · To →
              </th>
              {model.order.map((a) => (
                <th key={a} scope="col" title={a} className="whitespace-nowrap pb-1.5 text-center font-medium text-fg-secondary">
                  {model.short.get(a)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {model.order.map((src) => (
              <tr key={src}>
                <th scope="row" title={src} className="max-w-[180px] truncate whitespace-nowrap pr-2 text-left text-[12px] font-medium text-fg">
                  {src}
                </th>
                {model.order.map((tgt) => {
                  const key = `${src}||${tgt}`;
                  const v = model.lookup.get(key);
                  if (v === undefined)
                    return (
                      <td key={tgt} className="p-0">
                        <span className="block h-[26px] w-[50px] rounded bg-surface-0" aria-label={`${src} to ${tgt}: never`} />
                      </td>
                    );
                  const tv = t(v);
                  const on = key === selKey;
                  return (
                    <td key={tgt} className="p-0">
                      <button
                        type="button"
                        onClick={() => setSel(key)}
                        aria-pressed={on}
                        aria-label={`${src} to ${tgt}: ${fmtDuration(v)}`}
                        className={`h-[26px] w-[50px] rounded font-mono text-[10.5px] hover:outline hover:outline-[1.5px] hover:-outline-offset-1 hover:outline-fg ${
                          tv > 0.62 ? 'text-white' : 'text-fg'
                        } ${on ? 'ring-2 ring-fg' : ''}`}
                        style={{ background: heatColor(tv) }}
                      >
                        {fmtDuration(v)}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </section>

      <div className="grid items-start gap-3.5 md:grid-cols-2">
        <section aria-label="Selected hand-off" className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-[18px]">
          <span className="text-[12px] text-fg-muted">Selected hand-off</span>
          {selKey ? (
            <>
              <h3 className="text-[16px] font-semibold tracking-[-0.01em] text-fg">
                {selFrom} → {selTo}
              </h3>
              <span className={`font-mono text-[22px] font-semibold ${selVal !== undefined && t(selVal) > 0.62 ? 'text-accent-strong' : 'text-fg'}`}>
                {selVal !== undefined ? fmtDuration(selVal) : 'Never'}
              </span>
              <span className="text-[13px] text-fg-secondary">Average time from one to the next, when cases go that way.</span>
              <div className="mt-1.5 flex flex-wrap gap-2">
                <ButtonLink variant="primary" size="sm" to={`/process/${eventLogId}?tab=map`}>
                  Show on map
                </ButtonLink>
                <ButtonLink size="sm" to={`/process/${eventLogId}?tab=cases`}>
                  See cases
                </ButtonLink>
              </div>
            </>
          ) : (
            <span className="text-[13px] text-fg-secondary">Pick a cell to see the hand-off.</span>
          )}
        </section>
        <section aria-label="Slowest hand-offs" className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-[18px]">
          <h3 className="text-[15px] font-semibold text-fg">Slowest hand-offs</h3>
          {top && (
            <p className="mb-1 text-[13px] leading-normal text-fg-secondary">
              The slowest is {top.source} to {top.target}, at {fmtDuration(top.avg_duration)} on average. Pick a row to
              select it in the matrix.
            </p>
          )}
          {model.slowest.slice(0, 5).map((e) => {
            const key = `${e.source}||${e.target}`;
            return (
              <button
                key={key}
                type="button"
                onClick={() => setSel(key)}
                aria-pressed={key === selKey}
                className="-mx-2 flex min-h-[28px] items-center gap-2.5 rounded-md px-2 text-left text-[13px] text-fg hover:bg-surface-3"
              >
                <span className="flex-1">
                  {e.source} → {e.target}
                </span>
                <span className="font-mono font-medium">{fmtDuration(e.avg_duration)}</span>
              </button>
            );
          })}
        </section>
      </div>
      </div>
    </div>
  );
}
