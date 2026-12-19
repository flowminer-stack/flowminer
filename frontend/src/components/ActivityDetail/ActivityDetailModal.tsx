import { useEffect, useMemo, useState } from 'react';
import {
  Clock,
  ArrowLeft,
  ArrowRight,
  Hash,
  Users,
  Play,
  Flag,
} from 'lucide-react';
import EChart, { safeHtml } from '@/components/common/EChart';
import { baseChartOption, chartAxis, useChartTheme } from '@/components/viz/echartsViz';
import { Dialog, Pill } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { mining } from '@/api/client';
import { formatDuration, plural } from '@/utils/format';
import type { ActivityDetailResponse, ProcessFilter } from '@/types';

interface ActivityDetailModalProps {
  eventLogId: string;
  activityName: string;
  /** The active chips: the numbers cover the matching cases. */
  filters?: ProcessFilter;
  isOpen: boolean;
  onClose: () => void;
}

function StatPill({
  label,
  value,
  icon: Icon,
}: {
  label: string;
  value: string;
  icon: React.ElementType;
}) {
  return (
    <div className="flex flex-col items-center gap-1 rounded-xl border border-line bg-surface-1 px-4 py-3 text-center">
      <Icon size={14} className="text-fg-muted" aria-hidden />
      <span className="text-[16px] font-semibold tabular-nums text-fg">{value}</span>
      <span className="text-[12px] text-fg-muted">{label}</span>
    </div>
  );
}

function FreqBar({ label, value, max }: { label: string; value: number; max: number }) {
  const pct = max > 0 ? (value / max) * 100 : 0;
  return (
    <div className="flex items-center gap-2 text-[12px]">
      <span className="w-28 shrink-0 truncate text-fg-secondary" title={label}>{label}</span>
      <div className="flex-1 rounded-full bg-surface-1 overflow-hidden" style={{ height: 6 }}>
        <div
          className="h-full rounded-full bg-info/60 transition-all"
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="w-10 shrink-0 text-right text-fg-muted">{value.toLocaleString()}</span>
    </div>
  );
}

