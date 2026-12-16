import { useMemo } from 'react';
import type { EChartsOption } from 'echarts';
import EChart, { safeHtml } from '@/components/common/EChart';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { featureLabel, featureValue } from './featureLabels';
import type { ExplainResponse, FeatureContribution } from '@/types/predictive';
import { formatDuration } from '@/utils/format';

interface ShapWaterfallProps {
  data: ExplainResponse;
}

/** One resolved waterfall step, in plot order (left → right). */
interface Step {
  /** X-axis category label. */
  name: string;
  /** Cumulative value before this bar. */
  start: number;
  /** Cumulative value after this bar. */
  end: number;
  /** Signed delta for contribution steps; total value for endpoints. */
  delta: number;
  /** 'base' | 'pred' anchors, or 'pos'/'neg' contribution direction. */
  kind: 'base' | 'pred' | 'pos' | 'neg';
  /** Backing feature row (for tooltip), endpoints have none. */
  contribution?: FeatureContribution;
}

/**
 * True SHAP waterfall for a single case's risk explanation. Renders the
 * additive decomposition from `base_value` to `predicted_value`:
 *
 *   Base → +/− each top contribution → Other features → Prediction
 *
 * Implemented with the ECharts stacked-bar trick: a transparent placeholder
 * series positions each visible bar at its running cumulative offset. The
 * steps run top to bottom with their names level on the left. Bars use the
 * accent when a feature pushes risk up and the info blue when it pushes risk
 * down. The caller only mounts this when both anchors are present.
 */
