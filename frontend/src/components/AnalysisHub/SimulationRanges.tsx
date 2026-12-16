import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Dices, Plus } from 'lucide-react';
import advancedAnalyses, { type MonteCarloBand, type MonteCarloResponse } from '@/api/advancedAnalyses';
import ModificationCard from '@/components/Simulation/ModificationCard';
import { useEventLogData } from '@/hooks/useProcessMining';
import type { SimulationModification } from '@/types';
import { Note, RequestError, RequestProgress, duration, useRequest } from './analysisKit';

interface Props { eventLogId: string; }

// The API's limits (SimulationRequest.num_traces, the iterations query).
const MAX_TRACES = 10000;
const MAX_RUNS = 100;

type Row = { label: string; band: MonteCarloBand; fmt: (v: number) => string; help: string };

export default function SimulationRanges({ eventLogId }: Props) {
  const { eventLog } = useEventLogData(eventLogId);
  const activities = useMemo(() => eventLog?.activities_list ?? [], [eventLog]);
  const caseCount = eventLog?.total_cases ?? 0;

  const [mods, setMods] = useState<SimulationModification[]>([]);
  const [numTraces, setNumTraces] = useState(500);
  const [runs, setRuns] = useState(20);
  const [asked, setAsked] = useState<string | null>(null);

  // Replay up to 500 cases by default, fewer when the log is smaller.
  useEffect(() => {
    if (caseCount > 0) setNumTraces((n) => Math.min(n, caseCount, MAX_TRACES));
  }, [caseCount]);

  const key = asked ? `r006_monte_carlo::${asked}` : 'r006_monte_carlo::none';
  const req = useRequest<MonteCarloResponse>(eventLogId, key);
  const body = asked ? (JSON.parse(asked) as { mods: SimulationModification[]; numTraces: number; runs: number }) : null;

  const start = () => {
    if (mods.length === 0 || mods.some((m) => !m.activity)) return;
    setAsked(JSON.stringify({ mods, numTraces, runs }));
  };
  const call = () => body && req.run(
    () => advancedAnalyses.monteCarlo(eventLogId, body.mods, body.numTraces, body.runs),
    'Could not run the simulation.',
  );
  useEffect(() => {
    if (body && !req.data && !req.loading && !req.error) call();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const data = req.data;
  const rows: Row[] = data
    ? [
        {
          label: 'Change in average case time',
          band: data.bands.avg_duration_change_pct,
          fmt: (v) => `${v > 0 ? '+' : ''}${v.toFixed(1)}%`,
          help: 'Against the same replayed cases without your changes',
        },
        { label: 'Average case time after the change', band: data.bands.avg_case_duration_seconds, fmt: (v) => duration(v), help: 'Over the replayed cases' },
        { label: 'Cases that repeat an activity', band: data.bands.rework_rate, fmt: (v) => `${(v * 100).toFixed(1)}%`, help: 'Share of the replayed cases' },
        { label: 'Distinct paths', band: data.bands.variant_count, fmt: (v) => v.toFixed(0), help: 'Among the replayed cases' },
        { label: 'Cases replayed', band: data.bands.case_count, fmt: (v) => v.toFixed(0), help: 'Fewer than the sample when a frequency change drops cases' },
      ]
    : [];
  const validMods = mods.length > 0 && mods.every((m) => !!m.activity);

  return (
    <div className="space-y-4">
      <Note>
        Runs the what-if replay from the Simulate page many times and shows how much the result moves between runs.
        Each run replays a different random sample of the log&apos;s cases with your changes, and varies every
        duration change by about 8%. The range covers that sampling and wobble only. It does not cover what the
        replay doesn&apos;t model, such as queues, staff limits or new paths. For one detailed run, use{' '}
        <Link to={`/simulate/${eventLogId}`} className="text-accent hover:underline">Simulate</Link>.
      </Note>

      <div className="space-y-2">
        {mods.map((m, i) => (
          <ModificationCard
            key={i}
            mod={m}
            activities={activities}
            onChange={(next) => setMods((prev) => prev.map((x, j) => (j === i ? next : x)))}
            onDelete={() => setMods((prev) => prev.filter((_, j) => j !== i))}
          />
        ))}
        <button
          onClick={() => setMods((prev) => [...prev, { type: 'duration_scale', activity: activities[0] ?? '', value: 0.8 }])}
          className="btn-secondary text-[11px]"
          disabled={activities.length === 0}
        >
          <Plus size={12} /> Add a change
        </button>
      </div>

      <div className="flex flex-wrap items-end gap-3 text-[11px]">
        <div>
          <label htmlFor="r006-mc-traces" className="mb-1 block font-medium text-fg-secondary">Cases per run</label>
          <input
            id="r006-mc-traces"
            type="number"
            min={1}
            max={MAX_TRACES}
            value={numTraces}
            onChange={(e) => setNumTraces(Math.max(1, Math.min(MAX_TRACES, parseInt(e.target.value, 10) || 1)))}
            className="w-24 rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
          />
        </div>
        <div>
          <label htmlFor="r006-mc-runs" className="mb-1 block font-medium text-fg-secondary">Runs</label>
          <input
            id="r006-mc-runs"
            type="number"
            min={3}
            max={MAX_RUNS}
            value={runs}
            onChange={(e) => setRuns(Math.max(3, Math.min(MAX_RUNS, parseInt(e.target.value, 10) || 3)))}
            className="w-20 rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent"
          />
        </div>
        <button onClick={start} disabled={req.loading || !validMods} className="btn-primary text-[11px]">
          <Dices size={12} /> Run {runs} times
        </button>
        {!validMods && <span className="text-fg-faint">Add at least one change with an activity.</span>}
      </div>
      {caseCount > 0 && numTraces >= caseCount && (
        <Note>
          The log has {caseCount.toLocaleString()} cases, so every run replays all of them. Duration and frequency
          changes still vary between runs; removing an activity gives the same answer every time.
        </Note>
      )}

      {req.loading && (
        <RequestProgress label={`Replaying the log ${body?.runs ?? runs} times`} hint="More cases per run and more runs take longer." elapsedSec={req.elapsedSec} />
      )}
      {req.error && <RequestError message={req.error} onRetry={call} />}
      {data && !req.loading && (
        <div className="space-y-2">
          <p className="text-[11px] text-fg-muted">
            {data.iterations_succeeded} of {data.iterations_attempted} runs finished. Middle 90% of runs, with the median
            in between.
          </p>
          <div className="overflow-x-auto rounded-lg border border-line">
            <table className="w-full text-[11px]">
              <thead className="bg-surface-2 text-left text-fg-faint">
                <tr>
                  <th className="px-3 py-2 font-medium">Measure</th>
                  <th className="px-3 py-2 font-medium">Low (5th pct.)</th>
                  <th className="px-3 py-2 font-medium">Median</th>
                  <th className="px-3 py-2 font-medium">High (95th pct.)</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.label} className="border-t border-line">
                    <td className="px-3 py-1.5 text-fg-secondary" title={r.help}>
                      {r.label}
                      <span className="block text-[10px] text-fg-faint">{r.help}</span>
                    </td>
                    <td className="px-3 py-1.5 tabular-nums text-fg-muted">{r.fmt(r.band.p05)}</td>
                    <td className="px-3 py-1.5 tabular-nums font-medium text-fg">{r.fmt(r.band.p50)}</td>
                    <td className="px-3 py-1.5 tabular-nums text-fg-muted">{r.fmt(r.band.p95)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
