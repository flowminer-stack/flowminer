import { useEffect, useState } from 'react';
import { SegmentedControl } from '@/components/ui';
import { competitive } from '@/api/client';
import type { VariantEvolutionResponse } from '@/api/client';
import { plural } from '@/utils/format';

// Minit-style variant evolution chart: bucket cases by their start
// time (day / week / month / quarter) and show the top variant mix
// shifting over time. Reveals concept drift visually.

export default function VariantEvolution({ eventLogId }: { eventLogId: string }) {
  const [granularity, setGranularity] = useState<
    'day' | 'week' | 'month' | 'quarter'
  >('month');
  const [data, setData] = useState<VariantEvolutionResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    competitive
      .variantEvolution(eventLogId, granularity)
      .then(setData)
      .finally(() => setLoading(false));
  }, [eventLogId, granularity]);

  const maxTotal = Math.max(...(data?.buckets.map((b) => b.total_cases) ?? [1]), 1);
  const uniqueVariants = Array.from(
    new Set(
      data?.buckets.flatMap((b) => b.top_variants.map((v) => v.signature)) ?? [],
    ),
  ).slice(0, 8);
  // Stable colours per unique variant signature, from the theme tokens so
  // the bands follow light and dark mode.
  const palette = [
    'rgb(var(--c-ink))',
    'rgb(var(--c-accent))',
    'rgb(var(--c-info))',
    'rgb(var(--c-success))',
    'rgb(var(--c-warning))',
    'rgb(var(--c-danger))',
    'rgb(var(--c-fgm))',
    'rgb(var(--c-lines))',
  ];
  const colour = (sig: string) => {
    const idx = uniqueVariants.indexOf(sig);
    return palette[idx >= 0 ? idx % palette.length : 0];
  };

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-[13px] text-fg-secondary">
          The top five variants in each period. A band that grows or shrinks means the process is drifting.
        </p>
        <SegmentedControl
          label="Period"
          variant="muted"
          size="sm"
          value={granularity}
          onChange={setGranularity}
          options={(['day', 'week', 'month', 'quarter'] as const).map((g) => ({
            value: g,
            label: g[0].toUpperCase() + g.slice(1),
          }))}
        />
      </div>
      {loading ? (
        <p className="mt-4 text-[13px] text-fg-muted">Loading…</p>
      ) : data && data.buckets.length > 0 ? (
        <div className="mt-4 overflow-auto">
          <div className="flex items-end gap-2 pb-2" style={{ minHeight: 160 }}>
            {data.buckets.map((b) => {
              const total = b.top_variants.reduce((s, v) => s + v.case_count, 0);
              const height = Math.max(8, (b.total_cases / maxTotal) * 140);
              return (
                <div
                  key={b.period}
                  className="flex min-w-[48px] flex-col items-center gap-1"
                >
                  <div
                    className="flex w-full flex-col overflow-hidden rounded-t-sm border border-line"
                    style={{ height }}
                    title={`${b.period}: ${plural(b.total_cases, 'case')}`}
                  >
                    {b.top_variants.map((v, i) => (
                      <div
                        key={`${v.signature}-${i}`}
                        style={{
                          height: `${(v.case_count / Math.max(total, 1)) * 100}%`,
                          backgroundColor: colour(v.signature),
                        }}
                        title={`${v.signature}\n${plural(v.case_count, 'case')}`}
                      />
                    ))}
                  </div>
                  <span className="h-6 origin-top-left translate-x-2 rotate-[30deg] whitespace-nowrap font-mono text-[10px] text-fg-muted">
                    {b.period}
                  </span>
                </div>
              );
            })}
          </div>
          <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1.5 text-[12px]">
            {uniqueVariants.map((v, i) => (
              <span key={`${v}-${i}`} className="flex items-center gap-1 text-fg-muted">
                <span
                  className="h-2 w-2 rounded-sm"
                  style={{ backgroundColor: colour(v) }}
                />
                {v.slice(0, 40)}
                {v.length > 40 ? '…' : ''}
              </span>
            ))}
          </div>
        </div>
      ) : (
        <p className="mt-4 text-[13px] text-fg-muted">Not enough dated cases to show a trend.</p>
      )}
    </div>
  );
}
