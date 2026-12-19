import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, Clock, Percent, Filter, Ban, Hash } from 'lucide-react';
import EChart, { safeHtml } from '@/components/common/EChart';
import { baseChartOption, chartAxis, useChartTheme } from '@/components/viz/echartsViz';
import { Button, Dialog, Pill } from '@/components/ui';
import { mining } from '@/api/client';
import { formatDuration, plural } from '@/utils/format';
import type { EdgeStatsResponse, ProcessFilter } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';

interface EdgeDetailModalProps {
  eventLogId: string;
  source: string;
  target: string;
  /** The active chips: the numbers cover the matching cases. */
  filters?: ProcessFilter;
  open: boolean;
  onClose: () => void;
  onFilterWith: () => void;
  onFilterWithout: () => void;
}

export default function EdgeDetailModal({
  eventLogId,
  source,
  target,
  filters,
  open,
  onClose,
  onFilterWith,
  onFilterWithout,
}: EdgeDetailModalProps) {
  const fKey = filters ? JSON.stringify(filters) : '';
  const [data, setData] = useState<EdgeStatsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !eventLogId || !source || !target) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    mining
      .getEdgeStats(eventLogId, source, target, filters)
      .then((res) => {
        if (!cancelled) {
          setData(res);
          setLoading(false);
        }
      })
      .catch((e) => {
        if (!cancelled) {
          setError(e instanceof Error ? e.message : 'Failed to load edge stats');
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, eventLogId, source, target, fKey]);

  const c = useChartTheme();
  const chartData = useMemo(
    () =>
      data?.histogram.map((b) => ({
        name: formatDuration((b.bin_start + b.bin_end) / 2),
        count: b.count,
        rangeLabel: `${formatDuration(b.bin_start)} – ${formatDuration(b.bin_end)}`,
      })) ?? [],
    [data],
  );
  const option = useMemo(
    () => ({
      ...baseChartOption(c),
      animation: false,
      grid: { top: 8, right: 8, bottom: 0, left: 0, containLabel: true },
      tooltip: {
        ...baseChartOption(c).tooltip,
        trigger: 'axis' as const,
        axisPointer: { type: 'shadow' as const, shadowStyle: { color: c.grid, opacity: 0.5 } },
        formatter: (raw: unknown) => {
          const p = (Array.isArray(raw) ? raw[0] : raw) as { dataIndex?: number };
          const row = chartData[p.dataIndex ?? 0];
          return safeHtml`<div style="font-size:11px;opacity:0.7;margin-bottom:2px">${row?.rangeLabel ?? ''}</div><b>${row?.count ?? 0}</b> <span style="opacity:0.7">cases</span>`;
        },
      },
      xAxis: {
        type: 'category' as const,
        data: chartData.map((d) => d.name),
        ...chartAxis(c),
        splitLine: { show: false },
        axisLabel: { ...chartAxis(c).axisLabel, interval: Math.max(0, Math.floor(chartData.length / 6) - 1) },
      },
      yAxis: { type: 'value' as const, minInterval: 1, ...chartAxis(c) },
      series: [
        {
          type: 'bar' as const,
          data: chartData.map((d) => d.count),
          itemStyle: { color: c.info, borderRadius: [4, 4, 0, 0] },
        },
      ],
    }),
    [c, chartData],
  );

  const canFilter = !!data && !loading && !error && data.frequency > 0;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title="Edge detail"
      description={data?.is_eventually_follows ? 'Eventually-follows transition' : 'Directly-follows transition'}
      footer={
        canFilter && data ? (
          <>
            <Button
              size="sm"
              icon={<Ban size={14} />}
              onClick={() => {
                onFilterWithout();
                onClose();
              }}
              title={`Hide cases that contain this edge (${data.case_count_without.toLocaleString()} remain)`}
            >
              Filter to cases without this edge ({data.case_count_without.toLocaleString()})
            </Button>
            <Button
              size="sm"
              variant="primary"
              icon={<Filter size={14} />}
              onClick={() => {
                onFilterWith();
                onClose();
              }}
              title={`Keep only cases that contain this edge (${data.case_count_with.toLocaleString()} remain)`}
            >
              Filter to cases with this edge ({data.case_count_with.toLocaleString()})
            </Button>
          </>
        ) : undefined
      }
    >
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="rounded-md bg-tint px-2 py-1 text-[13px] font-medium text-fg-secondary">{source}</span>
        <ArrowRight size={14} className="text-fg-muted" aria-hidden />
        <span className="rounded-md bg-tint px-2 py-1 text-[13px] font-medium text-fg-secondary">{target}</span>
        {data?.is_eventually_follows && (
          <Pill
            tone="warning"
            title="Numbers are computed from cases where source eventually precedes target. No direct log transitions were found (typical of inductive and heuristic miner output)."
          >
            eventually-follows
          </Pill>
        )}
      </div>

      {loading && <LoadingSpinner text="Computing edge statistics…" />}
      {error && <ErrorState message={error} />}
      {data && !loading && !error && (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <StatCard icon={Hash} label="Traversals" value={data.frequency.toLocaleString()} />
            <StatCard
              icon={Percent}
              label="Case coverage"
              value={`${data.coverage_pct.toFixed(1)}%`}
              sub={`${plural(data.case_count_with, 'case')}`}
            />
            <StatCard
              icon={Clock}
              label="Avg time"
              value={formatDuration(data.avg_duration)}
              sub={`median ${formatDuration(data.median_duration)}`}
            />
            <StatCard
              icon={Clock}
              label="p95 time"
              value={formatDuration(data.p95_duration)}
              sub={`max ${formatDuration(data.max_duration)}`}
            />
          </div>

          {chartData.length > 0 && data.frequency > 0 && (
            <div className="mt-5">
              <p className="mb-2 text-[13px] font-medium text-fg-secondary">Transition time distribution</p>
              <EChart
                option={option}
                height={192}
                ariaLabel={`Histogram of how long the transition from ${source} to ${target} takes`}
              />
            </div>
          )}

          {data.frequency === 0 && (
            <div className="mt-5 rounded-lg border border-line bg-surface-1 p-4 text-center">
              <p className="text-[13px] font-medium text-fg">No traversals found for this pair</p>
              <p className="mt-1 text-[12px] text-fg-muted">
                The edge exists in the discovered model but the log has no cases where{' '}
                <span className="font-mono text-fg-secondary">{source}</span> precedes{' '}
                <span className="font-mono text-fg-secondary">{target}</span>. This is usually a silent or routing
                transition from the inductive miner. Try the heuristic or DFG algorithm to see only edges that appear
                in the log.
              </p>
            </div>
          )}
          {data.is_eventually_follows && data.frequency > 0 && (
            <p className="mt-4 rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[12px] text-warning">
              No <span className="font-semibold">direct</span>{' '}
              <code>
                {source}→{target}
              </code>{' '}
              transitions found. The numbers above come from cases where <code>{source}</code> eventually precedes{' '}
              <code>{target}</code>, which is typical for edges from an inductive or heuristic miner's control-flow
              abstraction rather than the DFG.
            </p>
          )}
        </>
      )}
    </Dialog>
  );
}

function StatCard({
  icon: Icon,
  label,
  value,
  sub,
}: {
  icon: typeof Hash;
  label: string;
  value: string;
  sub?: string;
}) {
  return (
    <div className="rounded-xl border border-line bg-surface-1 p-3">
      <div className="flex items-center gap-1.5">
        <Icon size={12} className="text-fg-muted" aria-hidden />
        <p className="text-[12px] font-medium text-fg-secondary">{label}</p>
      </div>
      <p className="mt-1 text-[18px] font-semibold tabular-nums text-fg">{value}</p>
      {sub && <p className="mt-0.5 text-[12px] text-fg-muted">{sub}</p>}
    </div>
  );
}
