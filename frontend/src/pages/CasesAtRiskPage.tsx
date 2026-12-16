import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { RefreshCw, ShieldAlert, X } from 'lucide-react';
import clsx from 'clsx';
import ErrorState from '@/components/common/ErrorState';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import RiskExplanationCard from '@/components/Predictive/RiskExplanationCard';
import { predictive } from '@/api/predictive';
import type { CasesAtRiskResponse, ModelHealthResponse, ModelHealthEntry } from '@/types/predictive';
import { useEventLogData } from '@/hooks/useProcessMining';
import { formatDuration, formatRelativeTime } from '@/utils/format';
import { Button, EmptyState, Pill, Table, buttonClasses, num } from '@/components/ui';
import {
  Callout,
  DetailActions,
  DetailFacts,
  DetailHeader,
  RankBar,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  SetupAsideCard,
  SetupBullets,
  SetupFirst,
  SetupPreview,
  SummaryStrip,
  calloutButtonClass,
  rankedRowClass,
} from '@/components/patterns';

const DEFAULT_SLA_DAYS = 7;
const DEFAULT_THRESHOLD = 70;

interface Settings {
  slaDays: number;
  /** Percent, 40 to 95. */
  threshold: number;
}

function loadSettings(logId: string): Settings | null {
  try {
    const raw = localStorage.getItem(`flowminer-at-risk::${logId}`);
    return raw ? (JSON.parse(raw) as Settings) : null;
  } catch {
    return null;
  }
}

function saveSettings(logId: string, s: Settings) {
  localStorage.setItem(`flowminer-at-risk::${logId}`, JSON.stringify(s));
}

