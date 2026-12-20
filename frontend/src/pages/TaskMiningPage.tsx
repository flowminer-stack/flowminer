import { useEffect, useState } from 'react';
import { logOptionLabel } from '@/utils/logLabel';
import { useParams } from 'react-router-dom';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import { Cpu, Link2, Play, Video } from 'lucide-react';
import {
  taskMining as taskMiningApi,
  eventLogs as eventLogsApi,
  type TaskPattern,
  type TaskPatternCrossLink,
} from '@/api/client';
import type { EventLog } from '@/types';
import { useUIStore } from '@/store';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Button, Card, CardHeader, EmptyState, Page, PageHeader, Pill, Select, StatBar, Table, num } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { useWriteLock } from '@/store/authStore';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import ErrorState from '@/components/common/ErrorState';
import { describeApiError } from '@/utils/apiError';
import InterAppGraph from '@/components/TaskMining/InterAppGraph';
import AppTeamHeatmap from '@/components/TaskMining/AppTeamHeatmap';
import { plural } from '@/utils/format';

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
  // Mining stores patterns, so it is off for the demo and viewers. Matching
  // to the process only computes and stays on.
  const lock = useWriteLock();
  const project = useActiveContextStore((s) => (s.project && s.project.id === projectId ? s.project : null));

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
      setPatternsError(describeApiError(err, "Task patterns didn't load.").message);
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
      // Not fatal. Patterns still show without a log to match against.
    }
  };

  const loadRecordings = async () => {
    if (!projectId) return;
    setRecordingsLoading(true);
    try {
      const list = await taskMiningApi.listRecordings(projectId);
      setRecordings(list);
    } catch {
      // Not fatal. The recordings card is only for information.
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
          message: `Discovered ${plural(r.patterns, 'pattern')}, kept the top ${r.stored ?? r.patterns}.`,
        });
        await loadPatterns();
      }
    } catch (err) {
      addNotification({
        type: 'error',
        title: "Mining didn't finish",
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
        title: 'Matched to the process',
        message: `${plural(r.cross_links.length, 'pattern')} matched against ${plural(r.activities_considered, 'activity', 'activities')}.`,
      });
    } catch (err) {
      addNotification({
        type: 'error',
        title: "Matching didn't work",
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

  const agentPath = <code className="rounded-[5px] bg-tint px-1 py-0.5 font-mono text-[12px] text-fg-secondary">tools/capture_agent/</code>;

  return (
    <Page>
      <PageHeader
        title="Task mining"
        breadcrumb={project ? [{ label: 'Projects', to: '/projects' }, { label: project.name, to: `/projects/${project.id}` }] : undefined}
        subtitle="Repeated desktop tasks found in screen recordings, matched to the steps of your process."
        actions={
          <Button
            variant="primary"
            size="lg"
            onClick={runMining}
            lockReason={lock}
            disabled={mining}
            title="Look for repeated task patterns in the recordings"
            icon={<Play size={15} />}
          >
            {mining ? 'Mining…' : 'Find patterns'}
          </Button>
        }
      />
      {projectId && <ProjectSubnav projectId={projectId} active="task-mining" className="" />}

      <Card aria-labelledby="rec-h">
        <CardHeader
          id="rec-h"
          title="Recordings"
          subtitle="Desktop events streamed in by the capture agent."
          action={recordings.length > 0 ? <Pill shape="count">{recordings.length}</Pill> : undefined}
        />
        {recordingsLoading ? (
          <p className="m-0 px-5 py-4 text-[13px] text-fg-muted">Loading recordings…</p>
        ) : recordings.length === 0 ? (
          <EmptyState
            variant="inline"
            icon={Video}
            title="No recordings yet"
            description={<>Run the capture agent in {agentPath} to stream desktop events into this project.</>}
          />
        ) : (
          <Table minWidth={520}>
            <thead>
              <tr>
                <th scope="col">Host</th>
                <th scope="col">Started</th>
                <th scope="col" className={num}>Events</th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {recordings.map((rec) => (
                <tr key={rec.id}>
                  <th scope="row" className="font-mono">{rec.hostname ?? '-'}</th>
                  <td className="font-mono">
                    {rec.started_at
                      ? new Date(rec.started_at).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })
                      : '-'}
                  </td>
                  <td className={num}>{rec.event_count.toLocaleString()}</td>
                  <td>{rec.ended_at ? <Pill tone="success">Complete</Pill> : <Pill tone="info" dot>Recording</Pill>}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>

      <Card aria-labelledby="pat-h">
        <CardHeader
          id="pat-h"
          title="Task patterns"
          subtitle="Sequences of app and window switches that repeat, with how easy each looks to automate."
          action={
            logs.length > 0 ? (
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor="tm-log" className="text-[13px] text-fg-secondary">
                  Match to
                </label>
                <Select
                  id="tm-log"
                  aria-label="Match to"
                  size="sm"
                  className="max-w-[220px]"
                  value={selectedLogId ?? ''}
                  onChange={(e) => setSelectedLogId(e.target.value)}
                  options={logs.map((l) => ({ value: l.id, label: logOptionLabel(l, logs) }))}
                />
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={runCrossLink}
                  disabled={linking || !selectedLogId || patterns.length === 0}
                  title="Match each task pattern to the closest activity in the log"
                  icon={<Link2 size={13} />}
                >
                  {linking ? 'Matching…' : 'Match to process'}
                </Button>
              </div>
            ) : undefined
          }
        />
        {loading ? (
          <div className="px-5 py-6">
            <LoadingSpinner text="Loading task patterns…" />
          </div>
        ) : patternsError ? (
          <div className="px-5 py-4">
            <ErrorState message={patternsError} onRetry={loadPatterns} />
          </div>
        ) : patterns.length === 0 ? (
          <EmptyState
            variant="inline"
            icon={Cpu}
            title="No task patterns yet"
            description={
              <>
                Patterns come from recordings made by the capture agent in {agentPath}. Once recordings arrive, click
                Find patterns.
              </>
            }
          />
        ) : (
          <Table minWidth={820}>
            <thead>
              <tr>
                <th scope="col">Pattern</th>
                <th scope="col" className={num}>Runs</th>
                <th scope="col" className={num}>Steps</th>
                <th scope="col">Automation score</th>
                <th scope="col">Matching process steps</th>
              </tr>
            </thead>
            <tbody>
              {patterns.map((p) => {
                const link = getCrossLinkFor(p.id);
                const score = p.automatable_score;
                return (
                  <tr key={p.id}>
                    <th scope="row" className="max-w-[320px] align-top">
                      <p className="m-0 truncate font-medium text-fg" title={p.name}>{p.name}</p>
                      {p.sequence.length > 0 && (
                        <p className="m-0 mt-0.5 truncate font-mono text-[11px] font-normal text-fg-muted">
                          {p.sequence.slice(0, 4).map(([a, t]) => `${a}::${t}`).join(' → ')}
                          {p.sequence.length > 4 && ` +${p.sequence.length - 4}`}
                        </p>
                      )}
                    </th>
                    <td className={`${num} align-top`}>{p.frequency.toLocaleString()}</td>
                    <td className={`${num} align-top`}>{p.sequence.length}</td>
                    <td className="align-top">
                      <div className="flex items-center gap-2">
                        <div className="w-16">
                          <StatBar value={score} tone="ink" />
                        </div>
                        <span className="font-mono text-[12px] text-fg-secondary">{(score * 100).toFixed(0)}%</span>
                        {score > 0.7 && <Pill tone="success" shape="tag">Good fit</Pill>}
                      </div>
                    </td>
                    <td className="align-top">
                      {!crossLinks ? (
                        <span className="text-[12px] text-fg-muted">Click Match to process</span>
                      ) : !link || link.top_activities.length === 0 ? (
                        <span className="text-[12px] text-fg-muted">No close match</span>
                      ) : (
                        <div className="flex flex-col gap-1">
                          {link.top_activities.map((a) => (
                            <div key={a.activity} className="flex items-center gap-2">
                              <Pill tone="info" shape="tag" title={`Overall similarity ${(link.overall_similarity * 100).toFixed(0)}%`}>
                                {a.activity}
                              </Pill>
                              <span className="font-mono text-[11px] text-fg-muted">{(a.score * 100).toFixed(0)}%</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        )}
      </Card>

      {/* Application views. They read an "application" column, so they only
          load for a log that has one. Without it the calls would answer 404. */}
      {selectedLog &&
        (hasAppColumn ? (
          <>
            <InterAppGraph eventLogId={selectedLog.id} />
            {selectedLog.resource_column && <AppTeamHeatmap eventLogId={selectedLog.id} />}
          </>
        ) : (
          <Callout>
            <span className="font-mono">{selectedLog.name}</span> has no <code className="font-mono">application</code>{' '}
            column, so the app switching graph and the team heatmap have nothing to show. Pick a log that records which
            application each event happened in.
          </Callout>
        ))}
    </Page>
  );
}
