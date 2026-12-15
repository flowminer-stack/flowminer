// Config inputs for a widget type, driven by the registry's `fields` list.
// Shared by the add-widget and widget-settings dialogs.

import { useEffect, useState } from 'react';
import type { ReactNode } from 'react';
import clsx from 'clsx';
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
      <label htmlFor={htmlFor} className="mb-1.5 block text-[12px] font-medium text-fg-muted">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-[11px] text-fg-faint">{hint}</p>}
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
  return (
    <div className="segment-group inline-flex" role="radiogroup" aria-label={ariaLabel}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          role="radio"
          aria-checked={value === o.value}
          onClick={() => onChange(o.value)}
          className={clsx('segment-btn', value === o.value && 'segment-btn-active')}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

const LIMITS = [5, 10, 15, 20];
const BIN_COUNTS = [8, 12, 20, 30];
const NODE_COUNTS = [8, 12, 16, 24];

function NumberSelect({
  id,
  value,
  options,
  onChange,
}: {
  id: string;
  value: number;
  options: number[];
  onChange: (v: number) => void;
}) {
  const opts = options.includes(value) ? options : [...options, value].sort((a, b) => a - b);
  return (
    <select id={id} value={value} onChange={(e) => onChange(Number(e.target.value))} className="select">
      {opts.map((n) => (
        <option key={n} value={n}>
          {n}
        </option>
      ))}
    </select>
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
    <Field label={`${label}${suffix ? ` (${suffix})` : ''}`} htmlFor={id}>
      <input
        id={id}
        type="number"
        step="any"
        value={text}
        placeholder={placeholder}
        onChange={(e) => {
          setText(e.target.value);
          const n = parseFloat(e.target.value);
          onChange(e.target.value.trim() === '' || Number.isNaN(n) ? undefined : n * factor);
        }}
        className="input"
      />
    </Field>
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
        <Field label="Metric" htmlFor={`${idPrefix}-metric`} hint={kpiHint}>
          <select
            id={`${idPrefix}-metric`}
            value={String(metric ?? 'total_cases')}
            onChange={(e) => set('metric', e.target.value)}
            className="select"
          >
            {KPI_METRICS.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </Field>
      )}

      {has('trendMetric') && (
        <Field label="Metric" htmlFor={`${idPrefix}-tmetric`}>
          <select
            id={`${idPrefix}-tmetric`}
            value={String(metric === 'throughput' ? 'cases_completed' : metric ?? 'cases_completed')}
            onChange={(e) => set('metric', e.target.value)}
            className="select"
          >
            {TREND_METRICS.map((m) => (
              <option key={m.value} value={m.value}>
                {m.label}
              </option>
            ))}
          </select>
        </Field>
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
        <Field label="SLA (days)" htmlFor={`${idPrefix}-sla`} hint="A case breaches when it runs longer than this.">
          <input
            id={`${idPrefix}-sla`}
            type="number"
            min={0.1}
            step="any"
            value={params.sla_days == null ? 7 : String(params.sla_days)}
            onChange={(e) => {
              const n = parseFloat(e.target.value);
              set('sla_days', Number.isNaN(n) || n <= 0 ? undefined : n);
            }}
            className="input w-32"
          />
        </Field>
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
        <Field label="Order" htmlFor={`${idPrefix}-sort`}>
          <select
            id={`${idPrefix}-sort`}
            value={String(params.sort ?? 'duration_desc')}
            onChange={(e) => set('sort', e.target.value)}
            className="select"
          >
            {CASE_SORTS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </Field>
      )}

      {(has('limit') || has('bins') || has('maxNodes')) && (
        <div className="grid grid-cols-2 gap-3">
          {has('limit') && (
            <Field label="Rows" htmlFor={`${idPrefix}-limit`}>
              <NumberSelect
                id={`${idPrefix}-limit`}
                value={Number(params.limit ?? def.defaultParams.limit ?? 10)}
                options={LIMITS}
                onChange={(v) => set('limit', v)}
              />
            </Field>
          )}
          {has('bins') && (
            <Field label="Bins" htmlFor={`${idPrefix}-bins`}>
              <NumberSelect
                id={`${idPrefix}-bins`}
                value={Number(params.bins ?? 12)}
                options={BIN_COUNTS}
                onChange={(v) => set('bins', v)}
              />
            </Field>
          )}
          {has('maxNodes') && (
            <Field label="Activities shown" htmlFor={`${idPrefix}-nodes`}>
              <NumberSelect
                id={`${idPrefix}-nodes`}
                value={Number(params.max_nodes ?? 12)}
                options={NODE_COUNTS}
                onChange={(v) => onParams({ ...params, max_nodes: v, max_edges: Math.round(v * 1.7) })}
              />
            </Field>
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
          <p className="mt-1 text-[11px] text-fg-faint">
            Either one adds a bar under the value that shows how far it is from the mark.
          </p>
        </div>
      )}

      {has('text') && (
        <Field
          label="Text"
          htmlFor={`${idPrefix}-text`}
          hint="Supports # headings, **bold**, *italic*, - lists, 1. lists and [links](https://example.com)."
        >
          <textarea
            id={`${idPrefix}-text`}
            value={extras.text ?? ''}
            onChange={(e) => onExtras({ ...extras, text: e.target.value })}
            rows={6}
            className="input resize-y font-mono text-[12px]"
            placeholder={'## What this dashboard tracks\nCycle time for **priority** orders.'}
          />
        </Field>
      )}
    </div>
  );
}
