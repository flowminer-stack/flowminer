import { useEffect, useMemo, useState } from 'react';
import advancedAnalyses, { type StaffAssignment as Assignment, type StaffAssignmentResponse } from '@/api/advancedAnalyses';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { EmptyState, SegmentedControl, Table, num } from '@/components/ui';
import { AnalysisHeaderActions } from './analysisHeader';
import {
  DetailHeader,
  DetailInset,
  RankBar,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  rankedRowClass,
} from '@/components/patterns';
import { AnalysisCard, Note, RequestError, RequestProgress, pct, useRequest } from './analysisKit';
import { plural } from '@/utils/format';

interface Props { eventLogId: string; }

// The service returns at most this many (activity, person) pairs.
const PAIR_CAP = 500;

export default function StaffAssignment({ eventLogId }: Props) {
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const req = useRequest<StaffAssignmentResponse>(eventLogId, fKey ? `r006_staff::${fKey}` : 'r006_staff');
  const [view, setView] = useState<'activity' | 'person'>('activity');
  const [selected, setSelected] = useState(0);
  const load = () => req.run(() => advancedAnalyses.staffAssignment(eventLogId, filters), 'Could not load who does what.');
  useEffect(() => {
    if (!req.data && !req.loading && !req.error) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, fKey]);

  const byActivity = useMemo(() => {
    const out = new Map<string, Assignment[]>();
    for (const a of req.data?.assignments ?? []) {
      const list = out.get(a.activity) ?? [];
      list.push(a);
      out.set(a.activity, list);
    }
    return [...out.entries()].sort((a, b) => b[1][0].activity_total - a[1][0].activity_total);
  }, [req.data]);

  // Per person, the activity they spend the most events on (the service's
  // "primary" field is where they do the largest share, a different question).
  const byPerson = useMemo(() => {
    const out = new Map<string, Assignment[]>();
    for (const a of req.data?.assignments ?? []) {
      const list = out.get(a.resource) ?? [];
      list.push(a);
      out.set(a.resource, list);
    }
    return [...out.entries()]
      .map(([resource, list]) => {
        const sorted = [...list].sort((x, y) => y.event_count - x.event_count);
        const events = sorted.reduce((s, a) => s + a.event_count, 0);
        return { resource, sorted, events };
      })
      .sort((x, y) => y.events - x.events);
  }, [req.data]);

  if (req.loading) return <RequestProgress label="Counting who does each activity" elapsedSec={req.elapsedSec} />;
  if (req.error) return <RequestError message={req.error} onRetry={load} />;
  if (!req.data) return null;
  if (req.data.reason || req.data.assignments.length === 0) {
    return (
      <EmptyState
        title={req.data.reason === 'no resource column' ? 'No resource column' : 'No assignments found'}
        description={
          req.data.reason === 'no resource column'
            ? 'This log has no resource column, so there is no one to assign.'
            : 'No person did any activity at least three times.'
        }
      />
    );
  }

  const maxEvents = byActivity[0]?.[1][0].activity_total || 1;
  const sel = byActivity[Math.min(selected, Math.max(0, byActivity.length - 1))];

  return (
    <div className="flex flex-col gap-3.5">
      <Note>
        For each activity, the people who did it and their share of its events. Pairs with fewer than three events
        are left out, so small shares may not add up to 100%. This counts what happened in the log. It says nothing
        about who is allowed or best suited to do the work.
        {req.data.assignments.length >= PAIR_CAP && ` Only the first ${PAIR_CAP} activity and person pairs, in activity name order, are shown.`}
      </Note>
      <AnalysisHeaderActions>
        <SegmentedControl
          label="Group by"
          variant="muted"
          value={view}
          onChange={setView}
          options={[{ value: 'activity', label: 'By activity' }, { value: 'person', label: 'By person' }]}
        />
      </AnalysisHeaderActions>

      {view === 'activity' ? (
        <RankedListDetail
          list={
            <RankedListCard id="staff-h" title="Activities, busiest first" subtitle="Select an activity to see who does it.">
              <Table minWidth={460}>
                <thead>
                  <tr>
                    <th scope="col" className="w-[40%]">Activity</th>
                    <th scope="col">Events</th>
                    <th scope="col" className="!text-right">People</th>
                  </tr>
                </thead>
                <tbody>
                  {byActivity.map(([activity, list], i) => {
                    const on = sel?.[0] === activity;
                    return (
                      <tr key={activity} className={rankedRowClass(on)}>
                        <td className="!py-1.5">
                          <RowSelectButton selected={on} onSelect={() => setSelected(i)}>{activity}</RowSelectButton>
                        </td>
                        <td>
                          <div className="flex items-center gap-2.5">
                            <RankBar share={list[0].activity_total / maxEvents} tone="ink" />
                            <span className="min-w-[56px] text-right font-mono text-fg-secondary">{list[0].activity_total.toLocaleString()}</span>
                          </div>
                        </td>
                        <td className={num + ' text-fg-secondary'}>{list.length}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            </RankedListCard>
          }
          detailLabel="Selected activity"
          detail={
            sel && (
              <>
                <DetailHeader eyebrow="Activity" title={sel[0]}>
                  {plural(sel[1][0].activity_total, 'event')}, done by {sel[1].length} {sel[1].length === 1 ? 'person' : 'people'} with three or more.
                </DetailHeader>
                <DetailInset title="Who does it">
                  <ul className="m-0 flex max-h-[420px] list-none flex-col gap-2.5 overflow-y-auto p-0 pr-1">
                    {sel[1].map((a) => (
                      <li key={a.resource} className="flex flex-col gap-1 text-[13px]">
                        <span className="flex justify-between gap-2">
                          <span className="truncate text-fg" title={a.resource}>{a.resource}</span>
                          <span className="shrink-0 font-mono text-fg-secondary">{pct(a.confidence)} ({a.event_count.toLocaleString()})</span>
                        </span>
                        <RankBar share={a.confidence} tone="ink" />
                      </li>
                    ))}
                  </ul>
                </DetailInset>
              </>
            )
          }
        />
      ) : (
        <AnalysisCard title="People, busiest first" padded={false}>
          <Table minWidth={560}>
            <thead>
              <tr>
                <th scope="col">Person</th>
                <th scope="col" className="!text-right">Events</th>
                <th scope="col" className="!text-right">Activities</th>
                <th scope="col">Most of their work</th>
              </tr>
            </thead>
            <tbody>
              {byPerson.map((p) => (
                <tr key={p.resource}>
                  <th scope="row" className="text-fg">{p.resource}</th>
                  <td className={num + ' text-fg-secondary'}>{p.events.toLocaleString()}</td>
                  <td className={num + ' text-fg-secondary'}>{p.sorted.length}</td>
                  <td className="text-fg-secondary">
                    {p.sorted[0].activity}{' '}
                    <span className="font-mono text-fg-muted">{pct(p.sorted[0].event_count / p.events)}</span> of their events
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </AnalysisCard>
      )}
    </div>
  );
}
