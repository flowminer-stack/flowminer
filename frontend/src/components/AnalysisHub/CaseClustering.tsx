import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import clsx from 'clsx';
import { mining as miningApi } from '@/api/client';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import type { ClusterResponse, VariantResponse } from '@/types';
import { Button, Input, SegmentedControl } from '@/components/ui';
import { SetupAsideCard, SetupBullets } from '@/components/patterns';
import { RequestError, useRequest } from './analysisKit';
import { useAnalysisSubtitle } from './analysisHeader';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { CATEGORY_COLORS, VizCard, fmtInt, shortDuration } from '@/components/viz/vizKit';
import { pluralWord } from '@/utils/format';

// Case clusters (Clusters.dc.html): set up, run, then one row per family.

interface Props {
  eventLogId: string;
}

type By = 'mix' | 'order' | 'time';

const BYS: { id: By; title: string; text: string; ready: boolean }[] = [
  { id: 'mix', title: 'Which steps they include', text: 'Cases with the same set of activities end up together.', ready: true },
  { id: 'order', title: 'Order of steps', text: 'Also considers the sequence, so detours split groups.', ready: false },
  { id: 'time', title: 'Timing', text: 'Groups by how long each stage takes.', ready: false },
];

const KS = ['3', '4', '5', '6'] as const;

/** A name from the steps that set a family's usual path apart from the others. */
function familyNames(clusters: ClusterResponse['clusters']): string[] {
  return clusters.map((c, i) => {
    const others = clusters.filter((o) => o !== c).map((o) => new Set(o.top_variant));
    const own = [...new Set(c.top_variant)].filter((a) => others.every((s) => !s.has(a)));
    return own.length ? own.slice(0, 2).join(' + ') : `Family ${i + 1}`;
  });
}

