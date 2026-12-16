import { useEffect, useMemo, useState } from 'react';
import { ListChecks } from 'lucide-react';
import advancedAnalyses, { type LtlCheckResponse } from '@/api/advancedAnalyses';
import { useEventLogData } from '@/hooks/useProcessMining';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { Fact, Note, RequestError, RequestProgress, pct, useRequest } from './analysisKit';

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

const SHOWN_VIOLATIONS = 25;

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

  return (
    <div className="space-y-4">
      <Note>
        Write a rule about which activities must or must not happen, and in what order. FlowMiner checks every case
        against it and lists the cases that break it. This is a small rule language for common compliance checks,
        not full linear temporal logic. Names must match the log exactly; put a name in quotes when it contains
        spaces or an operator word.
      </Note>

      <div className="flex flex-wrap items-end gap-2 text-[11px]">
        <div className="min-w-[16rem] flex-1">
          <label htmlFor="r006-ltl" className="mb-1 block font-medium text-fg-secondary">Rule</label>
          <input
            id="r006-ltl"
            value={formula}
            onChange={(e) => setFormula(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && formula.trim() && setAsked(formula.trim())}
            placeholder={example ?? '"Approve order" BEFORE "Ship order"'}
            className="w-full rounded border border-line bg-surface-1 px-2 py-1 font-mono text-fg outline-none focus:border-accent"
          />
        </div>
        <button onClick={() => formula.trim() && setAsked(formula.trim())} disabled={req.loading || !formula.trim()} className="btn-primary text-[11px]">
          <ListChecks size={12} /> Check every case
        </button>
      </div>

      <details className="rounded-lg border border-line bg-surface-2 px-3 py-2 text-[11px]">
        <summary className="cursor-pointer font-medium text-fg-secondary">Operators and activity names</summary>
        <table className="mt-2 w-full">
          <tbody>
            {OPERATORS.map((o) => (
              <tr key={o.op}>
                <td className="whitespace-nowrap py-0.5 pr-3 font-mono text-fg-secondary">{o.op}</td>
                <td className="py-0.5 text-fg-muted">{o.meaning}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {activities.length > 0 && (
          <div className="mt-2">
            <p className="mb-1 text-fg-faint">Click a name to add it to the rule.</p>
            <div className="flex flex-wrap gap-1">
              {activities.map((a) => (
                <button
                  key={a}
                  onClick={() => setFormula((f) => `${f}${f && !f.endsWith(' ') ? ' ' : ''}${quote(a)}`)}
                  className="rounded bg-surface-1 px-1.5 py-0.5 text-[10px] text-fg-secondary hover:bg-tint"
                >
                  {a}
                </button>
              ))}
            </div>
          </div>
        )}
      </details>

      {req.loading && <RequestProgress label="Checking every case" elapsedSec={req.elapsedSec} />}
      {req.error && <RequestError message={req.error} onRetry={call} />}
      {data && !req.loading && (
        <div className="space-y-3">
          {data.unknown_activities.length > 0 && (
            <p role="alert" className="rounded-lg border border-warning/30 bg-warning/5 px-3 py-2 text-[11px] text-fg-secondary">
              No activity in this log is named {data.unknown_activities.map((n) => `"${n}"`).join(', ')}. Check the
              spelling; a rule about a missing activity is rarely what you meant.
            </p>
          )}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Fact label="Cases that follow it" value={pct(data.compliance_rate, 1)} />
            <Fact label="Following" value={data.compliant_cases.toLocaleString()} />
            <Fact label="Breaking" value={(data.total_cases - data.compliant_cases).toLocaleString()} />
            <Fact label="Cases checked" value={data.total_cases.toLocaleString()} />
          </div>
          {data.sample_violations.length > 0 && (
            <div>
              <p className="mb-1.5 text-[11px] font-medium text-fg-secondary">
                Cases that break it (first {Math.min(SHOWN_VIOLATIONS, data.sample_violations.length)} of{' '}
                {(data.total_cases - data.compliant_cases).toLocaleString()})
              </p>
              <div className="space-y-1">
                {data.sample_violations.slice(0, SHOWN_VIOLATIONS).map((v) => (
                  <div key={v.case_id} className="rounded border border-line bg-surface-2 px-2 py-1 text-[10px]">
                    <span className="mr-2 font-mono text-fg-secondary">{v.case_id}</span>
                    <span className="text-fg-muted">
                      {v.activities.slice(0, 30).join(' > ')}
                      {v.activities.length > 30 && ` and ${v.activities.length - 30} more`}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
