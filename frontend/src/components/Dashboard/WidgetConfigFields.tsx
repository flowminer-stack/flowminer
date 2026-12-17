// Config inputs for a widget type, driven by the registry's `fields` list.
// Shared by the add-widget and widget-settings dialogs.

import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import { Input, Select, SegmentedControl, Textarea } from '@/components/ui';
import {
  BUCKETS,
  CASE_SORTS,
  KPI_METRICS,
  TREND_METRICS,
  kpiMetricUnit,
} from './registry';
import type { WidgetExtras, WidgetParams, WidgetTypeDef } from './registry';

export function Field({
  label,
  hint,
  htmlFor,
  children,
}: {
  label: string;
  hint?: ReactNode;
  htmlFor?: string;
  children: ReactNode;
}) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1.5 block text-[13px] font-medium text-fg-secondary">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1.5 text-[12px] text-fg-muted">{hint}</p>}
    </div>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: T;
  options: ReadonlyArray<{ value: T; label: string }>;
  onChange: (v: T) => void;
  ariaLabel: string;
}) {
  return <SegmentedControl label={ariaLabel} value={value} options={[...options]} onChange={onChange} />;
}

const LIMITS = [5, 10, 15, 20];
const BIN_COUNTS = [8, 12, 20, 30];
const NODE_COUNTS = [8, 12, 16, 24];

function NumberSelect({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: number;
  options: number[];
  onChange: (v: number) => void;
}) {
  const opts = options.includes(value) ? options : [...options, value].sort((a, b) => a - b);
  return (
    <Select
      label={label}
      value={String(value)}
      onChange={(e) => onChange(Number(e.target.value))}
      options={opts.map((n) => ({ value: String(n), label: String(n) }))}
    />
  );
}

/** Display scale for benchmark inputs: hours for durations, percent for rates. */
function benchmarkScale(metric: unknown): { factor: number; suffix: string } {
  const unit = kpiMetricUnit(metric);
  if (unit === 'seconds') return { factor: 3600, suffix: 'hours' };
  if (unit === 'ratio') return { factor: 0.01, suffix: '%' };
  return { factor: 1, suffix: '' };
}