export default function CaseClustering({ eventLogId }: Props) {
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const log = useActiveContextStore((s) => (s.log?.id === eventLogId ? s.log : null));
  const [by, setBy] = useState<By>('mix');
  const [k, setK] = useState('3');
  const [custom, setCustom] = useState('');
  const [asked, setAsked] = useState<number | null>(null);
  // The variant count for the header line. Same cache key as the other
  // variant views, so it is usually there already.
  const { data: variants } = useAnalysisData<VariantResponse>(eventLogId, 'variants', miningApi.getVariants, undefined, {
    applyFilters: true,
  });
  const nv = variants?.total_variants ?? null;
  useAnalysisSubtitle(
    nv == null
      ? null
      : nv <= 6
        ? `${fmtInt(nv)} ${nv === 1 ? 'variant' : 'variants'}, few enough to read one by one. Clustering still shows how the cases split.`
        : `${fmtInt(nv)} ${pluralWord(nv, 'variant')} is too many to read. Clustering folds near-identical cases into a few process families.`,
  );

  const key = asked ? `cluster::${asked}::${fKey}` : 'cluster::none';
  const req = useRequest<ClusterResponse>(eventLogId, key);
  const call = () => asked && req.run(() => miningApi.clusterCases(eventLogId, asked, filters), 'Could not group the cases.');
  useEffect(() => {
    if (asked && !req.data && !req.loading && !req.error) call();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const n = custom ? Math.max(2, Math.min(20, parseInt(custom, 10) || 0)) : Number(k);
  const data = req.data;
  const clusters = [...(data?.clusters ?? [])].sort((a, b) => b.case_count - a.case_count);
  const names = familyNames(clusters);
  const total = clusters.reduce((s, c) => s + c.case_count, 0) || 1;
  const largest = clusters[0]?.case_count ?? 1;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-start gap-3.5">
        <VizCard label="Set up" className="min-w-0 flex-[1_1_520px] overflow-hidden">
          <div className="flex flex-col gap-3 border-b border-line-divider px-[22px] py-5">
            <span className="text-[15px] font-semibold text-fg">Group cases by</span>
            <div role="radiogroup" aria-label="Group cases by" className="grid grid-cols-[repeat(auto-fit,minmax(180px,1fr))] gap-2.5">
              {BYS.map((b) => {
                const on = b.id === by;
                return (
                  <button
                    key={b.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    disabled={!b.ready}
                    onClick={() => setBy(b.id)}
                    className={clsx(
                      'flex flex-col gap-1 rounded-[10px] border bg-surface-2 p-3.5 text-left text-fg',
                      on ? 'border-ink shadow-[0_0_0_1px_rgb(var(--c-ink))]' : 'border-line',
                      !b.ready && 'cursor-not-allowed opacity-60',
                    )}
                  >
                    <span className="text-[14px] font-semibold">{b.title}</span>
                    <span className="text-[12.5px] leading-[1.45] text-fg-secondary">{b.text}</span>
                    {!b.ready && <span className="text-[12px] text-fg-muted">Not available yet</span>}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="flex flex-col gap-3 border-b border-line-divider px-[22px] py-5">
            <span className="text-[15px] font-semibold text-fg">How many families?</span>
            <div className="flex flex-wrap items-center gap-3">
              <SegmentedControl
                label="Number of clusters"
                variant="muted"
                value={custom ? '' : k}
                onChange={(v) => {
                  setCustom('');
                  setK(v);
                }}
                options={[
                  { value: 'auto', label: 'Auto', disabled: true, title: 'Not available yet' },
                  ...KS.map((v) => ({ value: v, label: v })),
                ]}
              />
              <Input
                label="Other"
                size="sm"
                type="number"
                min={2}
                max={20}
                value={custom}
                placeholder="2–20"
                onChange={(e) => setCustom(e.target.value)}
                className="!flex-row items-center gap-2"
                controlClassName="w-20"
              />
            </div>
            <span className="text-[12.5px] text-fg-muted">
              Auto, which would try 2 to 8 and keep the most distinct split, is not available yet. Pick a number.
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-3 px-[22px] py-[18px]">
            {req.loading ? (
              <>
                <span className="flex items-center gap-2.5 text-[13px] text-info" role="status">
                  <LoadingSpinner size="sm" />
                  Grouping cases… results appear here.
                  {req.elapsedSec > 0 && <span className="font-mono text-fg-muted">{req.elapsedSec}s</span>}
                </span>
                <Button variant="secondary" size="sm" onClick={() => setAsked(null)}>
                  Cancel
                </Button>
              </>
            ) : (
              <>
                <Button variant="primary" size="lg" onClick={() => setAsked(n)}>
                  Find families
                </Button>
                <span className="text-[13px] text-fg-secondary">
                  {log ? `Runs on all ${fmtInt(log.total_cases)} ${pluralWord(log.total_cases, 'case')}${fKey ? ' the filters leave' : ''}.` : 'Runs on all cases.'}
                  {log && log.total_cases > 20000 ? ' Large logs are grouped on a sample.' : ''}
                </span>
              </>
            )}
          </div>
        </VizCard>

        <aside aria-label="What you will get" className="flex min-w-[280px] flex-[0_1_340px] flex-col">
          <SetupAsideCard title="You'll get, for each family">
            <div aria-hidden className="flex flex-col gap-2.5">
              {[70, 46, 28].map((w, i) => (
                <div key={w} className="flex items-center gap-2.5">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: CATEGORY_COLORS[i] }} />
                  <span className="h-2.5 flex-1 rounded-[3px] bg-tint" />
                  <span
                    className="h-2.5 rounded-[3px]"
                    style={{ width: w, background: `color-mix(in srgb, ${CATEGORY_COLORS[i]} 28%, rgb(var(--c-s2)))` }}
                  />
                </div>
              ))}
            </div>
            <SetupBullets
              items={['A name based on its defining steps.', 'Size and typical duration, side by side.', 'Its most common path.']}
            />
            <Link to={`/variants/${eventLogId}`} className="text-[13px] text-fg hover:text-accent-strong">
              Or browse the raw variants →
            </Link>
          </SetupAsideCard>
        </aside>
      </div>

      {req.error && <RequestError message={req.error} onRetry={call} />}

      {data && !req.loading && (
        <VizCard labelledBy="fam-h" className="overflow-hidden">
          <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line-divider px-5 py-4">
            <h2 id="fam-h" className="m-0 text-[15px] font-semibold text-fg">
              {clusters.length} process families
            </h2>
            <span className="text-[12px] text-fg-muted">
              {data.sampled && data.sample_note ? data.sample_note : `${fmtInt(total)} ${pluralWord(total, 'case')} grouped.`}
            </span>
          </div>
          <ul className="m-0 list-none p-0">
            {clusters.map((c, i) => (
              <li key={c.cluster_id} className="flex flex-col gap-2 border-t border-line-divider px-5 py-3 first:border-t-0">
                <div className="grid grid-cols-[minmax(0,1fr)_minmax(120px,240px)_170px] items-center gap-3">
                  <span className="flex min-w-0 items-center gap-2.5">
                    <span
                      aria-hidden
                      className="h-2.5 w-2.5 shrink-0 rounded-full"
                      style={{ background: CATEGORY_COLORS[i % CATEGORY_COLORS.length] }}
                    />
                    <span className="truncate text-[14px] font-medium text-fg" title={names[i]}>
                      {names[i]}
                    </span>
                  </span>
                  <span className="flex items-center gap-2">
                    <span aria-hidden className="h-1.5 flex-1 rounded-full bg-tint">
                      <span
                        className="block h-1.5 rounded-full"
                        style={{
                          width: `${Math.max(2, (c.case_count / largest) * 100)}%`,
                          background: CATEGORY_COLORS[i % CATEGORY_COLORS.length],
                        }}
                      />
                    </span>
                    <span className="w-10 text-right font-mono text-[12px] text-fg-secondary">
                      {Math.round((c.case_count / total) * 100)}%
                    </span>
                  </span>
                  <span className="whitespace-nowrap text-right font-mono text-[12px] text-fg">
                    {fmtInt(c.case_count)} {pluralWord(c.case_count, 'case')} · {shortDuration(c.avg_duration)}
                  </span>
                </div>
                {c.top_variant.length > 0 && (
                  <p className="m-0 truncate pl-5 text-[12px] text-fg-muted" title={c.top_variant.join(' → ')}>
                    Usual path: {c.top_variant.join(' → ')}
                  </p>
                )}
              </li>
            ))}
          </ul>
        </VizCard>
      )}
    </div>
  );
}
