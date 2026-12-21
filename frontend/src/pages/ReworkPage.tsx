import { useEffect, useState, useMemo, useCallback } from 'react';
import { useTrackInitiative } from '@/components/Value/InitiativeDialog';
import { useParams, Link } from 'react-router-dom';
import { Download, Repeat } from 'lucide-react';
import { useActiveProcessFilter, filterKey, useFilterStore } from '@/store/filterStore';
import { useEventLogData } from '@/hooks/useProcessMining';
import { mining } from '@/api/client';
import ErrorState from '@/components/common/ErrorState';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import type { ReworkResponse, ActivityRework, LogSettings, StepRole } from '@/types';
import { clearForEventLog, getCached, setCached } from '@/store/analysisCache';
import { eventLogs } from '@/api/client';
import { useUIStore } from '@/store';
import { errorMessage } from '@/components/Project/workspaceMetrics';
import {
  clearBrowserMarks,
  isExpectedRole,
  readBrowserMarks,
  roleForMark,
  rolesForBrowserMarks,
} from '@/components/Rework/expectedRepeats';
import { Button, EmptyState, LockNote, Pill, SegmentedControl, Table, buttonClasses, num } from '@/components/ui';
import { useLogHeaderActions } from '@/components/Layout/LogFrame';
import LogExportShare from '@/components/Filters/LogExportShare';
import {
  Callout,
  calloutButtonClass,
  DetailActions,
  DetailHeader,
  DetailInset,
  RankBar,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  SummaryStrip,
  rankedRowClass,
} from '@/components/patterns';
import { useWriteLock } from '@/store/authStore';
import { plural } from '@/utils/format';

/** rework_rate arrives as a percentage (65.9), not a share. */
function pct(v: number): string {
  return `${v.toFixed(1)}%`;
}

/** "about 20 to 30%", "up to 30%" from under 1%, or "under 1%" and "about 4%" when the ends meet. */
function rangeText(low: number, high: number): string {
  const round = (v: number) => (v < 1 ? 'under 1' : String(Math.round(v)));
  const a = round(low);
  const b = round(high);
  if (a === b) return a === 'under 1' ? 'under 1%' : `about ${a}%`;
  if (a === 'under 1') return `up to ${b}%`;
  return `about ${a} to ${b}%`;
}

