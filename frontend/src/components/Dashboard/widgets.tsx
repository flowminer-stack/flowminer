// Widget bodies, one component per data kind, plus the dispatcher that picks
// the right one for a stored widget.

import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import clsx from 'clsx';
import { AlertTriangle, BellOff, BellRing, Info } from 'lucide-react';
import EChart, { safeHtml } from '@/components/common/EChart';
import { Pill, Table, num } from '@/components/ui';
import type { PillTone } from '@/components/ui';
import { baseChartOption, useChartTheme, useResolvedColors } from '@/components/viz/echartsViz';
import { alerts as alertsApi } from '@/api/alerts';
import type { Alert, WidgetConfig } from '@/types';
import type {
  ActivityFrequencyData,
  BottlenecksData,
  CasesData,
  ConformanceData,
  DurationHistogramData,
  KpiData,
  ProcessMapData,
  ReworkData,
  ResourceWorkloadData,
  TrendData,
  VariantsData,
} from '@/types/dashboardData';
import { formatDuration, formatRelativeTime, plural, pluralWord } from '@/utils/format';
import KPICard from './KPICard';
import MiniProcessMap from './MiniProcessMap';
import SafeMarkdown from './SafeMarkdown';
import { BarList, Histogram, TimeSeriesChart } from './charts';
import type { BarRow } from './charts';
import { formatDurationShort, formatMetric, pluralize, shortDate, timeFormatters } from './format';
import { readExtras, resolveWidget } from './registry';
import type { ResolvedWidget } from './registry';
import { useDashboardRuntime, useWidgetData } from './runtime';
import type { DrillTarget } from './runtime';
import { DataGate, WidgetMessage, WidgetSkeleton } from './WidgetStates';
import { useElementSize } from './useElementSize';

const DRILL_HINT = 'Click to open the process view filtered to this';

function useDrill() {
  const { onDrill, mode } = useDashboardRuntime();
  if (mode !== 'live' || !onDrill) return null;
  return (target: DrillTarget) => onDrill(target);
}

/** A line of context above a chart. */
function Caption({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 px-4 pt-2 text-[11px] text-fg-muted">
      <span className="min-w-0 truncate">{children}</span>
      {right && <span className="shrink-0 tabular-nums">{right}</span>}
    </div>
  );
}

/** Scrollable area that fades its bottom edge while more rows are hidden. */
function ScrollArea({ children, className }: { children: ReactNode; className?: string }) {
  // A scroll region needs a tab stop so keyboard users can scroll it.
  const ref = useRef<HTMLDivElement>(null);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const check = () => setMore(el.scrollTop + el.clientHeight < el.scrollHeight - 4);
    check();
    el.addEventListener('scroll', check, { passive: true });
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => {
      el.removeEventListener('scroll', check);
      ro.disconnect();
    };
  }, []);
  return (
    <div className="relative min-h-0 flex-1">
      <div
        ref={ref}
        className={clsx('h-full overflow-auto focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent', className)}
        data-scroll-area
        tabIndex={0}
        role="region"
        aria-label="Widget content"
      >
        {children}
      </div>
      {more && (
        <div
          className="pointer-events-none absolute inset-x-0 bottom-0 h-8 bg-gradient-to-t from-surface-2 to-transparent"
          aria-hidden="true"
          data-export-hide
        />
      )}
    </div>
  );
}

// ── KPI ──────────────────────────────────────────────────────────────────────

function KpiWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<KpiData>(widget.id, resolved);
  const extras = readExtras(widget.config ?? {});
  return (
    <DataGate state={state} skeleton="kpi">
      {(d) => {
        if (!d.available) {
          return (
            <WidgetMessage icon={<Info className="h-4 w-4 text-fg-faint" />} title={`${d.label} is not available`}>
              {d.reason ?? 'This log lacks the data this metric needs.'}
            </WidgetMessage>
          );
        }
        const fmt = (v: number | null) => formatMetric(v, d.unit);
        const changeTitle = d.period
          ? `Current ${plural(d.period.days, 'day')} (${shortDate(d.period.current_start)} to ${shortDate(
              d.period.current_end,
            )}): ${fmt(d.current_value)}\nPrevious ${plural(d.period.days, 'day')} (${shortDate(
              d.period.previous_start,
            )} to ${shortDate(d.period.previous_end)}): ${fmt(d.previous_value)}`
          : undefined;
        return (
          <KPICard
            value={fmt(d.value)}
            caption={
              d.metric === 'throughput'
                ? `${pluralWord(d.value ?? 0, 'case')} completed${d.period ? ` in the latest ${pluralize(d.period.days, 'day')}` : ''}`
                : undefined
            }
            numericValue={d.value}
            changePct={d.change_pct}
            lowerIsBetter={d.lower_is_better}
            periodDays={d.period?.days ?? null}
            changeTitle={changeTitle}
            sparkline={d.sparkline}
            sparklineLabel={`${d.label} over time`}
            target={extras.target}
            bestInClass={extras.bestInClass}
            formatBenchmark={(v) => formatMetric(v, d.unit)}
          />
        );
      }}
    </DataGate>
  );
}