function BenchmarkInput({
  id,
  label,
  value,
  metric,
  onChange,
  placeholder,
}: {
  id: string;
  label: string;
  value: number | undefined;
  metric: unknown;
  onChange: (v: number | undefined) => void;
  placeholder: string;
}) {
  const { factor, suffix } = benchmarkScale(metric);
  const toText = (v: number | undefined) => (v == null ? '' : String(+(v / factor).toFixed(4)));
  const [text, setText] = useState(toText(value));
  // Re-sync when the metric (and so the unit) changes.
  useEffect(() => {
    setText(toText(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [factor]);
  return (
    <Input
      id={id}
      label={`${label}${suffix ? ` (${suffix})` : ''}`}
      type="number"
      step="any"
      value={text}
      placeholder={placeholder}
      onChange={(e) => {
        setText(e.target.value);
        const n = parseFloat(e.target.value);
        onChange(e.target.value.trim() === '' || Number.isNaN(n) ? undefined : n * factor);
      }}
    />
  );
}

export default function WidgetConfigFields({
  def,
  params,
  onParams,
  extras,
  onExtras,
  idPrefix = 'wcf',
}: {
  def: WidgetTypeDef;
  params: WidgetParams;
  onParams: (p: WidgetParams) => void;
  extras: WidgetExtras;
  onExtras: (e: WidgetExtras) => void;
  idPrefix?: string;
}) {
  const set = (k: string, v: unknown) => onParams({ ...params, [k]: v });
  const has = (f: WidgetTypeDef['fields'][number]) => def.fields.includes(f);
  const metric = params.metric;
  const showSla = has('slaDays') && metric === 'sla_breach_rate';
  const kpiHint = KPI_METRICS.find((m) => m.value === metric)?.hint;

  if (def.fields.length === 0) return null;

  return (
    <div className="space-y-4">
      {has('kpiMetric') && (
        <Select
          id={`${idPrefix}-metric`}
          label="Metric"
          help={kpiHint}
          value={String(metric ?? 'total_cases')}
          onChange={(e) => set('metric', e.target.value)}
          options={KPI_METRICS.map((m) => ({ value: m.value, label: m.label }))}
        />
      )}

      {has('trendMetric') && (
        <Select
          id={`${idPrefix}-tmetric`}
          label="Metric"
          value={String(metric === 'throughput' ? 'cases_completed' : metric ?? 'cases_completed')}
          onChange={(e) => set('metric', e.target.value)}
          options={TREND_METRICS.map((m) => ({ value: m.value, label: m.label }))}
        />
      )}

      {has('bucket') && (
        <Field label="Time bucket" hint="Automatic picks days, weeks or months from the time span of the data.">
          <Segmented
            ariaLabel="Time bucket"
            value={String(params.bucket ?? 'auto') as (typeof BUCKETS)[number]['value']}
            options={BUCKETS}
            onChange={(v) => set('bucket', v)}
          />
        </Field>
      )}

      {showSla && (
        <Input
          id={`${idPrefix}-sla`}
          label="SLA (days)"
          help="A case breaches when it runs longer than this."
          type="number"
          min={0.1}
          step="any"
          value={params.sla_days == null ? 7 : String(params.sla_days)}
          onChange={(e) => {
            const n = parseFloat(e.target.value);
            set('sla_days', Number.isNaN(n) || n <= 0 ? undefined : n);
          }}
          className="w-32"
        />
      )}

      {has('activityBy') && (
        <Field label="Count">
          <Segmented
            ariaLabel="Count activities by"
            value={params.by === 'cases' ? 'cases' : 'events'}
            options={[
              { value: 'events', label: 'Events' },
              { value: 'cases', label: 'Cases' },
            ]}
            onChange={(v) => set('by', v)}
          />
        </Field>
      )}

      {has('caseSort') && (
        <Select
          id={`${idPrefix}-sort`}
          label="Order"
          value={String(params.sort ?? 'duration_desc')}
          onChange={(e) => set('sort', e.target.value)}
          options={CASE_SORTS.map((o) => ({ value: o.value, label: o.label }))}
        />
      )}

      {(has('limit') || has('bins') || has('maxNodes')) && (
        <div className="grid grid-cols-2 gap-3">
          {has('limit') && (
            <NumberSelect
              label="Rows"
              value={Number(params.limit ?? def.defaultParams.limit ?? 10)}
              options={LIMITS}
              onChange={(v) => set('limit', v)}
            />
          )}
          {has('bins') && (
            <NumberSelect
              label="Bins"
              value={Number(params.bins ?? 12)}
              options={BIN_COUNTS}
              onChange={(v) => set('bins', v)}
            />
          )}
          {has('maxNodes') && (
            <NumberSelect
              label="Activities shown"
              value={Number(params.max_nodes ?? 12)}
              options={NODE_COUNTS}
              onChange={(v) => onParams({ ...params, max_nodes: v, max_edges: Math.round(v * 1.7) })}
            />
          )}
        </div>
      )}

      {has('benchmark') && (
        <div>
          <div className="grid grid-cols-2 gap-3">
            <BenchmarkInput
              id={`${idPrefix}-target`}
              label="Target"
              value={extras.target}
              metric={metric}
              placeholder="Optional"
              onChange={(v) => onExtras({ ...extras, target: v })}
            />
            <BenchmarkInput
              id={`${idPrefix}-bic`}
              label="Best in class"
              value={extras.bestInClass}
              metric={metric}
              placeholder="Optional"
              onChange={(v) => onExtras({ ...extras, bestInClass: v })}
            />
          </div>
          <p className="mt-1.5 text-[12px] text-fg-muted">
            Either one adds a bar under the value that shows how far it is from the mark.
          </p>
        </div>
      )}

      {has('text') && (
        <Textarea
          id={`${idPrefix}-text`}
          label="Text"
          help="Supports # headings, **bold**, *italic*, - lists, 1. lists and [links](https://example.com)."
          value={extras.text ?? ''}
          onChange={(e) => onExtras({ ...extras, text: e.target.value })}
          rows={6}
          controlClassName="resize-y font-mono text-[12px]"
          placeholder={'## What this dashboard tracks\nCycle time for **priority** orders.'}
        />
      )}
    </div>
  );
}
