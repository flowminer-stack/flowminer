import { useMemo } from 'react';
import { CheckCircle2 } from 'lucide-react';
import EChart, { safeHtml } from '@/components/common/EChart';
import { baseChartOption, useChartTheme } from '@/components/viz/echartsViz';
import { Card, CardBody, CardHeader } from '@/components/ui';
import type { ConformanceResponse } from '@/types';
import { plural } from '@/utils/format';

interface Props {
  conformance: ConformanceResponse;
}

const DEVIATION_TYPE_LABELS: Record<string, string> = {
  missing_activity: 'Missing activity',
  unexpected_activity: 'Unexpected activity',
  wrong_order: 'Wrong order',
};

function labelFor(type: string): string {
  return DEVIATION_TYPE_LABELS[type] ?? type;
}

export default function ConformanceDeviationHeatmap({ conformance }: Props) {
  const c = useChartTheme();

  const { activities, types, cells, maxCount } = useMemo(() => {
    const deviations = conformance.deviations.filter((d) => d.activity !== null);

    if (deviations.length === 0) {
      return { activities: [], types: [], cells: [], maxCount: 0 };
    }

    // Collect distinct deviation types
    const typeSet = new Set<string>();
    // Plain labels from the API ("Step not in the model"), raw type as a fallback.
    const typeOf = (d: (typeof deviations)[number]) => d.deviation_label ?? d.deviation_type;
    deviations.forEach((d) => typeSet.add(typeOf(d)));
    const types = Array.from(typeSet).sort();

    // Aggregate: activity -> type -> count
    const countMap = new Map<string, Map<string, number>>();
    deviations.forEach((d) => {
      const act = d.activity as string;
      if (!countMap.has(act)) countMap.set(act, new Map());
      const inner = countMap.get(act)!;
      inner.set(typeOf(d), (inner.get(typeOf(d)) ?? 0) + 1);
    });

    // Sort activities by total deviation count desc, cap to top 25
    const activityTotals = Array.from(countMap.entries()).map(([act, inner]) => {
      const total = Array.from(inner.values()).reduce((a, b) => a + b, 0);
      return { act, total };
    });
    activityTotals.sort((a, b) => b.total - a.total);
    const activities = activityTotals.slice(0, 25).map((x) => x.act);

    // Build flat cell array [typeIndex, activityIndex, count]
    let maxCount = 0;
    const cells: [number, number, number][] = [];
    activities.forEach((act, ai) => {
      types.forEach((type, ti) => {
        const count = countMap.get(act)?.get(type) ?? 0;
        cells.push([ti, ai, count]);
        if (count > maxCount) maxCount = count;
      });
    });

    return { activities, types, cells, maxCount };
  }, [conformance.deviations]);

  // Zero-deviation positive state
  if (activities.length === 0) {
    const pct = (conformance.fitness * 100).toFixed(1);
    return (
      <Card padding="md" className="flex flex-col items-center justify-center gap-3 py-10">
        <CheckCircle2 size={36} className="text-success" aria-hidden />
        <p className="m-0 text-[14px] font-semibold text-fg">No deviations detected</p>
        <p className="m-0 text-[13px] text-fg-muted">
          Fitness {pct}%.{' '}
          {conformance.model_source === 'discovered_from_log'
            ? 'Expected: the model was discovered from this same log.'
            : 'All activities conform to the reference model.'}
        </p>
      </Card>
    );
  }

  const typeLabels = types.map(labelFor);

  const option = {
    ...baseChartOption(c),
    grid: {
      top: 16,
      right: 24,
      bottom: 80,
      left: Math.max(...activities.map((a) => a.length)) * 6 + 16,
    },
    tooltip: {
      ...baseChartOption(c).tooltip,
      trigger: 'item' as const,
      formatter: (params: any) => {
        const [ti, ai, count] = params.data;
        const act = activities[ai] ?? '';
        const type = typeLabels[ti] ?? '';
        return safeHtml`<strong>${act}</strong><br/>${type}<br/>Count: <strong>${count}</strong>`;
      },
    },
    visualMap: {
      min: 0,
      max: maxCount,
      calculable: false,
      orient: 'horizontal' as const,
      left: 'center',
      bottom: 4,
      textStyle: { color: c.textMuted, fontSize: 11 },
      // Deviations are findings, so the high end is the accent.
      inRange: { color: [c.tint, c.accent] },
      text: ['More', 'Fewer'],
    },
    xAxis: {
      type: 'category' as const,
      data: typeLabels,
      axisLine: { lineStyle: { color: c.axis } },
      axisTick: { show: false },
      axisLabel: {
        color: c.textMuted,
        fontSize: 11,
        interval: 0,
      },
      splitArea: { show: false },
    },
    yAxis: {
      type: 'category' as const,
      data: activities,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: {
        color: c.text,
        fontSize: 11,
      },
      splitArea: { show: false },
    },
    series: [
      {
        type: 'heatmap' as const,
        data: cells,
        itemStyle: { borderColor: c.surface, borderWidth: 1 },
        label: {
          show: true,
          formatter: (params: any) =>
            params.data[2] > 0 ? String(params.data[2]) : '',
          color: c.text,
          fontSize: 11,
        },
        emphasis: { itemStyle: { borderColor: c.text, borderWidth: 1 } },
      },
    ],
  };

  return (
    <Card>
      <CardHeader
        title="Where deviations concentrate"
        subtitle={`Deviations per activity and type, top ${plural(activities.length, 'activity', 'activities')} by total deviations.`}
      />
      <CardBody>
        <EChart
          option={option}
          height={Math.max(220, activities.length * 28 + 100)}
          className="w-full"
          ariaLabel="Heatmap of deviation counts by activity and deviation type"
        />
      </CardBody>
    </Card>
  );
}
