import { Fragment, useCallback, useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import {
  ShieldAlert,
  Clock,
  AlertTriangle,
  Activity,
  ChevronRight,
  RefreshCw,
  Brain,
} from 'lucide-react';
import FeatureGuide from '@/components/common/FeatureGuide';
import clsx from 'clsx';
import PageHeader from '@/components/common/PageHeader';
import EmptyState from '@/components/common/EmptyState';
import ErrorState from '@/components/common/ErrorState';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import HintTooltip from '@/components/common/Tooltip';
import RiskExplanationCard from '@/components/Predictive/RiskExplanationCard';
import InsightBanner from '@/components/common/InsightBanner';
import { predictive } from '@/api/predictive';
import type {
  CasesAtRiskResponse,
  ModelHealthResponse,
  ModelHealthEntry,
} from '@/types/predictive';
import { useEventLogData } from '@/hooks/useProcessMining';
import { formatDuration, formatRelativeTime } from '@/utils/format';

const DEFAULT_SLA_HOURS = 72;
const DEFAULT_RISK_THRESHOLD = 0.7;

// ─── Helpers ─────────────────────────────────────────────────────────────────

function riskTone(p: number): { bar: string; text: string } {
  if (p >= 0.8) return { bar: 'bg-danger', text: 'text-danger' };
  if (p >= 0.5) return { bar: 'bg-warning', text: 'text-warning' };
  return { bar: 'bg-success', text: 'text-success' };
}

function metricLabel(kind: string, metrics: ModelHealthEntry['metrics']): string {
  // The API sends validation_auc / validation_mae_seconds / validation_accuracy
  // (plus short aliases). Reading only `auc` and `mae` showed "no AUC" on
  // every trained model (A-320).
  const auc = metrics.validation_auc ?? metrics.auc;
  const mae = metrics.validation_mae_seconds ?? metrics.mae;
  const acc = metrics.validation_accuracy ?? metrics.accuracy;
  if (auc !== undefined) return `AUC ${auc.toFixed(2)}`;
  if (mae !== undefined) return `typically off by ${formatDuration(mae)}`;
  if (acc !== undefined) return `right ${(acc * 100).toFixed(0)}% of the time`;
  if (metrics.rmse !== undefined) return `RMSE ${formatDuration(metrics.rmse)}`;
  return kind.includes('time') || kind.includes('remaining') ? 'no error measured' : 'no AUC measured';
}

function metricHint(kind: string): string {
  if (kind.startsWith('outcome')) {
    return 'AUC: how well the model ranks breaching cases above the rest, measured on cases it never saw. 0.5 is a coin flip, 1.0 is perfect.';
  }
  if (kind.includes('remaining')) {
    return 'Mean absolute error of the predicted time left, measured on cases the model never saw.';
  }
  return 'Share of next steps predicted right, measured on cases the model never saw.';
}

/** A person-readable name for a stored model kind ("outcome__sla259200"). */
function modelName(kind: string): string {
  if (kind === 'remaining_time') return 'Remaining time';
  if (kind === 'next_activity') return 'Next activity';
  if (kind === 'outcome__median') return 'Slower than the median case';
  const sla = /^outcome__sla([0-9.e+]+)$/.exec(kind);
  if (sla) return `Breaches ${formatDuration(parseFloat(sla[1]))} SLA`;
  if (kind === 'outcome') return 'SLA breach';
  return kind.replace(/_/g, ' ');
}

function formatWhen(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

// ─── Model-health strip ──────────────────────────────────────────────────────

function ModelHealthStrip({ health }: { health: ModelHealthResponse | null }) {
  if (!health || health.models.length === 0) return null;
  return (
    <div className="mt-6 flex flex-wrap gap-2">
      {health.models.map((m) => (
        <div
          key={m.kind}
          className={clsx(
            'flex items-center gap-2.5 rounded-lg border px-3 py-2 text-[11px]',
            m.trained
              ? 'border-line bg-surface-2'
              : 'border-dashed border-line bg-tint',
          )}
        >
          <Brain
            size={14}
            className={m.trained ? 'text-accent' : 'text-fg-faint'}
          />
          <div>
            <div className="flex items-center gap-2">
              <span className="font-medium text-fg-secondary">
                {modelName(m.kind)}
              </span>
              <span
                className={clsx(
                  'rounded-full px-1.5 py-0.5 text-[9px] font-medium',
                  m.trained
                    ? 'bg-success/10 text-success'
                    : 'bg-warning/10 text-warning',
                )}
              >
                {m.trained ? 'trained' : 'not trained'}
              </span>
            </div>
            <div className="mt-0.5 flex items-center gap-2 text-fg-faint">
              {m.trained && (
                <HintTooltip text={metricHint(m.kind)}>
                  <span className="tabular-nums">{metricLabel(m.kind, m.metrics)}</span>
                </HintTooltip>
              )}
              {m.n_cases != null && (
                <span className="tabular-nums">{m.n_cases.toLocaleString()} cases</span>
              )}
              {m.trained_at && (
                <span>{formatRelativeTime(m.trained_at)}</span>
              )}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

// ─── Page ────────────────────────────────────────────────────────────────────

export default function CasesAtRiskPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const { eventLog } = useEventLogData(eventLogId);

  // Controls (committed values drive the query; inputs are debounced via form).
  const [slaHours, setSlaHours] = useState<number>(DEFAULT_SLA_HOURS);
  const [riskThreshold, setRiskThreshold] = useState<number>(DEFAULT_RISK_THRESHOLD);
  const [slaInput, setSlaInput] = useState<string>(String(DEFAULT_SLA_HOURS));
  // Empty = let the server choose the cutoff (and tell us which it chose).
  const [asOf, setAsOf] = useState<string>('');

  const [data, setData] = useState<CasesAtRiskResponse | null>(null);
  const [health, setHealth] = useState<ModelHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedCase, setSelectedCase] = useState<string | null>(null);

  const fetchData = useCallback(async () => {
    if (!eventLogId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await predictive.getCasesAtRisk(eventLogId, {
        slaHours,
        riskThreshold,
        asOf: asOf ? new Date(asOf).toISOString() : undefined,
      });
      setData(res);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to load cases at risk',
      );
    } finally {
      setLoading(false);
    }
  }, [eventLogId, slaHours, riskThreshold, asOf]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  // Model health is independent of the SLA controls — fetch once per log.
  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    predictive
      .getModelHealth(eventLogId)
      .then((h) => {
        if (!cancelled) setHealth(h);
      })
      .catch(() => {
        if (!cancelled) setHealth(null);
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId]);

  const applySla = () => {
    const parsed = parseFloat(slaInput);
    if (!Number.isNaN(parsed) && parsed > 0) setSlaHours(parsed);
    else setSlaInput(String(slaHours));
  };

  // Server sorts by breach_probability desc; re-sort defensively.
  const cases = [...(data?.cases_at_risk ?? [])].sort(
    (a, b) => b.breach_probability - a.breach_probability,
  );
  const overSlaCount = cases.filter((c) => c.predicted_finish_over_sla).length;
  const slaSeconds = data?.sla_seconds;
  // A cutoff before the log's last event means the log is history and the
  // "open" cases are the ones running at that past moment (U-034).
  const historical =
    !!data?.as_of && !!data?.log_end && new Date(data.as_of).getTime() < new Date(data.log_end).getTime();

  return (
    <div>
      <PageHeader
        title="Cases at Risk"
        icon={ShieldAlert}
        backTo={-1}
        description="Cases open at a cutoff, ranked by their predicted chance of breaching the SLA. Click a row to see why the model flagged it, and what is likely to happen next."
        subtitle={`${eventLog?.name ?? 'Event Log'} — SLA-breach prediction`}
        actions={
          <button
            onClick={fetchData}
            className="btn-secondary text-[12px]"
            disabled={loading}
          >
            <RefreshCw size={12} className={loading ? 'animate-spin' : undefined} />
            Refresh
          </button>
        }
      />

      <FeatureGuide
        storageKey="cases-at-risk"
        icon={ShieldAlert}
        title="Predicting SLA breaches before they happen"
        lead="A model trained on the log's cases scores each case that is open at the cutoff, using every event it had by then, for its chance of breaching the SLA. Each case is scored by a model that never saw it. Expand a case to see the factors driving its score."
        steps={[
          { label: 'Sort by risk', detail: 'the highest breach-probability cases sit at the top' },
          { label: 'Open the explanation', detail: 'the SHAP waterfall shows what pushes each case\'s risk up or down' },
          { label: 'Act early', detail: 'escalate or reassign the cases most likely to breach' },
        ]}
      />

      {/* Smart-narrative: the headline risk, in one sentence, above the table. */}
      {data && data.count > 0 && (() => {
        const counts = new Map<string, number>();
        for (const c of data.cases_at_risk) {
          counts.set(c.last_activity, (counts.get(c.last_activity) ?? 0) + 1);
        }
        let topAct = '';
        let topN = 0;
        counts.forEach((n, a) => {
          if (n > topN) {
            topN = n;
            topAct = a;
          }
        });
        return (
          <InsightBanner icon={ShieldAlert} tone="danger">
            <strong className="text-fg">{data.count.toLocaleString()}</strong>
            {data.open_cases ? ` of ${data.open_cases.toLocaleString()}` : ''} case
            {data.count === 1 && !data.open_cases ? '' : 's'} open on{' '}
            <strong className="text-fg">{formatWhen(data.as_of)}</strong>{' '}
            {data.count === 1 ? 'is' : 'are'} predicted to breach the{' '}
            <strong className="text-fg">{slaHours}h</strong> SLA
            {topAct ? (
              <>
                {' '}— most are currently stuck at <strong className="text-fg">“{topAct}”</strong>
              </>
            ) : null}
            . The list is sorted by breach probability — act on the top cases first.
          </InsightBanner>
        );
      })()}

      {/* The cutoff, said out loud: on a historical log it is a past moment. */}
      {data?.as_of && (
        <div className="mt-6 rounded-lg border border-line bg-surface-2 px-4 py-3 text-[12px] text-fg-secondary">
          Scored as of <strong className="text-fg">{formatWhen(data.as_of)}</strong>
          {data.as_of_source === 'default' ? ' (chosen automatically)' : ''}:{' '}
          {(data.open_cases ?? 0).toLocaleString()} case{data.open_cases === 1 ? ' was' : 's were'} open then.
          {historical && (
            <span className="text-fg-muted">
              {' '}This log runs to {formatWhen(data.log_end)}, so the cutoff is a point in its past. The
              cases counted as open are the ones still running at that moment; pick another cutoff below.
            </span>
          )}
        </div>
      )}

      {/* Controls */}
      <div className="card mt-6 flex flex-wrap items-end gap-5 p-4">
        <div>
          <label className="mb-1 block text-[11px] font-medium text-fg-muted">
            <HintTooltip text="Cases whose elapsed (and predicted remaining) time exceeds this many hours are considered at risk of an SLA breach.">
              SLA target (hours)
            </HintTooltip>
          </label>
          <div className="flex items-center gap-2">
            <input
              type="number"
              min={1}
              step={1}
              aria-label="Service level target in hours"
              value={slaInput}
              onChange={(e) => setSlaInput(e.target.value)}
              onBlur={applySla}
              onKeyDown={(e) => {
                if (e.key === 'Enter') applySla();
              }}
              className="input w-28 py-1.5 text-[12px]"
            />
            <button onClick={applySla} className="btn-secondary text-[12px]">
              Apply
            </button>
          </div>
        </div>

        <div className="min-w-[220px]">
          <label className="mb-1 block text-[11px] font-medium text-fg-muted">
            <HintTooltip text="Only cases whose predicted breach probability is at or above this threshold are listed.">
              Risk threshold
            </HintTooltip>
            <span className="ml-2 font-mono tabular-nums text-fg-secondary">
              {(riskThreshold * 100).toFixed(0)}%
            </span>
          </label>
          <input
            type="range"
            aria-label="Risk threshold"
            min={0}
            max={0.95}
            step={0.05}
            value={riskThreshold}
            onChange={(e) => setRiskThreshold(parseFloat(e.target.value))}
            className="w-full accent-accent"
          />
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-medium text-fg-muted">
            <HintTooltip text="The moment treated as 'now'. Cases that had started but not finished by then are scored on the events they had. Leave empty for the automatic cutoff.">
              Cutoff (as of)
            </HintTooltip>
          </label>
          <div className="flex items-center gap-2">
            <input
              type="datetime-local"
              aria-label="Cutoff (as of)"
              value={asOf}
              onChange={(e) => setAsOf(e.target.value)}
              className="input py-1.5 text-[12px]"
            />
            {asOf && (
              <button onClick={() => setAsOf('')} className="btn-secondary text-[12px]">
                Automatic
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Model health */}
      <ModelHealthStrip health={health} />

      {/* Summary cards */}
      {!loading && !error && data && (
        <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="card p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-md bg-danger/10 p-2">
                <ShieldAlert size={18} className="text-danger" />
              </div>
              <div>
                <p className="text-xl font-bold tabular-nums text-fg">{data.count}</p>
                <p className="text-[12px] text-fg-muted">Cases at risk</p>
              </div>
            </div>
          </div>
          <div className="card p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-md bg-warning/10 p-2">
                <AlertTriangle size={18} className="text-warning" />
              </div>
              <div>
                <p className="text-xl font-bold tabular-nums text-fg">{overSlaCount}</p>
                <p className="text-[12px] text-fg-muted">Predicted over SLA</p>
              </div>
            </div>
          </div>
          <div className="card p-4">
            <div className="flex items-center gap-3">
              <div className="rounded-md bg-accent/10 p-2">
                <Clock size={18} className="text-accent" />
              </div>
              <div>
                <p className="text-xl font-bold tabular-nums text-fg">
                  {slaSeconds !== undefined ? formatDuration(slaSeconds) : '—'}
                </p>
                <p className="text-[12px] text-fg-muted">SLA target</p>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* States */}
      {loading && (
        <div className="mt-10">
          <LoadingSpinner size="lg" text="Scoring open cases…" fullPage />
        </div>
      )}

      {!loading && error && (
        <div className="mt-6">
          <ErrorState message={error} onRetry={fetchData} />
        </div>
      )}

      {!loading && !error && data && cases.length === 0 && (
        <EmptyState
          className="mt-10"
          icon={ShieldAlert}
          title="No cases at risk"
          description={
            data.reason
              ? `Nothing was scored: ${data.reason}.`
              : 'No case open at the cutoff reaches the risk threshold for this SLA target. Lower the threshold, shorten the SLA or move the cutoff to widen the net.'
          }
        />
      )}

      {/* Table */}
      {!loading && !error && cases.length > 0 && (
        <div className="mt-6 overflow-hidden rounded-lg border border-line bg-surface-2">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line bg-surface-3">
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                  Case
                </th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                  Last activity
                </th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                  <HintTooltip text="Time from the case's first event to the cutoff.">
                    Elapsed
                  </HintTooltip>
                </th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                  <HintTooltip text="Model-estimated probability that this case breaches the SLA.">
                    P(breach)
                  </HintTooltip>
                </th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                  <HintTooltip text="Predicted time left after the cutoff until the case completes.">
                    Predicted remaining
                  </HintTooltip>
                </th>
                <th className="px-4 py-3 text-left text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                  Likely next
                </th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody>
              {cases.map((c) => {
                const tone = riskTone(c.breach_probability);
                const isOpen = selectedCase === c.case_id;
                return (
                  <Fragment key={c.case_id}>
                    <tr
                      onClick={() =>
                        setSelectedCase(isOpen ? null : c.case_id)
                      }
                      className={clsx(
                        'cursor-pointer border-b border-line/40 transition-colors last:border-0 hover:bg-surface-3',
                        isOpen && 'bg-surface-3',
                      )}
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[12px] font-medium text-fg-secondary">
                            {c.case_id}
                          </span>
                          {c.predicted_finish_over_sla && (
                            <HintTooltip text="Predicted to finish after the SLA target.">
                              <span className="rounded-full bg-danger/10 px-1.5 py-0.5 text-[9px] font-medium text-danger">
                                over SLA
                              </span>
                            </HintTooltip>
                          )}
                        </div>
                        <span className="text-[10px] text-fg-faint">
                          prefix {c.prefix_length}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-[12px] text-fg-secondary">
                        <span className="flex items-center gap-1.5">
                          <Activity size={11} className="text-fg-faint" />
                          {c.last_activity}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-[12px] text-fg-secondary tabular-nums">
                        {formatDuration(c.elapsed_seconds)}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <div className="h-1.5 w-20 overflow-hidden rounded-full bg-tint">
                            <div
                              className={clsx('h-full rounded-full', tone.bar)}
                              style={{
                                width: `${Math.min(c.breach_probability * 100, 100)}%`,
                              }}
                            />
                          </div>
                          <span
                            className={clsx(
                              'text-[12px] font-semibold tabular-nums',
                              tone.text,
                            )}
                          >
                            {(c.breach_probability * 100).toFixed(0)}%
                          </span>
                        </div>
                        <span className="text-[10px] capitalize text-fg-faint">
                          {c.risk_label}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-[12px] text-fg-secondary tabular-nums">
                        {c.predicted_remaining_seconds != null
                          ? formatDuration(c.predicted_remaining_seconds)
                          : '—'}
                        {c.predicted_total_seconds != null && (
                          <span className="block text-[10px] text-fg-faint">
                            total {formatDuration(c.predicted_total_seconds)}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {c.top_next_activities.slice(0, 3).map((n, i) => (
                            <HintTooltip
                              key={`${n.activity}-${i}`}
                              text={`${(n.probability * 100).toFixed(0)}% likely next`}
                            >
                              <span className="rounded-md bg-tint px-1.5 py-0.5 text-[10px] text-fg-muted">
                                {n.activity}
                                <span className="ml-1 tabular-nums text-fg-faint">
                                  {(n.probability * 100).toFixed(0)}%
                                </span>
                              </span>
                            </HintTooltip>
                          ))}
                          {c.top_next_activities.length === 0 && (
                            <span className="text-[11px] text-fg-faint">—</span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <ChevronRight
                          size={14}
                          className={clsx(
                            'text-fg-faint transition-transform',
                            isOpen && 'rotate-90',
                          )}
                        />
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className="bg-surface-3">
                        <td colSpan={7} className="px-4 py-3">
                          <RiskExplanationCard
                            eventLogId={eventLogId!}
                            caseId={c.case_id}
                            slaThreshold={slaSeconds}
                            asOf={data?.as_of ?? undefined}
                            onClose={() => setSelectedCase(null)}
                          />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
