import { useEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Sparkles } from 'lucide-react';
import advancedAnalyses, {
  type NextActivityResponse,
  type OutcomeResponse,
  type PredictionModelInfo,
  type RemainingTimeResponse,
  type SuffixResponse,
} from '@/api/advancedAnalyses';
import { Button, ButtonLink, Pill, SegmentedControl, Table, num } from '@/components/ui';
import {
  DetailActions,
  DetailHeader,
  DetailInset,
  RankBar,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  SetupAsideCard,
  SetupBullets,
  SetupFirst,
  SetupPreview,
  rankedRowClass,
} from '@/components/patterns';
import { AnalysisCard, Fact, FactRow, Note, RequestError, RequestProgress, duration, pct, useRequest } from './analysisKit';
import { plural, pluralWord } from '@/utils/format';

interface Props { eventLogId: string; }

type Tab = 'next' | 'suffix' | 'remaining' | 'outcome';

const TABS: { value: Tab; label: string }[] = [
  { value: 'next', label: 'Next activity' },
  { value: 'suffix', label: 'Rest of the case' },
  { value: 'remaining', label: 'Time left' },
  { value: 'outcome', label: 'Risk of a slow case' },
];

const TAB_HELP: Record<Tab, string> = {
  next: 'The most likely next step for each case, with the other candidates.',
  suffix: 'The usual route from where each case is now to its end.',
  remaining: 'How much time each case likely has left, with a range.',
  outcome: 'The chance each case ends up slower than a threshold you set.',
};

const TRAINING_HINT =
  'FlowMiner trains the model on this log the first time, which takes a while on a large log. ' +
  'Later visits load the stored result.';

const END_LABEL = '(case ends)';

/** "Trained on 1,050 cases" or "Trained on a sample of 20,000 of 251,734 cases". */
function trainingText(info: PredictionModelInfo): string | null {
  if (info.training_cases == null) return null;
  const used = info.training_cases.toLocaleString();
  if (info.training_sampled && info.log_cases != null) {
    return `Trained on a random sample of ${used} of the log's ${plural(info.log_cases, 'case')}.`;
  }
  return `Trained on all ${used} ${pluralWord(info.training_cases, 'case')} in the log.`;
}

