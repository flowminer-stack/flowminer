import { useMemo } from 'react';
import clsx from 'clsx';
import { Card, CardBody, CardHeader } from '@/components/ui';
import { alignTo, commonRoute } from '@/utils/commonRoute';
import { formatNumber, plural, pluralWord } from '@/utils/format';

interface Variant {
  id: number;
  activities: string[];
  frequency: number;
  percentage: number;
}

interface Props {
  variants: Variant[];
  totalCases: number;
}

const ROWS = 25;

/** Steps in a row that repeat fold into one block with a count. */
function fold(steps: string[], onPath: boolean[]) {
  const out: { name: string; times: number; shared: boolean }[] = [];
  steps.forEach((name, i) => {
    const last = out[out.length - 1];
    if (last && last.name === name) last.times++;
    else out.push({ name, times: 1, shared: onPath[i] });
    if (onPath[i]) out[out.length - 1].shared = true;
  });
  return out;
}

/**
 * The top variants as rows of steps. Steps on the common route stay quiet;
 * colour is kept for what makes a variant different. (One colour per
 * activity ran out of colours and gave two activities the same one.)
 */
export default function VariantDNA({ variants, totalCases }: Props) {
  const route = useMemo(() => commonRoute(variants, 0), [variants]);
  const rows = useMemo(
    () =>
      variants.slice(0, ROWS).map((v) => {
        const { onPath, missing } = alignTo(route, v.activities);
        return { v, blocks: fold(v.activities, onPath), missing };
      }),
    [variants, route],
  );

  if (rows.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-line bg-surface-1">
        <p className="text-[13px] text-fg-muted">No variants to display.</p>
      </div>
    );
  }

  return (
    <Card>
      <CardHeader
        title="What makes each variant different"
        subtitle={
          route.length > 0
            ? `Grey steps are on the common route, the steps at least half of the cases have. Orange steps are extra, repeated or out of order. Top ${rows.length} of ${plural(variants.length, 'variant')}.`
            : `No step is in at least half of the cases, so there is no common route to compare with. Top ${rows.length} of ${plural(variants.length, 'variant')}.`
        }
      />
      <CardBody>
        {route.length > 0 && (
          <p className="mb-3 text-[13px] leading-relaxed text-fg-secondary">
            <span className="text-fg-muted">Common route: </span>
            {route.join(' → ')}
          </p>
        )}
        <div className="overflow-x-auto">
          <ul className="flex min-w-max flex-col">
            {rows.map(({ v, blocks, missing }, i) => (
              <li key={v.id} className="flex items-center gap-3 border-t border-line-divider py-1.5">
                <span className="flex w-[132px] shrink-0 items-baseline gap-2 font-mono text-[11.5px]">
                  <span className="w-7 font-medium text-fg-secondary">#{i + 1}</span>
                  <span className="text-fg-muted" title={`${formatNumber(v.frequency)} of ${formatNumber(totalCases)} ${pluralWord(totalCases, 'case')}`}>
                    {formatNumber(v.frequency)} · {v.percentage.toFixed(1)}%
                  </span>
                </span>
                <span className="flex items-center gap-1">
                  {blocks.map((b, k) => (
                    <span
                      key={k}
                      title={b.shared ? `${b.name}, on the common route` : route.includes(b.name) ? `${b.name}, again or out of order` : `${b.name}, extra`}
                      className={clsx(
                        'flex h-6 items-center gap-1 whitespace-nowrap rounded-[5px] px-1.5 text-[11.5px]',
                        b.shared || route.length === 0 ? 'bg-tint text-fg-secondary' : 'bg-accent-soft font-medium text-accent-strong',
                      )}
                    >
                      {b.name}
                      {b.times > 1 && <span className="font-mono text-[11px]">×{b.times}</span>}
                    </span>
                  ))}
                  {missing.length > 0 && (
                    <span className="ml-1 whitespace-nowrap text-[11.5px] text-fg-muted">
                      without {missing.slice(0, 3).join(', ')}
                      {missing.length > 3 ? ` and ${missing.length - 3} more` : ''}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </div>
      </CardBody>
    </Card>
  );
}
