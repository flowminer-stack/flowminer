import { useEffect, useMemo, useState } from 'react';
import { eventLogs as eventLogsApi } from '@/api/client';
import { checkTimedDeclare } from '@/api/timedDeclare';
import type { EventLog } from '@/types';
import type {
  BoundUnit,
  TimedConstraint,
  TimedConstraintResult,
  TimedConstraintType,
  TimedDeclareResponse,
} from '@/types/compliance';
import { getCached, setCached } from '@/store/analysisCache';
import { Gauge, Plus, Trash2 } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button, Table } from '@/components/ui';
import {
  DetailFacts,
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
import { RequestError } from './analysisKit';

interface Props { eventLogId: string; }

// Local row model — `bound_value` is a string while editing so the input can
// be cleared without snapping to 0; it is coerced to a number on submit.
interface ConstraintRow {
  id: string;
  type: TimedConstraintType;
  activity_a: string;
  activity_b: string;
  bound_value: string;
  bound_unit: BoundUnit;
  business_days: boolean;
}

const CONSTRAINT_META: Record<TimedConstraintType, { label: string; binary: boolean; hint: string }> = {
  response: { label: 'Response', binary: true, hint: 'After A, B must follow within the SLA window.' },
  precedence: { label: 'Precedence', binary: true, hint: 'B may only occur if A preceded it within the SLA window.' },
  existence: { label: 'Existence', binary: false, hint: 'A must occur within the SLA window of the case start.' },
  absence: { label: 'Absence', binary: false, hint: 'A must not occur within the SLA window of the case start.' },
};

const UNITS: BoundUnit[] = ['minutes', 'hours', 'days'];

let rowSeq = 0;
function newRow(activities: string[]): ConstraintRow {
  rowSeq += 1;
  return {
    id: `row-${rowSeq}`,
    type: 'response',
    activity_a: activities[0] ?? '',
    activity_b: activities[1] ?? activities[0] ?? '',
    bound_value: '24',
    bound_unit: 'hours',
    business_days: false,
  };
}

function fmtNum(n: number | null): string {
  if (n == null) return '-';
  return Number.isInteger(n) ? n.toString() : n.toFixed(1);
}

function resultTitle(r: TimedConstraintResult): string {
  if (r.label) return r.label;
  const meta = CONSTRAINT_META[r.type as TimedConstraintType];
  const typeLabel = meta?.label ?? r.type;
  const window = `${fmtNum(r.bound_value)} ${r.bound_unit}${r.business_days ? ' (business days)' : ''}`;
  if (meta?.binary && r.activity_b) {
    return `${typeLabel}: ${r.activity_a} to ${r.activity_b} within ${window}`;
  }
  return `${typeLabel}: ${r.activity_a} within ${window}`;
}

export default function ComplianceDashboard({ eventLogId }: Props) {
  const cachedLog = getCached<EventLog>(eventLogId, 'eventLog');
  const [eventLog, setEventLog] = useState<EventLog | null>(cachedLog);
  const [loadingLog, setLoadingLog] = useState(!cachedLog);

  const activities = useMemo(() => eventLog?.activities_list ?? [], [eventLog]);

  const [rows, setRows] = useState<ConstraintRow[]>([]);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<TimedDeclareResponse | null>(null);
  const [selected, setSelected] = useState(0);

  // Load the event log (for the activity dropdowns) following the same
  // cache-first pattern as FourEyes.
  useEffect(() => {
    const existing = getCached<EventLog>(eventLogId, 'eventLog');
    if (existing) {
      setEventLog(existing);
      setLoadingLog(false);
      return;
    }
    setLoadingLog(true);
    eventLogsApi.get(eventLogId)
      .then((el) => {
        setCached(eventLogId, 'eventLog', el);
        setEventLog(el);
      })
      .catch(() => {})
      .finally(() => setLoadingLog(false));
  }, [eventLogId]);

  // Seed one starter row once activities are available.
  useEffect(() => {
    if (!loadingLog && activities.length > 0) {
      setRows((prev) => (prev.length === 0 ? [newRow(activities)] : prev));
    }
  }, [loadingLog, activities]);

  const updateRow = (id: string, patch: Partial<ConstraintRow>) => {
    setRows((prev) => prev.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };
  const addRow = () => setRows((prev) => [...prev, newRow(activities)]);
  const removeRow = (id: string) => setRows((prev) => prev.filter((r) => r.id !== id));

  const buildConstraints = (): TimedConstraint[] =>
    rows
      .filter((r) => r.activity_a)
      .map((r) => {
        const binary = CONSTRAINT_META[r.type].binary;
        const value = Number(r.bound_value);
        return {
          type: r.type,
          activity_a: r.activity_a,
          activity_b: binary ? (r.activity_b || null) : null,
          bound_value: Number.isFinite(value) && value > 0 ? value : 1,
          bound_unit: r.bound_unit,
          business_days: r.business_days,
        } satisfies TimedConstraint;
      });

  // A row is valid when A is set, the bound is positive, and binary
  // templates have a distinct B.
  const validRowCount = rows.filter((r) => {
    if (!r.activity_a) return false;
    const value = Number(r.bound_value);
    if (!Number.isFinite(value) || value <= 0) return false;
    if (CONSTRAINT_META[r.type].binary && !r.activity_b) return false;
    return true;
  }).length;

  const check = () => {
    const constraints = buildConstraints();
    if (constraints.length === 0) return;
    setChecking(true);
    setError(null);
    setResult(null);
    checkTimedDeclare(eventLogId, constraints)
      .then((r) => { setSelected(0); setResult(r); })
      .catch(() => setError('The compliance check failed. Try again.'))
      .finally(() => setChecking(false));
  };

  const field = 'input h-9 py-0 text-[13px]';
  const fieldLabel = 'flex flex-col gap-1 text-[12px] text-fg-muted';

  const editor = loadingLog ? (
    <div className="skeleton h-10 w-full rounded-lg" aria-label="Loading activities" />
  ) : activities.length === 0 ? (
    <p className="text-[13px] text-fg-secondary">No activities available for this log.</p>
  ) : (
    <div className="flex flex-col gap-2">
      {rows.length === 0 && <p className="text-[13px] text-fg-secondary">No rules yet. Add one to get started.</p>}
      {rows.map((row) => {
        const binary = CONSTRAINT_META[row.type].binary;
        return (
          <div key={row.id} className="flex flex-wrap items-end gap-2.5 rounded-[10px] bg-surface-0 p-3">
            <label className={fieldLabel}>
              Type
              <select
                value={row.type}
                onChange={(e) => updateRow(row.id, { type: e.target.value as TimedConstraintType })}
                title={CONSTRAINT_META[row.type].hint}
                className={field + ' w-36'}
              >
                {(Object.keys(CONSTRAINT_META) as TimedConstraintType[]).map((t) => (
                  <option key={t} value={t}>{CONSTRAINT_META[t].label}</option>
                ))}
              </select>
            </label>
            <label className={fieldLabel}>
              {binary ? 'Activity A' : 'Activity'}
              <select value={row.activity_a} onChange={(e) => updateRow(row.id, { activity_a: e.target.value })} className={field + ' w-44'}>
                {activities.map((a) => <option key={a} value={a}>{a}</option>)}
              </select>
            </label>
            {binary && (
              <label className={fieldLabel}>
                Activity B
                <select value={row.activity_b} onChange={(e) => updateRow(row.id, { activity_b: e.target.value })} className={field + ' w-44'}>
                  {activities.map((a) => <option key={a} value={a}>{a}</option>)}
                </select>
              </label>
            )}
            <label className={fieldLabel}>
              Within
              <input
                type="number"
                min={0}
                step="any"
                value={row.bound_value}
                onChange={(e) => updateRow(row.id, { bound_value: e.target.value })}
                className={field + ' w-20 font-mono'}
              />
            </label>
            <label className={fieldLabel}>
              Unit
              <select value={row.bound_unit} onChange={(e) => updateRow(row.id, { bound_unit: e.target.value as BoundUnit })} className={field + ' w-28'}>
                {UNITS.map((u) => <option key={u} value={u}>{u}</option>)}
              </select>
            </label>
            <label className="flex h-9 cursor-pointer items-center gap-1.5 text-[13px] text-fg-secondary" title="Measure the SLA window in Monday to Friday working time.">
              <input
                type="checkbox"
                checked={row.business_days}
                onChange={(e) => updateRow(row.id, { business_days: e.target.checked })}
                className="accent-accent"
              />
              Business days only
            </label>
            <Button
              variant="ghost"
              size="md"
              iconOnly
              aria-label="Remove rule"
              icon={<Trash2 size={15} />}
              onClick={() => removeRow(row.id)}
              className="ml-auto"
            />
            <p className="w-full text-[12px] text-fg-muted">{CONSTRAINT_META[row.type].hint}</p>
          </div>
        );
      })}
      <Button size="sm" className="self-start" icon={<Plus size={14} />} onClick={addRow}>
        Add a rule
      </Button>
    </div>
  );

  const results = result?.results ?? [];
  const ranked = results
    .map((r, i) => ({ r, i }))
    .sort((a, b) => b.r.violation_rate - a.r.violation_rate);
  const sel = ranked[Math.min(selected, Math.max(0, ranked.length - 1))]?.r;
  const ttv = sel?.time_to_violation;

  return (
    <div className="flex flex-col gap-3.5">
      <SetupFirst
        id="timed-compliance-h"
        title="Check SLA and timing rules"
        description="Write time limits in plain terms, no model and no code. Each rule pairs an order or must-happen relation with a deadline. FlowMiner measures how often the deadline is missed, how late the misses are, and which cases missed it."
        steps={[
          { title: 'Write your rules', hint: 'For example, Release A within 7 days of ER Registration.', children: editor },
          {
            title: 'Check every case',
            hint: validRowCount > 0 ? `${validRowCount} rule${validRowCount === 1 ? '' : 's'} ready.` : 'Add a rule with an activity and a time limit first.',
            state: checking ? 'running' : result ? 'done' : 'todo',
            children: (
              <Button
                variant="primary"
                size="lg"
                className="self-start"
                icon={<Gauge size={15} />}
                onClick={check}
                disabled={checking || loadingLog || validRowCount === 0}
              >
                {checking ? 'Checking…' : 'Check compliance'}
              </Button>
            ),
          },
        ]}
        aside={
          <SetupAsideCard title="Once checked, you'll see">
            <SetupPreview />
            <SetupBullets
              items={[
                'Each rule ranked by how often its deadline is missed.',
                'How late the misses are, and example cases that missed it.',
              ]}
            />
          </SetupAsideCard>
        }
      />

      {error && <RequestError message={error} onRetry={check} />}

      {result && (
        results.length === 0 ? (
          <p className="rounded-xl border border-line bg-surface-2 px-5 py-8 text-center text-[14px] text-fg-secondary">
            The check returned no results.
          </p>
        ) : (
          <RankedListDetail
            list={
              <RankedListCard
                id="timed-results-h"
                title="Rules, most missed first"
                subtitle={`Checked across ${result.total_cases.toLocaleString()} case${result.total_cases !== 1 ? 's' : ''}. Select a rule to see the misses.`}
              >
                <Table minWidth={520}>
                  <thead>
                    <tr>
                      <th scope="col" className="w-[46%]">Rule</th>
                      <th scope="col">Missed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ranked.map(({ r, i }, k) => {
                      const on = r === sel;
                      return (
                        <tr key={i} className={rankedRowClass(on)}>
                          <td className="!py-1.5">
                            <RowSelectButton selected={on} onSelect={() => setSelected(k)} className="!text-[13px]">
                              {resultTitle(r)}
                            </RowSelectButton>
                          </td>
                          <td>
                            <div className="flex items-center gap-2.5">
                              <span className="min-w-[52px] font-mono">{(r.violation_rate * 100).toFixed(1)}%</span>
                              <RankBar share={r.violation_rate} tone={r.violation_rate > 0 ? 'accent' : 'muted'} />
                              <span className="min-w-[40px] text-right font-mono text-fg-secondary">{r.violating_cases.toLocaleString()}</span>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </Table>
              </RankedListCard>
            }
            detailLabel="Selected rule"
            detail={
              sel && (
                <>
                  <DetailHeader eyebrow="Rule" title={resultTitle(sel)}>
                    {sel.narrative}
                  </DetailHeader>
                  <DetailFacts
                    facts={[
                      { label: 'Missed', value: `${sel.violating_cases.toLocaleString()} of ${sel.evaluated_cases.toLocaleString()}` },
                      { label: 'Met', value: sel.satisfied_cases.toLocaleString() },
                    ]}
                  />
                  {sel.violating_cases === 0 ? (
                    <p className="rounded-[10px] bg-success/10 px-3.5 py-3 text-[13px] text-success">
                      The deadline was met in every case this rule applies to.
                    </p>
                  ) : (
                    <>
                      {ttv && ttv.count > 0 && (
                        <DetailInset title={`How late, in ${ttv.unit}`}>
                          <div className="grid grid-cols-4 gap-2">
                            {[
                              { label: 'Mean', value: fmtNum(ttv.mean) },
                              { label: 'Median', value: fmtNum(ttv.median) },
                              { label: 'P95', value: fmtNum(ttv.p95) },
                              { label: 'Max', value: fmtNum(ttv.max) },
                            ].map((x) => (
                              <div key={x.label} className="flex flex-col gap-0.5">
                                <span className="text-[11px] text-fg-muted">{x.label}</span>
                                <span className="font-mono text-[14px] font-medium text-fg">{x.value}</span>
                              </div>
                            ))}
                          </div>
                        </DetailInset>
                      )}
                      {sel.violating_case_ids.length > 0 && (
                        <DetailInset title="Example cases that missed it">
                          <div className="flex flex-wrap gap-1.5">
                            {sel.violating_case_ids.map((id) => (
                              <Link
                                key={id}
                                to={`/process/${eventLogId}?tab=cases&case=${encodeURIComponent(id)}`}
                                className="rounded-md border border-line-strong bg-surface-2 px-2 py-0.5 font-mono text-[12px] text-fg hover:text-accent-strong"
                              >
                                {id}
                              </Link>
                            ))}
                          </div>
                        </DetailInset>
                      )}
                    </>
                  )}
                </>
              )
            }
          />
        )
      )}
    </div>
  );
}