export default function ActivityDetailModal({
  eventLogId,
  activityName,
  filters,
  isOpen,
  onClose,
}: ActivityDetailModalProps) {
  const fKey = filters ? JSON.stringify(filters) : '';
  const [data, setData] = useState<ActivityDetailResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen || !activityName || !eventLogId) return;
    setLoading(true);
    setError(null);
    setData(null);
    mining
      .getActivityDetail(eventLogId, activityName, filters)
      .then(setData)
      .catch((e) => setError(e?.response?.data?.detail ?? (e instanceof Error ? e.message : 'Failed to load activity details')))
      .finally(() => setLoading(false));
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, eventLogId, activityName, fKey]);

  const c = useChartTheme();
  const histogramData = useMemo(
    () =>
      data?.duration_histogram.map((bin, i) => ({
        name: `${i + 1}`,
        count: bin.count,
        label: `${formatDuration(bin.bin_start)} – ${formatDuration(bin.bin_end)}`,
      })) ?? [],
    [data],
  );
  const histogramOption = useMemo(
    () => ({
      ...baseChartOption(c),
      animation: false,
      grid: { top: 8, right: 4, bottom: 0, left: 0, containLabel: true },
      tooltip: {
        ...baseChartOption(c).tooltip,
        trigger: 'axis' as const,
        axisPointer: { type: 'shadow' as const, shadowStyle: { color: c.grid, opacity: 0.5 } },
        formatter: (raw: unknown) => {
          const p = (Array.isArray(raw) ? raw[0] : raw) as { dataIndex?: number };
          const row = histogramData[p.dataIndex ?? 0];
          return safeHtml`<div style="font-size:11px;opacity:0.7;margin-bottom:2px">${row?.label ?? ''}</div><b>${(row?.count ?? 0).toLocaleString()}</b> <span style="opacity:0.7">cases</span>`;
        },
      },
      xAxis: {
        type: 'category' as const,
        data: histogramData.map((d) => d.name),
        ...chartAxis(c),
        axisLine: { show: false },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value' as const,
        minInterval: 1,
        ...chartAxis(c),
        axisLine: { show: false },
      },
      series: [
        {
          type: 'bar' as const,
          data: histogramData.map((d) => d.count),
          itemStyle: { color: c.info, opacity: 0.8, borderRadius: [3, 3, 0, 0] },
        },
      ],
    }),
    [c, histogramData],
  );

  const maxResourceCount = data
    ? Math.max(...data.resources.map((r) => r.count), 1)
    : 1;
  const maxPredFreq = data
    ? Math.max(...data.predecessors.map((p) => p.frequency), 1)
    : 1;
  const maxSuccFreq = data
    ? Math.max(...data.successors.map((s) => s.frequency), 1)
    : 1;

  return (
    <Dialog open={isOpen} onClose={onClose} size="xl" title={activityName}>
      {data && (
        <div className="mb-5 flex flex-wrap items-center gap-2">
          <Pill tone="neutral">{plural(data.frequency, 'event')}</Pill>
          {data.is_start && (
            <Pill tone="success">
              <Play size={10} aria-hidden /> Start
            </Pill>
          )}
          {data.is_end && (
            <Pill tone="neutral">
              <Flag size={10} aria-hidden /> End
            </Pill>
          )}
        </div>
      )}

      {loading && (
        <div className="flex items-center justify-center py-16">
          <LoadingSpinner size="md" text="Loading activity details..." />
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-line bg-surface-1 p-8 text-center">
          <p className="text-[13px] text-fg-muted">{error}</p>
        </div>
      )}

      {data && (
        <div className="space-y-6">
          {/* Duration stats */}
          <div>
            <h3 className="mb-3 flex items-center gap-1.5 text-[13px] font-medium text-fg-secondary">
              <Clock size={13} aria-hidden />
              Time from the previous step
            </h3>
            <p className="-mt-2 mb-3 text-[12px] text-fg-muted">
              From the previous event in the case to this activity: the wait for it plus the work on it.
              {data.avg_duration == null && ' This activity only starts cases, so there is no previous step.'}
            </p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <StatPill label="Avg" value={data.avg_duration == null ? '—' : formatDuration(data.avg_duration)} icon={Clock} />
              <StatPill label="Median" value={data.median_duration == null ? '—' : formatDuration(data.median_duration)} icon={Clock} />
              <StatPill label="Min" value={data.min_duration == null ? '—' : formatDuration(data.min_duration)} icon={Clock} />
              <StatPill label="Max" value={data.max_duration == null ? '—' : formatDuration(data.max_duration)} icon={Clock} />
            </div>
          </div>

          {/* Duration histogram */}
          {histogramData.length > 0 && (
            <div>
              <h3 className="mb-3 text-[13px] font-medium text-fg-secondary">
                Distribution of the time from the previous step
              </h3>
              <EChart
                option={histogramOption}
                height={160}
                ariaLabel={`Histogram of the time from the previous step to ${activityName}`}
              />
            </div>
          )}

          {/* Two-column: Resources + Flow Context */}
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
            {/* Resources */}
            {data.resources.length > 0 && (
              <div>
                <h3 className="mb-3 flex items-center gap-1.5 text-[13px] font-medium text-fg-secondary">
                  <Users size={13} aria-hidden />
                  Resources
                </h3>
                <div className="space-y-2">
                  {data.resources.slice(0, 8).map((r) => (
                    <FreqBar
                      key={r.name}
                      label={r.name}
                      value={r.count}
                      max={maxResourceCount}
                    />
                  ))}
                  {data.resources.length > 8 && (
                    <p className="text-[12px] text-fg-muted">
                      +{data.resources.length - 8} more
                    </p>
                  )}
                </div>
              </div>
            )}

            {/* Cases */}
            <div>
              <h3 className="mb-3 flex items-center gap-1.5 text-[13px] font-medium text-fg-secondary">
                <Hash size={13} aria-hidden />
                Cases
              </h3>
              <div className="rounded-xl border border-line bg-surface-1 p-3 text-center">
                <p className="text-2xl font-bold tabular-nums text-fg">
                  {data.case_count.toLocaleString()}
                </p>
                <p className="text-[12px] text-fg-muted mt-0.5">cases involve this activity</p>
              </div>
            </div>
          </div>

          {/* Flow context */}
          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
            {/* Predecessors */}
            <div>
              <h3 className="mb-3 flex items-center gap-1.5 text-[13px] font-medium text-fg-secondary">
                <ArrowLeft size={13} aria-hidden />
                Predecessors
              </h3>
              {data.predecessors.length > 0 ? (
                <div className="space-y-2">
                  {data.predecessors.slice(0, 6).map((p) => (
                    <FreqBar
                      key={p.activity}
                      label={p.activity}
                      value={p.frequency}
                      max={maxPredFreq}
                    />
                  ))}
                </div>
              ) : (
                <p className="text-[12px] text-fg-muted">No predecessors (start activity)</p>
              )}
            </div>

            {/* Successors */}
            <div>
              <h3 className="mb-3 flex items-center gap-1.5 text-[13px] font-medium text-fg-secondary">
                <ArrowRight size={13} aria-hidden />
                Successors
              </h3>
              {data.successors.length > 0 ? (
                <div className="space-y-2">
                  {data.successors.slice(0, 6).map((s) => (
                    <FreqBar
                      key={s.activity}
                      label={s.activity}
                      value={s.frequency}
                      max={maxSuccFreq}
                    />
                  ))}
                </div>
              ) : (
                <p className="text-[12px] text-fg-muted">No successors (end activity)</p>
              )}
            </div>
          </div>
        </div>
      )}
    </Dialog>
  );
}
