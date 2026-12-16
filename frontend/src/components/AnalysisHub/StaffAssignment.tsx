import { useEffect, useMemo, useState } from 'react';
import clsx from 'clsx';
import advancedAnalyses, { type StaffAssignment as Assignment, type StaffAssignmentResponse } from '@/api/advancedAnalyses';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { Note, RequestError, RequestProgress, pct, useRequest } from './analysisKit';

interface Props { eventLogId: string; }

// The service returns at most this many (activity, person) pairs.
const PAIR_CAP = 500;

export default function StaffAssignment({ eventLogId }: Props) {
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const req = useRequest<StaffAssignmentResponse>(eventLogId, fKey ? `r006_staff::${fKey}` : 'r006_staff');
  const [view, setView] = useState<'activity' | 'person'>('activity');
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
    return [...out.entries()];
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
      <p className="py-10 text-center text-[12px] text-fg-muted">
        {req.data.reason === 'no resource column'
          ? 'This log has no resource column, so there is no one to assign.'
          : 'No person did any activity at least three times.'}
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <Note>
        For each activity, the people who did it and their share of its events. Pairs with fewer than three events
        are left out, so small shares may not add up to 100%. This counts what happened in the log; it says nothing
        about who is allowed or best suited to do the work.
        {req.data.assignments.length >= PAIR_CAP && ` Only the first ${PAIR_CAP} activity and person pairs, in activity name order, are shown.`}
      </Note>
      <div className="flex gap-1 text-[11px]" role="tablist">
        {(['activity', 'person'] as const).map((v) => (
          <button
            key={v}
            role="tab"
            aria-selected={view === v}
            onClick={() => setView(v)}
            className={clsx(
              'rounded-md px-2.5 py-1 font-medium transition-colors',
              view === v ? 'bg-accent/10 text-accent' : 'text-fg-muted hover:bg-tint',
            )}
          >
            {v === 'activity' ? 'By activity' : 'By person'}
          </button>
        ))}
      </div>

      {view === 'activity' ? (
        <div className="grid gap-3 lg:grid-cols-2">
          {byActivity.map(([activity, list]) => (
            <div key={activity} className="rounded-lg border border-line bg-surface-2 p-3">
              <p className="mb-2 text-[11px] font-semibold text-fg">
                {activity} <span className="font-normal text-fg-faint">{list[0].activity_total.toLocaleString()} events</span>
              </p>
              <div className="space-y-1">
                {list.slice(0, 8).map((a) => (
                  <div key={a.resource} className="flex items-center gap-2 text-[10px]">
                    <span className="w-24 shrink-0 truncate text-fg-secondary" title={a.resource}>{a.resource}</span>
                    <div className="h-1.5 flex-1 rounded-full bg-surface-1">
                      <div className="h-1.5 rounded-full bg-accent" style={{ width: `${Math.max(2, a.confidence * 100)}%` }} />
                    </div>
                    <span className="w-16 shrink-0 text-right tabular-nums text-fg-muted">{pct(a.confidence)} ({a.event_count})</span>
                  </div>
                ))}
                {list.length > 8 && <p className="text-[10px] text-fg-faint">and {list.length - 8} more people</p>}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-line">
          <table className="w-full text-[11px]">
            <thead className="bg-surface-2 text-left text-fg-faint">
              <tr>
                <th className="px-3 py-2 font-medium">Person</th>
                <th className="px-3 py-2 font-medium">Events</th>
                <th className="px-3 py-2 font-medium">Activities</th>
                <th className="px-3 py-2 font-medium">Most of their work</th>
              </tr>
            </thead>
            <tbody>
              {byPerson.map((p) => (
                <tr key={p.resource} className="border-t border-line">
                  <td className="px-3 py-1.5 text-fg-secondary">{p.resource}</td>
                  <td className="px-3 py-1.5 tabular-nums text-fg-muted">{p.events.toLocaleString()}</td>
                  <td className="px-3 py-1.5 tabular-nums text-fg-muted">{p.sorted.length}</td>
                  <td className="px-3 py-1.5 text-fg-secondary">
                    {p.sorted[0].activity}{' '}
                    <span className="tabular-nums text-fg-faint">{pct(p.sorted[0].event_count / p.events)} of their events</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
