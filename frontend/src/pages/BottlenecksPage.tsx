import { useEffect, useMemo, useState } from 'react';
import { Link, useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { Info } from 'lucide-react';
import clsx from 'clsx';
import { slowWaitChip, useActiveProcessFilter, useFilterStore } from '@/store/filterStore';
import { useMiningStore, useUIStore } from '@/store';
import { useEventLogData, useQueueAnalysis } from '@/hooks/useProcessMining';
import { useFilterUrlSync } from '@/hooks/useFilterUrlSync';
import { AutomationCandidates } from '@/components/Bottlenecks/WhatIfAndAutomation';
import WhatIfBox from '@/components/Bottlenecks/WhatIfBox';
import QueueAnalysis from '@/components/Bottlenecks/QueueAnalysis';
import CaseGantt from '@/components/CaseExplorer/CaseGantt';
import LogExportShare from '@/components/Filters/LogExportShare';
import { useLogHeaderActions } from '@/components/Layout/LogFrame';
import { Button, ButtonLink, Card, CardHeader, EmptyState, LockNote, Pill, Table, num } from '@/components/ui';
import { Callout, calloutButtonClass } from '@/components/patterns';
import { mining } from '@/api/client';
import { formatDuration, plural } from '@/utils/format';
import type { Bottleneck, ReturnVisitActivity } from '@/types';
import { useWriteLock } from '@/store/authStore';
import { useTrackInitiative } from '@/components/Value/InitiativeDialog';
import { bottleneckPrefill } from '@/components/Value/prefills';

type Flag = 'critical' | 'high' | 'medium' | 'few' | 'low' | 'between' | 'routine' | 'transfer' | 'end';

const TOP = 10;

function flagOf(b: Bottleneck): Flag {
  if (b.return_visit) return 'between';
  if (b.step_role === 'routine') return 'routine';
  if (b.step_role === 'transfer') return 'transfer';
  if (b.step_role === 'end') return 'end';
  if (b.too_few_events) return 'few';
  if (!b.is_bottleneck) return 'low';
  if (b.severity === 'critical') return 'critical';
  if (b.severity === 'high') return 'high';
  if (b.severity === 'medium') return 'medium';
  return 'low';
}

const FLAG_LABEL: Record<Flag, string> = {
  critical: 'Critical',
  high: 'High',
  medium: 'Medium',
  few: 'Few waits measured',
  low: 'Low',
  between: 'Between visits',
  routine: 'Scheduled step',
  transfer: 'Move between units',
  end: 'Ends the case',
};

const FLAG_BAR: Record<Flag, string> = {
  critical: 'bg-accent',
  high: 'bg-accent/75',
  medium: 'bg-accent/50',
  few: 'bg-fg-faint/60',
  low: 'bg-line-strong',
  between: 'bg-info/40',
  routine: 'bg-info/40',
  transfer: 'bg-info/40',
  end: 'bg-info/40',
};

// The table's default order: flagged rows first, worst severity first, then
// the longest wait. A slow step with a handful of runs no longer sits above
// a critical one.
const FLAG_RANK: Record<Flag, number> = {
  critical: 0, high: 1, medium: 2, low: 3, few: 4, between: 5, routine: 5, transfer: 5, end: 5,
};
function byFlagThenWait(a: Bottleneck, b: Bottleneck): number {
  return FLAG_RANK[flagOf(a)] - FLAG_RANK[flagOf(b)] || b.avg_duration - a.avg_duration;
}

/** A step whose wait is not a queue: the schedule, or a move between units. */
function isNotQueue(b: Bottleneck): boolean {
  return !!b.return_visit || b.step_role === 'routine' || b.step_role === 'transfer' || b.step_role === 'end';
}

// Why the wait before a step is not ranked, in the selected-step panel.
const NOT_QUEUE_TEXT: Record<'between' | 'routine' | 'transfer' | 'end', { title: string; body: string }> = {
  between: {
    title: 'Time until cases come back, not a queue',
    body: 'Cases reach this step after they had ended, so the wait before it is time between visits. Shortening it would mean cases come back sooner, which is not a saving.',
  },
  routine: {
    title: 'Scheduled or routine step',
    body: 'This step happens on a schedule, like a lab test taken at intervals. The wait before it is the schedule, not a queue, so it is not ranked as a bottleneck.',
  },
  transfer: {
    title: 'Move between units, not a delay',
    body: 'Someone on the team marked this step as a move between units. The time before it is not ranked as a bottleneck.',
  },
  end: {
    title: 'Time until the case ends, not a queue',
    body: 'This step ends most cases, and the wait before it is far longer than the usual step. That is the case staying open until it is done, like a patient staying until release. Part of it is work, so it is not ranked as a bottleneck or priced as a saving.',
  },
};

/** Routine steps or moves between units, listed apart from the ranking with a way to include them. */
function NotQueueCallout({
  title,
  items,
  included,
  onToggle,
  why,
}: {
  title: string;
  items: ReturnVisitActivity[];
  included: boolean;
  onToggle: () => void;
  why: string;
}) {
  if (items.length === 0) return null;
  return (
    <Callout
      className="m-4 mt-0"
      action={
        <button type="button" className={calloutButtonClass()} aria-pressed={included} onClick={onToggle}>
          {included ? 'Leave them out' : 'Include them in the ranking'}
        </button>
      }
    >
      <span className="block font-medium">{title}</span>
      <span className="block">
        {why} {included ? 'They are in the list because you included them, and they are never flagged.' : 'They are not in the list above.'}
      </span>
      <ul className="m-0 mt-1.5 flex list-disc flex-col gap-0.5 pl-5">
        {items.map((r) => (
          <li key={r.activity}>
            <span className="font-medium">{r.activity}</span>, waited {formatDuration(r.avg_duration)} on average,{' '}
            {plural(r.frequency, 'time')}.
          </li>
        ))}
      </ul>
    </Callout>
  );
}

// The design's flag chip: 11px semibold, 5px corners, 2px by 7px padding.
const CHIP = 'px-[7px] py-0.5 leading-[14px]';

function FlagPill({ flag, long = false }: { flag: Flag; long?: boolean }) {
  const label = FLAG_LABEL[flag] + (long && (flag === 'critical' || flag === 'high' || flag === 'medium') ? ' bottleneck' : '');
  if (flag === 'between' || flag === 'routine' || flag === 'transfer' || flag === 'end') return <Pill tone="info" shape="tag" className={CHIP}>{label}</Pill>;
  if (flag === 'critical') return <Pill tone="critical" shape="tag" className={CHIP}>{label}</Pill>;
  if (flag === 'high' || flag === 'medium') return <Pill tone="accent" shape="tag" className={CHIP}>{label}</Pill>;
  if (flag === 'few')
    return (
      <Pill shape="tag" className={clsx(CHIP, 'border border-dashed border-fg-faint bg-surface-2 py-px')}>
        {label}
      </Pill>
    );
  return <Pill shape="tag" className={CHIP}>{label}</Pill>;
}

export default function BottlenecksPage() {
  const writeLock = useWriteLock();
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const navigate = useNavigate();
  useFilterUrlSync(eventLogId);
  const askAI = useUIStore((s) => s.askAI);
  const addNotification = useUIStore((s) => s.addNotification);

  const { eventLog } = useEventLogData(eventLogId);
  const { bottlenecks, bottlenecksLoading, error, fetchBottlenecks } = useMiningStore();
  // The filter chips scope this page (A-007).
  const filters = useActiveProcessFilter(eventLogId);
  const { data: queueData, loading: queueLoading } = useQueueAnalysis(eventLogId, filters);
  const [searchParams] = useSearchParams();
  // Timing and Automation candidates are their own Performance pills (LogFrame).
  const view = searchParams.get('view') === 'timing' ? 'timing' : searchParams.get('view') === 'automation' ? 'automation' : 'list';
  const [selected, setSelected] = useState<string | null>(searchParams.get('activity'));
  const [showAll, setShowAll] = useState(false);
  // Time between visits stays out of the ranking unless asked for, as in Blueprint.
  const [includeReturns, setIncludeReturns] = useState(false);
  // Waits before scheduled steps and moves between units (the log's step
  // roles) stay out too, each with its own toggle.
  const [includeRoutine, setIncludeRoutine] = useState(false);
  const [includeTransfers, setIncludeTransfers] = useState(false);
  // Long waits into the step that ends the case (a hospital stay) too.
  const [includeEndings, setIncludeEndings] = useState(false);
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    if (eventLogId) fetchBottlenecks(eventLogId, filters);
  }, [eventLogId, fetchBottlenecks, filters]);

  // Deep link: ?activity=<name> (the map's "Why so slow?") selects that row.
  useEffect(() => {
    const activity = searchParams.get('activity');
    if (activity) setSelected(activity);
  }, [searchParams]);

  const returnVisits = useMemo(() => bottlenecks?.return_visit_activities ?? [], [bottlenecks]);
  const routineSteps = useMemo(() => bottlenecks?.routine_activities ?? [], [bottlenecks]);
  const transferSteps = useMemo(() => bottlenecks?.transfer_activities ?? [], [bottlenecks]);
  const endingSteps = useMemo(() => bottlenecks?.ending_activities ?? [], [bottlenecks]);
  const rows = useMemo(
    () =>
      [
        ...(bottlenecks?.bottlenecks ?? []),
        ...(includeReturns ? returnVisits : []),
        ...(includeRoutine ? routineSteps : []),
        ...(includeTransfers ? transferSteps : []),
        ...(includeEndings ? endingSteps : []),
      ].sort(byFlagThenWait),
    [
      bottlenecks, includeReturns, returnVisits, includeRoutine, routineSteps, includeTransfers, transferSteps,
      includeEndings, endingSteps,
    ],
  );
  const waitingTimes = useMemo(
    () =>
      (bottlenecks?.waiting_times ?? []).filter(
        (w) =>
          (includeReturns || !w.return_visit) &&
          (includeRoutine || w.step_role !== 'routine') &&
          (includeTransfers || w.step_role !== 'transfer') &&
          (includeEndings || w.step_role !== 'end'),
      ),
    [bottlenecks, includeReturns, includeRoutine, includeTransfers, includeEndings],
  );
  const flagged = rows.filter((b) => b.is_bottleneck && !b.too_few_events).length;
  const maxAvg = rows.reduce((m, b) => Math.max(m, b.avg_duration), 0) || 1;
  const dbsmByActivity = useMemo(
    () => new Map((bottlenecks?.dbsm_scores ?? []).map((s) => [s.activity, s])),
    [bottlenecks?.dbsm_scores],
  );

  // A deep link can pick any row. The default is the slowest flagged
  // bottleneck, then the slowest real wait, never time between visits.
  const current =
    rows.find((b) => b.activity === selected) ??
    rows.find((b) => b.is_bottleneck && !b.too_few_events && !isNotQueue(b)) ??
    rows.find((b) => !isNotQueue(b)) ??
    rows[0];
  // Keep a deep-linked row visible even when it is below the top ten.
  const currentIndex = current ? rows.indexOf(current) : -1;
  const visibleRows = showAll || currentIndex >= TOP ? rows : rows.slice(0, TOP);

  const handoffs = useMemo(
    () =>
      current
        ? waitingTimes
            .filter((w) => w.target === current.activity)
            .sort((a, b) => b.frequency - a.frequency)
            .slice(0, 3)
        : [],
    [current, waitingTimes],
  );

  // Wait and work can only be told apart with start times.
  const singleTimestamp = !!queueData?.per_activity.some((qa) => qa.wait_decomposition.processing_measured === false);

  useLogHeaderActions(
    eventLogId ? <LogExportShare eventLogId={eventLogId} analysis="bottlenecks" filters={filters} /> : null,
    [eventLogId, filters, flagged],
    flagged > 0
      ? {
          performance: (
            <Pill tone="critical" shape="count" aria-label={`${plural(flagged, 'bottleneck')}`}>
              {flagged}
            </Pill>
          ),
        }
      : undefined,
  );

  const { track, dialog: trackDialog } = useTrackInitiative(eventLog?.project_id);
  const trackAsInitiative = (b: Bottleneck) => track(bottleneckPrefill(b, eventLogId));

  // The slow tail: cases that waited longer than the median before the
  // step. It lands as a filter chip on the Cases view (P2-6).
  const addChip = useFilterStore((s) => s.addChip);
  const showSlowCases = (b: Bottleneck) => {
    if (!eventLogId) return;
    // Scoped to Cases: it goes when you leave, so this page's numbers stay
    // on the whole log when you come back.
    addChip({ ...slowWaitChip(b.activity, b.median_duration, 'the median'), scope: 'cases' });
    navigate(`/process/${eventLogId}?tab=cases`);
  };

  const downloadCsv = async () => {
    if (!eventLogId) return;
    setDownloading(true);
    try {
      await mining.exportCsv(eventLogId, 'bottlenecks', filters);
    } catch {
      addNotification({ type: 'error', title: 'CSV export failed' });
    } finally {
      setDownloading(false);
    }
  };

  const minRuns = bottlenecks?.min_events_to_rate ?? 5;
  const dbsm = current ? dbsmByActivity.get(current.activity) : undefined;

  return (
    <div className="flex flex-col gap-3.5">
      {trackDialog}
      {singleTimestamp && view !== 'automation' && (
        <div className="flex flex-wrap items-center gap-2.5 self-end rounded-[9px] border border-info/30 bg-info/10 py-[7px] pl-3 pr-2 text-[13px] text-info">
          <Info size={15} aria-hidden className="shrink-0" />
          <span>Wait and work are measured together: this log has one timestamp per event.</span>
          {eventLog?.project_id && (
            <ButtonLink
              to={`/upload/${eventLog.project_id}`}
              size="sm"
              className="h-7 rounded-[7px] border-info/30 px-2.5 text-[12px] font-medium text-info"
              title="Upload the log again with a start-time column mapped"
            >
              Map start time
            </ButtonLink>
          )}
        </div>
      )}

      {view === 'list' && (error && !bottlenecksLoading ? (
        <EmptyState
          title="Bottlenecks could not be loaded"
          description={error}
          action={<Button onClick={() => eventLogId && fetchBottlenecks(eventLogId, filters)}>Try again</Button>}
        />
      ) : (
        <div className="flex flex-wrap items-start gap-3.5">
          {/* Where cases wait */}
          <section
            aria-labelledby="bt-h"
            className="min-w-0 flex-[1_1_560px] overflow-hidden rounded-xl border border-line bg-surface-2"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2 px-4 pb-3 pt-4">
              <div className="flex flex-col gap-[3px]">
                <h2 id="bt-h" className="text-[16px] font-semibold text-fg">
                  Where cases wait
                </h2>
                <span className="text-[12px] text-fg-muted">
                  Average time from the previous step. Flagged steps first, worst first, then the longest waits. Select a row to dig in.
                </span>
              </div>
              <Button size="sm" className="h-[30px] text-[12px]" onClick={downloadCsv} disabled={downloading}>
                {downloading ? 'Downloading…' : 'Download CSV'}
              </Button>
            </div>
            {bottlenecksLoading ? (
              <div className="flex flex-col gap-2 px-4 pb-4" aria-label="Loading bottlenecks">
                {Array.from({ length: 8 }).map((_, i) => (
                  <div key={i} className="skeleton h-9" />
                ))}
              </div>
            ) : rows.length === 0 ? (
              <EmptyState
                variant="inline"
                title="No activities to rate"
                description="The log needs at least two events per case to measure waits."
              />
            ) : (
              <Table minWidth={620} className="table-fixed">
                <colgroup>
                  <col className="w-[26%]" />
                  <col className="w-[36%]" />
                  <col className="w-[14%]" />
                  <col className="w-[11%]" />
                  <col className="w-[13%]" />
                </colgroup>
                <thead>
                  <tr>
                    <th scope="col">Activity</th>
                    <th scope="col">Average wait</th>
                    <th scope="col" className="!text-right">
                      Median
                    </th>
                    <th scope="col" className="!text-right">
                      Runs
                    </th>
                    <th scope="col">Flag</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleRows.map((b) => {
                    const flag = flagOf(b);
                    const on = current?.activity === b.activity;
                    return (
                      <tr key={b.activity} className={clsx(on && 'bg-accent-soft')}>
                        <th scope="row" className="!py-1.5 !pl-2.5">
                          <button
                            type="button"
                            onClick={() => setSelected(b.activity)}
                            aria-pressed={on}
                            className="min-h-9 w-full truncate rounded-md px-1.5 text-left text-[14px] font-medium text-fg"
                            title={b.activity}
                          >
                            {b.activity}
                          </button>
                        </th>
                        <td className="!py-1.5">
                          <div className="flex items-center gap-2.5">
                            <span className="min-w-[62px] font-mono">{formatDuration(b.avg_duration)}</span>
                            <span aria-hidden className="h-2 flex-1 overflow-hidden rounded-[3px] bg-tint">
                              <span
                                className={clsx('block h-2', FLAG_BAR[flag])}
                                style={{ width: `${Math.max(1, (b.avg_duration / maxAvg) * 100).toFixed(1)}%` }}
                              />
                            </span>
                          </div>
                        </td>
                        <td className={clsx(num, '!py-1.5 text-fg-secondary')}>{formatDuration(b.median_duration)}</td>
                        <td className={clsx(num, '!py-1.5 text-fg-secondary')}>{b.frequency.toLocaleString()}</td>
                        <td className="!py-1.5">
                          <span
                            title={
                              flag === 'between'
                                ? 'Reached after the case had ended. Time between visits is never flagged.'
                                : flag === 'routine' || flag === 'transfer' || flag === 'end'
                                ? 'The wait before this step is not a queue, so it is never flagged.'
                                : flag === 'few'
                                ? `Only ${b.frequency} measured ${b.frequency === 1 ? 'time' : 'times'}. Activities need ${minRuns} or more to be rated.`
                                : 'Rated by the average wait against all rated activities: critical above the 95th percentile, high above the 90th, medium above the 75th.'
                            }
                          >
                            <FlagPill flag={flag} />
                          </span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            )}
            {rows.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-divider px-4 py-2.5 text-[12px] text-fg-muted">
                <span>
                  {visibleRows.length < rows.length ? `Top ${visibleRows.length} of ${plural(rows.length, 'activity', 'activities')}.` : `All ${plural(rows.length, 'activity', 'activities')}.`}{' '}
                  "{FLAG_LABEL.few}" rows have fewer than {minRuns} measured waits, too few to flag with confidence.
                </span>
                {rows.length > TOP && (
                  <button
                    type="button"
                    onClick={() => setShowAll((v) => !v)}
                    className="font-medium text-fg-secondary hover:text-fg"
                  >
                    {showAll ? 'Show top 10' : 'Show all'}
                  </button>
                )}
              </div>
            )}
            {returnVisits.length > 0 && !bottlenecksLoading && (
              <Callout
                className="m-4 mt-0"
                action={
                  <button
                    type="button"
                    className={calloutButtonClass()}
                    aria-pressed={includeReturns}
                    onClick={() => setIncludeReturns((v) => !v)}
                  >
                    {includeReturns ? 'Leave them out' : 'Include them in the ranking'}
                  </button>
                }
              >
                <span className="block font-medium">Time until cases come back, not a queue</span>
                <span className="block">
                  {includeReturns
                    ? 'These steps come after the case had ended, for example a patient released and later coming back. They are in the list because you included them. They are never flagged, and shortening them is not a saving.'
                    : 'These steps come after the case had ended, for example a patient released and later coming back. The time before them is spent between visits, so they are not in the list above.'}
                </span>
                <ul className="m-0 mt-1.5 flex list-disc flex-col gap-0.5 pl-5">
                  {returnVisits.map((r) => (
                    <li key={r.activity}>
                      <span className="font-medium">{r.activity}</span>, {formatDuration(r.avg_duration)} later on
                      average, {plural(r.frequency, 'time')}.{r.reason ? ` ${r.reason}.` : ''}
                    </li>
                  ))}
                </ul>
              </Callout>
            )}
            {!bottlenecksLoading && (
              <>
                <NotQueueCallout
                  title={routineSteps[0]?.label ?? 'Scheduled or routine steps'}
                  items={routineSteps}
                  included={includeRoutine}
                  onToggle={() => setIncludeRoutine((v) => !v)}
                  why="These steps happen on a schedule, like a lab test taken at intervals. The wait before them is the schedule, not a queue."
                />
                <NotQueueCallout
                  title={transferSteps[0]?.label ?? 'Moves between units, not delays'}
                  items={transferSteps}
                  included={includeTransfers}
                  onToggle={() => setIncludeTransfers((v) => !v)}
                  why="Someone on the team marked these steps as moves between units."
                />
                <NotQueueCallout
                  title={bottlenecks?.ending_label ?? endingSteps[0]?.label ?? 'Time until the case ends'}
                  items={endingSteps}
                  included={includeEndings}
                  onToggle={() => setIncludeEndings((v) => !v)}
                  why="These steps end most cases, and the wait before them is far longer than the usual step. That is the case staying open until it is done, like a patient's stay before release. Part of it is treatment or work, so it is not a queue to cut."
                />
                {eventLogId && (
                  <p className="m-4 mt-0 text-[12px] text-fg-muted">
                    <Link
                      to={`/step-roles/${eventLogId}`}
                      className="font-medium text-fg-secondary underline-offset-2 hover:text-fg hover:underline"
                    >
                      Not a delay? Set step roles
                    </Link>{' '}
                    to mark scheduled steps and moves between units.
                  </p>
                )}
              </>
            )}
          </section>

          {/* Selected activity */}
          {current && eventLogId && !bottlenecksLoading && (
            <aside
              aria-label="Selected activity"
              className="flex min-w-[280px] flex-[0_1_340px] flex-col gap-[18px] rounded-xl border border-line bg-surface-2 p-[18px] max-sm:min-w-0 max-sm:flex-[1_1_100%]"
            >
              <div className="flex flex-col gap-1.5">
                <span className="self-start">
                  <FlagPill flag={flagOf(current)} long />
                </span>
                <h2 className="break-words text-[20px] font-semibold tracking-[-0.02em] text-fg">{current.activity}</h2>
                <span className="text-[13px] leading-[1.5] text-fg-secondary">
                  Waits {formatDuration(current.avg_duration)} on average, {formatDuration(current.median_duration)} at the
                  median, across {plural(current.frequency, 'run')}.
                  {dbsm && ` Bottleneck score ${dbsm.dbsm_score} of 100, rank ${dbsm.rank}.`}
                </span>
              </div>

              {isNotQueue(current) ? (
                <div className="rounded-[10px] bg-surface-0 p-3.5 text-[13px] leading-[1.5] text-fg-secondary">
                  <span className="block font-semibold text-fg">
                    {flagOf(current) === 'end' && bottlenecks?.ending_label
                      ? bottlenecks.ending_label
                      : NOT_QUEUE_TEXT[flagOf(current) as 'between' | 'routine' | 'transfer' | 'end'].title}
                  </span>
                  {NOT_QUEUE_TEXT[flagOf(current) as 'between' | 'routine' | 'transfer' | 'end'].body}
                </div>
              ) : (
                <WhatIfBox
                  eventLogId={eventLogId}
                  activity={current.activity}
                  simulateHref={`/simulate/${eventLogId}?focus=${encodeURIComponent(current.activity)}&kind=des`}
                />
              )}

              <div className="flex flex-col gap-1.5">
                <span className="text-[12px] font-medium text-fg-secondary">Main hand-offs into this step</span>
                {handoffs.length === 0 ? (
                  <span className="text-[13px] text-fg-muted">No hand-offs recorded.</span>
                ) : (
                  handoffs.map((h) => (
                    <div key={h.source} className="flex min-h-[26px] items-center gap-2 text-[13px]">
                      <span className="min-w-0 flex-1 truncate" title={h.source}>
                        from {h.source}
                      </span>
                      <span className="font-mono text-fg-secondary">{h.frequency.toLocaleString()}×</span>
                      <span className="w-16 text-right font-mono">{formatDuration(h.avg_waiting)}</span>
                    </div>
                  ))
                )}
              </div>

              <div className="flex flex-col gap-2">
                {!isNotQueue(current) && (
                  <>
                    <Button
                      variant="primary"
                      size="lg"
                      className="w-full text-[13px]"
                      onClick={() => trackAsInitiative(current)}
                      lockReason={writeLock}
                      disabled={!eventLog?.project_id}
                    >
                      Track as initiative
                    </Button>
                    <LockNote reason={writeLock} />
                  </>
                )}
                <Button
                  size="lg"
                  className="w-full text-[13px]"
                  onClick={() => showSlowCases(current)}
                  title={`Open the cases that waited longer than the median (${formatDuration(current.median_duration)}) before this step`}
                >
                  Show these cases
                </Button>
                <span className="-mt-1 text-center text-[12px] text-fg-muted">
                  Opens Cases with the ones that waited over {formatDuration(current.median_duration)}, the median. The
                  filter stays on Cases and clears when you leave.
                </span>
                <div className="flex gap-2">
                  <ButtonLink
                    to={`/process/${eventLogId}?tab=map&activity=${encodeURIComponent(current.activity)}`}
                    size="lg"
                    className="flex-1 text-[13px]"
                  >
                    Show on map
                  </ButtonLink>
                  <Button
                    size="lg"
                    className="flex-1 text-[13px]"
                    onClick={() =>
                      askAI(
                        `Why do cases wait so long before "${current.activity}"? The average is ${formatDuration(current.avg_duration)} and the median ${formatDuration(current.median_duration)} over ${plural(current.frequency, 'run')}. What could cut it?`,
                      )
                    }
                  >
                    Explain with AI
                  </Button>
                </div>
              </div>
            </aside>
          )}
        </div>
      ))}

      {view === 'timing' && <QueueAnalysis data={queueData} loading={queueLoading} />}

      {view === 'timing' && waitingTimes.length > 0 && (
        <Card aria-labelledby="wt-h">
          <CardHeader
            id="wt-h"
            title="Waits between steps"
            subtitle="Time between two steps that follow each other in a case. With one timestamp per event it includes the work on the second step."
          />
          <Table minWidth={520}>
            <thead>
              <tr>
                <th scope="col">From</th>
                <th scope="col">To</th>
                <th scope="col" className="!text-right">
                  Average
                </th>
                <th scope="col" className="!text-right">
                  Longest
                </th>
                <th scope="col" className="!text-right">
                  Times
                </th>
              </tr>
            </thead>
            <tbody>
              {[...waitingTimes]
                .sort((a, b) => b.avg_waiting - a.avg_waiting)
                .slice(0, 25)
                .map((wt) => (
                  <tr key={`${wt.source}->${wt.target}`}>
                    <th scope="row">{wt.source}</th>
                    <td>{wt.target}</td>
                    <td className={num}>{formatDuration(wt.avg_waiting)}</td>
                    <td className={num}>{formatDuration(wt.max_waiting)}</td>
                    <td className={num}>{wt.frequency.toLocaleString()}</td>
                  </tr>
                ))}
            </tbody>
          </Table>
        </Card>
      )}

      {view === 'timing' && eventLogId && <CaseGantt eventLogId={eventLogId} />}

      {view === 'automation' && eventLogId && <AutomationCandidates eventLogId={eventLogId} />}
    </div>
  );
}
