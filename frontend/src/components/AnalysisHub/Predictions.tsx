import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import clsx from 'clsx';
import advancedAnalyses, {
  type NextActivityResponse,
  type OutcomeResponse,
  type PredictionModelInfo,
  type RemainingTimeResponse,
  type SuffixResponse,
} from '@/api/advancedAnalyses';
import { Fact, Note, RequestError, RequestProgress, duration, pct, useRequest } from './analysisKit';

interface Props { eventLogId: string; }

type Tab = 'next' | 'suffix' | 'remaining' | 'outcome';

const TABS: { id: Tab; label: string }[] = [
  { id: 'next', label: 'Next activity' },
  { id: 'suffix', label: 'Rest of the case' },
  { id: 'remaining', label: 'Time left' },
  { id: 'outcome', label: 'Risk of a slow case' },
];

const TRAINING_HINT =
  'FlowMiner trains the model on this log the first time, which takes a while on a large log. ' +
  'Later visits load the stored result.';

const END_LABEL = '(case ends)';

/** "Trained on 1,050 cases" or "Trained on a sample of 20,000 of 251,734 cases". */
function trainingText(info: PredictionModelInfo): string | null {
  if (info.training_cases == null) return null;
  const used = info.training_cases.toLocaleString();
  if (info.training_sampled && info.log_cases != null) {
    return `Trained on a random sample of ${used} of the log's ${info.log_cases.toLocaleString()} cases.`;
  }
  return `Trained on all ${used} cases in the log.`;
}

function ModelUnavailable({ info }: { info: PredictionModelInfo }) {
  return (
    <div className="rounded-lg border border-line bg-surface-2 px-4 py-6 text-center">
      <p className="text-[12px] font-medium text-fg-muted">FlowMiner could not train this model on this log.</p>
      {info.reason && <p className="mt-1 text-[11px] text-fg-faint">Reason given: {info.reason}.</p>}
      <p className="mt-1 text-[11px] text-fg-faint">Models need a few dozen cases with at least two different activities.</p>
    </div>
  );
}

function ScoredNote({ info }: { info: PredictionModelInfo }) {
  return (
    <Note>
      {trainingText(info)}{' '}
      {info.oof
        ? 'Each case is scored by a model that did not see that case during training, so the quality figure is an honest estimate.'
        : 'This log was too small to hold cases out, so the quality figure comes from cases the model trained on and looks better than it is.'}
    </Note>
  );
}

// ─── Next activity ──────────────────────────────────────────────────────────

