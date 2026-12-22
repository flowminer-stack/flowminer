import { useCallback, useEffect, useMemo, useState } from 'react';
import { LogSectionHeader } from '@/components/Layout/LogSectionHeader';
import { useParams } from 'react-router-dom';
import { Button, ButtonLink, Card, CardHeader, LockNote, Page, Pill, Select, Table } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { eventLogs } from '@/api/client';
import { errorMessage } from '@/components/Project/workspaceMetrics';
import { useWriteLock } from '@/store/authStore';
import { useUIStore } from '@/store';
import type { EventLog, LogSettings, StepRole, StepRoleRow } from '@/types';

// The log's step roles: what each activity is, so rework and bottlenecks
// only count what really is rework or a queue. Rules set the defaults; a
// person can override them for everyone who uses this log.

const ROLE_OPTIONS: { value: StepRole; label: string }[] = [
  { value: 'work', label: 'Work' },
  { value: 'routine', label: 'Scheduled or routine' },
  { value: 'transfer', label: 'Move between units' },
  { value: 'return', label: 'Return visit' },
  { value: 'end', label: 'Ends the case' },
];

const ROLE_LABEL: Record<StepRole, string> = {
  work: 'Work',
  routine: 'Scheduled or routine',
  transfer: 'Move between units',
  return: 'Return visit',
  end: 'Ends the case',
};

function sourceText(row: StepRoleRow): string {
  if (row.source === 'person') return row.set_by ? `Set by ${row.set_by}` : 'Set by a person';
  if (row.source === 'rule') return 'FlowMiner rule';
  return 'Default';
}

export default function StepRolesPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const lock = useWriteLock();
  const addNotification = useUIStore((s) => s.addNotification);
  const [, setLog] = useState<EventLog | null>(null);
  const [settings, setSettings] = useState<LogSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!eventLogId) return;
    setError(null);
    Promise.all([eventLogs.get(eventLogId), eventLogs.getSettings(eventLogId)])
      .then(([l, s]) => {
        setLog(l);
        setSettings(s);
      })
      .catch((e) => setError(errorMessage(e, 'Could not load the step roles')));
  }, [eventLogId]);

  useEffect(load, [load]);

  const save = async (activity: string, role: StepRole | null) => {
    if (!eventLogId || lock) return;
    setSaving(activity);
    try {
      const next = await eventLogs.updateSettings(eventLogId, { activity_roles: { [activity]: role } });
      setSettings(next);
      addNotification({
        type: 'success',
        title: role ? `"${activity}" is now set to "${ROLE_LABEL[role]}"` : `"${activity}" follows the rule again`,
      });
    } catch (e) {
      addNotification({ type: 'error', title: errorMessage(e, 'Could not save the step role') });
    } finally {
      setSaving(null);
    }
  };

  const rows = settings?.step_roles ?? [];
  const changed = useMemo(() => rows.filter((r) => r.source === 'person').length, [rows]);

  return (
    <Page width="narrow" gap="md">
      <LogSectionHeader
        eventLogId={eventLogId ?? ''}
        title="Step roles"
        subtitle="Log settings. Mark scheduled steps, moves between units and returns, so rework and waits count them right."
        actions={
          eventLogId && (
            <>
              <ButtonLink to={`/rework/${eventLogId}`}>Rework</ButtonLink>
              <ButtonLink to={`/bottlenecks/${eventLogId}`}>Bottlenecks</ButtonLink>
            </>
          )
        }
      />

      <Callout>
        <span className="block font-medium">What each role does</span>
        <span className="block">
          Work is a normal step. Scheduled or routine steps (a lab test taken at intervals) and moves between units are
          not rework, and the wait before them is not ranked as a bottleneck. A return visit starts a new visit, so the
          gap before it is time between visits, not a queue. A step that ends the case, like a release, has the long
          wait before it counted as time until the case ends, not a saving. FlowMiner sets roles from rules. A role you
          pick here wins for everyone who uses this log.
        </span>
      </Callout>

      <LockNote reason={lock} />

      {error ? (
        <Card>
          <div className="flex flex-wrap items-center gap-3 p-5 text-[13px] text-fg-secondary">
            {error}
            <Button size="sm" onClick={load}>
              Try again
            </Button>
          </div>
        </Card>
      ) : (
        <Card>
          <CardHeader
            title="Activities"
            subtitle={
              settings
                ? `${rows.length.toLocaleString()} activities, ${changed === 0 ? 'none changed by a person' : `${changed} set by a person`}.`
                : 'Loading...'
            }
          />
          <Table minWidth={720}>
            <thead>
              <tr>
                <th scope="col">Activity</th>
                <th scope="col">Role</th>
                <th scope="col">Source</th>
                <th scope="col">Why</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.activity}>
                  <th scope="row" className="max-w-[240px] truncate font-medium" title={row.activity}>
                    {row.activity}
                    <span className="block text-[12px] font-normal text-fg-muted">
                      {row.events.toLocaleString()} events
                    </span>
                  </th>
                  <td className="min-w-[200px]">
                    <Select
                      aria-label={`Role of ${row.activity}`}
                      size="sm"
                      value={row.role}
                      options={ROLE_OPTIONS}
                      // Locked in the demo: still focusable and read out, like
                      // the other locked controls, but a change is refused.
                      disabled={!lock && saving === row.activity}
                      aria-disabled={lock ? true : undefined}
                      controlClassName="aria-disabled:cursor-not-allowed aria-disabled:opacity-60"
                      title={lock ?? undefined}
                      onChange={(e) => {
                        if (lock) {
                          addNotification({ type: 'info', title: lock });
                          return;
                        }
                        void save(row.activity, e.target.value as StepRole);
                      }}
                    />
                  </td>
                  <td>
                    <span className="flex flex-wrap items-center gap-2">
                      <Pill shape="tag" tone={row.source === 'person' ? 'accent' : row.source === 'rule' ? 'info' : 'neutral'}>
                        {sourceText(row)}
                      </Pill>
                      {row.source === 'person' && (
                        <Button size="sm" variant="ghost" lockReason={lock} onClick={() => save(row.activity, null)}>
                          Use the rule ({ROLE_LABEL[row.rule_role].toLowerCase()})
                        </Button>
                      )}
                    </span>
                  </td>
                  <td className="text-[13px] text-fg-secondary">
                    {row.reason ??
                      (row.source === 'person'
                        ? `Set to "${ROLE_LABEL[row.role]}" by ${row.set_by ?? 'a person'}.`
                        : row.rule_reason ?? (row.rule_role === 'work' ? 'No rule applies, so it is a normal step.' : ''))}
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}
    </Page>
  );
}
