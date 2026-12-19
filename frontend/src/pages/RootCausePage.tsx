import { useEffect, useMemo, useState } from 'react';
import { useTrackInitiative } from '@/components/Value/InitiativeDialog';
import { Link, useParams } from 'react-router-dom';
import { Search } from 'lucide-react';
import { useActiveProcessFilter, useFilterStore } from '@/store/filterStore';
import { useMiningStore } from '@/store';
import { useEventLogData } from '@/hooks/useProcessMining';
import ErrorState from '@/components/common/ErrorState';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { formatDuration, plural } from '@/utils/format';
import { Button, Card, CardHeader, EmptyState, LockNote, Pill, Table, buttonClasses, num } from '@/components/ui';
import {
  DetailActions,
  DetailFacts,
  DetailHeader,
  DetailInset,
  RankBar,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  SummaryStrip,
  rankedRowClass,
} from '@/components/patterns';
import type { RootCauseResponse } from '@/types';
import { useWriteLock } from '@/store/authStore';

type Factor = RootCauseResponse['factors'][number];

/** How much longer (positive) or shorter (negative) the factor's cases run, in percent. */
function gapPct(f: Factor): number {
  return f.avg_duration_normal > 0 ? ((f.avg_duration_affected - f.avg_duration_normal) / f.avg_duration_normal) * 100 : 0;
}

function gapLabel(p: number): string {
  return `${p >= 0 ? '+' : '-'}${Math.abs(Math.round(p)).toLocaleString()}%`;
}

function pLabel(p: number | null | undefined): string {
  if (p == null) return '-';
  return p < 0.001 ? '< 0.001' : p.toFixed(3);
}

function factorKey(f: Factor): string {
  return `${f.attribute}=${f.value}`;
}

