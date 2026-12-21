/**
 * StochasticConformancePanel
 *
 * Visualises the EMD-based stochastic conformance result for one event log.
 * Shows:
 *   - Headline scores (EMD distance, stochastic fitness)
 *   - Severity breakdown (minor / moderate / severe variant counts)
 *   - Distribution comparison bar chart (log frequency vs model probability
 *     for the top deviating variants)
 *   - Deviating variants table
 *
 * Data is fetched independently via getStochasticConformance so this panel
 * is self-contained and can be dropped into any page.
 */

import { useEffect, useMemo, useState } from 'react';
import clsx from 'clsx';
import { Activity, AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import HintTooltip from '@/components/common/Tooltip';
import EChart, { safeHtml } from '@/components/common/EChart';
import { baseChartOption, chartAxis, useChartTheme } from '@/components/viz/echartsViz';
import { Card, CardBody, CardHeader, Pill, Table, num, type PillTone } from '@/components/ui';
import { getStochasticConformance } from '@/api/stochasticConformance';
import type { ConformanceModelChoice, ProcessFilter } from '@/types';
import type { StochasticConformanceResult, DeviatingVariant } from '@/types/stochastic';
import { plural } from '@/utils/format';

// ── Helpers ──────────────────────────────────────────────────────────────────

function pct(v: number) {
  return `${(v * 100).toFixed(1)}%`;
}

function severityColor(severity: 'minor' | 'moderate' | 'severe') {
  return {
    minor: 'text-success',
    moderate: 'text-warning',
    severe: 'text-danger',
  }[severity];
}

function severityTone(severity: 'minor' | 'moderate' | 'severe'): PillTone {
  return {
    minor: 'success',
    moderate: 'warning',
    severe: 'accent',
  }[severity] as PillTone;
}

function variantLabel(variant: string[], maxLen = 40): string {
  const joined = variant.join(' → ');
  if (joined.length <= maxLen) return joined;
  if (variant.length <= 2) return joined.slice(0, maxLen - 1) + '…';
  return `${variant[0]} → … (${plural(variant.length, 'step')}) → ${variant[variant.length - 1]}`;
}

function getSeverity(contribution: number): 'minor' | 'moderate' | 'severe' {
  if (contribution < 0.05) return 'minor';
  if (contribution < 0.15) return 'moderate';
  return 'severe';
}

// ── Sub-components ───────────────────────────────────────────────────────────

function ScoreCard({
  label,
  value,
  tooltip,
  colorClass,
}: {
  label: string;
  value: string;
  tooltip: string;
  colorClass: string;
}) {
  return (
    <Card padding="md" className="flex flex-col items-center">
      <HintTooltip text={tooltip}>
        <div className={clsx('text-[26px] font-semibold tabular-nums', colorClass)}>
          {value}
        </div>
      </HintTooltip>
      <div className="mt-1 text-[12px] text-fg-muted">{label}</div>
    </Card>
  );
}

function SeverityCard({
  severity,
  count,
  total,
}: {
  severity: 'minor' | 'moderate' | 'severe';
  count: number;
  total: number;
}) {
  const label = {
    minor: 'Minor',
    moderate: 'Moderate',
    severe: 'Severe',
  }[severity];
  const tooltip = {
    minor: '|Δ| < 5%. A negligible frequency mismatch between log and model.',
    moderate: '5% ≤ |Δ| < 15%. A noticeable deviation in variant frequency.',
    severe: '|Δ| ≥ 15%. A material deviation, where variants behave very differently from the model.',
  }[severity];
  const share = total > 0 ? ((count / total) * 100).toFixed(0) : '0';
  return (
    <Card padding="sm">
      <HintTooltip text={tooltip}>
        <div className="flex items-center justify-between">
          <span className="text-[13px] font-medium text-fg-secondary">{label}</span>
          <span className={clsx('font-mono text-[12px] font-semibold', severityColor(severity))}>
            {share}%
          </span>
        </div>
      </HintTooltip>
      <div className={clsx('mt-2 text-[22px] font-semibold tabular-nums', severityColor(severity))}>
        {count.toLocaleString()}
      </div>
      <div className="mt-1 text-[12px] text-fg-muted">variants</div>
    </Card>
  );
}

// ── Distribution chart ────────────────────────────────────────────────────────

interface ChartDatum {
  label: string;
  log_pct: number;
  model_pct: number;
}

function DistributionChart({ variants }: { variants: DeviatingVariant[] }) {
  const c = useChartTheme();
  // Show top 10 by contribution
  const data: ChartDatum[] = useMemo(
    () =>
      variants.slice(0, 10).map((v) => ({
        label: variantLabel(v.variant, 30),
        log_pct: parseFloat((v.log_frequency * 100).toFixed(2)),
        model_pct: parseFloat((v.model_probability * 100).toFixed(2)),
      })),
    [variants],
  );

  const option = useMemo(() => {
    // Horizontal bars list bottom to top, so reverse to keep rank 1 on top.
    const rows = [...data].reverse();
    return {
      ...baseChartOption(c),
      grid: { top: 8, right: 24, bottom: 36, left: 8, containLabel: true },
      tooltip: {
        ...baseChartOption(c).tooltip,
        trigger: 'axis' as const,
        axisPointer: { type: 'shadow' as const },
        formatter: (params: any) => {
          const list = Array.isArray(params) ? params : [params];
          return [
            safeHtml`<strong>${list[0]?.name}</strong>`,
            safeHtml`${list[0]?.seriesName}: <strong>${list[0]?.value}%</strong>`,
            safeHtml`${list[1]?.seriesName}: <strong>${list[1]?.value}%</strong>`,
          ].join('<br/>');
        },
      },
      legend: { ...baseChartOption(c).legend, bottom: 0 },
      xAxis: {
        type: 'value' as const,
        ...chartAxis(c),
        axisLabel: { ...chartAxis(c).axisLabel, formatter: '{value}%' },
      },
      yAxis: {
        type: 'category' as const,
        data: rows.map((d) => d.label),
        ...chartAxis(c),
        axisLabel: {
          ...chartAxis(c).axisLabel,
          width: 150,
          overflow: 'truncate' as const,
        },
        splitLine: { show: false },
      },
      series: [
        {
          name: 'Log frequency',
          type: 'bar' as const,
          data: rows.map((d) => d.log_pct),
          itemStyle: { color: c.accent, borderRadius: [0, 2, 2, 0] },
        },
        {
          name: 'Model probability',
          type: 'bar' as const,
          data: rows.map((d) => d.model_pct),
          itemStyle: { color: c.textMuted, borderRadius: [0, 2, 2, 0] },
        },
      ],
    };
  }, [c, data]);

  if (data.length === 0) {
    return (
      <p className="text-[12px] text-fg-muted">No variant data to display.</p>
    );
  }

  return (
    <EChart
      option={option}
      height={Math.max(200, data.length * 38 + 40)}
      ariaLabel="Bar chart comparing log frequency with model probability for the top deviating variants"
    />
  );
}

// ── Deviating variant table ───────────────────────────────────────────────────

function DeviatingVariantRow({ v, rank }: { v: DeviatingVariant; rank: number }) {
  const severity = getSeverity(v.contribution);
  return (
    <tr>
      <td className={clsx(num, 'text-fg-muted')}>{rank}</td>
      <td>
        <Pill tone={severityTone(severity)}>{severity}</Pill>
      </td>
      <th scope="row" className="max-w-[240px] font-normal">
        <span title={v.variant.join(' → ')}>
          {variantLabel(v.variant, 50)}
        </span>
        <span className="ml-1 text-fg-muted">({plural(v.variant.length, 'step')})</span>
      </th>
      <td className={num}>{pct(v.log_frequency)}</td>
      <td className={num}>{pct(v.model_probability)}</td>
      <td className={clsx(num, 'font-semibold', severityColor(severity))}>
        {pct(v.contribution)}
      </td>
    </tr>
  );
}

function DeviatingVariantsTable({ variants }: { variants: DeviatingVariant[] }) {
  if (variants.length === 0) {
    return (
      <div className="flex items-center gap-2 px-5 py-4 text-[13px] text-fg-muted">
        <CheckCircle2 size={14} className="text-success" />
        No significantly deviating variants found.
      </div>
    );
  }
  return (
    <Table minWidth={620} pinFirst={false}>
      <thead>
        <tr>
          <th>#</th>
          <th>Severity</th>
          <th>Variant</th>
          <th className="text-right">Log freq.</th>
          <th className="text-right">Model prob.</th>
          <th className="text-right">|Δ|</th>
        </tr>
      </thead>
      <tbody>
        {variants.map((v, i) => (
          <DeviatingVariantRow key={i} v={v} rank={i + 1} />
        ))}
      </tbody>
    </Table>
  );
}

// ── Main panel ────────────────────────────────────────────────────────────────

export default function StochasticConformancePanel({
  eventLogId,
  model = 'auto',
  filters,
}: {
  eventLogId: string;
  /** Same model choice as the rest of the conformance page. */
  model?: ConformanceModelChoice;
  filters?: ProcessFilter;
}) {
  const [data, setData] = useState<StochasticConformanceResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!eventLogId) return;
    setLoading(true);
    setError(null);
    getStochasticConformance(eventLogId, { model, filters })
      .then(setData)
      .catch((e) => {
        setError(
          e instanceof Error
            ? e.message
            : 'Failed to load stochastic conformance data.',
        );
      })
      .finally(() => setLoading(false));
  }, [eventLogId, model, filters]);

  if (loading) {
    return (
      <LoadingSpinner
        size="md"
        text="Computing stochastic conformance (EMD)…"
      />
    );
  }

  if (error) {
    return (
      <ErrorState
        message={error}
        onRetry={() => {
          setError(null);
          setLoading(true);
          getStochasticConformance(eventLogId, { model, filters })
            .then(setData)
            .catch((e) =>
              setError(e instanceof Error ? e.message : 'Failed to reload.'),
            )
            .finally(() => setLoading(false));
        }}
      />
    );
  }

  if (!data) return null;

  const totalVariants =
    data.severity_breakdown.minor +
    data.severity_breakdown.moderate +
    data.severity_breakdown.severe;

  return (
    <div className="space-y-6">
      {/* Section header */}
      <div className="flex items-center gap-2">
        <Activity size={18} className="text-fg-muted" aria-hidden />
        <div>
          <h2 className="text-[16px] font-semibold text-fg">
            Path frequencies against the model
          </h2>
          <p className="text-[12px] text-fg-muted">
            Measures how closely the log's variant frequency distribution
            matches the model. A 0.1% deviation reads differently from a 30%
            deviation.{data.model ? ` Compared with ${data.model}.` : ''}{' '}
            <HintTooltip
              text="Earth Mover's Distance between the log's variant distribution and 1,000 traces sampled from the model. Moving probability from one trace to another costs their edit distance over activities, divided by the longer trace's length. 0 means the same distribution, 1 means nothing in common. Ref: Leemans, Syring and van der Aalst, BPM Forum 2019."
            >
              <span className="inline-flex cursor-help items-center gap-0.5 text-fg-faint">
                <Info size={11} /> Reference
              </span>
            </HintTooltip>
          </p>
        </div>
      </div>

      {/* Score cards */}
      <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
        <ScoreCard
          label="EMD distance"
          value={data.emd_distance.toFixed(4)}
          tooltip="Earth Mover's Distance in [0, 1]. 0 = perfect distributional fit between log and model. Lower is better."
          colorClass={data.emd_distance < 0.1 ? 'text-success' : data.emd_distance < 0.3 ? 'text-warning' : 'text-danger'}
        />
        <ScoreCard
          label="Stochastic fitness"
          value={pct(data.stochastic_fitness)}
          tooltip="1 − EMD distance. Frequency-weighted fitness: how much of the log's variant mass the model explains. Higher is better."
          colorClass={data.stochastic_fitness > 0.9 ? 'text-success' : data.stochastic_fitness > 0.7 ? 'text-warning' : 'text-danger'}
        />
        <ScoreCard
          label="Log variants"
          value={data.log_variants_count.toLocaleString()}
          tooltip="Total distinct trace variants (unique ordered activity sequences) observed in the event log."
          colorClass="text-fg"
        />
        <ScoreCard
          label="Model traces sampled"
          value={data.model_traces_sampled.toLocaleString()}
          tooltip="Number of traces sampled from the process model during stochastic playout to estimate the model distribution."
          colorClass="text-fg"
        />
      </div>

      {/* Severity breakdown */}
      <div>
        <h3 className="mb-3 text-[13px] font-medium text-fg-secondary">
          Variant severity breakdown
          <HintTooltip text="All variants, including the ones that deviate least, are bucketed by how far their log frequency deviates from the model probability.">
            <AlertTriangle size={13} className="ml-1 inline text-fg-faint" />
          </HintTooltip>
        </h3>
        <div className="grid grid-cols-3 gap-3">
          <SeverityCard severity="minor" count={data.severity_breakdown.minor} total={totalVariants} />
          <SeverityCard severity="moderate" count={data.severity_breakdown.moderate} total={totalVariants} />
          <SeverityCard severity="severe" count={data.severity_breakdown.severe} total={totalVariants} />
        </div>
      </div>

      {/* Distribution comparison chart */}
      <Card>
        <CardHeader
          title="Distribution comparison"
          subtitle="Log frequency against model probability for the variants with the highest absolute deviation (|Δ|). Bars that differ strongly show where the model and the log disagree most."
        />
        <CardBody>
          <DistributionChart variants={data.top_deviating_variants} />
        </CardBody>
      </Card>

      {/* Deviating variants table */}
      <Card>
        <CardHeader title="Top deviating variants" />
        <DeviatingVariantsTable variants={data.top_deviating_variants} />
      </Card>
    </div>
  );
}
