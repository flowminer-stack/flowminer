import { useEffect, useState } from 'react';
import clsx from 'clsx';
import { Link } from 'react-router-dom';
import { competitive } from '@/api/client';
import type { WhatIfBottleneckResponse } from '@/api/client';
import { formatDuration, plural } from '@/utils/format';

const fmt = (s: number | null | undefined) => (s == null || Number.isNaN(s) ? '–' : s < 1 ? '0' : formatDuration(s));

/**
 * "What if it were faster?" for one activity: a speed-up slider and what it
 * would do to the average case, from the what-if endpoint (the same numbers
 * as the full what-if view). `simulateHref` adds a link to the full
 * simulation under the estimate.
 */
export default function WhatIfBox({
  eventLogId,
  activity,
  simulateHref,
}: {
  eventLogId: string;
  activity: string;
  simulateHref?: string;
}) {
  const [pct, setPct] = useState(20);
  const [data, setData] = useState<WhatIfBottleneckResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    // Wait for the slider to settle before asking.
    const t = setTimeout(() => {
      competitive
        .whatIfBottleneck(eventLogId, activity, pct)
        .then((d) => {
          if (cancelled) return;
          setData(d);
          setFailed(false);
        })
        .catch(() => !cancelled && setFailed(true))
        .finally(() => !cancelled && setLoading(false));
    }, 250);
    return () => {
      cancelled = true;
      clearTimeout(t);
    };
  }, [eventLogId, activity, pct]);

  const change = data && data.original_case_avg_seconds > 0 ? (data.saving_per_case_seconds / data.original_case_avg_seconds) * 100 : 0;

  return (
    <div className="flex flex-col gap-3 rounded-[10px] bg-surface-0 p-3.5">
      <div className="flex items-baseline justify-between">
        <span className="text-[13px] font-semibold text-fg">What if it were faster?</span>
        <span className="font-mono text-[13px] font-medium">−{pct}%</span>
      </div>
      <input
        type="range"
        min={0}
        max={80}
        step={5}
        value={pct}
        onChange={(e) => setPct(Number(e.target.value))}
        aria-label="Speed-up percentage"
        aria-valuetext={`${pct}% faster`}
        className="w-full cursor-pointer"
        style={{ accentColor: 'rgb(var(--c-accent))' }}
      />
      {failed ? (
        <p className="text-[12px] text-fg-muted">The estimate is not available for this activity.</p>
      ) : (
        <div className={clsx('flex flex-col gap-3 transition-opacity', loading && 'opacity-50')}>
          <div className="grid grid-cols-2 gap-2.5">
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="text-[11px] text-fg-muted">Avg case would take</span>
              <span className="font-mono text-[16px] font-medium">{fmt(data?.new_case_avg_seconds)}</span>
              <span className="text-[11px] text-fg-muted">now {fmt(data?.original_case_avg_seconds)}</span>
            </div>
            <div className="flex min-w-0 flex-col gap-0.5">
              <span className="text-[11px] text-fg-muted">Saved per case</span>
              <span className="font-mono text-[16px] font-medium text-accent-strong">{fmt(data?.saving_per_case_seconds)}</span>
              <span className="text-[11px] text-fg-muted">−{change.toFixed(1)}% cycle time</span>
            </div>
          </div>
          <span className="text-[12px] text-fg-secondary">
            {data
              ? `${
                  data.total_saving_seconds >= 86_400
                    ? `${Math.round(data.total_saving_seconds / 86_400).toLocaleString()} case-days`
                    : fmt(data.total_saving_seconds)
                } saved across the whole log, over ${data.cases_affected.toLocaleString()} of ${plural(data.cases_total, 'case')}.`
              : 'Working it out…'}
            {simulateHref && (
              <>
                {' '}
                <Link to={simulateHref} className="font-medium text-fg underline decoration-line-strong underline-offset-2 hover:decoration-fg">
                  Simulate a fix
                </Link>
              </>
            )}
          </span>
        </div>
      )}
    </div>
  );
}
