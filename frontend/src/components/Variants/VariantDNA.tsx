import { Fragment, useMemo } from 'react';
import { Card, CardBody, CardHeader } from '@/components/ui';
import { seriesColor } from '@/components/viz/echartsViz';
import { plural } from '@/utils/format';

interface Variant {
  id: number;
  activities: string[];
  frequency: number;
  percentage: number;
  avg_duration?: number | null;
  min_duration?: number | null;
  max_duration?: number | null;
}

interface Props {
  variants: Variant[];
  totalCases: number;
}

// Hash a string to an index in the palette. Deterministic and stable across renders.
function hashStr(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) {
    h = (Math.imul(31, h) + s.charCodeAt(i)) | 0;
  }
  return Math.abs(h);
}

// Token-derived categorical colours, so blocks follow the light and dark themes.
function activityColor(name: string): string {
  return seriesColor(hashStr(name));
}

// How many "steps" (columns) do we need?
function maxSteps(variants: Variant[]): number {
  return Math.max(...variants.map((v) => v.activities.length), 1);
}

export default function VariantDNA({ variants }: Props) {
  const top = useMemo(() => variants.slice(0, 25), [variants]);

  const steps = useMemo(() => maxSteps(top), [top]);

  // Legend: activities sorted by total frequency across top variants.
  const legend = useMemo(() => {
    const freq = new Map<string, number>();
    for (const v of top) {
      for (const a of v.activities) {
        freq.set(a, (freq.get(a) ?? 0) + v.frequency);
      }
    }
    return Array.from(freq.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 12)
      .map(([name]) => name);
  }, [top]);

  if (top.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-line bg-surface-1">
        <p className="text-[13px] text-fg-muted">No variants to display.</p>
      </div>
    );
  }

  // Block width: fill available space per step, min 32 px, max 80 px.
  const BLOCK_W = 'minmax(32px, 80px)';
  const META_W = 160; // px

  return (
    <Card>
      <CardHeader
        title="Variant DNA"
        subtitle={`Each row is a variant and each block is one activity step. Columns align so common prefixes line up. Hover a block for the activity name. Showing top ${top.length} of ${plural(variants.length, 'variant')}.`}
      />
      <CardBody>
      <div className="overflow-auto">
        {/* Grid: meta column + one column per step */}
        <div
          className="min-w-max"
          style={{
            display: 'grid',
            gridTemplateColumns: `${META_W}px repeat(${steps}, ${BLOCK_W})`,
            gap: '2px 2px',
          }}
        >
          {/* Header row */}
          <div className="flex items-center pb-1 text-[12px] font-medium text-fg-muted">
            Variant
          </div>
          {Array.from({ length: steps }, (_, i) => (
            <div
              key={i}
              className="pb-1 text-center font-mono text-[11px] text-fg-muted"
            >
              {i + 1}
            </div>
          ))}

          {/* Variant rows */}
          {top.map((v, rowIdx) => (
            <Fragment key={v.id}>
              {/* Meta */}
              <div
                key={`meta-${v.id}`}
                className="flex items-center gap-2 pr-2"
                style={{ minHeight: 24 }}
              >
                <span className="shrink-0 font-mono text-[11px] font-medium text-fg-secondary">
                  #{rowIdx + 1}
                </span>
                <span className="truncate font-mono text-[11px] text-fg-muted">
                  {v.frequency.toLocaleString()}
                </span>
                <span className="ml-auto shrink-0 font-mono text-[11px] text-fg-muted">
                  {v.percentage.toFixed(1)}%
                </span>
              </div>

              {/* Activity blocks */}
              {Array.from({ length: steps }, (_, col) => {
                const act = v.activities[col];
                if (!act) {
                  return (
                    <div
                      key={`block-${v.id}-${col}`}
                      className="rounded-sm"
                      style={{ minHeight: 24, backgroundColor: 'transparent' }}
                    />
                  );
                }
                const bg = activityColor(act);
                return (
                  <div
                    key={`block-${v.id}-${col}`}
                    title={act}
                    className="flex items-center justify-center overflow-hidden rounded-sm px-1 text-[11px] font-medium text-surface-0"
                    style={{
                      minHeight: 24,
                      backgroundColor: bg,
                      opacity: 0.92,
                    }}
                  >
                    <span className="truncate leading-none">{act}</span>
                  </div>
                );
              })}
            </Fragment>
          ))}
        </div>
      </div>

      {/* Legend */}
      {legend.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-x-3 gap-y-1.5 border-t border-line-divider pt-3">
          {legend.map((name) => (
            <span
              key={name}
              className="flex items-center gap-1.5 text-[12px] text-fg-secondary"
            >
              <span
                className="h-2.5 w-2.5 shrink-0 rounded-sm"
                style={{ backgroundColor: activityColor(name) }}
              />
              {name}
            </span>
          ))}
        </div>
      )}
      </CardBody>
    </Card>
  );
}
