import { useMemo, useState } from 'react';
import { mining as miningApi } from '@/api/client';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import type { CaseOverlapResponse, ProcessStatistics } from '@/types';
import { ButtonLink } from '@/components/ui';
import { RequestProgress } from './analysisKit';
import { AnalysisHeaderActions } from './analysisHeader';
import { calendarTicks } from '@/components/viz/CaseTimelineRows';
import { VizCard, VizStat, fmtInt, infoTint, shortDuration, vizColor } from '@/components/viz/vizKit';

// Workload (Overlap.dc.html): how many cases are open at once over the log.

interface Props {
  eventLogId: string;
}

const H = 220;

function niceMax(v: number): number {
  if (v <= 4) return 4;
  const mag = 10 ** Math.floor(Math.log10(v));
  const step = [1, 2, 2.5, 5, 10].find((s) => (s * mag * 4) >= v) ?? 10;
  return step * mag * 4;
}

const fmtDate = (t: number) =>
  new Date(t).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });

export default function CaseOverlap({ eventLogId }: Props) {
  const { data, loading, error, retry, elapsedSec } = useAnalysisData<CaseOverlapResponse>(
    eventLogId,
    'case_overlap',
    miningApi.getCaseOverlap,
    'Failed to load the workload',
    { applyFilters: true },
  );
  // The workload call has no case lengths, so the partial-case bands use
  // the average case duration from the statistics call.
  const { data: stats } = useAnalysisData<ProcessStatistics>(eventLogId, 'statistics', miningApi.getStatistics, undefined, {
    applyFilters: true,
  });
  const [whole, setWhole] = useState(false);
  const [pos, setPos] = useState<number | null>(null);

  const series = useMemo(
    () =>
      (data?.concurrency ?? [])
        .map((p) => ({ t: Date.parse(p.timestamp), v: p.open_cases }))
        .filter((p) => !Number.isNaN(p.t)),
    [data],
  );

  // Most logs hold a few stray events years before or after the bulk. By
  // default the chart shows the span where the load is at least 1% of the
  // peak, and says so.
  const span = useMemo(() => {
    if (series.length === 0) return { from: 0, to: -1, cropped: false };
    const peak = Math.max(...series.map((p) => p.v));
    const floor = peak * 0.01;
    let from = series.findIndex((p) => p.v >= floor);
    let to = series.length - 1 - [...series].reverse().findIndex((p) => p.v >= floor);
    from = Math.max(0, from - 1);
    to = Math.min(series.length - 1, to + 1);
    const cropped = to - from + 1 < series.length * 0.8;
    return whole || !cropped ? { from: 0, to: series.length - 1, cropped } : { from, to, cropped };
  }, [series, whole]);

  if (loading) return <RequestProgress label="Counting open cases over time" elapsedSec={elapsedSec} />;
  if (error) return <ErrorState compact message={error} onRetry={retry} />;
  if (!data || series.length === 0)
    return <p className="py-10 text-center text-[13px] text-fg-muted">No workload data for this log.</p>;

  const pts = series.slice(span.from, span.to + 1);
  const t0 = pts[0].t;
  const t1 = Math.max(t0 + 1, pts[pts.length - 1].t);
  const yMax = niceMax(Math.max(...pts.map((p) => p.v)));
  const X = (t: number) => ((t - t0) / (t1 - t0)) * 1000;
  const Y = (v: number) => H - (v / yMax) * H;
  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${X(p.t).toFixed(1)} ${Y(p.v).toFixed(1)}`).join(' ');
  const area = `${line} L1000 ${H} L0 ${H} Z`;
  const cur = Math.min(pts.length - 1, pos ?? pts.reduce((best, p, i) => (p.v > pts[best].v ? i : best), 0));
  const cp = pts[cur];
  const xTicks = calendarTicks(t0, t1);
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * yMax);
  const peakAt = pts.reduce((b, p) => (p.v > b.v ? p : b), pts[0]);

  // Grey bands where the log starts and stops: a case open there may have
  // begun before the first event or ended after the last, so it is cut off.
  // Width is the average case length, as a rough reach of the cut.
  const caseLen = (stats?.avg_case_duration ?? 0) * 1000;
  const logStart = series[0].t;
  const logEnd = series[series.length - 1].t;
  const bandOk = caseLen > 0 && caseLen < (logEnd - logStart) * 0.45;
  const bandTip = (which: string) =>
    `About one average case length (${shortDuration(caseLen / 1000)}) from where the log ${which}. Cases open here may have started before the first event or ended after the last, so they are only partly in the log.`;
  const bands = bandOk
    ? [
        { key: 'start', label: 'Log starts: partial cases', from: Math.max(t0, logStart), to: Math.min(t1, logStart + caseLen), which: 'starts' },
        { key: 'end', label: 'Log ends: partial cases', from: Math.max(t0, logEnd - caseLen), to: Math.min(t1, logEnd), which: 'ends' },
      ].filter((b) => b.to - b.from > (t1 - t0) * 0.01)
    : [];

  const onPointer = (e: React.PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const f = (e.clientX - r.left) / r.width;
    const t = t0 + f * (t1 - t0);
    let best = 0;
    pts.forEach((p, i) => {
      if (Math.abs(p.t - t) < Math.abs(pts[best].t - t)) best = i;
    });
    setPos(best);
  };

  return (
    <div className="flex flex-col gap-4">
      <AnalysisHeaderActions>
        <ButtonLink to={`/animation/${eventLogId}`} variant="secondary" size="md">
          Replay this period
        </ButtonLink>
      </AnalysisHeaderActions>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3">
        <VizStat size="lg" label="Peak" value={fmtInt(data.max_overlap)} unit="open cases" />
        <VizStat size="lg" label="Average" value={fmtInt(data.avg_overlap)} unit="open cases" />
        <VizStat
          size="lg"
          label="Most-overlapped case"
          value={fmtInt(data.max_case_overlap ?? 0)}
          unit="cases overlap it"
        />
      </div>

      <VizCard labelledBy="overlap-h" className="px-5 pb-3.5 pt-[18px]">
        <div className="mb-2.5 flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="overlap-h" className="m-0 text-[15px] font-semibold text-fg">
            Open cases over time
          </h2>
          <span className="text-[13px]" aria-live="polite">
            <span className="text-fg-muted">{fmtDate(cp.t)}</span> ·{' '}
            <span className="font-mono font-medium text-fg">{fmtInt(cp.v)}</span> open
          </span>
        </div>
        <div className="grid grid-cols-[40px_1fr] gap-2">
          <div className="relative font-mono text-[10.5px] text-fg-muted" style={{ height: H + 20 }} aria-hidden>
            {yTicks.map((v) => (
              <span key={v} className="absolute right-0" style={{ top: Y(v) - 6 }}>
                {v >= 10000 ? `${Math.round(v / 1000)}k` : fmtInt(v)}
              </span>
            ))}
          </div>
          <div
            className="relative touch-none"
            style={{ height: H + 20 }}
            onPointerMove={onPointer}
            onPointerDown={onPointer}
            role="img"
            aria-label={`Open cases from ${fmtDate(t0)} to ${fmtDate(t1)}. Peak ${fmtInt(peakAt.v)} on ${fmtDate(peakAt.t)}.`}
          >
            {bands.map((b) => (
              <span
                key={b.key}
                title={bandTip(b.which)}
                className={`absolute top-0 flex bg-surface-0 px-2 pt-1.5 text-[11px] text-fg-muted ${b.key === 'end' ? 'justify-end' : ''}`}
                style={{ left: `${X(b.from) / 10}%`, width: `${(X(b.to) - X(b.from)) / 10}%`, height: H }}
              >
                <span className="hidden whitespace-nowrap sm:inline">{b.label}</span>
              </span>
            ))}
            <svg
              viewBox={`0 0 1000 ${H}`}
              preserveAspectRatio="none"
              aria-hidden
              className="absolute left-0 top-0 w-full"
              style={{ height: H }}
            >
              <path
                d={yTicks
                  .slice(1, -1)
                  .map((v) => `M0 ${Y(v)}H1000`)
                  .join('')}
                stroke={vizColor.divider}
                strokeWidth={1}
                vectorEffect="non-scaling-stroke"
              />
              <path d={area} fill={infoTint(18)} />
              <path d={line} fill="none" stroke={vizColor.info} strokeWidth={2} vectorEffect="non-scaling-stroke" />
              <path d={`M0 ${H - 0.5}H1000`} stroke={vizColor.lineStrong} strokeWidth={1} vectorEffect="non-scaling-stroke" />
            </svg>
            <span
              aria-hidden
              className="absolute top-0 w-px bg-fg opacity-40"
              style={{ left: `${X(cp.t) / 10}%`, height: H }}
            />
            <span
              aria-hidden
              className="absolute -ml-[5px] -mt-[5px] h-2.5 w-2.5 rounded-full bg-info"
              style={{ left: `${X(cp.t) / 10}%`, top: Y(cp.v), boxShadow: '0 0 0 2px rgb(var(--c-s2))' }}
            />
            <div className="absolute inset-x-0 text-[11px] text-fg-muted" style={{ top: H + 4 }} aria-hidden>
              {xTicks.map((k) => (
                <span
                  key={k.t}
                  className="absolute -translate-x-1/2 whitespace-nowrap"
                  style={{ left: `${X(k.t) / 10}%` }}
                >
                  {k.label}
                </span>
              ))}
            </div>
          </div>
        </div>
        <input
          type="range"
          min={0}
          max={pts.length - 1}
          value={cur}
          onChange={(e) => setPos(Number(e.target.value))}
          aria-label="Move the cursor along the chart"
          aria-valuetext={`${fmtDate(cp.t)}, ${fmtInt(cp.v)} open cases`}
          className="ml-12 mt-4 w-[calc(100%-48px)] accent-info"
        />
        <p className="m-0 mt-2.5 text-[13px] leading-normal text-fg-secondary">
          Load is highest around {fmtDate(peakAt.t)}. The curve samples {fmtInt(series.length)} moments, so its top can
          sit a little under the exact peak above.{' '}
          {bands.length > 0
            ? 'The grey bands at each end are where the log starts and stops, so cases there are cut off and load looks lower than it was.'
            : 'Near the start and end of the log, cases are cut off, so the load there looks lower than it was.'}
        </p>
        {span.cropped && (
          <p className="m-0 mt-2 text-[12px] text-fg-muted">
            {whole
              ? 'Showing the whole log.'
              : `Showing ${fmtDate(t0)} to ${fmtDate(t1)}, where the load is at least 1% of the peak. A few events lie outside it.`}{' '}
            <button
              type="button"
              onClick={() => {
                setWhole((w) => !w);
                setPos(null);
              }}
              className="font-medium text-fg underline-offset-2 hover:text-accent-strong hover:underline"
            >
              {whole ? 'Show the busy period' : 'Show the whole log'}
            </button>
          </p>
        )}
      </VizCard>
    </div>
  );
}
