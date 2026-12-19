import { useEffect, useMemo, useState } from 'react';
import { ListChecks } from 'lucide-react';
import { Button, ButtonLink, Input, Table } from '@/components/ui';
import {
  Callout,
  DetailActions,
  DetailHeader,
  DetailInset,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  SetupAsideCard,
  SetupBullets,
  SetupFirst,
  SetupPreview,
  SummaryStrip,
  rankedRowClass,
} from '@/components/patterns';
import advancedAnalyses, { type LtlCheckResponse } from '@/api/advancedAnalyses';
import { useEventLogData } from '@/hooks/useProcessMining';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { RequestError, RequestProgress, pct, useRequest } from './analysisKit';
import { plural } from '@/utils/format';

interface Props { eventLogId: string; }

// The dialect check_ltl understands (services/mining/formal_methods.py).
const OPERATORS: { op: string; meaning: string }[] = [
  { op: 'A BEFORE B', meaning: 'both happen, and the first A comes before the first B' },
  { op: 'A AFTER B', meaning: 'both happen, and the first A comes after the first B' },
  { op: 'A ALWAYS_WITH B', meaning: 'if A happens, B happens too' },
  { op: 'A NEVER_WITH B', meaning: 'A and B never happen in the same case' },
  { op: 'A AT_LEAST_ONCE', meaning: 'A happens (same as just writing A)' },
  { op: 'A EXACTLY_ONCE', meaning: 'A happens once, no more' },
  { op: 'NOT, AND, OR, ( )', meaning: 'combine rules; AND binds tighter than OR' },
];

const SHOWN_VIOLATIONS = 200;

const OPERATOR_WORDS = new Set(['AND', 'OR', 'NOT', 'BEFORE', 'AFTER', 'ALWAYS_WITH', 'NEVER_WITH', 'AT_LEAST_ONCE', 'EXACTLY_ONCE']);

/** A name as the rule language reads it: bare when it is one plain word,
 *  otherwise in whichever quote it doesn't contain. */
function quote(name: string): string {
  if (/^[A-Za-z0-9_]+$/.test(name) && !OPERATOR_WORDS.has(name.toUpperCase())) return name;
  return name.includes('"') ? `'${name}'` : `"${name}"`;
}