// ── Trend ────────────────────────────────────────────────────────────────────

const BUCKET_WORD: Record<string, string> = { day: 'day', week: 'week', month: 'month' };

function TrendWidget({
  widget,
  resolved,
  area,
}: {
  widget: WidgetConfig;
  resolved: ResolvedWidget;
  area: boolean;
}) {
  const state = useWidgetData<TrendData>(widget.id, resolved);
  return (
    <DataGate
      state={state}
      isEmpty={(d) => d.series.length === 0 || d.series.every((p) => p.value == null)}
      emptyTitle="No points to plot"
      emptyText="The selected range has no cases for this metric."
    >
      {(d) => {
        const fmt = timeFormatters(
          d.series.map((p) => p.t),
          d.bucket,
        );
        const first = d.series[0]?.t;
        const last = d.series[d.series.length - 1]?.t;
        const per = d.metric === 'wip' ? `Open at the end of each ${BUCKET_WORD[d.bucket]}` : `Per ${BUCKET_WORD[d.bucket]}`;
        return (
          <div className="flex h-full flex-col">
            <Caption right={first && last ? `${fmt.tick(first)} to ${fmt.tick(last)}` : undefined}>
              {d.label} · {per}
            </Caption>
            <div className="min-h-0 flex-1 px-2 pb-2 pt-1">
              <TimeSeriesChart series={d.series} unit={d.unit} bucket={d.bucket} label={d.label} area={area} />
            </div>
          </div>
        );
      }}
    </DataGate>
  );
}

// ── Activities ───────────────────────────────────────────────────────────────

function ActivityBarsWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<ActivityFrequencyData>(widget.id, resolved);
  const drill = useDrill();
  return (
    <DataGate state={state} skeleton="rows" isEmpty={(d) => d.items.length === 0} emptyTitle="No activities">
      {(d, env) => {
        const unit = d.by === 'cases' ? 'cases' : 'events';
        const rows: BarRow[] = d.items.map((it) => ({
          key: it.label,
          label: it.label,
          value: it.value,
          title: `${it.label}: ${it.value.toLocaleString('en-US')} ${unit}`,
        }));
        return (
          <div className="flex h-full flex-col">
            <Caption right={d.other > 0 ? `+${d.other.toLocaleString('en-US')} in other activities` : undefined}>
              {d.by === 'cases' ? 'Cases containing each activity' : 'Events per activity'}
            </Caption>
            <ScrollArea className="px-2.5 pb-2 pt-1.5">
              <BarList
                rows={rows}
                onSelect={
                  drill
                    ? (row) => drill({ eventLogId: env.event_log_id, filters: { activities_include: [row.key] } })
                    : undefined
                }
                selectHint={drill ? `${DRILL_HINT} activity` : undefined}
              />
            </ScrollArea>
          </div>
        );
      }}
    </DataGate>
  );
}

// Slices shown before the rest fold into "Other".
const MAX_SLICES = 6;

interface Slice {
  name: string;
  value: number;
  color: string;
  other: boolean;
}

