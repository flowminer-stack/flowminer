import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import {
  Cpu,
  Link2,
  Play,
  Activity,
  Zap,
  AlertCircle,
  Video,
} from 'lucide-react';
import clsx from 'clsx';
import {
  taskMining as taskMiningApi,
  eventLogs as eventLogsApi,
  type TaskPattern,
  type TaskPatternCrossLink,
} from '@/api/client';
import type { EventLog } from '@/types';
import { useUIStore } from '@/store';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import PageHeader from '@/components/common/PageHeader';
import ErrorState from '@/components/common/ErrorState';
import { describeApiError } from '@/utils/apiError';
import InterAppGraph from '@/components/TaskMining/InterAppGraph';
import AppTeamHeatmap from '@/components/TaskMining/AppTeamHeatmap';

type Recording = {
  id: string;
  agent_version: string | null;
  hostname: string | null;
  started_at: string | null;
  ended_at: string | null;
  event_count: number;
};

export default function TaskMiningPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const addNotification = useUIStore((s) => s.addNotification);

  const [patterns, setPatterns] = useState<TaskPattern[]>([]);
  const [loading, setLoading] = useState(true);
  const [patternsError, setPatternsError] = useState<string | null>(null);
  const [mining, setMining] = useState(false);
  const [linking, setLinking] = useState(false);
  const [logs, setLogs] = useState<EventLog[]>([]);
  const [selectedLogId, setSelectedLogId] = useState<string | null>(null);
  const [crossLinks, setCrossLinks] = useState<TaskPatternCrossLink[] | null>(null);
  const [recordings, setRecordings] = useState<Recording[]>([]);
  const [recordingsLoading, setRecordingsLoading] = useState(true);

  const loadPatterns = async () => {
    if (!projectId) return;
    setLoading(true);
    setPatternsError(null);
    try {
      const list = await taskMiningApi.listPatterns(projectId);
      setPatterns(list);
    } catch (err) {
      setPatternsError(describeApiError(err, 'Could not load task patterns.').message);
    } finally {
      setLoading(false);
    }
  };

  const loadEventLogs = async () => {
    if (!projectId) return;
    try {
      const list = await eventLogsApi.list(projectId);
      setLogs(list);
      if (list.length > 0 && !selectedLogId) {
        setSelectedLogId(list[0].id);
      }
    } catch {
      // Non-fatal — user can still view patterns without cross-linking
    }
  };

  const loadRecordings = async () => {
    if (!projectId) return;
    setRecordingsLoading(true);
    try {
      const list = await taskMiningApi.listRecordings(projectId);
      setRecordings(list);
    } catch {
      // Non-fatal — recordings panel is informational
    } finally {
      setRecordingsLoading(false);
    }
  };

  useEffect(() => {
    loadPatterns();
    loadEventLogs();
    loadRecordings();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  const runMining = async () => {
    if (!projectId) return;
    setMining(true);
    try {
      const r = await taskMiningApi.mine(projectId);
      if (r.message) {
        addNotification({
          type: 'info',
          title: 'No recordings to mine',
          message: r.message,
        });
      } else {
        addNotification({
          type: 'success',
          title: 'Task mining complete',
          message: `Discovered ${r.patterns} patterns, kept the top ${r.stored ?? r.patterns}.`,
        });
        await loadPatterns();
      }
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'Mining failed',
        message: describeApiError(err, 'Something went wrong. Try again.').message,
      });
    } finally {
      setMining(false);
    }
  };

  const runCrossLink = async () => {
    if (!projectId || !selectedLogId) return;
    setLinking(true);
    try {
      const r = await taskMiningApi.crossLink(projectId, selectedLogId, 0.4);
      setCrossLinks(r.cross_links);
      addNotification({
        type: 'success',
        title: 'Cross-link complete',
        message: `${r.cross_links.length} patterns matched against ${r.activities_considered} activities.`,
      });
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'Cross-link failed',
        message: describeApiError(err, 'Something went wrong. Try again.').message,
      });
    } finally {
      setLinking(false);
    }
  };

  const selectedLog = logs.find((l) => l.id === selectedLogId) ?? null;
  const hasAppColumn = !!selectedLog?.additional_columns?.includes('application');

  const getCrossLinkFor = (patternId: string): TaskPatternCrossLink | undefined => {
    return crossLinks?.find((cl) => cl.pattern_id === patternId);
  };

  return (
    <div>
      <PageHeader
        title="Task mining"
        icon={Cpu}
        description="Find repeatable desktop-task patterns in captured recordings, then link them to the activities in your process log."
        backTo={-1}
      />

      <div className="mt-5 flex flex-wrap items-center gap-2">
        <button onClick={runMining} disabled={mining} className="btn-primary flex items-center gap-1.5">
          <Play size={13} />
          {mining ? 'Mining…' : 'Run pattern mining'}
        </button>

        {logs.length > 0 && (
          <>
            <div className="h-6 w-px bg-line" />
            <label className="text-[11px] text-fg-muted">Cross-link against:</label>
            <select
              value={selectedLogId ?? ''}
              onChange={(e) => setSelectedLogId(e.target.value)}
              className="input text-[11px]"
              style={{ minWidth: 200 }}
            >
              {logs.map((l) => (
                <option key={l.id} value={l.id}>
                  {l.name}
                </option>
              ))}
            </select>
            <button
              onClick={runCrossLink}
              disabled={linking || !selectedLogId || patterns.length === 0}
              className="btn-secondary flex items-center gap-1.5"
              title="Match each task pattern to its closest process-mining activity"
            >
              <Link2 size={13} />
              {linking ? 'Linking…' : 'Cross-link to process'}
            </button>
          </>
        )}
      </div>

      {/* Recordings summary */}
      <div className="mt-6">
        <div className="mb-1 flex items-center gap-2">
          <Video size={14} className="text-fg-faint" />
          <p className="text-[11px] font-semibold uppercase tracking-wider text-fg-faint">
            Captured recordings
          </p>
        </div>
        {recordingsLoading ? (
          <div className="card flex items-center gap-2 p-4 text-[12px] text-fg-muted">
            <div className="h-3 w-3 animate-spin rounded-full border border-line border-t-accent" />
            Loading recordings…
          </div>
        ) : recordings.length === 0 ? (
          <div className="card flex items-center gap-3 p-4">
            <Video size={20} className="shrink-0 text-fg-ghost" />
            <p className="text-[12px] text-fg-muted">
              No recordings yet. Run the capture agent in{' '}
              <code className="rounded bg-tint px-1 py-0.5 text-[11px] text-fg-secondary">
                tools/capture_agent/
              </code>{' '}
              to start streaming desktop events into FlowMiner.
            </p>
          </div>
        ) : (
          <div className="card overflow-hidden">
            <table className="w-full text-[12px]">
              <thead>
                <tr className="border-b border-line bg-surface-1 text-left">
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                    Host
                  </th>
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                    Started
                  </th>
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                    Events
                  </th>
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">
                    Status
                  </th>
                </tr>
              </thead>
              <tbody>
                {recordings.map((rec) => (
                  <tr key={rec.id} className="border-b border-line last:border-b-0 hover:bg-tint">
                    <td className="px-3 py-2.5 font-medium text-fg">
                      {rec.hostname ?? <span className="text-fg-faint">—</span>}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums text-fg-secondary">
                      {rec.started_at
                        ? new Date(rec.started_at).toLocaleString(undefined, {
                            dateStyle: 'short',
                            timeStyle: 'short',
                          })
                        : <span className="text-fg-faint">—</span>}
                    </td>
                    <td className="px-3 py-2.5 tabular-nums text-fg-secondary">
                      {rec.event_count.toLocaleString()}
                    </td>
                    <td className="px-3 py-2.5">
                      {rec.ended_at ? (
                        <span className="badge badge-emerald">Complete</span>
                      ) : (
                        <span className="badge badge-accent">Recording</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="mt-6">
        {loading ? (
          <LoadingSpinner text="Loading task patterns..." />
        ) : patternsError ? (
          <ErrorState message={patternsError} onRetry={loadPatterns} />
        ) : patterns.length === 0 ? (
          <div className="card flex flex-col items-center p-10 text-center">
            <Cpu className="text-fg-ghost" size={40} />
            <p className="mt-4 text-[14px] font-semibold text-fg">No task patterns yet</p>
            <p className="mt-1 max-w-md text-[12px] text-fg-muted">
              Task patterns come from desktop recordings captured by the reference capture agent in{' '}
              <code className="rounded bg-tint px-1 py-0.5 text-[11px] text-fg-secondary">tools/capture_agent/</code>.
              Run the agent to stream active-window events into FlowMiner, then click <b>Run pattern mining</b> above.
            </p>
          </div>
        ) : (
          <div className="card overflow-hidden">
            <table className="w-full text-[12px]">
              <thead>
                <tr className="border-b border-line bg-surface-1 text-left">
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">Pattern</th>
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">Frequency</th>
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">Steps</th>
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">Automation score</th>
                  <th className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-fg-muted">Matched process activities</th>
                </tr>
              </thead>
              <tbody>
                {patterns.map((p) => {
                  const link = getCrossLinkFor(p.id);
                  return (
                    <tr key={p.id} className="border-b border-line last:border-b-0 hover:bg-tint">
                      <td className="px-3 py-3 align-top">
                        <div className="flex items-start gap-2">
                          <Activity size={14} className="mt-0.5 shrink-0 text-accent" />
                          <div className="min-w-0">
                            <p className="truncate font-medium text-fg" title={p.name}>
                              {p.name}
                            </p>
                            {p.sequence.length > 0 && (
                              <p className="mt-0.5 truncate text-[10px] text-fg-faint">
                                {p.sequence.slice(0, 4).map(([a, t]) => `${a}::${t}`).join(' → ')}
                                {p.sequence.length > 4 && ` +${p.sequence.length - 4}`}
                              </p>
                            )}
                          </div>
                        </div>
                      </td>
                      <td className="px-3 py-3 align-top tabular-nums text-fg-secondary">
                        {p.frequency.toLocaleString()}
                      </td>
                      <td className="px-3 py-3 align-top tabular-nums text-fg-secondary">
                        {p.sequence.length}
                      </td>
                      <td className="px-3 py-3 align-top">
                        <div className="flex items-center gap-2">
                          <div className="h-1.5 w-16 overflow-hidden rounded-full bg-line">
                            <div
                              className={clsx(
                                'h-full rounded-full',
                                p.automatable_score > 0.7
                                  ? 'bg-success'
                                  : p.automatable_score > 0.4
                                    ? 'bg-warning'
                                    : 'bg-danger',
                              )}
                              style={{ width: `${p.automatable_score * 100}%` }}
                            />
                          </div>
                          <span className="tabular-nums text-[11px] text-fg-muted">
                            {(p.automatable_score * 100).toFixed(0)}%
                          </span>
                          {p.automatable_score > 0.7 && <Zap size={11} className="text-success" />}
                        </div>
                      </td>
                      <td className="px-3 py-3 align-top">
                        {!crossLinks ? (
                          <span className="text-[10px] text-fg-faint">Click &ldquo;Cross-link to process&rdquo;</span>
                        ) : !link || link.top_activities.length === 0 ? (
                          <span className="inline-flex items-center gap-1 text-[10px] text-fg-faint">
                            <AlertCircle size={10} /> No strong match
                          </span>
                        ) : (
                          <div className="space-y-1">
                            {link.top_activities.map((a) => (
                              <div key={a.activity} className="flex items-center gap-2">
                                <span
                                  className="rounded bg-accent/10 px-1.5 py-0.5 text-[10px] font-medium text-accent"
                                  title={`Overall similarity: ${(link.overall_similarity * 100).toFixed(0)}%`}
                                >
                                  {a.activity}
                                </span>
                                <span className="tabular-nums text-[10px] text-fg-faint">
                                  {(a.score * 100).toFixed(0)}%
                                </span>
                              </div>
                            ))}
                          </div>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Application views. They read an "application" column, so they only
          load for a log that has one. Without it the calls would answer 404. */}
      {selectedLog && (
        <div className="mt-8 space-y-4">
          {hasAppColumn ? (
            <>
              <InterAppGraph eventLogId={selectedLog.id} />
              {selectedLog.resource_column && <AppTeamHeatmap eventLogId={selectedLog.id} />}
            </>
          ) : (
            <div className="card p-5">
              <p className="text-[13px] font-semibold text-fg">No application data in {selectedLog.name}</p>
              <p className="mt-1 text-[12px] text-fg-muted">
                The application graph and the team heatmap need a log with an <code>application</code> column.
                Pick another log above, or upload one that records which application each event happened in.
              </p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
