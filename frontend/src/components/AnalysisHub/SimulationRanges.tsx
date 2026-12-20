import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Dices, Plus } from 'lucide-react';
import advancedAnalyses, { type MonteCarloBand, type MonteCarloResponse } from '@/api/advancedAnalyses';
import ModificationCard from '@/components/Simulation/ModificationCard';
import { useEventLogData } from '@/hooks/useProcessMining';
import type { SimulationModification } from '@/types';
import { Button, Table, num } from '@/components/ui';
import { SetupAsideCard, SetupBullets, SetupFirst, SetupPreview } from '@/components/patterns';
import { AnalysisCard, Note, RequestError, RequestProgress, duration, useRequest } from './analysisKit';
import { plural } from '@/utils/format';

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

  const numberField = (id: string, label: string, value: number, min: number, max: number, set: (n: number) => void) => (
    <label htmlFor={id} className="flex h-10 items-center gap-2 rounded-[9px] border border-line-strong bg-surface-2 px-3 text-[14px]">
      <span className="text-fg-secondary">{label}</span>
      <input
        id={id}
        type="number"
        min={min}
        max={max}
        value={value}
        onChange={(e) => set(Math.max(min, Math.min(max, parseInt(e.target.value, 10) || min)))}
        className="w-20 border-0 bg-transparent font-mono text-[14px] text-fg outline-none"
      />
    </label>
  );

  return (
    <div className="flex flex-col gap-3.5">
      <SetupFirst
        id="sim-ranges-h"
        title="See how much a what-if result moves"
        description={
          <>
            Runs the what-if replay from the Simulate page many times. Each run replays a different random sample of
            the log&apos;s cases with your changes, and varies every duration change by about 8%. The range covers
            that sampling and wobble only, not queues, staff limits or new paths. For one detailed run, use{' '}
            <Link to={`/simulate/${eventLogId}`} className="font-medium text-accent-strong hover:underline">Simulate</Link>.
          </>
        }
        steps={[
          {
            title: 'Describe the change',
            hint: 'Make a step faster or slower, rarer, or remove it.',
            children: (
              <div className="flex flex-col gap-2">
                {mods.map((m, i) => (
                  <ModificationCard
                    key={i}
                    mod={m}
                    activities={activities}
                    onChange={(next) => setMods((prev) => prev.map((x, j) => (j === i ? next : x)))}
                    onDelete={() => setMods((prev) => prev.filter((_, j) => j !== i))}
                  />
                ))}
                <Button
                  size="sm"
                  className="self-start"
                  icon={<Plus size={14} />}
                  onClick={() => setMods((prev) => [...prev, { type: 'duration_scale', activity: activities[0] ?? '', value: 0.8 }])}
                  disabled={activities.length === 0}
                >
                  Add a change
                </Button>
              </div>
            ),
          },
          {
            title: 'How many runs?',
            hint: 'More cases per run and more runs give a steadier range but take longer.',
            children: (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  {numberField('r006-mc-traces', 'Cases per run', numTraces, 1, MAX_TRACES, setNumTraces)}
                  {numberField('r006-mc-runs', 'Runs', runs, 3, MAX_RUNS, setRuns)}
                </div>
                {caseCount > 0 && numTraces >= caseCount && (
                  <Note>
                    The log has {plural(caseCount, 'case')}, so every run replays all of them. Duration and
                    frequency changes still vary between runs. Removing an activity gives the same answer every time.
                  </Note>
                )}
              </>
            ),
          },
          {
            title: 'Run the simulation',
            hint: validMods ? `Replays the log ${plural(runs, 'time')}.` : 'Add at least one change with an activity first.',
            state: req.loading ? 'running' : data ? 'done' : 'todo',
            children: (
              <Button
                variant="primary"
                size="lg"
                className="self-start"
                icon={<Dices size={15} />}
                onClick={start}
                disabled={req.loading || !validMods}
              >
                Run {plural(runs, 'time')}
              </Button>
            ),
          },
        ]}
        aside={
          <SetupAsideCard title="Once run, you'll see">
            <SetupPreview />
            <SetupBullets
              items={[
                'The change in average case time, as a low, middle and high value.',
                'Rework and distinct paths after the change, with the same range.',
              ]}
            />
          </SetupAsideCard>
        }
      />

      {req.loading && (
        <RequestProgress label={`Replaying the log ${body?.runs ?? runs} times`} hint="More cases per run and more runs take longer." elapsedSec={req.elapsedSec} />
      )}
      {req.error && <RequestError message={req.error} onRetry={call} />}
      {data && !req.loading && (
        <AnalysisCard
          title="Range across runs"
          subtitle={`${data.iterations_succeeded} of ${plural(data.iterations_attempted, 'run')} finished. Middle 90% of runs, with the median in between.`}
          padded={false}
        >
          <Table minWidth={560}>
            <thead>
              <tr>
                <th scope="col">Measure</th>
                <th scope="col" className="!text-right">Low (5th pct.)</th>
                <th scope="col" className="!text-right">Median</th>
                <th scope="col" className="!text-right">High (95th pct.)</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.label}>
                  <th scope="row" className="text-fg">
                    {r.label}
                    <span className="block text-[12px] text-fg-muted">{r.help}</span>
                  </th>
                  <td className={num + ' text-fg-secondary'}>{r.fmt(r.band.p05)}</td>
                  <td className={num + ' font-medium text-fg'}>{r.fmt(r.band.p50)}</td>
                  <td className={num + ' text-fg-secondary'}>{r.fmt(r.band.p95)}</td>
                </tr>
              ))}
            </tbody>
          </Table>
        </AnalysisCard>
      )}
    </div>
  );
}