function ActivityShareChart({
  slices,
  total,
  by,
  onSelect,
}: {
  slices: Slice[];
  total: number;
  by: string;
  onSelect?: (name: string) => void;
}) {
  const c = useChartTheme();
  // The canvas keeps the click handler it was given at init, so route it
  // through a ref that always holds the latest callback.
  const selectRef = useRef(onSelect);
  selectRef.current = onSelect;
  const option = useMemo(
    () => ({
      ...baseChartOption(c),
      animation: false,
      tooltip: {
        ...baseChartOption(c).tooltip,
        trigger: 'item' as const,
        formatter: (raw: unknown) => {
          const p = raw as { name?: string; value?: number };
          const v = Number(p.value ?? 0);
          return safeHtml`<div style="font-size:11px;opacity:0.7;margin-bottom:2px">${p.name}</div><b>${((v / total) * 100).toFixed(
            1,
          )}%</b> <span style="opacity:0.7">(${v.toLocaleString('en-US')} ${by})</span>`;
        },
      },
      series: [
        {
          type: 'pie' as const,
          radius: ['58%', '94%'],
          center: ['50%', '50%'],
          cursor: onSelect ? 'pointer' : 'default',
          label: { show: false },
          labelLine: { show: false },
          itemStyle: { borderColor: c.surface, borderWidth: 2 },
          emphasis: { scale: false },
          data: slices.map((s) => ({ name: s.name, value: s.value, itemStyle: { color: s.color } })),
        },
      ],
    }),
    [c, slices, total, by, onSelect],
  );
  const ariaLabel = `Share of ${by} by activity: ${slices
    .map((s) => `${s.name} ${((s.value / total) * 100).toFixed(0)}%`)
    .join(', ')}`;
  return (
    <EChart
      option={option}
      height="100%"
      ariaLabel={ariaLabel}
      onInit={(chart) => {
        chart.on('click', (p) => {
          const name = (p as { name?: string }).name;
          const slice = slices.find((s) => s.name === name);
          if (name && slice && !slice.other) selectRef.current?.(name);
        });
      }}
    />
  );
}

function ActivityShareWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<ActivityFrequencyData>(widget.id, resolved);
  const drill = useDrill();
  const c = useChartTheme();
  const [otherColor] = useResolvedColors(['rgb(var(--c-fgg))']);
  const { ref, width, height } = useElementSize<HTMLDivElement>();
  // Legend beside the donut in wide widgets, below it in narrow ones.
  const row = width > height * 1.5;
  return (
    <div ref={ref} className="h-full">
      <DataGate state={state} isEmpty={(d) => d.items.length === 0} emptyTitle="No activities">
        {(d, env) => {
          const items = d.items.slice(0, MAX_SLICES);
          const rest = d.items.slice(MAX_SLICES).reduce((s, it) => s + it.value, 0) + d.other;
          const slices: Slice[] = [
            ...items.map((it, i) => ({ name: it.label, value: it.value, color: c.categorical[i], other: false })),
            ...(rest > 0 ? [{ name: 'Other', value: rest, color: otherColor, other: true }] : []),
          ];
          const total = slices.reduce((s, x) => s + x.value, 0) || 1;
          return (
            <div className={clsx('flex h-full min-h-0 gap-3 px-3 py-2.5', row ? 'flex-row items-center' : 'flex-col')}>
              <div className={clsx('min-h-[96px]', row ? 'h-full w-[45%] min-w-[96px]' : 'w-full flex-1')}>
                <ActivityShareChart
                  slices={slices}
                  total={total}
                  by={d.by}
                  onSelect={
                    drill
                      ? (name) => drill({ eventLogId: env.event_log_id, filters: { activities_include: [name] } })
                      : undefined
                  }
                />
              </div>
              <ul
                className={clsx(
                  'min-w-0 text-[11px]',
                  row ? 'flex-1 space-y-1' : 'grid shrink-0 grid-cols-2 gap-x-3 gap-y-1',
                )}
              >
                {slices.map((s) => (
                  <li key={s.name} className="flex min-w-0 items-center gap-1.5" title={s.name}>
                    <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: s.color }} />
                    <span className="min-w-0 flex-1 truncate text-fg-secondary">{s.name}</span>
                    <span className="shrink-0 tabular-nums text-fg-muted">{((s.value / total) * 100).toFixed(0)}%</span>
                  </li>
                ))}
              </ul>
            </div>
          );
        }}
      </DataGate>
    </div>
  );
}

// ── Resources ────────────────────────────────────────────────────────────────

function ResourceWorkloadWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<ResourceWorkloadData>(widget.id, resolved);
  const drill = useDrill();
  return (
    <DataGate state={state} skeleton="rows">
      {(d, env) => {
        if (!d.available) {
          return (
            <WidgetMessage icon={<Info className="h-4 w-4 text-fg-faint" />} title="No resource data">
              {d.reason ?? 'This log has no resource column.'}
            </WidgetMessage>
          );
        }
        if (d.items.length === 0) return <WidgetMessage title="No resources" />;
        const rows: BarRow[] = d.items.map((it) => ({
          key: it.label,
          label: it.label,
          value: it.events,
          valueText: `${it.events.toLocaleString('en-US')} · ${(it.share * 100).toFixed(0)}%`,
          title: `${it.label}: ${pluralize(it.events, 'event')} in ${pluralize(it.cases, 'case')}, ${(it.share * 100).toFixed(1)}% of all events`,
        }));
        return (
          <div className="flex h-full flex-col">
            <Caption>Events handled per resource · share of all events</Caption>
            <ScrollArea className="px-2.5 pb-2 pt-1.5">
              <BarList
                rows={rows}
                onSelect={
                  drill
                    ? (row) =>
                        drill({
                          eventLogId: env.event_log_id,
                          filters: { attributes: [{ column: 'org:resource', values: [row.key] }] },
                        })
                    : undefined
                }
                selectHint={drill ? `${DRILL_HINT} resource` : undefined}
              />
            </ScrollArea>
          </div>
        );
      }}
    </DataGate>
  );
}

// ── Durations ────────────────────────────────────────────────────────────────

function DurationHistogramWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<DurationHistogramData>(widget.id, resolved);
  return (
    <DataGate state={state} isEmpty={(d) => d.bins.length === 0} emptyTitle="No completed cases">
      {(d) => {
        const markers: Array<{ value: number; label: string }> = [];
        if (d.median != null) markers.push({ value: d.median, label: 'Median' });
        if (d.p90 != null) {
          const sameBin =
            d.median != null &&
            d.bins.findIndex((b) => d.median! >= b.start && d.median! <= b.end) ===
              d.bins.findIndex((b) => d.p90! >= b.start && d.p90! <= b.end);
          if (sameBin) markers[0] = { value: d.median!, label: 'Median, P90' };
          else markers.push({ value: d.p90, label: 'P90' });
        }
        return (
          <div className="flex h-full flex-col">
            <Caption
              right={
                <>
                  Median <b className="font-semibold text-fg-secondary">{d.median != null ? formatDuration(d.median) : '–'}</b>
                  {' · '}P90 <b className="font-semibold text-fg-secondary">{d.p90 != null ? formatDuration(d.p90) : '–'}</b>
                </>
              }
            >
              Cases by duration
            </Caption>
            <div className="min-h-0 flex-1 px-2 pb-2 pt-1">
              <Histogram bins={d.bins} markers={markers} formatEdge={formatDurationShort} />
            </div>
          </div>
        );
      }}
    </DataGate>
  );
}

// ── Rework ───────────────────────────────────────────────────────────────────

function ReworkWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<ReworkData>(widget.id, resolved);
  const drill = useDrill();
  return (
    <DataGate state={state} skeleton="rows">
      {(d, env) => (
        <div className="flex h-full flex-col">
          <div className="flex items-baseline gap-2 px-4 pt-2">
            <span className="text-[20px] font-semibold tabular-nums text-fg">{(d.rework_rate * 100).toFixed(1)}%</span>
            <span className="text-[11px] text-fg-muted">
              of cases repeat an activity ({d.rework_cases.toLocaleString('en-US')} of{' '}
              {pluralize(d.total_cases, 'case')})
            </span>
          </div>
          {d.items.length === 0 ? (
            <WidgetMessage title="No activity repeats inside a case" />
          ) : (
            <ScrollArea className="px-2.5 pb-2 pt-1.5">
              <BarList
                rows={d.items.map((it) => ({
                  key: it.activity,
                  label: it.activity,
                  value: it.cases,
                  valueText: pluralize(it.cases, 'case'),
                  title: `${it.activity}: repeated in ${pluralize(it.cases, 'case')}, ${pluralize(it.repeats, 'extra run')} in total`,
                }))}
                onSelect={
                  drill
                    ? (row) => drill({ eventLogId: env.event_log_id, filters: { activities_include: [row.key] } })
                    : undefined
                }
                selectHint={drill ? `${DRILL_HINT} activity` : undefined}
              />
            </ScrollArea>
          )}
        </div>
      )}
    </DataGate>
  );
}

