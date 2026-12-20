import { useEffect, useState } from 'react';
import { mining as miningApi, eventLogs as eventLogsApi } from '@/api/client';
import type { FourEyesResponse, EventLog } from '@/types';
import { Eye } from 'lucide-react';
import { getCached, setCached } from '@/store/analysisCache';
import { useActiveProcessFilter } from '@/store/filterStore';
import { Button, ButtonLink, Select, Table } from '@/components/ui';
import {
  RankedListDetail,
  RankedListCard,
  RowSelectButton,
  rankedRowClass,
  DetailHeader,
  DetailActions,
  SetupFirst,
  SetupAsideCard,
  SetupPreview,
  SetupBullets,
  SummaryStrip,
} from '@/components/patterns';
import { RequestError } from './analysisKit';
import { plural } from '@/utils/format';

interface Props { eventLogId: string; }


export default function FourEyes({ eventLogId }: Props) {
  const cachedLog = getCached<EventLog>(eventLogId, 'eventLog');
  const [eventLog, setEventLog] = useState<EventLog | null>(cachedLog);
  const [act1, setAct1] = useState(() => {
    const acts = cachedLog?.activities_list ?? [];
    return acts.length >= 1 ? acts[0] : '';
  });
  const [act2, setAct2] = useState(() => {
    const acts = cachedLog?.activities_list ?? [];
    return acts.length >= 2 ? acts[1] : '';
  });
  const [result, setResult] = useState<FourEyesResponse | null>(null);
  const [checkedPair, setCheckedPair] = useState<[string, string]>(['', '']);
  const [loading, setLoading] = useState(!cachedLog);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState(0);

  useEffect(() => {
    const existing = getCached<EventLog>(eventLogId, 'eventLog');
    if (existing) {
      setEventLog(existing);
      const acts = existing.activities_list ?? [];
      if (acts.length >= 1) setAct1(acts[0]);
      if (acts.length >= 2) setAct2(acts[1]);
      setLoading(false);
      return;
    }
    setLoading(true);
    eventLogsApi.get(eventLogId)
      .then((el) => {
        setCached(eventLogId, 'eventLog', el);
        setEventLog(el);
        const acts = el.activities_list ?? [];
        if (acts.length >= 1) setAct1(acts[0]);
        if (acts.length >= 2) setAct2(acts[1]);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [eventLogId]);

  // The filter chips scope the cases checked (A-007).
  const filters = useActiveProcessFilter(eventLogId);

  const check = () => {
    if (!act1 || !act2) return;
    setChecking(true);
    setError(null);
    setResult(null);
    miningApi.checkFourEyes(eventLogId, act1, act2, filters)
      .then((r) => {
        setCheckedPair([act1, act2]);
        setSelected(0);
        setResult(r);
      })
      .catch(() => setError('The four-eyes check failed. Try again.'))
      .finally(() => setChecking(false));
  };

  const activities = eventLog?.activities_list ?? [];
  const same = act1 !== '' && act1 === act2;

  const picker = (label: string, value: string, onChange: (v: string) => void) =>
    loading ? (
      <div className="skeleton h-10 w-full max-w-[280px] rounded-lg" aria-label="Loading activities" />
    ) : (
      <Select
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full max-w-[280px]"
        options={activities.map((a) => ({ value: a, label: a }))}
      />
    );

  const setup = (
    <SetupFirst
      id="four-eyes-h"
      title="Check that two steps are done by two people"
      description="Segregation of duties. FlowMiner looks for cases where the same person did both steps, for example created and approved an order."
      steps={[
        { title: 'First step', hint: 'Usually the one that creates or requests.', children: picker('First activity', act1, setAct1) },
        { title: 'Second step', hint: 'Usually the one that approves or releases.', children: picker('Second activity', act2, setAct2) },
        {
          title: 'Run the check',
          hint: same ? 'Pick two different steps.' : 'Checks every case in scope. Takes a few seconds.',
          state: checking ? 'running' : result ? 'done' : 'todo',
          children: (
            <Button
              variant="primary"
              size="lg"
              className="self-start"
              icon={<Eye size={15} />}
              onClick={check}
              disabled={checking || loading || !act1 || !act2 || same}
            >
              {checking ? 'Checking…' : result ? 'Check again' : 'Check cases'}
            </Button>
          ),
        },
      ]}
      aside={
        <SetupAsideCard title="Once checked, you'll see">
          <SetupPreview />
          <SetupBullets
            items={[
              'How many cases broke the rule, out of all cases in scope.',
              'Each case where one person did both steps, and who it was.',
            ]}
            footnote="Needs a resource column, so FlowMiner knows who did each step."
          />
        </SetupAsideCard>
      }
    />
  );

  const rate = result && result.total_cases > 0 ? (result.violating_cases / result.total_cases) * 100 : 0;
  const v = result?.violations[selected] ?? result?.violations[0];

  return (
    <div className="flex flex-col gap-3.5">
      {setup}
      {error && <RequestError message={error} onRetry={check} />}

      {result && (
        result.violating_cases > 0 ? (
          <RankedListDetail
            summary={
              <SummaryStrip
                ariaLabel="Four-eyes result"
                value={`${rate.toFixed(1)}%`}
                label="of cases had one person do both steps"
                sub={`${result.violating_cases.toLocaleString()} of ${result.total_cases.toLocaleString()}`}
              >
                Checked &quot;{checkedPair[0]}&quot; against &quot;{checkedPair[1]}&quot;. Each row is a case
                where the same resource did both.
              </SummaryStrip>
            }
            list={
              <RankedListCard
                id="four-eyes-list"
                title="Cases that break the rule"
                subtitle="Select a row to see the case."
                footer={
                  result.violations.length < result.violating_cases
                    ? `Showing ${result.violations.length.toLocaleString()} of ${plural(result.violating_cases, 'case')}.`
                    : undefined
                }
              >
                <Table minWidth={360}>
                  <thead>
                    <tr>
                      <th scope="col">Case</th>
                      <th scope="col">Resource</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.violations.map((row, i) => (
                      <tr key={`${row.case_id}-${i}`} className={rankedRowClass(i === selected)}>
                        <td className="!py-1.5">
                          <RowSelectButton mono selected={i === selected} onSelect={() => setSelected(i)}>
                            {row.case_id}
                          </RowSelectButton>
                        </td>
                        <td className="text-fg-secondary">{row.resource}</td>
                      </tr>
                    ))}
                  </tbody>
                </Table>
              </RankedListCard>
            }
            detailLabel="Selected case"
            detail={
              v && (
                <>
                  <DetailHeader eyebrow="Case" title={v.case_id} mono>
                    {v.resource} did both &quot;{checkedPair[0]}&quot; and &quot;{checkedPair[1]}&quot; in this case.
                  </DetailHeader>
                  <DetailActions
                    primary={
                      <ButtonLink
                        variant="primary"
                        to={`/process/${eventLogId}?tab=cases&case=${encodeURIComponent(v.case_id)}`}
                      >
                        Open the case
                      </ButtonLink>
                    }
                  />
                </>
              )
            }
          />
        ) : (
          <div role="status" className="rounded-xl border border-success/30 bg-success/5 px-5 py-4 text-[14px] text-success">
            No violations. In <span className="font-mono">{result.total_cases.toLocaleString()}</span>{' '}
            {result.total_cases === 1 ? 'case' : 'cases'}, nobody did
            both &quot;{checkedPair[0]}&quot; and &quot;{checkedPair[1]}&quot;.
          </div>
        )
      )}
    </div>
  );
}