function downloadCsv(name: string, rows: ActivityRework[]) {
  const esc = (s: string) => (/[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s);
  const lines = [
    'activity,cases_with_repeats,repeat_rate_pct,avg_repeats,runs,status',
    ...rows.map((r) =>
      [
        esc(r.activity),
        r.cases_with_rework,
        r.rework_rate.toFixed(2),
        r.avg_repetitions.toFixed(2),
        r.total_occurrences,
        isExpectedRole(r.step_role) ? 'expected' : 'rework',
      ].join(','),
    ),
  ];
  const url = URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export default function ReworkPage() {
  const writeLock = useWriteLock();
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const { eventLog } = useEventLogData(eventLogId);
  const addChip = useFilterStore((s) => s.addChip);

  // The filter chips scope this page (A-007); the cache key includes them.
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  // Steps repeated by design (regular lab tests) are left out unless counted.
  const [includeRoutine, setIncludeRoutine] = useState(false);
  const cacheKey = (fKey ? `rework::${fKey}` : 'rework') + (includeRoutine ? '::routine' : '');

  const cached = eventLogId ? getCached<ReworkResponse>(eventLogId, cacheKey) : null;
  const [data, setData] = useState<ReworkResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);
  const [retryCount, setRetryCount] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const addNotification = useUIStore((s) => s.addNotification);
  // The log's step roles: who marked what. The Rework page's "expected"
  // mark is the role "routine" (E4, UX evaluation 3).
  const [settings, setSettings] = useState<LogSettings | null>(null);
  const [savingRole, setSavingRole] = useState(false);
  const [browserMarks, setBrowserMarks] = useState<string[]>([]);
  const [scoping, setScoping] = useState(false);
  const [scopeNote, setScopeNote] = useState<string | null>(null);

  const retry = useCallback(() => {
    setError(null);
    setLoading(true);
    setRetryCount((c) => c + 1);
  }, []);

  useEffect(() => {
    if (!eventLogId) return;
    if (retryCount === 0) {
      const existing = getCached<ReworkResponse>(eventLogId, cacheKey);
      if (existing) {
        setData(existing);
        setLoading(false);
        return;
      }
    }
    setLoading(true);
    setError(null);
    mining
      .getRework(eventLogId, filters, includeRoutine)
      .then((d) => {
        setCached(eventLogId, cacheKey, d);
        setData(d);
      })
      .catch((e) =>
        setError(e?.response?.data?.detail ?? (e instanceof Error ? e.message : 'Failed to load rework data')),
      )
      .finally(() => setLoading(false));
  }, [eventLogId, retryCount, cacheKey]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    setBrowserMarks(readBrowserMarks(eventLogId));
    eventLogs
      .getSettings(eventLogId)
      .then((st) => !cancelled && setSettings(st))
      .catch(() => !cancelled && setSettings(null));
    return () => {
      cancelled = true;
    };
  }, [eventLogId]);

  const roleRows = useMemo(() => new Map((settings?.step_roles ?? []).map((r) => [r.activity, r])), [settings]);

  const saveRoles = useCallback(
    async (roles: Record<string, StepRole | null>, done: string) => {
      if (!eventLogId || writeLock) return false;
      setSavingRole(true);
      try {
        const next = await eventLogs.updateSettings(eventLogId, { activity_roles: roles });
        setSettings(next);
        // Rework, findings and Blueprint all change with the role.
        clearForEventLog(eventLogId);
        retry();
        addNotification({ type: 'success', title: done });
        return true;
      } catch (e) {
        addNotification({ type: 'error', title: errorMessage(e, 'Could not save the step role') });
        return false;
      } finally {
        setSavingRole(false);
      }
    },
    [eventLogId, writeLock, retry, addNotification],
  );

  const markExpected = useCallback(
    (activity: string, expected: boolean) => {
      if (writeLock) {
        addNotification({ type: 'info', title: writeLock });
        return;
      }
      const role = roleForMark(expected, roleRows.get(activity));
      if (role === undefined) return;
      void saveRoles(
        { [activity]: role },
        expected
          ? `"${activity}" is now a scheduled or routine step for everyone using this log`
          : `"${activity}" counts as rework again`,
      );
    },
    [writeLock, roleRows, saveRoles, addNotification],
  );

  const saveBrowserMarks = useCallback(async () => {
    if (!eventLogId) return;
    const roles = rolesForBrowserMarks(browserMarks, settings?.step_roles ?? []);
    const ok =
      Object.keys(roles).length === 0 ||
      (await saveRoles(roles, `Saved ${plural(Object.keys(roles).length, 'expected repeat')} for everyone`));
    if (ok) {
      clearBrowserMarks(eventLogId);
      setBrowserMarks([]);
    }
  }, [eventLogId, browserMarks, settings, saveRoles]);

  const dropBrowserMarks = useCallback(() => {
    if (!eventLogId) return;
    clearBrowserMarks(eventLogId);
    setBrowserMarks([]);
  }, [eventLogId]);

  // Only steps that repeat somewhere, highest share first.
  const rows = useMemo(
    () =>
      [...(data?.activities ?? [])]
        .filter((a) => a.cases_with_rework > 0)
        .sort((a, b) => b.rework_rate - a.rework_rate),
    [data],
  );
  const neverRepeat = (data?.activities.length ?? 0) - rows.length;
  const current = rows.find((r) => r.activity === selected) ?? rows[0] ?? null;
  const loops = useMemo(
    () => Object.fromEntries((data?.self_loops ?? []).map((l) => [l.activity, l.count])),
    [data],
  );

  useLogHeaderActions(
    eventLogId ? (
      <LogExportShare
        eventLogId={eventLogId}
        items={
          data && rows.length > 0
            ? [
                {
                  label: 'Rework CSV',
                  icon: Download,
                  onSelect: () => downloadCsv(`rework_${eventLog?.name ?? eventLogId}.csv`, rows),
                },
              ]
            : []
        }
      />
    ) : null,
    [eventLogId, data, rows, eventLog?.name],
  );

  const { track, dialog: trackDialog } = useTrackInitiative(eventLog?.project_id);
  const trackFix = useCallback(
    (row: ActivityRework) => {
      if (!eventLog?.project_id) return;
      // The step's own rework rate, which "Measure again" reads the same way.
      track({
        name: `Reduce rework on "${row.activity}"`,
        description: `"${row.activity}" is repeated in ${plural(row.cases_with_rework, 'case')} (${row.rework_rate.toFixed(1)}% of cases).`,
        metric: 'activity_rework_rate',
        baseline_value: row.rework_rate,
        target_value: Math.max(0, row.rework_rate / 2),
        event_log_id: eventLogId,
        scope: { activity: row.activity },
      });
    },
    [eventLog?.project_id, eventLogId, track],
  );

  // The filter language has no "runs twice" test, so the scope is built from
  // the case list: each case's path says how often the step ran.
  const scopeToRepeats = useCallback(
    async (activity: string) => {
      if (!eventLogId) return;
      setScoping(true);
      setScopeNote(null);
      try {
        const res = await mining.getCases(eventLogId, filters);
        const ids = res.cases
          .filter((c) => (c.variant ?? '').split(' → ').filter((s) => s === activity).length > 1)
          .map((c) => c.case_id);
        if (ids.length === 0) {
          setScopeNote('No case in the loaded list repeats this step.');
          return;
        }
        const partial = res.cases.length < res.total_cases;
        addChip({
          type: 'case',
          label: `Repeats ${activity} (${ids.length.toLocaleString()}${partial ? ' of the first ' + res.cases.length.toLocaleString() : ''})`,
          payload: { case_ids: ids },
        });
        setScopeNote(
          partial
            ? `Scoped to ${plural(ids.length, 'case')}. Only the first ${res.cases.length.toLocaleString()} of ${plural(res.total_cases, 'case')} ${res.total_cases === 1 ? 'was' : 'were'} checked.`
            : `Scoped to ${plural(ids.length, 'case')}. The filter applies across this log's pages.`,
        );
      } catch {
        setScopeNote('The case list could not be loaded, so nothing was scoped.');
      } finally {
        setScoping(false);
      }
    },
    [eventLogId, filters, addChip],
  );

  if (loading) {
    return (
      <div role="status" className="flex min-h-[40vh] flex-col items-center justify-center gap-3 text-[13px] text-fg-secondary">
        <LoadingSpinner size="md" />
        Finding steps that repeat…
      </div>
    );
  }
  if (error) return <ErrorState message={error} onRetry={retry} />;
  if (!data) return null;

  const routine = data.routine_repeats ?? [];
  const routineNames = routine
    .map((r) => {
      const who = roleRows.get(r.activity);
      return who?.source === 'person' ? `${r.activity} (marked by ${who.set_by ?? 'a person'})` : r.activity;
    })
    .join(', ');
  const routineNote = routine.length > 0 && (
    <Callout
      action={
        <button
          type="button"
          className={calloutButtonClass()}
          aria-pressed={includeRoutine}
          onClick={() => setIncludeRoutine((v) => !v)}
        >
          {includeRoutine ? 'Leave them out' : 'Count them as rework'}
        </button>
      }
    >
      <span className="block font-medium">{data.routine_repeat_label ?? 'Repeated by design, like regular lab tests'}</span>
      <span className="block">
        {includeRoutine
          ? `${routineNames} are repeated by design or marked as expected. They are counted as rework below because you included them.`
          : `${routineNames} are repeated by design, like a measurement taken at intervals, or marked as expected. They are not counted as rework. With them, ${pct(data.overall_rework_rate_with_routine ?? data.overall_rework_rate)} of cases would repeat a step.`}
      </span>
    </Callout>
  );

  const transfers = data.transfers ?? [];
  const transferNote = transfers.length > 0 && (
    <Callout>
      <span className="block font-medium">{data.transfer_label ?? 'Moves between units, not rework'}</span>
      <span className="block">
        {includeRoutine
          ? `${transfers.map((r) => r.activity).join(', ')} are moves between units, set in this log's step roles. They are counted as rework below because you included them.`
          : `${transfers.map((r) => r.activity).join(', ')} are moves between units, set in this log's step roles. Moving a case again is not rework, so they are left out.`}
      </span>
    </Callout>
  );
  const rolesLink = eventLogId && (
    <p className="m-0 text-[12px] text-fg-muted">
      <Link
        to={`/step-roles/${eventLogId}`}
        className="font-medium text-fg-secondary underline-offset-2 hover:text-fg hover:underline"
      >
        Not rework? Set step roles
      </Link>{' '}
      to mark scheduled steps, moves between units and returns.
    </p>
  );

  const pendingMarks = browserMarks.filter((a) => roleRows.has(a) && !isExpectedRole(roleRows.get(a)?.role));
  const migrateNote = settings && pendingMarks.length > 0 && (
    <Callout
      action={
        <span className="flex flex-wrap gap-2">
          <Button size="sm" variant="primary" lockReason={writeLock} disabled={savingRole} onClick={() => void saveBrowserMarks()}>
            Save for everyone
          </Button>
          <Button size="sm" variant="ghost" onClick={dropBrowserMarks}>
            Discard
          </Button>
        </span>
      }
    >
      <span className="block font-medium">Marks kept in this browser</span>
      <span className="block">
        Earlier, you marked {pendingMarks.map((a) => `"${a}"`).join(', ')} as expected in this browser only, and no
        number used it. Save {pendingMarks.length === 1 ? 'it' : 'them'} as scheduled or routine steps so rework rates,
        findings and Blueprint leave {pendingMarks.length === 1 ? 'it' : 'them'} out for everyone.
      </span>
      <LockNote reason={writeLock} />
    </Callout>
  );

  const top = rows.slice(0, 2);
  const rateOf = (a: ActivityRework) => (a.total_cases ? (a.cases_with_rework / a.total_cases) * 100 : a.rework_rate);

  return (
    <div className="flex flex-col gap-3.5">
      {trackDialog}
      <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />
      {migrateNote}
      {routineNote}
      {transferNote}
      {rolesLink}
      {rows.length === 0 ? (
        <EmptyState
          icon={Repeat}
          title="No step repeats within a case"
          description={
            routine.length > 0 || transfers.length > 0
              ? 'The only steps that repeat are repeated by design or are moves between units, so there is no rework to look at.'
              : 'Every activity runs at most once per case, so there is no rework to look at.'
          }
        />
      ) : (
        <RankedListDetail
          detailLabel="Selected activity"
          summary={
            <SummaryStrip
              ariaLabel="Rework summary"
              value={pct(data.overall_rework_rate)}
              label="of cases repeat a step"
              sub={`${data.cases_with_rework.toLocaleString()} of ${data.total_cases.toLocaleString()}`}
            >
              <p className="m-0">
                Most of it is {top.map((t) => t.activity).join(' and ')}
                {top.length > 1
                  ? `, which repeat in ${rangeText(rateOf(top[1]), rateOf(top[0]))} of cases.`
                  : `, which repeats in ${rangeText(rateOf(top[0]), rateOf(top[0]))} of cases.`}{' '}
                Repeats can be planned monitoring rather than errors, so mark the ones you expect and the rest stand
                out.
              </p>
            </SummaryStrip>
          }
          list={
            <RankedListCard
              id="rw-h"
              title="Steps that repeat"
              subtitle="Share of cases where the step runs more than once. Select a row to dig in."
              footer={
                neverRepeat > 0
                  ? `The other ${neverRepeat} ${neverRepeat === 1 ? 'activity never repeats' : 'activities never repeat'} within a case.`
                  : undefined
              }
            >
              <Table minWidth={600} className="[&_tr>:first-child]:!pl-2.5">
                <thead>
                  <tr>
                    <th scope="col" className="w-[24%] !pl-4">
                      Activity
                    </th>
                    <th scope="col" className="w-[36%]">
                      Cases with repeats
                    </th>
                    <th scope="col" className="w-[14%] !text-right">
                      Avg repeats
                    </th>
                    <th scope="col" className="w-[12%] !text-right">
                      Runs
                    </th>
                    <th scope="col" className="w-[14%]">
                      Status
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const isSel = current?.activity === r.activity;
                    const isExp = isExpectedRole(r.step_role) && roleRows.get(r.activity)?.source === 'person';
                    return (
                      <tr key={r.activity} className={rankedRowClass(isSel)}>
                        <th scope="row" className="!py-1.5">
                          <RowSelectButton selected={isSel} onSelect={() => setSelected(r.activity)}>
                            {r.activity}
                          </RowSelectButton>
                        </th>
                        <td className="!py-1.5">
                          <div className="flex items-center gap-2.5">
                            <span className="min-w-[50px] font-mono">{pct(r.rework_rate)}</span>
                            <RankBar share={r.rework_rate / 100} tone={isExp ? 'muted' : 'accent'} />
                            <span className="min-w-[32px] text-right font-mono text-fg-secondary">
                              {r.cases_with_rework.toLocaleString()}
                            </span>
                          </div>
                        </td>
                        <td className={`${num} !py-1.5 text-fg-secondary`}>{r.avg_repetitions.toFixed(2)}</td>
                        <td className={`${num} !py-1.5 text-fg-secondary`}>{r.total_occurrences.toLocaleString()}</td>
                        <td className="!py-1.5">
                          <Pill shape="tag" tone={isExp ? 'success' : r.routine_repeat ? 'info' : 'accent'}>
                            {isExp ? 'Expected' : r.routine_repeat ? 'By design' : 'Rework'}
                          </Pill>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            </RankedListCard>
          }
          detail={
            current && (
              <>
                <DetailHeader eyebrow="Activity" title={current.activity}>
                  Repeats in {plural(current.cases_with_rework, 'case')} ({pct(current.rework_rate)}),{' '}
                  {current.avg_repetitions.toFixed(2)} times on average.{' '}
                  {loops[current.activity]
                    ? `It runs twice in a row ${plural(loops[current.activity], 'time')}.`
                    : 'It never runs twice in a row.'}
                </DetailHeader>
                <DetailInset title="Is this repeat expected?">
                  <span className="text-[12.5px] leading-[1.45] text-fg-secondary">
                    Expected marks the step as scheduled or routine in this log&apos;s step roles. Rework rates,
                    findings and Blueprint then leave it out for everyone who uses this log.
                  </span>
                  <SegmentedControl
                    label="Expected or not"
                    variant="muted"
                    className="w-full [&>button]:flex-1 [&>button]:justify-center"
                    value={isExpectedRole(current.step_role) ? 'expected' : 'rework'}
                    onChange={(v) => {
                      if (!savingRole) markExpected(current.activity, v === 'expected');
                    }}
                    options={[
                      { value: 'rework', label: 'Treat as rework' },
                      { value: 'expected', label: 'Expected' },
                    ]}
                  />
                  {(() => {
                    const roleRow = roleRows.get(current.activity);
                    if (roleRow?.source !== 'person') return null;
                    return (
                      <span className="text-[12px] text-fg-muted">
                        Set by {roleRow.set_by ?? 'a person'} in the{' '}
                        <Link to={`/step-roles/${eventLogId}`} className="font-medium text-fg-secondary underline-offset-2 hover:underline">
                          step roles
                        </Link>
                        .
                      </span>
                    );
                  })()}
                  <LockNote reason={writeLock} />
                </DetailInset>
                {scopeNote && (
                  <p role="status" className="m-0 text-[12.5px] leading-[1.45] text-fg-secondary">
                    {scopeNote}
                  </p>
                )}
                <DetailActions
                  primary={
                    <Button variant="primary" disabled={scoping} onClick={() => scopeToRepeats(current.activity)}>
                      {scoping ? 'Finding cases…' : 'Scope to cases that repeat it'}
                    </Button>
                  }
                  secondary={[
                    <Link key="map" to={`/process/${eventLogId}?tab=map`} className={buttonClasses({ variant: 'secondary' })}>
                      Show on map
                    </Link>,
                    <Button
                      key="track"
                      variant="secondary"
                      onClick={() => trackFix(current)}
                      lockReason={writeLock}
                      disabled={!eventLog?.project_id}
                      title="Start an initiative to bring this rework down"
                    >
                      Track fix
                    </Button>,
                  ]}
                  note={<LockNote reason={writeLock} />}
                />
              </>
            )
          }
        />
      )}
    </div>
  );
}
