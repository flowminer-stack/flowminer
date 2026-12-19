import clsx from 'clsx';
import { ArrowDownRight, ArrowUpRight, Minus } from 'lucide-react';
import type { SeriesPoint } from '@/types/dashboardData';
import { Sparkline } from './charts';
import { changeTone, formatChange } from './format';

interface KPICardProps {
  /** Formatted headline value. */
  value: string;
  /** What the value counts and over what time, when the number alone doesn't say ("cases completed in the latest 30 days"). */
  caption?: string;
  /** Raw value, used to place the benchmark marker. */
  numericValue: number | null;
  changePct: number | null;
  lowerIsBetter: boolean;
  /** Length of the comparison period in days. */
  periodDays: number | null;
  /** Hover text that spells out both periods. */
  changeTitle?: string;
  sparkline?: SeriesPoint[];
  sparklineLabel?: string;
  target?: number;
  bestInClass?: number;
  formatBenchmark?: (v: number) => string;
}

/**
 * KPI content that sits directly in the widget card: the value, its change
 * against the previous period, a sparkline and, when set, a bar showing the
 * value against its target and best in class.
 */
export default function KPICard({
  value,
  caption,
  numericValue,
  changePct,
  lowerIsBetter,
  periodDays,
  changeTitle,
  sparkline,
  sparklineLabel,
  target,
  bestInClass,
  formatBenchmark = (v) => v.toLocaleString('en-US'),
}: KPICardProps) {
  const tone = changeTone(changePct, lowerIsBetter);
  const hasBenchmark = numericValue != null && (target != null || bestInClass != null);
  const ChangeIcon = changePct == null || tone === 'flat' ? Minus : changePct > 0 ? ArrowUpRight : ArrowDownRight;

  return (
    <div className="flex h-full min-h-0 flex-col px-4 pb-3 pt-2">
      <div className="text-[28px] font-semibold leading-tight tracking-tight text-fg tabular-nums">
        {value}
      </div>
      {caption && <div className="text-[12px] leading-snug text-fg-muted">{caption}</div>}

      <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[11px]" title={changeTitle}>
        {changePct != null ? (
          <>
            <span
              className={clsx(
                'inline-flex items-center gap-0.5 rounded px-1 py-0.5 font-semibold tabular-nums',
                tone === 'good' && 'bg-success/10 text-success',
                tone === 'bad' && 'bg-danger/10 text-danger',
                tone === 'flat' && 'bg-tint text-fg-muted',
              )}
            >
              <ChangeIcon className="h-3 w-3" aria-hidden="true" />
              {formatChange(changePct)}
            </span>
            <span className="text-fg-muted">
              vs previous {periodDays != null ? `${periodDays} ${periodDays === 1 ? 'day' : 'days'}` : 'period'}
            </span>
          </>
        ) : (
          <span className="text-fg-faint">
            {periodDays != null ? 'No previous period to compare' : 'Not enough history to compare'}
          </span>
        )}
      </div>

      {sparkline && sparkline.length > 1 && (
        <div className="mt-auto min-h-[20px] flex-1 pt-2">
          <Sparkline points={sparkline} className="h-full max-h-20" ariaLabel={sparklineLabel} />
        </div>
      )}

      {hasBenchmark && (
        <BenchmarkBar
          current={numericValue!}
          target={target}
          bestInClass={bestInClass}
          lowerIsBetter={lowerIsBetter}
          format={formatBenchmark}
        />
      )}
    </div>
  );
}

function BenchmarkBar({
  current,
  target,
  bestInClass,
  lowerIsBetter,
  format,
}: {
  current: number;
  target?: number;
  bestInClass?: number;
  lowerIsBetter: boolean;
  format: (v: number) => string;
}) {
  // Fit all three markers on one scale with some padding.
  const values = [current, target, bestInClass].filter((v): v is number => v != null);
  const min = Math.min(...values, 0);
  const max = Math.max(...values);
  const range = max - min || 1;
  const pad = range * 0.1;
  const scaleMin = min - pad;
  const scaleRange = max + pad - scaleMin || 1;
  const pct = (v: number) => ((v - scaleMin) / scaleRange) * 100;

  let onTrack: boolean | null = null;
  if (target != null) onTrack = lowerIsBetter ? current <= target : current >= target;

  return (
    <div className="mt-2 border-t border-line/60 pt-2.5">
      <div className="relative h-1.5 rounded-full bg-tint">
        {bestInClass != null && (
          <div
            className="absolute -bottom-1 -top-1 border-l-2 border-dashed border-fg-muted"
            style={{ left: `${pct(bestInClass)}%` }}
            title={`Best in class: ${format(bestInClass)}`}
          />
        )}
        {target != null && (
          <div
            className="absolute -bottom-1 -top-1 w-0.5 bg-fg-faint"
            style={{ left: `${pct(target)}%` }}
            title={`Target: ${format(target)}`}
          />
        )}
        <div
          className={clsx(
            'absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface-2',
            onTrack === true && 'bg-success',
            onTrack === false && 'bg-danger',
            onTrack == null && 'bg-accent',
          )}
          style={{ left: `${pct(current)}%` }}
          title={`Current: ${format(current)}`}
        />
      </div>
      <div className="mt-1.5 flex items-center justify-between gap-2 text-[10px] text-fg-faint">
        <span className="truncate">
          {target != null && (
            <>
              Target <span className="font-semibold text-fg-muted">{format(target)}</span>
              {onTrack != null && (
                <span className={onTrack ? 'text-success' : 'text-danger'}>
                  {onTrack ? ' · on track' : ' · off track'}
                </span>
              )}
            </>
          )}
        </span>
        <span className="truncate">
          {bestInClass != null && (
            <>
              Best in class <span className="font-semibold text-fg-muted">{format(bestInClass)}</span>
            </>
          )}
        </span>
      </div>
    </div>
  );
}