function formatWhen(iso: string | null | undefined): string {
  if (!iso) return '-';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

/** The three models the setup card lists, matched to stored model kinds. */
const MODEL_ROWS: { name: string; match: (kind: string) => boolean }[] = [
  { name: 'Breach risk', match: (k) => k === 'outcome' || k.startsWith('outcome__') },
  { name: 'Time remaining', match: (k) => k === 'remaining_time' },
  { name: 'Next step', match: (k) => k === 'next_activity' },
];

function metricLabel(m: ModelHealthEntry): string | null {
  const x = m.metrics;
  const auc = x.validation_auc ?? x.auc;
  const mae = x.validation_mae_seconds ?? x.mae;
  const acc = x.validation_accuracy ?? x.accuracy;
  if (auc !== undefined) return `AUC ${auc.toFixed(2)}`;
  if (mae !== undefined) return `off by ${formatDuration(mae)} typically`;
  if (acc !== undefined) return `right ${(acc * 100).toFixed(0)}% of the time`;
  return null;
}

function ModelList({ health, training }: { health: ModelHealthResponse | null; training: boolean }) {
  return (
    <ul className="m-0 flex list-none flex-col gap-3 p-0">
      {MODEL_ROWS.map((row) => {
        const entries = (health?.models ?? []).filter((m) => row.match(m.kind));
        const trained = entries.find((m) => m.trained);
        const status = trained ? 'Trained' : training ? 'Training' : 'Not trained';
        const metric = trained ? metricLabel(trained) : null;
        return (
          <li key={row.name} className="flex items-center justify-between gap-2.5 text-[13px]">
            <span className="flex min-w-0 flex-col">
              <span className="text-fg">{row.name}</span>
              {trained && (
                <span className="font-mono text-[12px] text-fg-muted">
                  {[metric, trained.trained_at ? formatRelativeTime(trained.trained_at) : null].filter(Boolean).join(' · ')}
                </span>
              )}
            </span>
            <Pill tone={trained ? 'success' : training ? 'info' : 'neutral'}>{status}</Pill>
          </li>
        );
      })}
    </ul>
  );
}

export default function CasesAtRiskPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const { eventLog } = useEventLogData(eventLogId);

  const [settings, setSettings] = useState<Settings>({ slaDays: DEFAULT_SLA_DAYS, threshold: DEFAULT_THRESHOLD });
  const [slaInput, setSlaInput] = useState(String(DEFAULT_SLA_DAYS));
  const [asOf, setAsOf] = useState('');
  const [health, setHealth] = useState<ModelHealthResponse | null>(null);
  const [healthLoaded, setHealthLoaded] = useState(false);
  const [data, setData] = useState<CasesAtRiskResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const runSeq = useRef(0);

  // Saved settings for this log, if the user has scored it before.
  useEffect(() => {
    if (!eventLogId) return;
    const s = loadSettings(eventLogId);
    if (s) {
      setSettings(s);
      setSlaInput(String(s.slaDays));
    }
  }, [eventLogId]);

  const loadHealth = useCallback(() => {
    if (!eventLogId) return Promise.resolve(null);
    return predictive
      .getModelHealth(eventLogId)
      .then((h) => {
        setHealth(h);
        return h;
      })
      .catch(() => {
        setHealth(null);
        return null;
      })
      .finally(() => setHealthLoaded(true));
  }, [eventLogId]);

  const run = useCallback(
    async (s: Settings, cutoff: string) => {
      if (!eventLogId) return;
      const id = ++runSeq.current;
      setRunning(true);
      setError(null);
      try {
        // Scoring trains the models first when they are missing, on the server.
        const res = await predictive.getCasesAtRisk(eventLogId, {
          slaHours: s.slaDays * 24,
          riskThreshold: s.threshold / 100,
          asOf: cutoff ? new Date(cutoff).toISOString() : undefined,
        });
        if (runSeq.current !== id) return;
        saveSettings(eventLogId, s);
        setData(res);
        void loadHealth();
      } catch (err) {
        if (runSeq.current !== id) return;
        const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
        setError(typeof detail === 'string' ? detail : err instanceof Error ? err.message : 'Scoring failed.');
      } finally {
        if (runSeq.current === id) setRunning(false);
      }
    },
    [eventLogId, loadHealth],
  );

  // Once a breach model exists for this log, go straight to the results.
  useEffect(() => {
    if (!eventLogId) return;
    setData(null);
    setHealthLoaded(false);
    void loadHealth().then((h) => {
      const hasModel = !!h?.models.some((m) => m.trained && MODEL_ROWS[0].match(m.kind));
      if (hasModel) void run(loadSettings(eventLogId) ?? settings, '');
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId]);

  const cancel = () => {
    runSeq.current += 1;
    setRunning(false);
  };

  const commitSla = (): Settings => {
    const parsed = parseFloat(slaInput);
    const next = !Number.isNaN(parsed) && parsed > 0 ? { ...settings, slaDays: parsed } : settings;
    if (next !== settings) setSettings(next);
    else setSlaInput(String(settings.slaDays));
    return next;
  };

  const cases = useMemo(
    () => [...(data?.cases_at_risk ?? [])].sort((a, b) => b.breach_probability - a.breach_probability),
    [data],
  );
  const current = cases.find((c) => c.case_id === selected) ?? cases[0] ?? null;


  if (!healthLoaded) {
    return (
      <div role="status" className="flex min-h-[40vh] items-center justify-center">
        <LoadingSpinner size="md" />
      </div>
    );
  }

  // ── Pattern B: set up and train first ───────────────────────────────────
  if (!data) {
    const nCases = eventLog?.total_cases;
    return (
      <div className="flex flex-col gap-3.5">
        <SetupFirst
          title="Spot cases before they breach the SLA"
          description="FlowMiner learns from finished cases, then scores every open case for its chance of missing the SLA. Two settings and one click get you there."
          steps={[
            {
              title: 'What counts as late?',
              hint: 'Cases longer than this breach the SLA.',
              children: (
                <label className="flex h-10 w-fit items-center gap-2 rounded-[9px] border border-line-strong bg-surface-2 px-3 text-[14px] focus-within:border-fg-faint">
                  <span className="text-fg-secondary">SLA</span>
                  <input
                    type="number"
                    min={0.1}
                    step={1}
                    aria-label="SLA in days"
                    value={slaInput}
                    onChange={(e) => setSlaInput(e.target.value)}
                    onBlur={commitSla}
                    className="w-12 border-0 bg-transparent font-mono text-[14px] text-fg outline-none"
                  />
                  <span className="text-fg-secondary">days</span>
                </label>
              ),
            },
            {
              title: 'When should a case be flagged?',
              hint: 'Lower catches more breaches but flags more false alarms.',
              children: (
                <div className="flex flex-wrap items-center gap-3.5">
                  <input
                    type="range"
                    min={40}
                    max={95}
                    step={5}
                    value={settings.threshold}
                    onChange={(e) => setSettings((s) => ({ ...s, threshold: Number(e.target.value) }))}
                    aria-label="Risk threshold"
                    className="max-w-[360px] flex-[1_1_260px] accent-accent"
                  />
                  <span className="font-mono text-[14px] font-medium text-fg">{settings.threshold}% risk or more</span>
                </div>
              ),
            },
            {
              title: 'Train the models',
              state: running ? 'running' : 'todo',
              hint: running
                ? 'Started. Scores appear here when it finishes.'
                : `Learns from the ${nCases != null ? nCases.toLocaleString() + ' ' : ''}cases in this log. Runs on the server.`,
              children: (
                <>
                  {!running && (
                    <Button variant="primary" size="lg" className="self-start" onClick={() => run(commitSla(), '')}>
                      Train and score open cases
                    </Button>
                  )}
                  {running && (
                    <Callout
                      tone="info"
                      action={
                        <button type="button" onClick={cancel} className={calloutButtonClass('info')}>
                          Cancel
                        </button>
                      }
                    >
                      Training on the server. On a large log this takes a few minutes. If you leave, the server
                      finishes and keeps the result, so it shows when you come back.
                    </Callout>
                  )}
                  {error && <ErrorState message={error} onRetry={() => run(settings, '')} />}
                </>
              ),
            },
          ]}
          aside={
            <>
              <SetupAsideCard title="Models">
                <ModelList health={health} training={running} />
              </SetupAsideCard>
              <SetupAsideCard title="Once scored, you'll see">
                <SetupPreview />
                <SetupBullets
                  items={[
                    'Open cases ranked by breach risk, highest first.',
                    'Why each case was flagged: the factors that raise or lower its risk.',
                    'Its likely next step and time left, so you can escalate early.',
                  ]}
                  footnote="Each case is scored by a model that never saw it during training."
                />
              </SetupAsideCard>
            </>
          }
        />
      </div>
    );
  }

  // ── Results: Pattern A ──────────────────────────────────────────────────
  const historical =
    !!data.as_of && !!data.log_end && new Date(data.as_of).getTime() < new Date(data.log_end).getTime();
  const lastActs = new Map<string, number>();
  for (const c of cases) lastActs.set(c.last_activity, (lastActs.get(c.last_activity) ?? 0) + 1);
  const topAct = [...lastActs.entries()].sort((a, b) => b[1] - a[1])[0];

  const settingsBar = (
    <section
      aria-label="Scoring settings"
      className="flex flex-wrap items-end gap-x-5 gap-y-3 rounded-xl border border-line bg-surface-2 px-4 py-3"
    >
      <label className="flex flex-col gap-1 text-[12px] text-fg-muted">
        SLA in days
        <input
          type="number"
          min={0.1}
          step={1}
          value={slaInput}
          onChange={(e) => setSlaInput(e.target.value)}
          onBlur={commitSla}
          className="input h-8 w-24 font-mono text-[13px]"
        />
      </label>
      <label className="flex min-w-[220px] flex-col gap-1 text-[12px] text-fg-muted">
        <span>
          Flag at <span className="font-mono text-fg">{settings.threshold}%</span> risk or more
        </span>
        <input
          type="range"
          min={40}
          max={95}
          step={5}
          value={settings.threshold}
          onChange={(e) => setSettings((s) => ({ ...s, threshold: Number(e.target.value) }))}
          className="accent-accent"
        />
      </label>
      <div className="flex flex-col gap-1 text-[12px] text-fg-muted">
        <span id="cutoff-l">Score cases open at</span>
        {/* A field in the design's style: a bordered box with the value in
            mono and a clear button, not the browser's bare date input. */}
        <span className="flex h-8 items-center gap-1.5 rounded-lg border border-line-strong bg-surface-2 pl-3 pr-1 focus-within:border-fg-faint focus-within:ring-2 focus-within:ring-accent/25">
          <input
            type="datetime-local"
            aria-labelledby="cutoff-l"
            value={asOf}
            onChange={(e) => setAsOf(e.target.value)}
            className={clsx(
              'h-full min-w-0 flex-1 appearance-none border-0 bg-transparent p-0 font-mono text-[13px] text-fg outline-none [color-scheme:light] dark:[color-scheme:dark]',
              '[&::-webkit-calendar-picker-indicator]:cursor-pointer [&::-webkit-calendar-picker-indicator]:opacity-50 [&::-webkit-calendar-picker-indicator]:hover:opacity-90',
              !asOf && 'text-fg-muted',
            )}
          />
          {asOf ? (
            <button
              type="button"
              onClick={() => setAsOf('')}
              aria-label="Clear the cutoff"
              title="Clear: pick a cutoff automatically"
              className="flex h-6 w-6 items-center justify-center rounded-md text-fg-muted hover:bg-surface-3 hover:text-fg"
            >
              <X size={13} aria-hidden />
            </button>
          ) : (
            <span className="whitespace-nowrap pr-2 text-[12px] text-fg-muted">auto</span>
          )}
        </span>
      </div>
      <Button
        size="sm"
        variant="secondary"
        icon={<RefreshCw size={14} className={running ? 'animate-spin' : undefined} />}
        disabled={running}
        onClick={() => run(commitSla(), asOf)}
        title="Score the open cases again with these settings"
      >
        {running ? 'Scoring…' : 'Rescore'}
      </Button>
    </section>
  );

  return (
    <div className="flex flex-col gap-3.5">
      {error && <ErrorState message={error} onRetry={() => run(settings, asOf)} />}
      <RankedListDetail
        detailLabel="Selected case"
        summary={
          <>
            <SummaryStrip
              ariaLabel="Risk summary"
              value={data.count.toLocaleString()}
              emphasis={data.count > 0}
              label={`open ${data.count === 1 ? 'case is' : 'cases are'} likely to breach the ${formatDuration(data.sla_seconds)} SLA`}
              sub={data.open_cases != null ? `of ${data.open_cases.toLocaleString()} open` : undefined}
            >
              <p className="m-0">
                Scored as of {formatWhen(data.as_of)}
                {data.as_of_source === 'default' ? ', a cutoff picked automatically' : ''}.{' '}
                {historical
                  ? `This log runs to ${formatWhen(data.log_end)}, so the cutoff is a point in its past and "open" means still running then. `
                  : ''}
                {topAct ? `Most flagged cases are waiting after ${topAct[0]}.` : ''}
              </p>
            </SummaryStrip>
            {settingsBar}
          </>
        }
        list={
          <RankedListCard
            id="risk-h"
            title="Open cases by breach risk"
            subtitle="Highest risk first. Select a case to see why it was flagged."
            footer={
              cases.length > 0
                ? `Showing ${cases.length.toLocaleString()} cases at ${settings.threshold}% risk or more.`
                : undefined
            }
          >
            {cases.length === 0 ? (
              <EmptyState
                variant="inline"
                icon={ShieldAlert}
                title="No cases at risk"
                description={
                  data.reason
                    ? `Nothing was scored. ${data.reason}.`
                    : 'No open case reaches the threshold for this SLA. Lower the threshold, shorten the SLA or move the cutoff.'
                }
              />
            ) : (
              <Table minWidth={640} className="[&_tr>:first-child]:!pl-2.5">
                <thead>
                  <tr>
                    <th scope="col" className="!pl-4">
                      Case
                    </th>
                    <th scope="col">Waiting after</th>
                    <th scope="col" className="!text-right">
                      Elapsed
                    </th>
                    <th scope="col" className="w-[30%]">
                      Breach risk
                    </th>
                    <th scope="col" className="!text-right">
                      Time left
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {cases.map((c) => {
                    const isSel = current?.case_id === c.case_id;
                    return (
                      <tr key={c.case_id} className={rankedRowClass(isSel)}>
                        <th scope="row" className="!py-1.5">
                          <RowSelectButton mono selected={isSel} onSelect={() => setSelected(c.case_id)}>
                            {c.case_id}
                          </RowSelectButton>
                        </th>
                        <td className="!py-1.5 text-fg-secondary">{c.last_activity}</td>
                        <td className={`${num} !py-1.5 text-fg-secondary`}>{formatDuration(c.elapsed_seconds)}</td>
                        <td className="!py-1.5">
                          <div className="flex items-center gap-2.5">
                            <span className="min-w-[40px] font-mono">{Math.round(c.breach_probability * 100)}%</span>
                            <RankBar share={c.breach_probability} />
                          </div>
                        </td>
                        <td className={`${num} !py-1.5 text-fg-secondary`}>
                          {c.predicted_remaining_seconds != null ? formatDuration(c.predicted_remaining_seconds) : '-'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            )}
          </RankedListCard>
        }
        detail={
          current && (
            <>
              <DetailHeader eyebrow="Case" title={current.case_id} mono>
                {Math.round(current.breach_probability * 100)}% likely to breach the SLA
                {current.predicted_finish_over_sla ? ', and predicted to finish after it.' : '.'} It has had{' '}
                {current.prefix_length} events so far and is waiting after {current.last_activity}.
              </DetailHeader>
              <DetailFacts
                facts={[
                  { label: 'Elapsed', value: formatDuration(current.elapsed_seconds) },
                  {
                    label: 'Time left',
                    value:
                      current.predicted_remaining_seconds != null ? formatDuration(current.predicted_remaining_seconds) : '-',
                  },
                ]}
              />
              {current.top_next_activities.length > 0 && (
                <div className="flex flex-col gap-1.5">
                  <span className="text-[12px] text-fg-muted">Likely next step</span>
                  <ul className="m-0 flex list-none flex-col gap-1 p-0">
                    {current.top_next_activities.slice(0, 3).map((n) => (
                      <li key={n.activity} className="flex items-center justify-between gap-2 text-[13px]">
                        <span className="text-fg">{n.activity}</span>
                        <span className="font-mono text-fg-secondary">{Math.round(n.probability * 100)}%</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <RiskExplanationCard
                key={current.case_id}
                eventLogId={eventLogId!}
                caseId={current.case_id}
                slaThreshold={data.sla_seconds}
                asOf={data.as_of ?? undefined}
                onClose={() => setSelected(null)}
              />
              <DetailActions
                primary={
                  <Link
                    to={`/process/${eventLogId}?tab=cases&case=${encodeURIComponent(current.case_id)}`}
                    className={buttonClasses({ variant: 'primary' })}
                  >
                    Open case
                  </Link>
                }
              />
            </>
          )
        }
      />
      <section aria-label="Models" className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-[18px]">
        <h2 className="m-0 text-[15px] font-semibold text-fg">Models</h2>
        <ModelList health={health} training={running} />
        <span className="text-[12px] leading-[1.45] text-fg-muted">
          Each case is scored by a model that never saw it during training.
        </span>
      </section>
    </div>
  );
}
