import { useEffect, useMemo, useState } from 'react';
import clsx from 'clsx';
import { Wand2 } from 'lucide-react';
import { mining as miningApi } from '@/api/client';
import advancedAnalyses, { type CounterfactualResponse } from '@/api/advancedAnalyses';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import type { CaseInfo } from '@/types';
import { Fact, Note, RequestError, RequestProgress, pct, useRequest } from './analysisKit';

interface Props { eventLogId: string; }

type Step = { kind: 'same' | 'removed' | 'added'; activity: string };

/** Line up two traces by their longest common subsequence, so the result
 *  reads as "kept", "dropped" and "added" steps. The service's own edit log
 *  lists every mutation along the search, including ones a later edit undid,
 *  so it is not shown. */
function diffTraces(a: string[], b: string[]): Step[] {
  const n = a.length;
  const m = b.length;
  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array<number>(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const out: Step[] = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) {
      out.push({ kind: 'same', activity: a[i] });
      i++;
      j++;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) {
      out.push({ kind: 'removed', activity: a[i++] });
    } else {
      out.push({ kind: 'added', activity: b[j++] });
    }
  }
  while (i < n) out.push({ kind: 'removed', activity: a[i++] });
  while (j < m) out.push({ kind: 'added', activity: b[j++] });
  return out;
}

const NOISE_OPTIONS = [
  { value: 0.1, label: 'Paths in at least 10% of cases' },
  { value: 0.2, label: 'Paths in at least 20% of cases' },
  { value: 0.3, label: 'Paths in at least 30% of cases' },
];

export default function Counterfactual({ eventLogId }: Props) {
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const [caseInput, setCaseInput] = useState('');
  const [noise, setNoise] = useState(0.2);
  const [asked, setAsked] = useState<{ caseId: string; noise: number } | null>(null);
  const [cases, setCases] = useState<CaseInfo[]>([]);

  // Case ids for the picker (the first 1,000 the case list returns).
  useEffect(() => {
    let ignore = false;
    miningApi.getCases(eventLogId, filters)
      .then((r) => { if (!ignore) setCases(r.cases); })
      .catch(() => { if (!ignore) setCases([]); });
    return () => { ignore = true; };
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, fKey]);

  const key = asked ? `r006_counterfactual::${asked.caseId}::${asked.noise}::${fKey}` : 'r006_counterfactual::none';
  const req = useRequest<CounterfactualResponse>(eventLogId, key);

  const run = () => {
    const caseId = caseInput.trim();
    if (!caseId) return;
    setAsked({ caseId, noise });
  };

  // Start the search once the key for the new question is in place.
  useEffect(() => {
    if (!asked || req.data || req.loading || req.error) return;
    req.run(
      () => advancedAnalyses.counterfactual(eventLogId, asked.caseId, asked.noise, filters),
      'Could not search for a fitting version of this case.',
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const retry = () => asked && req.run(
    () => advancedAnalyses.counterfactual(eventLogId, asked.caseId, asked.noise, filters),
    'Could not search for a fitting version of this case.',
  );

  const data = req.data;
  const steps = useMemo(
    () => (data?.original_trace && data.counterfactual_trace ? diffTraces(data.original_trace, data.counterfactual_trace) : []),
    [data],
  );
  const fits = (data?.final_fitness ?? 0) >= 0.999;

  return (
    <div className="space-y-4">
      <Note>
        Pick a case that doesn&apos;t follow the usual process. FlowMiner looks for the smallest change to its steps that
        would make it fit a model of this log&apos;s usual behaviour, while keeping every &quot;A always comes before B&quot;
        order seen in the log. It is a search over small edits, not a proof: it can miss a smaller fix, and a fix that
        needs many edits means the case took an unusual route, not that it was wrong.
      </Note>

      <div className="flex flex-wrap items-end gap-2 text-[11px]">
        <div>
          <label htmlFor="r006-cf-case" className="mb-1 block font-medium text-fg-secondary">Case ID</label>
          <input
            id="r006-cf-case"
            list="r006-cf-cases"
            value={caseInput}
            onChange={(e) => setCaseInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && run()}
            placeholder="Type or pick a case"
            className="w-48 rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
          />
          <datalist id="r006-cf-cases">
            {cases.map((c) => <option key={c.case_id} value={c.case_id}>{`${c.event_count} events, ${c.start_activity} to ${c.end_activity}`}</option>)}
          </datalist>
        </div>
        <div>
          <label htmlFor="r006-cf-noise" className="mb-1 block font-medium text-fg-secondary">Usual behaviour means</label>
          <select
            id="r006-cf-noise"
            value={noise}
            onChange={(e) => setNoise(parseFloat(e.target.value))}
            className="rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
          >
            {NOISE_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </div>
        <button onClick={run} disabled={req.loading || !caseInput.trim()} className="btn-primary text-[11px]">
          <Wand2 size={12} /> Find a fitting version
        </button>
      </div>

      {req.loading && (
        <RequestProgress
          label="Mining the usual process and trying edits to the case"
          hint="Mining the model of usual behaviour takes most of the time on a large log."
          elapsedSec={req.elapsedSec}
        />
      )}
      {req.error && <RequestError message={req.error} onRetry={retry} />}
      {data?.error && !req.loading && <RequestError message={data.error} />}

      {data && !data.error && !req.loading && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Fact label="Fit before" value={pct(data.initial_fitness)} title="Token-replay fitness against the model of usual behaviour" />
            <Fact label="Fit after" value={pct(data.final_fitness)} />
            <Fact label="Edits needed" value={data.edit_distance ?? 0} />
            <Fact label="Steps" value={`${data.original_trace?.length ?? 0} to ${data.counterfactual_trace?.length ?? 0}`} />
          </div>
          {data.note && <Note>{data.note}</Note>}
          {!data.note && !fits && (
            <Note>
              The search found no fully fitting version within its budget. This is the closest one it found.
            </Note>
          )}
          {data.edit_distance !== 0 && (
            <div>
              <p className="mb-1.5 text-[11px] font-medium text-fg-secondary">The case, with the changes marked</p>
              <div className="flex flex-wrap items-center gap-1">
                {steps.map((s, i) => (
                  <span
                    key={i}
                    className={clsx(
                      'rounded px-1.5 py-0.5 text-[10px]',
                      s.kind === 'same' && 'bg-surface-2 text-fg-secondary',
                      s.kind === 'removed' && 'bg-danger/10 text-danger line-through',
                      s.kind === 'added' && 'bg-success/10 text-success',
                    )}
                    title={s.kind === 'removed' ? 'Dropped' : s.kind === 'added' ? 'Added' : 'Kept'}
                  >
                    {s.kind === 'added' ? '+ ' : ''}{s.activity}
                  </span>
                ))}
              </div>
              <p className="mt-1.5 text-[10px] text-fg-faint">Struck through: dropped. Plus sign: added. A moved step shows as dropped in one place and added in another.</p>
            </div>
          )}
          {data.reference_model?.description && (
            <Note>Model of usual behaviour: {data.reference_model.description} Fit is token-replay fitness against it, from 0% to 100%.</Note>
          )}
        </div>
      )}
    </div>
  );
}