function ModelUnavailable({ info }: { info: PredictionModelInfo }) {
  return (
    <div className="rounded-xl border border-dashed border-line-strong bg-surface-2 px-6 py-10 text-center">
      <p className="text-[15px] font-semibold text-fg">FlowMiner could not train this model on this log</p>
      {info.reason && <p className="mt-1 text-[13px] text-fg-secondary">Reason given: {info.reason}.</p>}
      <p className="mt-1 text-[13px] text-fg-secondary">Models need a few dozen cases with at least two different activities.</p>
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

function NextActivity({ data, eventLogId }: { data: NextActivityResponse; eventLogId: string }) {
  const [continuingOnly, setContinuingOnly] = useState(false);
  const [selected, setSelected] = useState(0);
  const { predictions, model_info: info } = data;
  if (predictions.length === 0) return <ModelUnavailable info={info} />;
  const rows = continuingOnly ? predictions.filter((p) => p.top_predictions[0]?.activity !== END_LABEL) : predictions;
  const ending = predictions.length - predictions.filter((p) => p.top_predictions[0]?.activity !== END_LABEL).length;
  const sel = rows[Math.min(selected, Math.max(0, rows.length - 1))];

  return (
    <>
      <FactRow>
        <Fact label="Right first guess" value={pct(info.validation_accuracy)} title="Share of held-out steps where the most likely activity was the one that happened next" />
        <Fact label="Possible outcomes" value={info.num_classes ?? '-'} />
        <Fact label="Cases listed" value={predictions.length.toLocaleString()} />
      </FactRow>
      <ScoredNote info={info} />
      <Note>
        Every case is scored at its latest event, finished or not. For a finished case the right answer is
        &quot;{END_LABEL}&quot;. {ending.toLocaleString()} of the listed cases are expected to end where they are.
        The list holds at most 200 cases, in case ID order.
      </Note>
      <RankedListDetail
        list={
          <RankedListCard
            id="pred-next-h"
            title="Most likely next step"
            subtitle="Select a case to see every candidate."
            toolbar={
              <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
                <input
                  type="checkbox"
                  checked={continuingOnly}
                  onChange={(e) => { setContinuingOnly(e.target.checked); setSelected(0); }}
                  className="accent-accent"
                />
                Only cases expected to continue
              </label>
            }
          >
            <Table minWidth={560}>
              <thead>
                <tr>
                  <th scope="col">Case</th>
                  <th scope="col" className="!text-right">Events</th>
                  <th scope="col">Latest activity</th>
                  <th scope="col">Most likely next</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((p, i) => {
                  const first = p.top_predictions[0];
                  const on = p === sel;
                  return (
                    <tr key={p.case_id} className={rankedRowClass(on)}>
                      <td className="!py-1.5">
                        <RowSelectButton mono selected={on} onSelect={() => setSelected(i)}>{p.case_id}</RowSelectButton>
                      </td>
                      <td className={num + ' text-fg-secondary'}>{p.prefix_length}</td>
                      <td className="text-fg-secondary">{p.current_activity}</td>
                      <td className="text-fg">
                        {first ? <>{first.activity} <span className="font-mono text-fg-muted">{pct(first.probability)}</span></> : '-'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </RankedListCard>
        }
        detailLabel="Selected case"
        detail={
          sel && (
            <>
              <DetailHeader eyebrow="Case" title={sel.case_id} mono>
                {plural(sel.prefix_length, 'event')} so far. The latest is {sel.current_activity}.
              </DetailHeader>
              <DetailInset title="What comes next">
                <ul className="m-0 flex list-none flex-col gap-2.5 p-0">
                  {sel.top_predictions.map((c) => (
                    <li key={c.activity} className="flex flex-col gap-1 text-[13px]">
                      <span className="flex justify-between gap-2">
                        <span className="text-fg">{c.activity}</span>
                        <span className="font-mono text-fg-secondary">{pct(c.probability)}</span>
                      </span>
                      <RankBar share={c.probability} tone="ink" />
                    </li>
                  ))}
                </ul>
              </DetailInset>
              <DetailActions
                secondary={[
                  <ButtonLink key="open" to={`/process/${eventLogId}?tab=cases&case=${encodeURIComponent(sel.case_id)}`}>
                    Open the case
                  </ButtonLink>,
                ]}
              />
            </>
          )
        }
      />
    </>
  );
}

// ─── Rest of the case (suffix) ──────────────────────────────────────────────

function RestOfCase({ data }: { data: SuffixResponse }) {
  const { predictions, model_info: info } = data;
  if (predictions.length === 0) return <ModelUnavailable info={info} />;
  const continuing = predictions.filter((p) => p.suffix_length > 0);

  return (
    <>
      <Note>
        For the {predictions.length.toLocaleString()} most recently active cases, FlowMiner repeats the next-activity guess
        until it predicts the case ends (or after {info.max_suffix_length ?? 20} steps). Each step takes the single most
        likely activity, so a path shows the most common way forward, not every possible one.
      </Note>
      <Note>
        {trainingText(info)} These models trained on the same cases they score, so the paths look more certain than
        they are. Treat them as the usual route from here, not a forecast for one case.
        {predictions.length - continuing.length > 0 &&
          ` ${plural(predictions.length - continuing.length, 'case')} ${predictions.length - continuing.length === 1 ? 'is' : 'are'} expected to end where ${predictions.length - continuing.length === 1 ? 'it is and is' : 'they are and are'} not shown.`}
      </Note>
      {continuing.length === 0 ? (
        <p className="rounded-xl border border-line bg-surface-2 px-5 py-8 text-center text-[14px] text-fg-secondary">
          Every listed case is expected to end at its latest event.
        </p>
      ) : (
        <AnalysisCard title="Predicted routes" subtitle={`${plural(continuing.length, 'case')} expected to continue.`} padded={false}>
          <ul className="m-0 list-none p-0">
            {continuing.map((p) => (
              <li key={p.case_id} className="flex flex-col gap-2 border-b border-line-divider px-[18px] py-3 last:border-b-0">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
                  <span className="font-mono font-medium text-fg">{p.case_id}</span>
                  <span className="text-fg-muted">
                    <span className="font-mono">{p.prefix_length}</span> {pluralWord(p.prefix_length, 'event')} so far, latest {p.current_activity}
                  </span>
                  {p.predicted_suffix[0]?.remaining_seconds_estimate != null && (
                    <span className="text-fg-muted">About <span className="font-mono">{duration(p.predicted_suffix[0].remaining_seconds_estimate)}</span> left</span>
                  )}
                  {!p.reached_sink && <Pill tone="warning" shape="tag">No end within {info.max_suffix_length ?? 20} steps</Pill>}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  {p.predicted_suffix.map((s) => (
                    <span
                      key={s.step}
                      className="rounded-md bg-tint px-2 py-0.5 text-[12px] text-fg-secondary"
                      title={`Step ${s.step}: ${pct(s.probability)} likely`}
                    >
                      {s.activity} <span className="font-mono text-fg-muted">{pct(s.probability)}</span>
                    </span>
                  ))}
                </div>
              </li>
            ))}
          </ul>
        </AnalysisCard>
      )}
    </>
  );
}

// ─── Time left ──────────────────────────────────────────────────────────────

function TimeLeft({ data }: { data: RemainingTimeResponse }) {
  const { predictions, model_info: info } = data;
  if (predictions.length === 0) return <ModelUnavailable info={info} />;

  return (
    <>
      <FactRow>
        <Fact label="Typical error" value={duration(info.validation_mae_seconds)} title="Mean absolute error on held-out steps of cases still running" />
        <Fact label="Cases listed" value={predictions.length.toLocaleString()} />
      </FactRow>
      <ScoredNote info={info} />
      <Note>
        Typical error is how far off the model was, on average, for steps of cases that were still running. Judge
        every number below against it. The range is the prediction plus or minus one standard deviation of those
        errors. It is not a guarantee. A finished case should show about zero. The list shows the 200 cases with the
        most time left.
      </Note>
      <AnalysisCard title="Time left per case" padded={false}>
        <Table minWidth={620}>
          <thead>
            <tr>
              <th scope="col">Case</th>
              <th scope="col">Latest activity</th>
              <th scope="col" className="!text-right">Time so far</th>
              <th scope="col" className="!text-right">Predicted time left</th>
              <th scope="col" className="!text-right">Range</th>
            </tr>
          </thead>
          <tbody>
            {predictions.map((p) => (
              <tr key={p.case_id}>
                <th scope="row" className="font-mono font-medium text-fg">{p.case_id}</th>
                <td className="text-fg-secondary">{p.last_activity}</td>
                <td className={num + ' text-fg-secondary'}>{duration(p.elapsed_seconds)}</td>
                <td className={num + ' font-medium text-fg'}>{duration(p.predicted_remaining_seconds)}</td>
                <td className={num + ' text-fg-muted'}>
                  {duration(p.confidence_low)} to {duration(p.confidence_high)}
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      </AnalysisCard>
    </>
  );
}

// ─── Risk of a slow case ────────────────────────────────────────────────────

function SlowRisk({ data, slaSeconds, eventLogId }: { data: OutcomeResponse; slaSeconds: number | null; eventLogId: string }) {
  const info = data.model_info;
  if (data.predictions.length === 0) return <ModelUnavailable info={info} />;
  return (
    <>
      <FactRow>
        <Fact label="Slow means over" value={duration(data.threshold_seconds)} />
        <Fact label="Slow cases in training" value={data.overall_slow_rate != null ? `${data.overall_slow_rate}%` : '-'} />
        <Fact label="Ranking quality (AUC)" value={info.validation_auc?.toFixed(2) ?? '-'} title="0.5 is a coin flip, 1.0 ranks every slow case above every fast one" />
        <Fact label="Cases listed" value={data.predictions.length.toLocaleString()} />
      </FactRow>
      <ScoredNote info={info} />
      <Note>
        Risk is the model&apos;s chance that the case ends up slower than the threshold. AUC says how well it
        ranks cases. 0.5 is a coin flip and 1.0 is perfect.
        {slaSeconds == null && ' With the median as the threshold, about half of all cases count as slow by definition.'}{' '}
        Cases already over the threshold are marked. For them the answer is already known. The list shows the
        200 cases with the highest risk. For open cases against your SLA, use{' '}
        <Link to={`/cases-at-risk/${eventLogId}`} className="font-medium text-accent-strong hover:underline">Cases at risk</Link>.
      </Note>
      <AnalysisCard title="Risk per case" padded={false}>
        <Table minWidth={560}>
          <thead>
            <tr>
              <th scope="col">Case</th>
              <th scope="col">Latest activity</th>
              <th scope="col" className="!text-right">Time so far</th>
              <th scope="col">Risk</th>
              <th scope="col">Already over</th>
            </tr>
          </thead>
          <tbody>
            {data.predictions.map((p) => (
              <tr key={p.case_id}>
                <th scope="row" className="font-mono font-medium text-fg">{p.case_id}</th>
                <td className="text-fg-secondary">{p.last_activity}</td>
                <td className={num + ' text-fg-secondary'}>{duration(p.duration_seconds)}</td>
                <td>
                  <Pill
                    shape="tag"
                    className="font-mono"
                    tone={p.risk_label === 'high' ? 'accent' : p.risk_label === 'medium' ? 'warning' : 'neutral'}
                  >
                    {pct(p.risk_score)}
                  </Pill>
                </td>
                <td className="text-fg-secondary">{p.is_slow ? 'Yes' : 'No'}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      </AnalysisCard>
    </>
  );
}

// ─── View ───────────────────────────────────────────────────────────────────

export default function Predictions({ eventLogId }: Props) {
  const [tab, setTab] = useState<Tab>('next');
  const [slaInput, setSlaInput] = useState('');
  const [unit, setUnit] = useState<'hours' | 'days'>('days');
  const [slaSeconds, setSlaSeconds] = useState<number | null>(null);

  // One request per model. Results stay in the analysis cache, so a trained
  // model shows straight away on the next visit.
  const next = useRequest<NextActivityResponse>(eventLogId, 'r006_predict_next');
  const suffix = useRequest<SuffixResponse>(eventLogId, 'r006_predict_suffix');
  const remaining = useRequest<RemainingTimeResponse>(eventLogId, 'r006_predict_remaining');
  const outcome = useRequest<OutcomeResponse>(eventLogId, `r006_predict_outcome::${slaSeconds ?? 'median'}`);

  const threshold = (): number | null => {
    const n = parseFloat(slaInput);
    if (!slaInput.trim() || !(n > 0)) return null;
    return n * (unit === 'days' ? 86400 : 3600);
  };

  const run = () => {
    if (tab === 'next') next.run(() => advancedAnalyses.predictNextActivity(eventLogId), 'Could not load next-activity predictions.');
    if (tab === 'suffix') suffix.run(() => advancedAnalyses.predictSuffix(eventLogId), 'Could not load predicted paths.');
    if (tab === 'remaining') remaining.run(() => advancedAnalyses.predictRemainingTime(eventLogId), 'Could not load remaining-time predictions.');
    if (tab === 'outcome') {
      // The cache key changes with the threshold, so the request starts in
      // the effect below, once the hook has switched to the new key.
      setSlaSeconds(threshold());
      setOutcomePending((n) => n + 1);
    }
  };

  const [outcomePending, setOutcomePending] = useState(0);
  useEffect(() => {
    if (outcomePending === 0) return;
    outcome.run(() => advancedAnalyses.predictOutcome(eventLogId, slaSeconds), 'Could not load slow-case predictions.');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [outcomePending]);

  const req = { next, suffix, remaining, outcome }[tab];
  const loadingLabel: Record<Tab, string> = {
    next: 'Training and scoring the next-activity model',
    suffix: 'Training the models and unrolling each case',
    remaining: 'Training and scoring the remaining-time model',
    outcome: 'Training and scoring the slow-case model',
  };

  let result: ReactNode = null;
  if (req.loading) result = <RequestProgress label={loadingLabel[tab]} hint={TRAINING_HINT} elapsedSec={req.elapsedSec} />;
  else if (req.error) result = <RequestError message={req.error} onRetry={run} />;
  else if (tab === 'next' && next.data) result = <NextActivity data={next.data} eventLogId={eventLogId} />;
  else if (tab === 'suffix' && suffix.data) result = <RestOfCase data={suffix.data} />;
  else if (tab === 'remaining' && remaining.data) result = <TimeLeft data={remaining.data} />;
  else if (tab === 'outcome' && outcome.data) result = <SlowRisk data={outcome.data} slaSeconds={slaSeconds} eventLogId={eventLogId} />;

  const picker = (
    <div>
      <SegmentedControl label="Prediction" variant="muted" value={tab} onChange={setTab} options={TABS} />
    </div>
  );

  const steps = [
    { title: 'What do you want to predict?', hint: TAB_HELP[tab], children: picker },
    ...(tab === 'outcome'
      ? [{
          title: 'When is a case slow?',
          hint: 'Leave empty to use the median case duration.',
          children: (
            <div className="flex flex-wrap items-center gap-2">
              <label className="flex h-10 items-center gap-2 rounded-[9px] border border-line-strong bg-surface-2 px-3 text-[14px]">
                <span className="text-fg-secondary">Over</span>
                <input
                  id="r006-sla"
                  type="number"
                  min={0}
                  step="any"
                  placeholder="median"
                  aria-label="Slow-case threshold"
                  value={slaInput}
                  onChange={(e) => setSlaInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && run()}
                  className="w-20 border-0 bg-transparent font-mono text-[14px] text-fg outline-none"
                />
              </label>
              <SegmentedControl
                label="Unit"
                variant="muted"
                value={unit}
                onChange={setUnit}
                options={[{ value: 'days', label: 'days' }, { value: 'hours', label: 'hours' }]}
              />
            </div>
          ),
        }]
      : []),
    {
      title: 'Train the model',
      hint: req.data
        ? 'Trained. Run again after you change the settings above.'
        : "Learns from this log's finished history. The first run on a large log takes a while.",
      state: (req.loading ? 'running' : req.data ? 'done' : 'todo') as 'running' | 'done' | 'todo',
      children: (
        <Button variant="primary" size="lg" className="self-start" icon={<Sparkles size={15} />} onClick={run} disabled={req.loading}>
          {req.data ? 'Train and score again' : 'Train and score cases'}
        </Button>
      ),
    },
  ];

  // Once the chosen model has a result, the setup folds into one compact
  // card so the result sits near the top.
  const compact = !!req.data && !req.loading;

  return (
    <div className="flex flex-col gap-3.5">
      {compact ? (
        <AnalysisCard
          title="Prediction"
          subtitle={TAB_HELP[tab]}
          action={
            <Button size="sm" icon={<Sparkles size={14} />} onClick={run}>
              Train and score again
            </Button>
          }
        >
          <div className="flex flex-col gap-3">
            {picker}
            {tab === 'outcome' && steps[1].children}
            <Note>
              Models trained on this log&apos;s own history. They see a case&apos;s latest activity, its events and
              repeats so far, the time so far, and the hour and weekday of its latest event. Read them as patterns in
              this log, not as facts about a case.
            </Note>
          </div>
        </AnalysisCard>
      ) : (
        <SetupFirst
          id="predictions-h"
          title="See what each case will likely do next"
          description="Four models trained on this log's own history. They see a case's latest activity, how many events and repeats it has so far, the time so far, and the hour and weekday of its latest event. They don't see case attributes or the full order of earlier steps, so read them as patterns in this log, not as facts about a case."
          steps={steps}
          aside={
            <SetupAsideCard title="Once trained, you'll see">
              <SetupPreview />
              <SetupBullets
                items={[
                  'Each case with its most likely next step and the other candidates.',
                  'How long it likely has left, and the usual route to its end.',
                  'How often the model was right, measured on cases it never saw.',
                ]}
              />
            </SetupAsideCard>
          }
        />
      )}
      {result}
    </div>
  );
}