export default function RootCausePage() {
  const writeLock = useWriteLock();
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const { eventLog } = useEventLogData(eventLogId);
  const { track, dialog: trackDialog } = useTrackInitiative(eventLog?.project_id);
  const { rootCause, rootCauseLoading, error, fetchRootCause } = useMiningStore();
  const addChip = useFilterStore((s) => s.addChip);
  // The filter chips scope this page (A-007).
  const filters = useActiveProcessFilter(eventLogId);
  const [selected, setSelected] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    if (eventLogId) fetchRootCause(eventLogId, filters);
  }, [eventLogId, fetchRootCause, filters]);

  // Slower factors first, by the size of the gap; faster ones after.
  const factors = useMemo(
    () => [...(rootCause?.factors ?? [])].sort((a, b) => gapPct(b) - gapPct(a)),
    [rootCause],
  );
  const shown = showAll ? factors : factors.slice(0, 15);
  const current = factors.find((f) => factorKey(f) === selected) ?? factors[0] ?? null;
  const maxGap = Math.max(1, ...factors.map((f) => Math.abs(gapPct(f))));

  if (rootCauseLoading) {
    return (
      <div role="status" className="flex min-h-[40vh] flex-col items-center justify-center gap-3 text-[13px] text-fg-secondary">
        <LoadingSpinner size="md" />
        Comparing slow and fast cases…
      </div>
    );
  }
  if (error) return <ErrorState message={error} onRetry={() => eventLogId && fetchRootCause(eventLogId, filters)} />;
  if (!rootCause) return null;

  const scope = (f: Factor) => {
    if (f.attribute === 'resource') {
      addChip({ type: 'resource', label: `resource: ${f.value}`, payload: { name: f.value } });
    } else {
      addChip({
        type: 'attribute_value',
        label: `${f.attribute}: ${f.value}`,
        payload: { attribute: f.attribute, value: f.value, exclude: false },
      });
    }
  };

  const trackFix = (f: Factor) => {
    if (!eventLog?.project_id) return;
    // Measured on the cases with this value, as the factor was.
    track({
      name: `Speed up cases where ${f.attribute} is "${f.value}"`,
      description: `Cases where ${f.attribute} is "${f.value}" average ${formatDuration(f.avg_duration_affected)}, against ${formatDuration(f.avg_duration_normal)} for the rest (${plural(f.case_count, 'case')}).`,
      metric: 'segment_case_duration',
      baseline_value: f.avg_duration_affected,
      target_value: f.avg_duration_normal,
      event_log_id: eventLogId,
      scope: { attribute: f.attribute, value: f.value },
    });
  };

  const top = factors[0];
  const topGap = top ? gapPct(top) : 0;
  const significant = factors.filter((f) => f.p_value != null && f.p_value < 0.05).length;

  return (
    <div className="flex flex-col gap-3.5">
      {trackDialog}
      <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />
      {factors.length === 0 ? (
        <EmptyState
          icon={Search}
          title="No factors found"
          description="No case attribute value or resource covers at least 5 cases with others to compare against. Add attribute columns to the log to find what drives slow cases."
        />
      ) : (
        <RankedListDetail
          detailLabel="Selected factor"
          summary={
            <SummaryStrip
              ariaLabel="Root cause summary"
              value={gapLabel(topGap)}
              emphasis={topGap > 0}
              label={`${topGap >= 0 ? 'longer' : 'shorter'} when ${top.attribute} is ${top.value}`}
              sub={`${plural(top.case_count, 'case')}`}
            >
              <p className="m-0">
                FlowMiner compared case duration across every attribute value and resource. {factors.length} factors
                cover enough cases to compare, and {significant} of them are unlikely to be chance. A factor that goes
                with slow cases is a lead, not proof that it causes them.
              </p>
            </SummaryStrip>
          }
          list={
            <RankedListCard
              id="rc-h"
              title="What goes with slow cases"
              subtitle="Average duration of cases with this value against all other cases. Select a row to dig in."
              footer={
                factors.length > 15 ? (
                  <button type="button" onClick={() => setShowAll((v) => !v)} className="font-medium text-fg hover:text-accent-strong">
                    {showAll ? 'Show the top 15' : `Show all ${factors.length} factors`}
                  </button>
                ) : undefined
              }
            >
              <Table minWidth={640} className="[&_tr>:first-child]:!pl-2.5">
                <thead>
                  <tr>
                    <th scope="col" className="w-[30%] !pl-4">
                      Factor
                    </th>
                    <th scope="col" className="w-[34%]">
                      Duration gap
                    </th>
                    <th scope="col" className="!text-right">
                      Cases
                    </th>
                    <th scope="col" className="!text-right">
                      Average
                    </th>
                    <th scope="col">Evidence</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((f) => {
                    const k = factorKey(f);
                    const isSel = current ? factorKey(current) === k : false;
                    const g = gapPct(f);
                    const sig = f.p_value != null && f.p_value < 0.05;
                    return (
                      <tr key={k} className={rankedRowClass(isSel)}>
                        <th scope="row" className="!py-1.5">
                          <RowSelectButton selected={isSel} onSelect={() => setSelected(k)} className="!text-[13.5px]">
                            <span className="text-fg-secondary">{f.attribute}</span> = {f.value}
                          </RowSelectButton>
                        </th>
                        <td className="!py-1.5">
                          <div className="flex items-center gap-2.5">
                            <span className="min-w-[56px] font-mono">{gapLabel(g)}</span>
                            <RankBar share={Math.abs(g) / maxGap} tone={g >= 0 ? 'accent' : 'muted'} />
                          </div>
                        </td>
                        <td className={`${num} !py-1.5 text-fg-secondary`}>{f.case_count.toLocaleString()}</td>
                        <td className={`${num} !py-1.5 text-fg-secondary`}>{formatDuration(f.avg_duration_affected)}</td>
                        <td className="!py-1.5">
                          <Pill shape="tag" tone={sig ? 'accent' : 'neutral'}>
                            {sig ? 'Strong' : 'Maybe chance'}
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
                <DetailHeader eyebrow="Factor" title={`${current.attribute} = ${current.value}`}>
                  Cases where {current.attribute} is {current.value} take {formatDuration(current.avg_duration_affected)} on
                  average, against {formatDuration(current.avg_duration_normal)} for the rest. That is{' '}
                  {Math.abs(Math.round(gapPct(current)))}% {gapPct(current) >= 0 ? 'longer' : 'shorter'}, across{' '}
                  {plural(current.case_count, 'case')}.
                </DetailHeader>
                <DetailFacts
                  facts={[
                    { label: 'These cases', value: formatDuration(current.avg_duration_affected) },
                    { label: 'All others', value: formatDuration(current.avg_duration_normal) },
                  ]}
                />
                <DetailInset title="Could this be chance?">
                  <span className="text-[12.5px] leading-[1.45] text-fg-secondary">
                    {current.p_value == null
                      ? 'No test result for this factor.'
                      : current.p_value < 0.05
                        ? `Unlikely. A Mann-Whitney test gives p ${pLabel(current.p_value)}, below the usual 0.05 line.`
                        : `Possibly. A Mann-Whitney test gives p ${pLabel(current.p_value)}, above the usual 0.05 line. Check it on more cases before acting.`}
                  </span>
                </DetailInset>
                <DetailActions
                  primary={
                    <Button variant="primary" onClick={() => scope(current)}>
                      Scope to these cases
                    </Button>
                  }
                  secondary={[
                    <Link key="map" to={`/process/${eventLogId}?tab=map`} className={buttonClasses({ variant: 'secondary' })}>
                      Show on map
                    </Link>,
                    <Button key="track" variant="secondary" lockReason={writeLock} disabled={!eventLog?.project_id} onClick={() => trackFix(current)}>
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

      {rootCause.correlations.length > 0 && (
        <Card aria-labelledby="corr-h">
          <CardHeader
            id="corr-h"
            title="Numeric attributes"
            subtitle="Correlation with case duration. Above zero means higher values go with longer cases."
          />
          <Table minWidth={520}>
            <thead>
              <tr>
                <th scope="col">Attribute</th>
                <th scope="col" className="!text-right">
                  Correlation
                </th>
                <th scope="col" className="!text-right">
                  p-value
                </th>
                <th scope="col">Evidence</th>
              </tr>
            </thead>
            <tbody>
              {rootCause.correlations.map((c) => (
                <tr key={c.attribute}>
                  <th scope="row" className="font-medium text-fg">
                    {c.attribute}
                  </th>
                  <td className={num}>
                    {c.correlation_value > 0 ? '+' : ''}
                    {c.correlation_value.toFixed(3)}
                  </td>
                  <td className={`${num} text-fg-secondary`}>{pLabel(c.p_value)}</td>
                  <td>
                    <Pill shape="tag" tone={c.p_value < 0.05 ? 'accent' : 'neutral'}>
                      {c.p_value < 0.05 ? 'Strong' : 'Maybe chance'}
                    </Pill>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </Card>
      )}
    </div>
  );
}
