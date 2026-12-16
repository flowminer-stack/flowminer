import { analytics as analyticsApi } from '@/api/client';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { Bot, User } from 'lucide-react';
import { EmptyState, Pill, Table, num } from '@/components/ui';
import { AnalysisCard, Fact, FactRow, Note, RequestError, RequestProgress } from './analysisKit';

interface Props {
  eventLogId: string;
}

export default function AgentMining({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<any>(
    eventLogId,
    'agent_mining',
    analyticsApi.agentMining,
    'Failed to load agent mining',
  );

  if (loading) return <RequestProgress label="Sorting bot work from human work" elapsedSec={0} />;
  if (error) return <RequestError message={error} onRetry={retry} />;
  if (!data) return <EmptyState title="No data" description="The analysis returned nothing for this log." />;

  const { resources = [], handoffs = [], automation_ratio, bot_events, human_events, summary, method } = data;
  const pct = Math.round((automation_ratio || 0) * 100);

  return (
    <div className="flex flex-col gap-3.5">
      {summary && <p className="text-[14px] leading-normal text-fg-secondary">{summary}</p>}
      {method && <Note>How resources are classed: {method}</Note>}

      <FactRow>
        <Fact label="Automation ratio" value={`${pct}%`} />
        <Fact label="Bot events" value={(bot_events || 0).toLocaleString()} />
        <Fact label="Human events" value={(human_events || 0).toLocaleString()} />
      </FactRow>

      <AnalysisCard
        title="Handoffs"
        subtitle="The next step in a case goes to a different resource. Steps that stay with one resource are not counted."
        padded={false}
      >
        {handoffs.length === 0 ? (
          <p className="px-[18px] py-4 text-[13px] text-fg-secondary">No handoffs between resources.</p>
        ) : (
          <Table minWidth={360}>
            <thead>
              <tr>
                <th scope="col">Handoff</th>
                <th scope="col" className="!text-right">Count</th>
              </tr>
            </thead>
            <tbody>
              {handoffs.map((h: any) => (
                <tr key={h.transition}>
                  <th scope="row" className="text-fg">{h.transition}</th>
                  <td className={num + ' text-fg-secondary'}>{h.count.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </AnalysisCard>

      <AnalysisCard title="Resources" subtitle="The 20 busiest." padded={false}>
        <Table minWidth={560}>
          <thead>
            <tr>
              <th scope="col">Resource</th>
              <th scope="col">Kind</th>
              <th scope="col" className="!text-right">Events</th>
              <th
                scope="col"
                className="!text-right"
                title="Median time from this resource's events to the next event in the case, waiting included. A case's last event has no gap."
              >
                Median gap to next
              </th>
              <th scope="col" className="!text-right">Activities</th>
            </tr>
          </thead>
          <tbody>
            {resources.slice(0, 20).map((r: any) => (
              <tr key={r.resource}>
                <th scope="row" className="text-fg">
                  <span className="inline-flex items-center gap-1.5">
                    {r.kind === 'human' ? <User size={13} aria-hidden className="text-fg-muted" /> : <Bot size={13} aria-hidden className="text-fg-muted" />}
                    {r.resource}
                  </span>
                </th>
                <td>
                  <Pill shape="tag" tone={r.kind === 'bot' ? 'info' : r.kind === 'likely_bot' ? 'warning' : 'neutral'}>
                    {r.kind === 'likely_bot' ? 'Likely bot' : r.kind === 'bot' ? 'Bot' : r.kind === 'human' ? 'Human' : r.kind}
                  </Pill>
                </td>
                <td className={num}>{r.events}</td>
                <td className={num}>{r.median_duration_sec != null ? `${r.median_duration_sec}s` : '-'}</td>
                <td className={num}>{r.unique_activities}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      </AnalysisCard>
    </div>
  );
}