// ── Tables ───────────────────────────────────────────────────────────────────

const SEVERITY_TONE: Record<string, PillTone> = {
  critical: 'critical',
  high: 'accent',
  medium: 'warning',
  low: 'success',
};

/** Compact table inside a widget: fixed layout, tight rows, 8px edge padding. */
const WIDGET_TABLE =
  'table-fixed text-[12px] [&_thead_th]:py-1.5 [&_thead_th]:text-[11px] [&_tbody_th]:py-1.5 [&_tbody_td]:py-1.5 [&_tr>:first-child]:pl-2 [&_tr>:last-child]:pr-2';

function rowProps(onClick: (() => void) | undefined, title: string) {
  if (!onClick) return { title };
  return {
    title,
    onClick,
    onKeyDown: (e: React.KeyboardEvent) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        onClick();
      }
    },
    tabIndex: 0,
    role: 'link' as const,
    className: 'cursor-pointer focus-visible:bg-tint focus-visible:outline-none',
  };
}

function BottlenecksWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<BottlenecksData>(widget.id, resolved);
  const drill = useDrill();
  return (
    <DataGate state={state} skeleton="rows" isEmpty={(d) => d.items.length === 0} emptyTitle="No bottlenecks found">
      {(d, env) => (
        <div className="flex h-full flex-col">
          {d.flagged !== undefined && d.total_activities !== undefined && (
            <Caption>
              {pluralize(d.flagged, 'bottleneck')} among {pluralize(d.total_activities, 'activity', 'activities')}
              {d.items.some((b) => b.too_few_events) &&
                ` · rows marked n/a have fewer than ${d.min_events_to_rate ?? 5} events`}
            </Caption>
          )}
          <ScrollArea className="px-2 pb-2">
            <Table className={WIDGET_TABLE}>
              <thead>
                <tr>
                  <th>Activity</th>
                  <th className="text-right">
                    <span title="Average time from the previous event in the case to this activity (wait plus work)">
                      Avg time before
                    </span>
                  </th>
                  <th className="text-right">Events</th>
                  <th className="text-right">Severity</th>
                </tr>
              </thead>
              <tbody>
                {d.items.map((b) => {
                  const go = drill
                    ? () => drill({ eventLogId: env.event_log_id, filters: { activities_include: [b.activity] } })
                    : undefined;
                  const p = rowProps(go, `${b.activity}${go ? `\n${DRILL_HINT} activity` : ''}`);
                  return (
                    <tr key={b.activity} {...p}>
                      <th scope="row" className="truncate font-medium text-fg-secondary">
                        {b.activity}
                      </th>
                      <td className={clsx(num, 'text-fg-muted')}>{formatDuration(b.avg_duration)}</td>
                      <td className={clsx(num, 'text-fg-muted')}>{b.frequency.toLocaleString('en-US')}</td>
                      <td className="text-right">
                        {b.too_few_events ? (
                          <Pill shape="tag" title="Too few events to rate">
                            n/a
                          </Pill>
                        ) : (
                          <Pill shape="tag" tone={SEVERITY_TONE[b.severity] ?? 'neutral'} className="capitalize">
                            {b.severity}
                          </Pill>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </ScrollArea>
        </div>
      )}
    </DataGate>
  );
}

function VariantsWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<VariantsData>(widget.id, resolved);
  const drill = useDrill();
  return (
    <DataGate state={state} skeleton="rows" isEmpty={(d) => d.items.length === 0} emptyTitle="No variants">
      {(d, env) => (
        <div className="flex h-full flex-col">
          <Caption>
            Top {d.items.length} of {pluralize(d.total_variants, 'variant')} · {pluralize(d.total_cases, 'case')}
          </Caption>
          <ScrollArea className="space-y-1.5 px-3 pb-2 pt-1.5">
            {d.items.map((v) => {
              const go = drill
                ? () => drill({ eventLogId: env.event_log_id, filters: { variants: [v.index] } })
                : undefined;
              const body = (
                <>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[11px] font-semibold text-fg-faint">#{v.index + 1}</span>
                    <span className="text-[11px] tabular-nums text-fg-muted">
                      {pluralize(v.count, 'case')} · {(v.share * 100).toFixed(1)}%
                    </span>
                  </div>
                  <p className="mt-0.5 truncate text-left text-[12px] text-fg-secondary">
                    {v.activities.join(' → ')}
                  </p>
                  <div className="mt-1 h-1 rounded-full bg-tint" aria-hidden="true">
                    <div className="h-1 rounded-full bg-accent" style={{ width: `${Math.max(v.share * 100, 1)}%` }} />
                  </div>
                </>
              );
              const title = `${v.activities.join(' → ')}\n${plural(v.activities.length, 'step')}${go ? `\n${DRILL_HINT} variant` : ''}`;
              return go ? (
                <button
                  key={v.index}
                  type="button"
                  onClick={go}
                  title={title}
                  className="block w-full rounded-lg bg-tint/60 px-3 py-2 text-left transition-colors hover:bg-tint focus-visible:bg-tint focus-visible:outline-none"
                >
                  {body}
                </button>
              ) : (
                <div key={v.index} title={title} className="rounded-lg bg-tint/60 px-3 py-2">
                  {body}
                </div>
              );
            })}
          </ScrollArea>
        </div>
      )}
    </DataGate>
  );
}

function CasesWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<CasesData>(widget.id, resolved);
  const drill = useDrill();
  return (
    <DataGate state={state} skeleton="rows" isEmpty={(d) => d.items.length === 0} emptyTitle="No cases">
      {(d, env) => (
        <ScrollArea className="px-2 pb-2">
          <Table className={WIDGET_TABLE}>
            <colgroup>
              <col className="w-[22%]" />
              <col className="w-[18%]" />
              <col className="w-[12%]" />
              <col />
              <col className="w-[22%]" />
            </colgroup>
            <thead>
              <tr>
                <th>Case</th>
                <th className="text-right">Duration</th>
                <th className="text-right">Events</th>
                <th>Last activity</th>
                <th className="text-right">Ended</th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((c) => {
                const go = drill
                  ? () =>
                      drill({
                        eventLogId: env.event_log_id,
                        filters: { attributes: [{ column: 'case:concept:name', values: [c.case_id] }] },
                        tab: 'cases',
                        caseId: c.case_id,
                      })
                  : undefined;
                const p = rowProps(go, `Case ${c.case_id}${go ? '\nClick to open this case in the process view' : ''}`);
                return (
                  <tr key={c.case_id} {...p}>
                    <th scope="row" className="truncate font-mono text-[11px] text-fg-secondary">
                      {c.case_id}
                    </th>
                    <td className={clsx(num, 'text-fg-secondary')}>{formatDuration(c.duration)}</td>
                    <td className={clsx(num, 'text-fg-muted')}>{c.events}</td>
                    <td className="truncate text-fg-muted">{c.last_activity}</td>
                    <td className={clsx(num, 'text-fg-muted')}>{shortDate(c.end)}</td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          {d.total > d.items.length && (
            <p className="px-2 pt-1.5 text-[11px] text-fg-faint">
              Showing {d.items.length} of {pluralize(d.total, 'case')}
            </p>
          )}
        </ScrollArea>
      )}
    </DataGate>
  );
}

// ── Conformance ──────────────────────────────────────────────────────────────

function Dial({ label, value }: { label: string; value: number | null }) {
  const pct = value == null ? null : Math.round(value * 100);
  const stroke =
    pct == null
      ? 'rgb(var(--c-fgg))'
      : pct >= 80
        ? 'rgb(var(--c-success))'
        : pct >= 60
          ? 'rgb(var(--c-warning))'
          : 'rgb(var(--c-danger))';
  const C = 2 * Math.PI * 40;
  return (
    <div className="flex flex-col items-center">
      <div className="relative h-16 w-16">
        <svg className="h-full w-full -rotate-90" viewBox="0 0 100 100" aria-hidden="true">
          <circle cx="50" cy="50" r="40" fill="none" stroke="var(--chart-grid)" strokeWidth="9" />
          {pct != null && (
            <circle
              cx="50"
              cy="50"
              r="40"
              fill="none"
              stroke={stroke}
              strokeWidth="9"
              strokeLinecap="round"
              strokeDasharray={`${(pct / 100) * C} ${C}`}
            />
          )}
        </svg>
        <div className="absolute inset-0 flex items-center justify-center">
          <span className={clsx('font-semibold tabular-nums', pct == null ? 'text-[12px] text-fg-muted' : 'text-[15px] text-fg')}>
            {pct == null ? 'n/a' : `${pct}%`}
          </span>
        </div>
      </div>
      <p className="mt-1 text-[11px] font-medium text-fg-muted">{label}</p>
    </div>
  );
}

function ConformanceWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<ConformanceData>(widget.id, resolved);
  return (
    <DataGate state={state} skeleton="kpi">
      {(d) => (
        <div className="flex h-full min-h-0 flex-col gap-2 overflow-auto px-4 py-2.5">
          <div className="flex items-start justify-center gap-6">
            <Dial label="Fitness" value={d.fitness} />
            <Dial label="Precision" value={d.precision} />
          </div>
          {d.precision == null && d.precision_reason && (
            <p className="flex gap-1.5 text-[11px] leading-snug text-fg-muted">
              <Info className="mt-px h-3 w-3 shrink-0 text-fg-faint" aria-hidden="true" />
              <span>
                <span className="font-medium text-fg-secondary">No precision: </span>
                {d.precision_reason}
              </span>
            </p>
          )}
          <p className="text-[11px] leading-snug text-fg-muted">
            <span className="font-medium text-fg-secondary">Checked against: </span>
            {d.model}
            {d.method && <span className="text-fg-faint"> · {d.method.replace(/_/g, ' ')}</span>}
          </p>
        </div>
      )}
    </DataGate>
  );
}

// ── Process map ──────────────────────────────────────────────────────────────

function ProcessMapWidget({ widget, resolved }: { widget: WidgetConfig; resolved: ResolvedWidget }) {
  const state = useWidgetData<ProcessMapData>(widget.id, resolved);
  const drill = useDrill();
  return (
    <DataGate state={state} isEmpty={(d) => d.nodes.length === 0} emptyTitle="No activities to draw">
      {(d, env) => (
        <div className="flex h-full flex-col">
          <Caption right={d.truncated ? 'Most frequent paths only' : undefined}>
            {pluralize(d.nodes.length, 'activity', 'activities')} · {pluralize(d.edges.length, 'path')}
          </Caption>
          <div className="min-h-0 flex-1 p-2">
            <MiniProcessMap
              data={d}
              onSelectActivity={
                drill
                  ? (activity) => drill({ eventLogId: env.event_log_id, filters: { activities_include: [activity] } })
                  : undefined
              }
            />
          </div>
        </div>
      )}
    </DataGate>
  );
}

// ── Alerts ───────────────────────────────────────────────────────────────────

const CONDITION: Record<string, string> = { gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=' };

/** Alert thresholds are raw values: seconds for durations, 0..1 for rates. */
function alertValue(metric: string, v: number): string {
  if (/duration|cycle_time|wait/.test(metric)) return formatDuration(v);
  if (/rate|ratio|share/.test(metric) && v <= 1) return `${(v * 100).toFixed(1)}%`;
  return v.toLocaleString('en-US', { maximumFractionDigits: 2 });
}

function AlertsFeedWidget() {
  const { mode, projectId, refreshNonce } = useDashboardRuntime();
  const [state, setState] = useState<{ items: Alert[] | null; error: string | null }>({
    items: null,
    error: null,
  });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (mode !== 'live') return;
    let cancelled = false;
    alertsApi
      .list(projectId ?? undefined)
      .then((items) => {
        if (!cancelled) setState({ items, error: null });
      })
      .catch(() => {
        if (!cancelled) setState((s) => ({ items: s.items, error: 'Could not load alerts.' }));
      });
    return () => {
      cancelled = true;
    };
  }, [mode, projectId, refreshNonce, tick]);

  if (mode !== 'live') {
    return (
      <WidgetMessage icon={<BellOff className="h-4 w-4 text-fg-faint" />} title="Not available in shared view">
        Alerts are only shown to signed-in project members.
      </WidgetMessage>
    );
  }
  if (state.error && !state.items) {
    return (
      <WidgetMessage
        icon={<AlertTriangle className="h-4 w-4 text-danger" />}
        title={state.error}
        action={
          <button
            type="button"
            onClick={() => setTick((t) => t + 1)}
            className="mt-1 text-[11px] font-semibold text-accent hover:text-accent-hover"
          >
            Try again
          </button>
        }
      />
    );
  }
  if (!state.items) return <WidgetSkeleton variant="rows" />;
  if (state.items.length === 0) {
    return (
      <WidgetMessage icon={<BellOff className="h-4 w-4 text-fg-faint" />} title="No alert rules yet">
        Create alerts on the Alerts page to see them here.
      </WidgetMessage>
    );
  }
  const sorted = [...state.items].sort((a, b) => {
    const ta = a.last_triggered ? Date.parse(a.last_triggered) : 0;
    const tb = b.last_triggered ? Date.parse(b.last_triggered) : 0;
    return tb - ta;
  });
  return (
    <ScrollArea className="px-3 py-2">
      <ul className="space-y-1.5">
        {sorted.map((a) => {
          const fired = !!a.last_triggered;
          return (
            <li key={a.id} className="flex items-start gap-2.5 rounded-lg bg-tint/60 px-2.5 py-2">
              <span
                className={clsx(
                  'mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full',
                  fired ? 'bg-warning/15 text-warning' : 'bg-surface-3 text-fg-faint',
                )}
                aria-hidden="true"
              >
                {fired ? <BellRing className="h-3 w-3" /> : <BellOff className="h-3 w-3" />}
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-[12px] font-medium text-fg-secondary" title={a.name}>
                  {a.name}
                </p>
                <p className="truncate text-[11px] text-fg-muted">
                  {a.metric.replace(/_/g, ' ')} {CONDITION[a.condition] ?? a.condition} {alertValue(a.metric, a.threshold)}
                  {a.last_value != null && <> · now {alertValue(a.metric, a.last_value)}</>}
                </p>
                <p className="text-[10px] text-fg-faint">
                  {fired ? `Fired ${formatRelativeTime(a.last_triggered!)}` : 'Never fired'}
                  {!a.is_active && ' · paused'}
                </p>
              </div>
            </li>
          );
        })}
      </ul>
    </ScrollArea>
  );
}

// ── Text note ────────────────────────────────────────────────────────────────

function TextNoteWidget({ widget }: { widget: WidgetConfig }) {
  const text = typeof widget.config?.text === 'string' ? widget.config.text : '';
  if (!text.trim()) {
    return <WidgetMessage title="Empty note">Open the widget settings to write it.</WidgetMessage>;
  }
  return (
    <div className="h-full overflow-auto px-4 py-3">
      <SafeMarkdown text={text} />
    </div>
  );
}

// ── Dispatcher ───────────────────────────────────────────────────────────────

export function WidgetBody({ widget }: { widget: WidgetConfig }) {
  const resolved = resolveWidget(widget);
  switch (widget.type) {
    case 'text_note':
      return <TextNoteWidget widget={widget} />;
    case 'alerts_feed':
      return <AlertsFeedWidget />;
    default:
      break;
  }
  switch (resolved.kind) {
    case 'kpi':
      return <KpiWidget widget={widget} resolved={resolved} />;
    case 'trend':
      return <TrendWidget widget={widget} resolved={resolved} area={widget.type === 'area_chart'} />;
    case 'activity_frequency':
      return widget.type === 'pie_chart' ? (
        <ActivityShareWidget widget={widget} resolved={resolved} />
      ) : (
        <ActivityBarsWidget widget={widget} resolved={resolved} />
      );
    case 'resource_workload':
      return <ResourceWorkloadWidget widget={widget} resolved={resolved} />;
    case 'case_duration_histogram':
      return <DurationHistogramWidget widget={widget} resolved={resolved} />;
    case 'rework':
      return <ReworkWidget widget={widget} resolved={resolved} />;
    case 'bottlenecks':
      return <BottlenecksWidget widget={widget} resolved={resolved} />;
    case 'variants':
      return <VariantsWidget widget={widget} resolved={resolved} />;
    case 'cases':
      return <CasesWidget widget={widget} resolved={resolved} />;
    case 'conformance':
      return <ConformanceWidget widget={widget} resolved={resolved} />;
    case 'process_map':
      return <ProcessMapWidget widget={widget} resolved={resolved} />;
    default:
      return (
        <WidgetMessage title="Unknown widget type">
          The type &quot;{widget.type}&quot; is not one this version can draw.
        </WidgetMessage>
      );
  }
}