export default function RuleCheck({ eventLogId }: Props) {
  const { eventLog } = useEventLogData(eventLogId);
  const activities = useMemo(() => eventLog?.activities_list ?? [], [eventLog]);
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const [formula, setFormula] = useState('');
  const [asked, setAsked] = useState<string | null>(null);

  const key = asked ? `r006_ltl::${asked}::${fKey}` : 'r006_ltl::none';
  const req = useRequest<LtlCheckResponse>(eventLogId, key);
  const call = () => asked && req.run(
    () => advancedAnalyses.ltlCheck(eventLogId, asked, filters),
    'Could not check the rule.',
  );
  useEffect(() => {
    if (asked && !req.data && !req.loading && !req.error) call();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const example = activities.length >= 2 ? `${quote(activities[0])} BEFORE ${quote(activities[1])}` : null;
  const data = req.data;
  const [selected, setSelected] = useState(0);
  const [shown, setShown] = useState(50);
  useEffect(() => { setSelected(0); setShown(50); }, [key]);
  const submit = () => formula.trim() && setAsked(formula.trim());
  const breaking = data ? data.total_cases - data.compliant_cases : 0;
  const sel = data?.sample_violations[Math.min(selected, Math.max(0, data.sample_violations.length - 1))];

  return (
    <div className="flex flex-col gap-3.5">
      <SetupFirst
        id="rule-check-h"
        title="Check every case against a rule"
        description="Write which steps must or must not happen, and in what order. FlowMiner checks every case and lists the ones that break it. This is a small rule language for common compliance checks, not full linear temporal logic."
        steps={[
          {
            title: 'Write the rule',
            hint: 'Names must match the log exactly. Put a name in quotes when it has spaces or an operator word.',
            children: (
              <>
                <Input
                  id="r006-ltl"
                  aria-label="Rule"
                  value={formula}
                  onChange={(e) => setFormula(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && submit()}
                  placeholder={example ?? '"Approve order" BEFORE "Ship order"'}
                  controlClassName="font-mono"
                />
                <details className="rounded-[10px] bg-surface-0 px-3.5 py-2.5 text-[13px]">
                  <summary className="cursor-pointer font-medium text-fg-secondary">Operators and activity names</summary>
                  <table className="mt-2 w-full">
                    <tbody>
                      {OPERATORS.map((o) => (
                        <tr key={o.op}>
                          <td className="whitespace-nowrap py-1 pr-3 align-top font-mono text-[12px] text-fg">{o.op}</td>
                          <td className="py-1 text-fg-secondary">{o.meaning}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {activities.length > 0 && (
                    <div className="mt-3">
                      <p className="mb-1.5 text-[12px] text-fg-muted">Select a name to add it to the rule.</p>
                      <div className="flex flex-wrap gap-1.5">
                        {activities.map((a) => (
                          <button
                            type="button"
                            key={a}
                            onClick={() => setFormula((f) => `${f}${f && !f.endsWith(' ') ? ' ' : ''}${quote(a)}`)}
                            className="h-7 rounded-full border border-line-strong bg-surface-2 px-2.5 text-[12px] text-fg-secondary hover:bg-surface-3 hover:text-fg"
                          >
                            {a}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </details>
              </>
            ),
          },
          {
            title: 'Check every case',
            hint: 'Takes a few seconds. The filter chips decide which cases are checked.',
            state: req.loading ? 'running' : data ? 'done' : 'todo',
            children: (
              <Button
                variant="primary"
                size="lg"
                className="self-start"
                icon={<ListChecks size={15} />}
                onClick={submit}
                disabled={req.loading || !formula.trim()}
              >
                Check every case
              </Button>
            ),
          },
        ]}
        aside={
          <SetupAsideCard title="Once checked, you'll see">
            <SetupPreview />
            <SetupBullets
              items={[
                'The share of cases that follow the rule.',
                'Each case that breaks it, with its steps in order.',
              ]}
            />
          </SetupAsideCard>
        }
      />

      {req.loading && <RequestProgress label="Checking every case" elapsedSec={req.elapsedSec} />}
      {req.error && <RequestError message={req.error} onRetry={call} />}
      {data && !req.loading && (
        <>
          {data.unknown_activities.length > 0 && (
            <Callout tone="warning">
              No activity in this log is named {data.unknown_activities.map((n) => `"${n}"`).join(', ')}. Check the
              spelling. A rule about a missing activity is rarely what you meant.
            </Callout>
          )}
          <RankedListDetail
            summary={
              <SummaryStrip
                ariaLabel="Rule check result"
                emphasis={breaking > 0}
                value={pct(data.compliance_rate, 1)}
                label="of cases follow the rule"
                sub={`${data.compliant_cases.toLocaleString()} of ${data.total_cases.toLocaleString()}`}
              >
                <span className="font-mono text-[13px] text-fg">{data.formula}</span>
                <br />
                {breaking > 0
                  ? `${plural(breaking, 'case')} ${breaking === 1 ? 'breaks' : 'break'} it.`
                  : 'No case breaks it.'}
              </SummaryStrip>
            }
            list={
              data.sample_violations.length > 0 ? (
                <RankedListCard
                  id="rule-violations-h"
                  title="Cases that break it"
                  subtitle="Select a case to see its steps."
                  footer={
                    breaking > Math.min(shown, data.sample_violations.length) ? (
                      <span className="flex flex-wrap items-center justify-between gap-2">
                        <span>
                          Showing the first {Math.min(shown, data.sample_violations.length).toLocaleString()} of{' '}
                          {breaking.toLocaleString()}.
                          {breaking > data.sample_violations.length && ' The check returns up to 200 example cases.'}
                        </span>
                        {shown < data.sample_violations.length && (
                          <Button size="sm" onClick={() => setShown((n) => n + 50)}>Show more</Button>
                        )}
                      </span>
                    ) : undefined
                  }
                >
                  <Table minWidth={480}>
                    <thead>
                      <tr>
                        <th scope="col" className="w-[24%]">Case</th>
                        <th scope="col">Steps</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.sample_violations.slice(0, Math.min(shown, SHOWN_VIOLATIONS)).map((v, i) => {
                        const on = v === sel;
                        return (
                          <tr key={v.case_id} className={rankedRowClass(on)}>
                            <td className="!py-1.5">
                              <RowSelectButton mono selected={on} onSelect={() => setSelected(i)}>{v.case_id}</RowSelectButton>
                            </td>
                            <td className="max-w-[420px] truncate text-fg-secondary" title={v.activities.join(' > ')}>
                              {v.activities.join(' > ')}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </Table>
                </RankedListCard>
              ) : (
                <div className="rounded-xl border border-success/30 bg-success/5 px-5 py-4 text-[14px] text-success">
                  Every case in scope follows the rule.
                </div>
              )
            }
            detailLabel="Selected case"
            detail={
              sel && (
                <>
                  <DetailHeader eyebrow="Case" title={sel.case_id} mono>
                    {plural(sel.activities.length, 'step')}. This case breaks the rule.
                  </DetailHeader>
                  <DetailInset title="Steps in order">
                    <ol className="m-0 flex max-h-[330px] list-none flex-col overflow-y-auto p-0 pr-1">
                      {sel.activities.map((a, i) => (
                        <li key={i} className="flex min-h-[26px] items-center gap-2.5 text-[13px]">
                          <span className="w-5 text-right font-mono text-[11px] text-fg-muted">{i + 1}</span>
                          <span className="text-fg">{a}</span>
                        </li>
                      ))}
                    </ol>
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
      )}
    </div>
  );
}
