import { useEffect, useMemo, useState, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import { ChevronRight, ScatterChart as ScatterIcon } from 'lucide-react';
import type { EChartsOption } from 'echarts';
import EChart, { safeHtml } from '@/components/common/EChart';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { RequestError, RequestProgress } from '@/components/AnalysisHub/analysisKit';
import { Button, EmptyState, Page, SegmentedControl } from '@/components/ui';
import { useActiveProcessFilter, filterKey } from '@/store/filterStore';
import { mining } from '@/api/client';
import type { DottedChartResponse } from '@/types';
import { getCached, setCached } from '@/store/analysisCache';
import { describeApiError } from '@/utils/apiError';
import CaseTimelineRows, {
  TimelineLegend,
  activityPalette,
  type TimelineCase,
  type TimelineMode,
} from '@/components/viz/CaseTimelineRows';
import { VizCard, VizControl, VizPageHeader, fmtInt, shortDuration } from '@/components/viz/vizKit';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { plural, pluralWord } from '@/utils/format';

// Case timelines (Timelines.dc.html). One row per case, one mark per event,
// lined up by time since arrival or by calendar date. The full dotted chart
// (every sampled event, by case, activity or resource) is folded away below
// it, for when the sample rows are not enough.

/** Sample rows shown at first, as in the design. */
const FIRST_ROWS = 9;
/** Rows each "Show more" adds. */
const PAGE_ROWS = 20;

type YMode = 'case' | 'activity' | 'resource';

function quantile(sorted: number[], q: number): number {
  if (sorted.length === 0) return 0;
  const i = Math.min(sorted.length - 1, Math.max(0, Math.round(q * (sorted.length - 1))));
  return sorted[i];
}

export default function DottedChartPage() {
  const { eventLogId = '' } = useParams<{ eventLogId: string }>();

  // The filter chips scope this page (A-007); the cache key includes them.
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const cacheKey = fKey ? `dotted_chart::${fKey}` : 'dotted_chart';
  const [data, setData] = useState<DottedChartResponse | null>(() =>
    eventLogId ? getCached<DottedChartResponse>(eventLogId, cacheKey) : null,
  );
  const [loading, setLoading] = useState(!data);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const [mode, setMode] = useState<TimelineMode>('relative');
  const [rows, setRows] = useState(FIRST_ROWS);
  const [yMode, setYMode] = useState<YMode>('case');

  const retry = useCallback(() => setAttempt((a) => a + 1), []);

  useEffect(() => {
    if (!eventLogId) return;
    if (attempt === 0) {
      const existing = getCached<DottedChartResponse>(eventLogId, cacheKey);
      if (existing) {
        setData(existing);
        setLoading(false);
        return;
      }
    }
    let ignore = false;
    const started = Date.now();
    setLoading(true);
    setError(null);
    setElapsed(0);
    const tick = setInterval(() => !ignore && setElapsed(Math.round((Date.now() - started) / 1000)), 1000);
    mining
      .getDottedChart(eventLogId, filters)
      .then((d) => {
        setCached(eventLogId, cacheKey, d);
        if (!ignore) setData(d);
      })
      .catch((e) => !ignore && setError(describeApiError(e, 'Could not load the case timelines.').message))
      .finally(() => {
        clearInterval(tick);
        if (!ignore) setLoading(false);
      });
    return () => {
      ignore = true;
      clearInterval(tick);
    };
  }, [eventLogId, attempt, cacheKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Cases in the response, each with its events in time order, sorted by
  // arrival.
  const model = useMemo(() => {
    if (!data) return null;
    const byCase = new Map<string, { t: number; activity: string; resource: string | null }[]>();
    const counts = new Map<string, number>();
    for (const ev of data.events) {
      const t = Date.parse(ev.timestamp);
      if (Number.isNaN(t)) continue;
      let list = byCase.get(ev.case_id);
      if (!list) {
        list = [];
        byCase.set(ev.case_id, list);
      }
      list.push({ t, activity: ev.activity, resource: ev.resource });
      counts.set(ev.activity, (counts.get(ev.activity) ?? 0) + 1);
    }
    const cases: TimelineCase[] = [];
    for (const [id, events] of byCase) {
      events.sort((a, b) => a.t - b.t);
      cases.push({ id, events });
    }
    cases.sort((a, b) => a.events[0].t - b.events[0].t);
    const durations = cases.map((c) => (c.events[c.events.length - 1].t - c.events[0].t) / 1000).sort((a, b) => a - b);
    return { cases, counts, durations, palette: activityPalette(counts) };
  }, [data]);

  // Rows to draw: spread evenly over all cases so the sample covers the whole
  // time range, then shown in arrival order.
  const shown = useMemo(() => {
    if (!model) return [];
    const n = model.cases.length;
    if (n <= rows) return model.cases;
    const step = n / rows;
    return Array.from({ length: rows }, (_, i) => model.cases[Math.floor(i * step + step / 2)]);
  }, [model, rows]);

  const total = data?.case_count ?? 0;
  const sampled = model?.cases.length ?? 0;
  const header = (
    <VizPageHeader
      eventLogId={eventLogId}
      title="Case timelines"
      subtitle="One row per case, one mark per event. Replaces the separate Gantt and dotted charts."
      actions={
        <VizControl label="Line up by">
          <SegmentedControl
            label="Line up by"
            variant="muted"
            value={mode}
            onChange={setMode}
            options={[
              { value: 'relative', label: 'Time since arrival' },
              { value: 'calendar', label: 'Calendar date' },
            ]}
          />
        </VizControl>
      }
    />
  );

  let body: React.ReactNode;
  if (loading) {
    body = (
      <VizCard>
        <RequestProgress
          label="Reading the events of each case"
          hint="Large logs take a few seconds. The chart reads a sample of whole cases."
          elapsedSec={elapsed}
        />
      </VizCard>
    );
  } else if (error) {
    body = <RequestError message={error} onRetry={retry} />;
  } else if (!model || model.cases.length === 0) {
    body = (
      <EmptyState
        icon={ScatterIcon}
        title="No events to show"
        description="The log, or the part of it the filters leave, has no events with a time."
      />
    );
  } else {
    const median = quantile(model.durations, 0.5);
    const p90 = quantile(model.durations, 0.9);
    const scaleNote =
      (mode === 'relative' ? 'Time axis is logarithmic.' : 'Linear calendar time.') +
      ` ${fmtInt(shown.length)} of ${fmtInt(total)} ${pluralWord(total, 'case')} shown.`;
    body = (
      <>
        {mode === 'relative' && (
          <p className="m-0 rounded-[10px] border border-line bg-surface-2 px-4 py-3 text-[14px] leading-normal text-fg-secondary">
            Half of these cases finish within <span className="font-mono text-fg">{shortDuration(median)}</span>. One in ten
            takes longer than <span className="font-mono text-fg">{shortDuration(p90)}</span>. The log scale gives the first
            hours as much room as the following months, so early steps stay readable.
          </p>
        )}
        <VizCard label="Timelines" className="overflow-hidden">
          <div className="overflow-x-auto px-5 pb-3 pt-4">
            <CaseTimelineRows cases={shown} mode={mode} colorFor={model.palette.colorFor} />
          </div>
          {shown.length < model.cases.length && (
            <div className="flex flex-wrap items-center gap-3 border-t border-line-divider px-5 py-2.5">
              <Button variant="secondary" size="sm" onClick={() => setRows((r) => Math.min(model.cases.length, r + PAGE_ROWS))}>
                Show more
                <span className="sr-only"> cases</span>
              </Button>
              {rows > FIRST_ROWS && (
                <Button variant="ghost" size="sm" onClick={() => setRows(FIRST_ROWS)}>
                  Show fewer
                </Button>
              )}
            </div>
          )}
          <TimelineLegend items={model.palette.legend} others={model.palette.others} note={scaleNote} />
        </VizCard>
        {data?.truncated && (
          <p className="m-0 text-[12px] leading-normal text-fg-muted">
            The log has more events than the page draws, so it reads{' '}
            <span className="font-mono">{fmtInt(sampled)}</span> of <span className="font-mono">{fmtInt(total)}</span> cases,
            spread evenly over the whole time range. Every event of a case it reads is drawn.
          </p>
        )}
        <EveryEvent data={data!} cases={model.cases} yMode={yMode} setYMode={setYMode} />
      </>
    );
  }

  return (
    <Page width="narrow" gap="md">
      {header}
      <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />
      {body}
    </Page>
  );
}

// ─── Every event (the dotted chart) ─────────────────────────────────────────

/**
 * The dotted chart, folded away by default: the timelines above are the
 * design's answer, this is for checking every event. The chart only mounts
 * once it is opened.
 */
function EveryEvent(props: {
  data: DottedChartResponse;
  cases: TimelineCase[];
  yMode: YMode;
  setYMode: (m: YMode) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <details
      className="group overflow-hidden rounded-xl border border-line bg-surface-2"
      onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}
    >
      <summary className="flex cursor-pointer list-none items-baseline gap-2.5 px-5 py-3.5 hover:bg-surface-3 [&::-webkit-details-marker]:hidden">
        <ChevronRight size={15} aria-hidden className="shrink-0 text-fg-muted transition-transform group-open:rotate-90" />
        <span className="whitespace-nowrap text-[14px] font-semibold text-fg">Every event</span>
        <span className="min-w-0 text-[12px] text-fg-muted">
          <span className="font-mono">{fmtInt(props.data.events.length)}</span> events as a dotted chart, by case, activity or
          person
        </span>
      </summary>
      {open && <EveryEventChart {...props} />}
    </details>
  );
}

function EveryEventChart({
  data,
  cases,
  yMode,
  setYMode,
}: {
  data: DottedChartResponse;
  cases: TimelineCase[];
  yMode: YMode;
  setYMode: (m: YMode) => void;
}) {
  const hasResources = data.resources.length > 0;
  const mode: YMode = yMode === 'resource' && !hasResources ? 'case' : yMode;
  const [dot, tick, grid, text, surface, border, info, track, infoSoft] = useResolvedColors([
    'rgb(var(--c-fg2))',
    'rgb(var(--c-fgm))',
    'rgb(var(--c-divider))',
    'rgb(var(--c-fg2))',
    'rgb(var(--c-s2))',
    'rgb(var(--c-line))',
    'rgb(var(--c-info))',
    'rgb(var(--c-tint))',
    'color-mix(in srgb, rgb(var(--c-info)) 24%, transparent)',
  ]);

  const option = useMemo((): EChartsOption => {
    const caseRow = new Map(cases.map((c, i) => [c.id, i]));
    const actRow = new Map(data.activities.map((a, i) => [a, i]));
    const resRow = new Map(data.resources.map((r, i) => [r, i]));
    // [time, row, event index], so the tooltip can find the event. One
    // neutral colour: the rows already split activities or people, and the
    // tooltip names the step.
    const pts: [number, number, number][] = [];
    data.events.forEach((ev, i) => {
      const t = Date.parse(ev.timestamp);
      if (Number.isNaN(t)) return;
      const y =
        mode === 'case'
          ? caseRow.get(ev.case_id) ?? 0
          : mode === 'activity'
            ? actRow.get(ev.activity) ?? 0
            : ev.resource
              ? resRow.get(ev.resource) ?? 0
              : 0;
      pts.push([t, y, i]);
    });
    // Stray events years away from the rest squash the chart, so start
    // zoomed to the 1st to 99th percentile of event times.
    const times = pts.map((b) => b[0]).sort((a, b) => a - b);
    const lo = times[Math.floor(times.length * 0.01)] ?? undefined;
    const hi = times[Math.min(times.length - 1, Math.ceil(times.length * 0.99))] ?? undefined;
    const pad = lo !== undefined && hi !== undefined ? (hi - lo) * 0.02 : 0;
    const startValue = lo !== undefined ? lo - pad : undefined;
    const endValue = hi !== undefined ? hi + pad : undefined;
    const categories = mode === 'activity' ? data.activities : mode === 'resource' ? data.resources : null;
    const events = data.events;
    return {
      animation: false,
      grid: { left: categories ? 150 : 56, right: 20, top: 12, bottom: 64 },
      tooltip: {
        trigger: 'item',
        backgroundColor: surface,
        borderColor: border,
        textStyle: { color: text, fontSize: 12 },
        formatter: (p: unknown) => {
          const v = (p as { value?: [number, number, number] }).value;
          const ev = v ? events[v[2]] : undefined;
          if (!ev) return '';
          return safeHtml`<b>${ev.activity}</b><br/>Case <span style="font-family:Geist Mono,monospace">${ev.case_id}</span><br/>${new Date(ev.timestamp).toLocaleString()}${ev.resource ? ` · ${ev.resource}` : ''}`;
        },
      },
      xAxis: {
        type: 'time',
        axisLine: { lineStyle: { color: grid } },
        axisTick: { show: false },
        axisLabel: { color: tick, fontSize: 11 },
        splitLine: { show: true, lineStyle: { color: grid } },
      },
      yAxis: categories
        ? {
            type: 'category',
            data: categories,
            inverse: true,
            axisLabel: { color: tick, fontSize: 11, width: 136, overflow: 'truncate' },
            axisLine: { lineStyle: { color: grid } },
            axisTick: { show: false },
            splitLine: { show: false },
          }
        : {
            type: 'value',
            inverse: true,
            min: 0,
            max: Math.max(1, cases.length - 1),
            name: 'Cases, by arrival',
            nameLocation: 'middle',
            nameGap: 40,
            nameTextStyle: { color: tick, fontSize: 11 },
            axisLabel: { color: tick, fontSize: 11 },
            splitLine: { lineStyle: { color: grid } },
          },
      dataZoom: [
        { type: 'inside', xAxisIndex: 0, startValue, endValue },
        {
          type: 'slider',
          xAxisIndex: 0,
          startValue,
          endValue,
          height: 16,
          bottom: 14,
          backgroundColor: track,
          borderColor: 'transparent',
          fillerColor: infoSoft,
          showDataShadow: false,
          handleIcon: 'path://M0,0 h4 v16 h-4 Z',
          handleSize: '100%',
          handleStyle: { color: info, borderColor: info },
          moveHandleSize: 0,
          brushSelect: false,
          textStyle: { color: tick, fontSize: 10 },
          emphasis: { handleStyle: { color: info, borderColor: info } },
          // The kept window reads as a filled bar on a tinted track.
          selectedDataBackground: { lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 } },
        },
      ],
      series: [
        {
          type: 'scatter',
          name: 'Events',
          data: pts,
          symbolSize: 4,
          large: true,
          largeThreshold: 1500,
          itemStyle: { color: dot, opacity: 0.55 },
        },
      ],
    };
  }, [data, cases, mode, dot, tick, grid, text, surface, border, info, track, infoSoft]);

  const rowsCount = mode === 'activity' ? data.activities.length : mode === 'resource' ? data.resources.length : cases.length;
  const height = mode === 'case' ? 520 : Math.max(280, Math.min(900, rowsCount * 22 + 90));

  return (
    <div className="border-t border-line-divider">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3">
        <span className="text-[12px] text-fg-muted">Calendar time. Scroll on the chart, or drag the ends of the bar under it, to zoom.</span>
        <VizControl label="Rows">
          <SegmentedControl
            label="Rows"
            variant="muted"
            size="sm"
            value={mode}
            onChange={setYMode}
            options={[
              { value: 'case', label: 'Cases' },
              { value: 'activity', label: 'Activities' },
              {
                value: 'resource',
                label: 'Resources',
                disabled: !hasResources,
                title: hasResources ? undefined : 'This log has no resource column',
              },
            ]}
          />
        </VizControl>
      </div>
      <div
        role="img"
        aria-label={`Dotted chart of ${plural(data.events.length, 'event')} over time, one row per ${mode}.`}
        className="px-2"
      >
        <EChart option={option} height={height} />
      </div>
    </div>
  );
}
