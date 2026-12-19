import { useState, useCallback, useEffect, useRef } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { FlaskConical, Plus, RefreshCw } from 'lucide-react';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { VizPageHeader } from '@/components/viz/vizKit';
import { Button, Card, CardHeader, EmptyState, Page, SegmentedControl } from '@/components/ui';
import { mining } from '@/api/client';
import { useEventLogData } from '@/hooks/useProcessMining';
import { useUIStore } from '@/store';
import { PageLoading } from '@/components/common/PageStates';
import DESPanel from '@/components/Simulation/DESPanel';
import ModificationCard from '@/components/Simulation/ModificationCard';
import MonteCarloResults from '@/components/Simulation/MonteCarloResults';
import type {
  SimulationModification,
  SimulationResponse,
} from '@/types';
import { plural } from '@/utils/format';

// ─── Page ─────────────────────────────────────────────────────────────────────

// The API's limit for num_traces (SimulationRequest.num_traces, le=10000).
const MAX_TRACES = 10000;

export default function SimulationPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const addNotification = useUIStore((s) => s.addNotification);

  const { eventLog, loading: eventLogLoading } = useEventLogData(eventLogId);

  const mountedRef = useRef(true);
  useEffect(() => {
    // Set it again on mount: StrictMode mounts twice in development.
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  // Tab: 'montecarlo' | 'des'
  const kindParam = searchParams.get('kind');
  const focusActivity = searchParams.get('focus');
  const [activeTab, setActiveTab] = useState<'montecarlo' | 'des'>(
    kindParam === 'des' ? 'des' : 'montecarlo',
  );

  // Default to every case in the log (up to the API's 10,000) so the
  // replay covers the whole log unless the user asks for a sample.
  const [numTraces, setNumTraces] = useState(500);
  const caseCount = eventLog?.total_cases ?? 0;
  const defaultedRef = useRef(false);
  useEffect(() => {
    if (!defaultedRef.current && caseCount > 0) {
      defaultedRef.current = true;
      setNumTraces(Math.min(caseCount, MAX_TRACES));
    }
  }, [caseCount]);
  const [modifications, setModifications] = useState<SimulationModification[]>([]);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<SimulationResponse | null>(null);

  const activities = eventLog?.activities_list ?? [];

  const addMod = useCallback(() => {
    setModifications((prev) => [
      ...prev,
      { type: 'duration_scale', activity: activities[0] ?? '', value: 1.0 },
    ]);
  }, [activities]);

  const updateMod = useCallback((idx: number, mod: SimulationModification) => {
    setModifications((prev) => prev.map((m, i) => (i === idx ? mod : m)));
  }, []);

  const deleteMod = useCallback((idx: number) => {
    setModifications((prev) => prev.filter((_, i) => i !== idx));
  }, []);

  const handleRun = useCallback(async () => {
    if (!eventLogId) return;
    setRunning(true);
    setResult(null);
    try {
      const res = await mining.simulate({
        event_log_id: eventLogId,
        num_traces: numTraces,
        modifications,
      });
      setResult(res);
    } catch (e) {
      addNotification({
        type: 'error',
        title: 'Simulation failed',
        message: e instanceof Error ? e.message : 'Could not run simulation',
      });
    } finally {
      if (mountedRef.current) setRunning(false);
    }
  }, [eventLogId, numTraces, modifications, addNotification]);

  if (eventLogLoading) {
    return <PageLoading title="Simulation" icon={FlaskConical} what="the event log" />;
  }

  if (!eventLog) {
    return (
      <Page width="narrow">
        <EmptyState
          icon={FlaskConical}
          title="Event log not found"
          action={<Button onClick={() => navigate('/projects')}>Back to projects</Button>}
        />
      </Page>
    );
  }

  return (
    <Page width="wide" gap="md">
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="What-if simulation"
        subtitle="Change the process, replay the log's own cases and see what it does to case duration."
        actions={
          <SegmentedControl
            label="Simulation kind"
            variant="muted"
            value={activeTab}
            onChange={setActiveTab}
            options={[
              { value: 'montecarlo', label: 'What-if replay', title: 'Replay real cases with your changes' },
              { value: 'des', label: 'Resources and queues', title: 'Discrete-event simulation with staff and waiting lines' },
            ]}
          />
        }
      />

      {activeTab === 'des' && eventLogId && (
        <div className="flex min-h-[560px]">
          <DESPanel eventLogId={eventLogId} activities={activities} focusActivity={focusActivity} />
        </div>
      )}

      {activeTab === 'montecarlo' && (
        <div className="flex flex-wrap items-start gap-3.5">
          <div className="flex min-w-0 flex-[1_1_300px] flex-col gap-3.5 lg:max-w-[380px]">
            <Card aria-labelledby="sim-cases-h">
              <CardHeader id="sim-cases-h" title="Cases to replay" divider={false} className="pb-0" />
              <div className="px-5 pb-4 pt-3">
                <input
                  type="number"
                  aria-label="Cases to replay"
                  min={1}
                  max={MAX_TRACES}
                  value={numTraces}
                  onChange={(e) =>
                    setNumTraces(Math.min(MAX_TRACES, Math.max(1, parseInt(e.target.value) || 500)))
                  }
                  className="h-9 w-full rounded-lg border border-line-strong bg-surface-2 px-3 font-mono text-[13px] text-fg focus:border-ink focus:outline-none"
                />
                <p className="m-0 mt-2 text-[12px] leading-relaxed text-fg-muted">
                  Each case runs twice, once as it happened and once with your changes.
                  {caseCount > 0 && numTraces < caseCount
                    ? ` A random sample of ${numTraces.toLocaleString('en-US')} of the ${plural(caseCount, 'case')} is replayed.`
                    : ' Up to 10,000 cases.'}
                </p>
              </div>
            </Card>

            <Card aria-labelledby="sim-mods-h">
              <CardHeader
                id="sim-mods-h"
                title="Changes"
                subtitle="Speed up, slow down or remove a step."
                action={
                  <Button size="sm" icon={<Plus size={13} />} onClick={addMod}>
                    Add
                  </Button>
                }
              />
              <div className="p-3.5">
                {modifications.length === 0 ? (
                  <p className="m-0 rounded-lg border border-dashed border-line-strong px-4 py-6 text-center text-[13px] text-fg-muted">
                    No changes yet. Without one, the replay shows the log as it is.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {modifications.map((mod, idx) => (
                      <ModificationCard
                        key={idx}
                        mod={mod}
                        activities={activities}
                        onChange={(m) => updateMod(idx, m)}
                        onDelete={() => deleteMod(idx)}
                      />
                    ))}
                  </div>
                )}
              </div>
            </Card>

            <Button
              variant="primary"
              size="lg"
              onClick={handleRun}
              disabled={running}
              icon={running ? <RefreshCw size={14} className="animate-spin" /> : <FlaskConical size={14} />}
            >
              {running ? 'Running…' : 'Run simulation'}
            </Button>
          </div>

          <div className="flex min-w-0 flex-[2_1_560px] flex-col gap-3">
            {running && <LoadingSpinner size="md" text={`Replaying up to ${plural(numTraces, 'case')}…`} />}
            {!running && !result && (
              <EmptyState
                icon={FlaskConical}
                title="Add a change, then run"
                description="For example, make a slow step twice as fast or drop a rework loop. The result compares case duration before and after, with a range."
              />
            )}
            {!running && result && eventLogId && <MonteCarloResults result={result} eventLogId={eventLogId} />}
          </div>
        </div>
      )}
    </Page>
  );
}