function NextActivity({ eventLogId }: Props) {
  const req = useRequest<NextActivityResponse>(eventLogId, 'r006_predict_next');
  const [continuingOnly, setContinuingOnly] = useState(false);
  const load = () => req.run(() => advancedAnalyses.predictNextActivity(eventLogId), 'Could not load next-activity predictions.');
  useEffect(() => {
    if (!req.data && !req.loading && !req.error) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId]);

  if (req.loading) return <RequestProgress label="Training and scoring the next-activity model" hint={TRAINING_HINT} elapsedSec={req.elapsedSec} />;
  if (req.error) return <RequestError message={req.error} onRetry={load} />;
  if (!req.data) return null;
  const { predictions, model_info: info } = req.data;
  if (predictions.length === 0) return <ModelUnavailable info={info} />;
  const rows = continuingOnly ? predictions.filter((p) => p.top_predictions[0]?.activity !== END_LABEL) : predictions;
  const ending = predictions.length - predictions.filter((p) => p.top_predictions[0]?.activity !== END_LABEL).length;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <Fact label="Right first guess" value={pct(info.validation_accuracy)} title="Share of held-out steps where the most likely activity was the one that happened next" />
        <Fact label="Possible outcomes" value={info.num_classes ?? '-'} />
        <Fact label="Cases listed" value={predictions.length.toLocaleString()} />
      </div>
      <ScoredNote info={info} />
      <Note>
        Every case is scored at its latest event, finished or not. For a finished case the right answer is
        &quot;{END_LABEL}&quot;. {ending.toLocaleString()} of the listed cases are expected to end where they are.
        The list holds at most 200 cases, in case ID order.
      </Note>
      <label className="flex items-center gap-2 text-[11px] text-fg-secondary">
        <input type="checkbox" checked={continuingOnly} onChange={(e) => setContinuingOnly(e.target.checked)} />
        Only cases expected to continue
      </label>
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-[11px]">
          <thead className="bg-surface-2 text-left text-fg-faint">
            <tr>
              <th className="px-3 py-2 font-medium">Case</th>
              <th className="px-3 py-2 font-medium">Events so far</th>
              <th className="px-3 py-2 font-medium">Latest activity</th>
              <th className="px-3 py-2 font-medium">Most likely next</th>
              <th className="px-3 py-2 font-medium">Other candidates</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => {
              const [first, ...rest] = p.top_predictions;
              return (
                <tr key={p.case_id} className="border-t border-line">
                  <td className="px-3 py-1.5 font-mono text-fg-secondary">{p.case_id}</td>
                  <td className="px-3 py-1.5 tabular-nums text-fg-muted">{p.prefix_length}</td>
                  <td className="px-3 py-1.5 text-fg-secondary">{p.current_activity}</td>
                  <td className="px-3 py-1.5 text-fg">
                    {first ? <>{first.activity} <span className="tabular-nums text-fg-faint">{pct(first.probability)}</span></> : '-'}
                  </td>
                  <td className="px-3 py-1.5 text-fg-muted">
                    {rest.map((r) => `${r.activity} ${pct(r.probability)}`).join(', ') || '-'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ─── Rest of the case (suffix) ──────────────────────────────────────────────

function RestOfCase({ eventLogId }: Props) {
  const req = useRequest<SuffixResponse>(eventLogId, 'r006_predict_suffix');
  const load = () => req.run(() => advancedAnalyses.predictSuffix(eventLogId), 'Could not load predicted paths.');
  useEffect(() => {
    if (!req.data && !req.loading && !req.error) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId]);

  if (req.loading) return <RequestProgress label="Training the models and unrolling each case" hint={TRAINING_HINT} elapsedSec={req.elapsedSec} />;
  if (req.error) return <RequestError message={req.error} onRetry={load} />;
  if (!req.data) return null;
  const { predictions, model_info: info } = req.data;
  if (predictions.length === 0) return <ModelUnavailable info={info} />;
  const continuing = predictions.filter((p) => p.suffix_length > 0);

  return (
    <div className="space-y-3">
      <Note>
        For the {predictions.length.toLocaleString()} most recently active cases, FlowMiner repeats the next-activity guess
        until it predicts the case ends (or after {info.max_suffix_length ?? 20} steps). Each step takes the single most
        likely activity, so a path shows the most common way forward, not every possible one.
      </Note>
      <Note>
        {trainingText(info)} These models trained on the same cases they score, so the paths look more certain than
        they are. Treat them as the usual route from here, not a forecast for one case.
        {predictions.length - continuing.length > 0 &&
          ` ${(predictions.length - continuing.length).toLocaleString()} cases are expected to end where they are and are not shown.`}
      </Note>
      {continuing.length === 0 ? (
        <p className="py-6 text-center text-[12px] text-fg-muted">Every listed case is expected to end at its latest event.</p>
      ) : (
        <div className="space-y-2">
          {continuing.map((p) => (
            <div key={p.case_id} className="rounded-lg border border-line bg-surface-2 px-3 py-2">
              <div className="mb-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
                <span className="font-mono text-fg-secondary">{p.case_id}</span>
                <span className="text-fg-faint">{p.prefix_length} events so far, latest {p.current_activity}</span>
                {p.predicted_suffix[0]?.remaining_seconds_estimate != null && (
                  <span className="text-fg-faint">About {duration(p.predicted_suffix[0].remaining_seconds_estimate)} left</span>
                )}
                {!p.reached_sink && <span className="text-warning">No end within {info.max_suffix_length ?? 20} steps</span>}
              </div>
              <div className="flex flex-wrap items-center gap-1">
                {p.predicted_suffix.map((s) => (
                  <span key={s.step} className="rounded bg-surface-1 px-1.5 py-0.5 text-[10px] text-fg-secondary" title={`Step ${s.step}: ${pct(s.probability)} likely`}>
                    {s.activity} <span className="text-fg-faint">{pct(s.probability)}</span>
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ─── Time left ──────────────────────────────────────────────────────────────

function TimeLeft({ eventLogId }: Props) {
  const req = useRequest<RemainingTimeResponse>(eventLogId, 'r006_predict_remaining');
  const load = () => req.run(() => advancedAnalyses.predictRemainingTime(eventLogId), 'Could not load remaining-time predictions.');
  useEffect(() => {
    if (!req.data && !req.loading && !req.error) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId]);

  if (req.loading) return <RequestProgress label="Training and scoring the remaining-time model" hint={TRAINING_HINT} elapsedSec={req.elapsedSec} />;
  if (req.error) return <RequestError message={req.error} onRetry={load} />;
  if (!req.data) return null;
  const { predictions, model_info: info } = req.data;
  if (predictions.length === 0) return <ModelUnavailable info={info} />;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
        <Fact label="Typical error" value={duration(info.validation_mae_seconds)} title="Mean absolute error on held-out steps of cases still running" />
        <Fact label="Cases listed" value={predictions.length.toLocaleString()} />
      </div>
      <ScoredNote info={info} />
      <Note>
        Typical error is how far off the model was, on average, for steps of cases that were still running. Judge
        every number below against it. The range is the prediction plus or minus one standard deviation of those
        errors; it is not a guarantee. A finished case should show about zero. The list shows the 200 cases with the
        most time left.
      </Note>
      <div className="overflow-x-auto rounded-lg border border-line">
        <table className="w-full text-[11px]">
          <thead className="bg-surface-2 text-left text-fg-faint">
            <tr>
              <th className="px-3 py-2 font-medium">Case</th>
              <th className="px-3 py-2 font-medium">Latest activity</th>
              <th className="px-3 py-2 font-medium">Time so far</th>
              <th className="px-3 py-2 font-medium">Predicted time left</th>
              <th className="px-3 py-2 font-medium">Range</th>
            </tr>
          </thead>
          <tbody>
            {predictions.map((p) => (
              <tr key={p.case_id} className="border-t border-line">
                <td className="px-3 py-1.5 font-mono text-fg-secondary">{p.case_id}</td>
                <td className="px-3 py-1.5 text-fg-secondary">{p.last_activity}</td>
                <td className="px-3 py-1.5 tabular-nums text-fg-muted">{duration(p.elapsed_seconds)}</td>
                <td className="px-3 py-1.5 tabular-nums font-medium text-fg">{duration(p.predicted_remaining_seconds)}</td>
                <td className="px-3 py-1.5 tabular-nums text-fg-faint">
                  {duration(p.confidence_low)} to {duration(p.confidence_high)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

// ─── Risk of a slow case ────────────────────────────────────────────────────

function SlowRisk({ eventLogId }: Props) {
  const [slaInput, setSlaInput] = useState('');
  const [unit, setUnit] = useState<'hours' | 'days'>('days');
  const [slaSeconds, setSlaSeconds] = useState<number | null>(null);
  const req = useRequest<OutcomeResponse>(eventLogId, `r006_predict_outcome::${slaSeconds ?? 'median'}`);
  const load = () => req.run(() => advancedAnalyses.predictOutcome(eventLogId, slaSeconds), 'Could not load slow-case predictions.');
  useEffect(() => {
    if (!req.data && !req.loading && !req.error) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, slaSeconds]);

  const apply = () => {
    const n = parseFloat(slaInput);
    if (!slaInput.trim()) setSlaSeconds(null);
    else if (n > 0) setSlaSeconds(n * (unit === 'days' ? 86400 : 3600));
  };

  const data = req.data;
  const info = data?.model_info;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        <label htmlFor="r006-sla" className="font-medium text-fg-secondary">A case is slow after</label>
        <input
          id="r006-sla"
          type="number"
          min={0}
          step="any"
          placeholder="median"
          value={slaInput}
          onChange={(e) => setSlaInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && apply()}
          className="w-24 rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
        />
        <select
          value={unit}
          onChange={(e) => setUnit(e.target.value as 'hours' | 'days')}
          className="rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
          aria-label="Unit"
        >
          <option value="days">days</option>
          <option value="hours">hours</option>
        </select>
        <button onClick={apply} disabled={req.loading} className="btn-secondary text-[11px]">Apply</button>
        <span className="text-fg-faint">Leave empty to use the median case duration.</span>
      </div>

      {req.loading && <RequestProgress label="Training and scoring the slow-case model" hint={TRAINING_HINT} elapsedSec={req.elapsedSec} />}
      {req.error && <RequestError message={req.error} onRetry={load} />}
      {data && info && !req.loading && (
        data.predictions.length === 0 ? (
          <ModelUnavailable info={info} />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <Fact label="Slow means over" value={duration(data.threshold_seconds)} />
              <Fact label="Slow cases in training" value={data.overall_slow_rate != null ? `${data.overall_slow_rate}%` : '-'} />
              <Fact label="Ranking quality (AUC)" value={info.validation_auc?.toFixed(2) ?? '-'} title="0.5 is a coin flip, 1.0 ranks every slow case above every fast one" />
              <Fact label="Cases listed" value={data.predictions.length.toLocaleString()} />
            </div>
            <ScoredNote info={info} />
            <Note>
              Risk is the model&apos;s chance that the case ends up slower than the threshold. AUC says how well it
              ranks cases: 0.5 is a coin flip, 1.0 is perfect.
              {slaSeconds == null && ' With the median as the threshold, about half of all cases count as slow by definition.'}{' '}
              Cases already over the threshold are marked; for them the answer is already known. The list shows the
              200 cases with the highest risk. For open cases against your SLA, use{' '}
              <Link to={`/cases-at-risk/${eventLogId}`} className="text-accent hover:underline">Cases at Risk</Link>.
            </Note>
            <div className="overflow-x-auto rounded-lg border border-line">
              <table className="w-full text-[11px]">
                <thead className="bg-surface-2 text-left text-fg-faint">
                  <tr>
                    <th className="px-3 py-2 font-medium">Case</th>
                    <th className="px-3 py-2 font-medium">Latest activity</th>
                    <th className="px-3 py-2 font-medium">Time so far</th>
                    <th className="px-3 py-2 font-medium">Risk</th>
                    <th className="px-3 py-2 font-medium">Already over</th>
                  </tr>
                </thead>
                <tbody>
                  {data.predictions.map((p) => (
                    <tr key={p.case_id} className="border-t border-line">
                      <td className="px-3 py-1.5 font-mono text-fg-secondary">{p.case_id}</td>
                      <td className="px-3 py-1.5 text-fg-secondary">{p.last_activity}</td>
                      <td className="px-3 py-1.5 tabular-nums text-fg-muted">{duration(p.duration_seconds)}</td>
                      <td className="px-3 py-1.5">
                        <span
                          className={clsx(
                            'rounded px-1.5 py-0.5 tabular-nums font-medium',
                            p.risk_label === 'high' ? 'bg-danger/10 text-danger' : p.risk_label === 'medium' ? 'bg-warning/10 text-warning' : 'bg-success/10 text-success',
                          )}
                        >
                          {pct(p.risk_score)}
                        </span>
                      </td>
                      <td className="px-3 py-1.5 text-fg-muted">{p.is_slow ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )
      )}
    </div>
  );
}

// ─── View ───────────────────────────────────────────────────────────────────

export default function Predictions({ eventLogId }: Props) {
  const [tab, setTab] = useState<Tab>('next');
  return (
    <div className="space-y-4">
      <Note>
        Four models trained on this log&apos;s own history. They see a case&apos;s latest activity, how many events and
        repeats it has so far, the time so far, and the hour and weekday of its latest event. They don&apos;t see case
        attributes or the full order of earlier steps, so read them as patterns in this log, not as facts about a case.
      </Note>
      <div role="tablist" className="flex flex-wrap gap-1 border-b border-line">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={clsx(
              '-mb-px border-b-2 px-3 py-1.5 text-[11px] font-medium transition-colors',
              tab === t.id ? 'border-accent text-accent' : 'border-transparent text-fg-muted hover:text-fg-secondary',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === 'next' && <NextActivity eventLogId={eventLogId} />}
      {tab === 'suffix' && <RestOfCase eventLogId={eventLogId} />}
      {tab === 'remaining' && <TimeLeft eventLogId={eventLogId} />}
      {tab === 'outcome' && <SlowRisk eventLogId={eventLogId} />}
    </div>
  );
}
