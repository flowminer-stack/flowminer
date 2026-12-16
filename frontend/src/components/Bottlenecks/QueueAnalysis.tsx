import clsx from 'clsx';
import { Card, CardHeader, Pill } from '@/components/ui';
import { formatDuration } from '@/utils/format';
import type { QueueMiningResponse } from '@/types';

const HEALTH_TONE = {
  saturated: 'critical',
  strained: 'accent',
  healthy: 'success',
  unknown: 'neutral',
} as const;

const HEALTH_BAR = {
  saturated: 'bg-accent',
  strained: 'bg-accent/60',
  healthy: 'bg-success',
  unknown: 'bg-fg-faint/50',
} as const;

/**
 * Queue model per activity (M/M/c, Erlang C): utilisation and, when the log
 * has start times, how the wait splits into contention, batching, external
 * dependencies and processing.
 */
export default function QueueAnalysis({ data, loading }: { data: QueueMiningResponse | null; loading: boolean }) {
  return (
    <Card aria-labelledby="queue-h">
      <CardHeader
        id="queue-h"
        title="Queues"
        subtitle="A queueing model per activity estimates how busy each step is. It needs start times to tell waiting from working."
      />
      <div className="flex flex-col gap-3 px-5 py-4">
        {loading ? (
          <p className="text-[13px] text-fg-muted">Running the queue model…</p>
        ) : !data || data.per_activity.length === 0 ? (
          <p className="text-[13px] text-fg-muted">No queue data for this log.</p>
        ) : (
          <>
            {data.summary.note && <p className="text-[13px] text-fg-secondary">{data.summary.note}</p>}
            <ul className="flex flex-col divide-y divide-line-divider">
              {data.per_activity.slice(0, 8).map((qa) => {
                const pct = qa.utilization === null ? null : Math.round(qa.utilization * 100);
                const bound = qa.utilization_is_upper_bound === true;
                const split = qa.wait_decomposition.processing_measured !== false;
                const d = qa.wait_decomposition;
                const total = d.resource_contention_s + d.inter_batch_wait_s + d.external_dependency_s + d.processing_s;
                const parts = [
                  { label: 'Contention', s: d.resource_contention_s, cls: 'bg-accent' },
                  { label: 'Batching', s: d.inter_batch_wait_s, cls: 'bg-accent/55' },
                  { label: 'External', s: d.external_dependency_s, cls: 'bg-info/70' },
                  { label: 'Processing', s: d.processing_s, cls: 'bg-fg-faint/50' },
                ];
                const health = qa.queue_health as keyof typeof HEALTH_TONE;
                const delta = qa.expected_wait_time_s !== null ? qa.actual_avg_wait_time_s - qa.expected_wait_time_s : null;
                return (
                  <li key={qa.activity} className="flex flex-wrap items-start gap-x-6 gap-y-2 py-3 first:pt-0 last:pb-0">
                    <div className="flex min-w-0 flex-[1_1_280px] flex-col gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-[14px] font-medium text-fg">{qa.activity}</span>
                        <Pill
                          tone={HEALTH_TONE[health] ?? 'neutral'}
                          shape="tag"
                          title={
                            health === 'unknown'
                              ? 'Without start times the data can only show a queue is healthy, not that it is strained'
                              : undefined
                          }
                        >
                          {health[0].toUpperCase() + health.slice(1)}
                        </Pill>
                        {qa.stability === false && (
                          <Pill tone="critical" shape="tag">
                            Unstable
                          </Pill>
                        )}
                      </div>
                      <div className="flex items-center gap-2.5">
                        <span aria-hidden className="h-1.5 flex-1 overflow-hidden rounded-full bg-tint">
                          <span
                            className={clsx('block h-full rounded-full', HEALTH_BAR[health] ?? 'bg-fg-faint')}
                            style={{ width: `${Math.min(pct ?? 0, 100)}%` }}
                          />
                        </span>
                        <span className="font-mono text-[12px] text-fg">
                          {pct === null ? 'n/a' : `${bound ? '≤ ' : ''}${pct}%`}
                        </span>
                        <span className="text-[12px] text-fg-muted">
                          {bound ? 'busy at most' : 'busy'}, <span className="font-mono">{qa.estimated_servers}</span>{' '}
                          {qa.estimated_servers === 1 ? 'server' : 'servers'}
                        </span>
                      </div>
                      {!split ? (
                        <p className="text-[12px] text-fg-muted">
                          Wait and work together: <span className="font-mono">{formatDuration(qa.actual_avg_wait_time_s)}</span>.
                          They can't be split without start times.
                        </p>
                      ) : (
                        total > 0 && (
                          <div className="flex flex-col gap-1.5">
                            <div aria-hidden className="flex h-2 overflow-hidden rounded-sm">
                              {parts.map((p) => (
                                <span key={p.label} className={p.cls} style={{ width: `${(p.s / total) * 100}%` }} />
                              ))}
                            </div>
                            <div className="flex flex-wrap gap-x-3 gap-y-0.5 text-[12px] text-fg-muted">
                              {parts.map((p) => (
                                <span key={p.label} className="flex items-center gap-1">
                                  <span aria-hidden className={clsx('h-2 w-2 rounded-sm', p.cls)} />
                                  {p.label} <span className="font-mono text-fg-secondary">{formatDuration(p.s)}</span>
                                </span>
                              ))}
                            </div>
                          </div>
                        )
                      )}
                    </div>
                    <dl className="m-0 grid grid-cols-[auto_auto] gap-x-3 gap-y-0.5 text-[12px]">
                      <dt className="text-fg-muted">{split ? 'Actual wait' : 'Time before'}</dt>
                      <dd className="m-0 text-right font-mono">{formatDuration(qa.actual_avg_wait_time_s)}</dd>
                      {qa.expected_wait_time_s !== null && (
                        <>
                          <dt className="text-fg-muted">Model expects</dt>
                          <dd className="m-0 text-right font-mono">{formatDuration(qa.expected_wait_time_s)}</dd>
                        </>
                      )}
                      {delta !== null && (
                        <>
                          <dt className="text-fg-muted">Difference</dt>
                          <dd className={clsx('m-0 text-right font-mono', delta > 0 ? 'text-accent-strong' : 'text-success')}>
                            {delta > 0 ? '+' : '−'}
                            {formatDuration(Math.abs(delta))}
                          </dd>
                        </>
                      )}
                    </dl>
                  </li>
                );
              })}
            </ul>
            <p className="text-[12px] text-fg-muted">
              M/M/c Erlang C model per activity. Busy share is arrivals over servers times service rate, with the service
              rate from measured processing time (Senderovich et al., 2015).
            </p>
          </>
        )}
      </div>
    </Card>
  );
}
