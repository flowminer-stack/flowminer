/**
 * CostOfQualityCard
 *
 * Fetches POST /scorecards/cost-of-quality/{event_log_id} and renders the
 * dollar cost of quality issues — a headline total plus a per-line breakdown
 * (Rework / Bottleneck queues / Escalations). Includes an inline "Adjust
 * assumptions" editor so the user can re-cost with their own rates.
 *
 * Self-contained: takes only `eventLogId`. Drop it into a project/process
 * overview surface.
 */

import { useCallback, useEffect, useState } from 'react';
import { DollarSign, Loader2, RefreshCw, SlidersHorizontal } from 'lucide-react';
import { Button, Card, Input } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import { costOfQuality } from '@/api/scorecards';
import type { CostInputs, CostOfQualityResult } from '@/types/scorecards';

interface Props {
  eventLogId: string;
}

const usd = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
});

const DEFAULT_INPUTS: CostInputs = {
  fte_cost_per_hour: 50,
  cost_per_rework_case: 25,
  cost_per_escalation: 100,
};

const INPUT_FIELDS: { key: keyof CostInputs; label: string }[] = [
  { key: 'fte_cost_per_hour', label: 'FTE cost per hour ($)' },
  { key: 'cost_per_rework_case', label: 'Cost per rework case ($)' },
  { key: 'cost_per_escalation', label: 'Cost per escalation ($)' },
];

function errMessage(e: unknown): string {
  const ax = e as { response?: { data?: { detail?: string } }; message?: string };
  return ax?.response?.data?.detail || ax?.message || 'Failed to load cost of quality.';
}

export default function CostOfQualityCard({ eventLogId }: Props) {
  const [data, setData] = useState<CostOfQualityResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [inputs, setInputs] = useState<CostInputs>(DEFAULT_INPUTS);

  const load = useCallback(
    (body?: Partial<CostInputs>) => {
      if (!eventLogId) return;
      setLoading(true);
      setError(null);
      costOfQuality(eventLogId, body)
        .then((r) => {
          setData(r);
          setInputs(r.inputs);
        })
        .catch((e) => {
          setError(errMessage(e));
          setData(null);
        })
        .finally(() => setLoading(false));
    },
    [eventLogId],
  );

  useEffect(() => {
    load();
  }, [load]);

  if (loading && !data) {
    return (
      <Card padding="md" className="flex min-h-[200px] items-center justify-center">
        <LoadingSpinner size="md" text="Costing quality issues…" />
      </Card>
    );
  }

  if (error && !data) {
    return <ErrorState message={error} onRetry={() => load()} />;
  }

  if (!data) return null;

  return (
    <Card padding="md">
      {/* Header */}
      <div className="flex items-start justify-between">
        <div className="flex items-center gap-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-tint text-fg-secondary">
            <DollarSign size={17} aria-hidden />
          </div>
          <div>
            <h3 className="m-0 text-[16px] font-semibold text-fg">Cost of quality</h3>
            <p className="m-0 text-[12px] text-fg-muted">
              Annualised dollar impact of rework, bottlenecks and escalations.
            </p>
          </div>
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setEditing((v) => !v)}
          aria-expanded={editing}
          icon={<SlidersHorizontal size={13} />}
        >
          {editing ? 'Hide' : 'Adjust'}
        </Button>
      </div>

      {/* Total */}
      <div className="mt-4">
        <div className="text-[34px] font-semibold leading-none tracking-[-0.02em] tabular-nums text-fg">
          {usd.format(data.total)}
        </div>
        <div className="mt-1 text-[12px] text-fg-muted">total cost of quality</div>
      </div>

      {/* Assumptions editor */}
      {editing && (
        <div className="mt-4 rounded-xl border border-line bg-surface-1 p-3">
          <div className="grid grid-cols-[repeat(auto-fit,minmax(150px,1fr))] gap-2.5">
            {INPUT_FIELDS.map((f) => (
              <Input
                key={f.key}
                label={f.label}
                size="sm"
                type="number"
                min={0}
                step="any"
                value={inputs[f.key]}
                onChange={(e) =>
                  setInputs((prev) => ({
                    ...prev,
                    [f.key]: Number(e.target.value),
                  }))
                }
                controlClassName="font-mono"
              />
            ))}
          </div>
          <div className="mt-3 flex items-center gap-2">
            <Button
              size="sm"
              onClick={() => load(inputs)}
              disabled={loading}
              icon={loading ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}
            >
              Recompute
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setInputs(DEFAULT_INPUTS);
                load(DEFAULT_INPUTS);
              }}
              disabled={loading}
            >
              Reset
            </Button>
          </div>
        </div>
      )}

      {/* Line items */}
      <div className="mt-4 space-y-2">
        {data.line_items.map((li) => {
          const share = data.total > 0 ? (li.value / data.total) * 100 : 0;
          return (
            <div key={li.label}>
              <div className="flex items-baseline justify-between">
                <span className="text-[13px] font-medium text-fg">{li.label}</span>
                <span className="font-mono text-[13px] text-fg">
                  {usd.format(li.value)}
                </span>
              </div>
              <div className="mt-1 flex items-center gap-2">
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-tint">
                  <div
                    className="h-full rounded-full bg-accent"
                    style={{ width: `${Math.min(100, Math.max(0, share))}%` }}
                  />
                </div>
                <span className="w-28 shrink-0 text-right text-[12px] text-fg-muted">
                  {li.detail}
                </span>
              </div>
            </div>
          );
        })}
      </div>

      {error && (
        <p className="m-0 mt-3 text-[12px] text-danger" role="alert">
          {error}
        </p>
      )}
    </Card>
  );
}