export default function ShapWaterfall({ data }: ShapWaterfallProps) {
  const [accent, info, neutral, ink, tick, grid, text, surface, border] = useResolvedColors([
    'rgb(var(--c-accent))',
    'rgb(var(--c-info))',
    'rgb(var(--c-fgf))',
    'rgb(var(--c-fg))',
    'rgb(var(--c-fgm))',
    'rgb(var(--c-divider))',
    'rgb(var(--c-fg2))',
    'rgb(var(--c-s2))',
    'rgb(var(--c-line))',
  ]);
  const isOutcome = (data.kind ?? 'outcome') === 'outcome';

  // Endpoint formatter — probability as a percent for outcome models, a raw
  // duration (seconds) otherwise. Matches the spark-bar fallback's semantics.
  const fmtAnchor = useMemo(
    () => (v: number) =>
      isOutcome ? `${(v * 100).toFixed(1)}%` : formatDuration(v),
    [isOutcome],
  );

  const steps = useMemo<Step[]>(() => {
    const base = data.base_value ?? 0;
    const predicted = data.predicted_value ?? 0;
    const contribs = data.top_contributions ?? [];

    const out: Step[] = [];

    // Base anchor: 0 → base_value.
    out.push({ name: 'Typical case', start: 0, end: base, delta: base, kind: 'base' });

    // Each shown contribution, in order, stacked from the running cumulative.
    let cum = base;
    let shownSum = 0;
    for (const c of contribs) {
      const start = cum;
      const end = cum + c.contribution;
      out.push({
        name: featureLabel(c.feature),
        start,
        end,
        delta: c.contribution,
        kind: c.contribution >= 0 ? 'pos' : 'neg',
        contribution: c,
      });
      cum = end;
      shownSum += c.contribution;
    }

    // Residual: everything the unshown features account for. Only render it
    // when its magnitude is non-trivial relative to the total span.
    const other = predicted - base - shownSum;
    const span = Math.max(Math.abs(predicted - base), Math.abs(base), 1e-9);
    if (Math.abs(other) > span * 0.005) {
      out.push({
        name: 'Other features',
        start: cum,
        end: cum + other,
        delta: other,
        kind: other >= 0 ? 'pos' : 'neg',
      });
    }

    // Prediction anchor: 0 → predicted_value.
    out.push({
      name: 'This case',
      start: 0,
      end: predicted,
      delta: predicted,
      kind: 'pred',
    });

    return out;
  }, [data]);

  const option = useMemo<EChartsOption>(() => {
    const categories = steps.map((s) => s.name);

    // Placeholder = the lower of the two cumulative bounds (transparent).
    const placeholder = steps.map((s) => Math.min(s.start, s.end));
    // Visible bar = the absolute height of the step's delta.
    const values = steps.map((s) => Math.abs(s.end - s.start));

    const colorFor = (kind: Step['kind']) => {
      switch (kind) {
        case 'base':
          return neutral;
        case 'pred':
          return ink;
        case 'pos':
          return accent;
        case 'neg':
          return info;
      }
    };
    const ends = steps.flatMap((s) => (s.kind === 'base' || s.kind === 'pred' ? [s.end] : [s.start, s.end]));
    const spanLo = Math.min(...ends);
    const spanHi = Math.max(...ends);
    const pad = (spanHi - spanLo) * 0.15 || Math.abs(spanHi) * 0.1 || 0.01;
    const lo = Math.max(0, spanLo - pad);
    const hi = isOutcome ? Math.min(1, spanHi + pad) : spanHi + pad;
    const axisFmt = (v: number) => (isOutcome ? `${Math.round(v * 100)}%` : formatDuration(v));

    return {
      animation: false,
      grid: { left: 4, right: 42, top: 8, bottom: 8, containLabel: true },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow', shadowStyle: { color: grid, opacity: 0.5 } },
        backgroundColor: surface,
        borderColor: border,
        borderWidth: 1,
        textStyle: { color: text, fontSize: 12 },
        formatter: (params: unknown) => {
          const arr = params as Array<{ dataIndex: number }>;
          const idx = arr?.[0]?.dataIndex ?? 0;
          const s = steps[idx];
          if (!s) return '';
          if (s.kind === 'base') {
            return safeHtml`<strong>Typical case</strong><br/>Model average: ${fmtAnchor(s.end)}`;
          }
          if (s.kind === 'pred') {
            return safeHtml`<strong>This case</strong><br/>Predicted: ${fmtAnchor(s.end)}`;
          }
          const signed = `${s.delta >= 0 ? '+' : ''}${isOutcome ? `${(s.delta * 100).toFixed(1)} pts` : formatDuration(Math.abs(s.delta))}`;
          const dir = s.delta >= 0 ? 'raises the risk' : 'lowers the risk';
          const featLine = s.contribution
            ? `${featureLabel(s.contribution.feature)}: ${featureValue(s.contribution.feature, s.contribution.value)}`
            : 'Other features';
          return [
            safeHtml`<strong>${featLine}</strong>`,
            safeHtml`<span style="color:${colorFor(s.kind)}">${signed}</span>, ${dir}`,
            safeHtml`Running total: ${fmtAnchor(s.end)}`,
          ].join('<br/>');
        },
      },
      yAxis: {
        type: 'category',
        data: categories,
        inverse: true,
        axisLine: { lineStyle: { color: border } },
        axisTick: { show: false },
        axisLabel: { color: text, fontSize: 11.5, width: 112, overflow: 'truncate' },
      },
      xAxis: {
        type: 'value',
        // base/predicted are non-negative (probability or seconds), so clamp the
        // axis, which avoids negative ticks when a cumulative briefly dips
        // below zero on a large negative contribution.
        // Start near the lowest running total rather than at 0, so the
        // feature steps are wide enough to see in a narrow card.
        min: lo,
        max: hi,
        splitNumber: 2,
        axisLine: { show: false },
        axisTick: { show: false },
        splitLine: { lineStyle: { color: grid } },
        axisLabel: { color: tick, fontSize: 11, formatter: axisFmt, hideOverlap: true },
      },
      series: [
        {
          // Transparent spacer that moves each visible bar to its offset.
          name: 'placeholder',
          type: 'bar',
          stack: 'shap',
          silent: true,
          itemStyle: { color: 'transparent' },
          emphasis: { itemStyle: { color: 'transparent' } },
          data: placeholder,
        },
        {
          name: 'contribution',
          type: 'bar',
          stack: 'shap',
          barMaxWidth: 18,
          data: steps.map((s, i) => ({
            value: values[i],
            itemStyle: { color: colorFor(s.kind), borderRadius: 3 },
          })),
          label: {
            show: true,
            color: tick,
            fontSize: 11,
            position: 'right',
            formatter: (p: { dataIndex: number }) => {
              const s = steps[p.dataIndex];
              if (!s) return '';
              if (s.kind === 'base' || s.kind === 'pred') return fmtAnchor(s.end);
              return isOutcome ? `${s.delta >= 0 ? '+' : '−'}${Math.abs(s.delta * 100).toFixed(1)}` : '';
            },
          },
        },
      ],
    };
  }, [steps, fmtAnchor, isOutcome, accent, info, neutral, ink, tick, grid, text, surface, border]);

  const height = Math.max(200, steps.length * 32 + 40);

  return (
    <div className="flex flex-col gap-2">
      <EChart option={option} height={height} />
      {isOutcome && <p className="m-0 text-[12px] text-fg-muted">Feature numbers are percentage points of breach risk.</p>}
    </div>
  );
}
