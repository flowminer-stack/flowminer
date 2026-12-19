import { useEffect, useMemo, useState } from 'react';
import clsx from 'clsx';
import { Wand2 } from 'lucide-react';
import { mining as miningApi } from '@/api/client';
import advancedAnalyses, { type CounterfactualResponse } from '@/api/advancedAnalyses';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import type { CaseInfo } from '@/types';
import { Button, Input, SegmentedControl } from '@/components/ui';
import { SetupAsideCard, SetupBullets, SetupFirst, SetupPreview } from '@/components/patterns';
import { AnalysisCard, Fact, FactRow, Note, RequestError, RequestProgress, pct, useRequest } from './analysisKit';
import { plural } from '@/utils/format';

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
  { value: '0.1', label: '10% of cases' },
  { value: '0.2', label: '20% of cases' },
  { value: '0.3', label: '30% of cases' },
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
    <div className="flex flex-col gap-3.5">
      <SetupFirst
        id="counterfactual-h"
        title="Find the smallest change that makes a case fit"
        description={'FlowMiner looks for the smallest edit to a case\'s steps that would make it fit a model of this log\'s usual behaviour, while keeping every "A always comes before B" order seen in the log. It is a search over small edits, not a proof. A fix that needs many edits means the case took an unusual route, not that it was wrong.'}
        steps={[
          {
            title: 'Pick a case',
            hint: "Usually one that doesn't follow the usual process.",
            children: (
              <>
                <Input
                  id="r006-cf-case"
                  aria-label="Case ID"
                  list="r006-cf-cases"
                  value={caseInput}
                  onChange={(e) => setCaseInput(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && run()}
                  placeholder="Type or pick a case"
                  className="max-w-[280px]"
                  controlClassName="font-mono"
                />
                <datalist id="r006-cf-cases">
                  {cases.map((c) => <option key={c.case_id} value={c.case_id}>{`${plural(c.event_count, 'event')}, ${c.start_activity} to ${c.end_activity}`}</option>)}
                </datalist>
              </>
            ),
          },
          {
            title: 'What counts as usual?',
            hint: 'Only paths taken by at least this share of cases go into the model.',
            children: (
              <div>
                <SegmentedControl
                  label="Usual behaviour means paths in at least"
                  variant="muted"
                  value={String(noise)}
                  onChange={(v) => setNoise(parseFloat(v))}
                  options={NOISE_OPTIONS}
                />
              </div>
            ),
          },
          {
            title: 'Search for a fix',
            hint: 'Mining the model takes most of the time on a large log.',
            state: req.loading ? 'running' : data && !data.error ? 'done' : 'todo',
            children: (
              <Button
                variant="primary"
                size="lg"
                className="self-start"
                icon={<Wand2 size={15} />}
                onClick={run}
                disabled={req.loading || !caseInput.trim()}
              >
                Find a fitting version
              </Button>
            ),
          },
        ]}
        aside={
          <SetupAsideCard title="Once found, you'll see">
            <SetupPreview />
            <SetupBullets
              items={[
                'How well the case fits before and after the change.',
                'The case with each dropped and added step marked.',
              ]}
            />
          </SetupAsideCard>
        }
      />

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
        <>
          <FactRow>
            <Fact label="Fit before" value={pct(data.initial_fitness)} title="Token-replay fitness against the model of usual behaviour" />
            <Fact label="Fit after" value={pct(data.final_fitness)} />
            <Fact label="Edits needed" value={data.edit_distance ?? 0} />
            <Fact label="Steps" value={`${data.original_trace?.length ?? 0} to ${data.counterfactual_trace?.length ?? 0}`} />
          </FactRow>
          {data.note && <Note>{data.note}</Note>}
          {!data.note && !fits && (
            <Note>
              The search found no fully fitting version within its budget. This is the closest one it found.
            </Note>
          )}
          {data.edit_distance !== 0 && (
            <AnalysisCard
              title={<>Case <span className="font-mono">{data.case_id ?? asked?.caseId}</span>, with the changes marked</>}
              subtitle="Struck through means dropped. A plus sign means added. A moved step shows as dropped in one place and added in another."
            >
              <div className="flex flex-wrap items-center gap-1.5">
                {steps.map((s, i) => (
                  <span
                    key={i}
                    className={clsx(
                      'rounded-md px-2 py-0.5 text-[12.5px]',
                      s.kind === 'same' && 'bg-tint text-fg-secondary',
                      s.kind === 'removed' && 'bg-accent-soft text-accent-strong line-through',
                      s.kind === 'added' && 'bg-success/10 text-success',
                    )}
                    title={s.kind === 'removed' ? 'Dropped' : s.kind === 'added' ? 'Added' : 'Kept'}
                  >
                    {s.kind === 'added' ? '+ ' : ''}{s.activity}
                  </span>
                ))}
              </div>
            </AnalysisCard>
          )}
          {data.reference_model?.description && (
            <Note>Model of usual behaviour: {data.reference_model.description} Fit is token-replay fitness against it, from 0% to 100%.</Note>
          )}
        </>
      )}
    </div>
  );
}
