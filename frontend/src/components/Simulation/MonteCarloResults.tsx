import { Minus, TrendingDown, TrendingUp } from 'lucide-react';
import { type ColumnDef } from '@tanstack/react-table';
import clsx from 'clsx';
import DataTable from '@/components/common/DataTable';
import { Card, CardHeader, Pill, Table, num } from '@/components/ui';
import ActivityCostTable from '@/components/Simulation/ActivityCostTable';
import { formatDuration } from '@/utils/format';
import { formatPct } from './format';
import type { SimulationResponse } from '@/types';

// ─── Activity comparison table row type ──────────────────────────────────────

interface ActivityRow {
  name: string;
  originalFreq: number;
  simulatedFreq: number;
  originalDuration: number;
  simulatedDuration: number;
  removed: boolean;
}

interface MonteCarloResultsProps {
  result: SimulationResponse;
  eventLogId: string;
}

export default function MonteCarloResults({ result, eventLogId }: MonteCarloResultsProps) {
  // Build activity table rows
  const activityRows: ActivityRow[] = (() => {
    const origMap = new Map(result.original.activities.map((a) => [a.name, a]));
    const simMap = new Map(result.simulated.activities.map((a) => [a.name, a]));
    const removed = new Set(result.improvement.activities_removed);
    const allNames = new Set([...origMap.keys(), ...simMap.keys()]);
    return [...allNames].map((name) => ({
      name,
      originalFreq: origMap.get(name)?.frequency ?? 0,
      simulatedFreq: simMap.get(name)?.frequency ?? 0,
      originalDuration: origMap.get(name)?.avg_duration ?? 0,
      simulatedDuration: simMap.get(name)?.avg_duration ?? 0,
      removed: removed.has(name),
    }));
  })();

  const activityColumns: ColumnDef<ActivityRow, unknown>[] = [
    {
      accessorKey: 'name',
      header: 'Step',
      cell: ({ row }) => (
        <span className={clsx('text-[12px]', row.original.removed ? 'line-through text-fg-faint' : 'text-fg-secondary')}>
          {row.original.name}
          {row.original.removed && (
            <Pill tone="accent" shape="tag" className="ml-1.5">
              removed
            </Pill>
          )}
        </span>
      ),
    },
    {
      accessorKey: 'originalFreq',
      header: 'Runs before',
      cell: ({ getValue }) => (
        <span className="text-[12px] font-mono tabular-nums text-fg-secondary">{(getValue() as number).toLocaleString()}</span>
      ),
    },
    {
      accessorKey: 'simulatedFreq',
      header: 'Runs after',
      cell: ({ row }) => {
        const diff = row.original.simulatedFreq - row.original.originalFreq;
        return (
          <span className={clsx('text-[12px] font-mono tabular-nums font-medium', diff < 0 ? 'text-success' : diff > 0 ? 'text-accent-strong' : 'text-fg-secondary')}>
            {row.original.simulatedFreq.toLocaleString()}
          </span>
        );
      },
    },
    {
      id: 'freqChange',
      header: 'Change',
      cell: ({ row }) => {
        const orig = row.original.originalFreq;
        const sim = row.original.simulatedFreq;
        if (orig === 0) return <span className="text-[12px] text-fg-muted">new</span>;
        const pct = ((sim - orig) / orig) * 100;
        if (pct === 0) return <span className="text-[11px] font-mono tabular-nums text-fg-faint">no change</span>;
        const improved = pct < 0;
        return (
          <span className={clsx('text-[11px] font-semibold font-mono tabular-nums', improved ? 'text-success' : 'text-accent-strong')}>
            {formatPct(pct)}
          </span>
        );
      },
    },
    {
      accessorKey: 'originalDuration',
      header: 'Time to next event',
      cell: ({ row }) => {
        const { originalDuration: orig, simulatedDuration: sim } = row.original;
        const changed = Math.abs(sim - orig) >= 1;
        return (
          <span className="text-[12px] font-mono tabular-nums text-fg-secondary">
            {formatDuration(orig)}
            {changed && (
              <span className={clsx('ml-1.5 font-medium', sim < orig ? 'text-success' : 'text-accent-strong')}>
                → {formatDuration(sim)}
              </span>
            )}
          </span>
        );
      },
    },
  ];

  // ── Improvement banner ───────────────────────────────────────────────────────

  // The baseline is the same replayed cases without changes, so a run
  // with no effective change reads exactly 0 and is shown as neutral.
  const durationChange = result.improvement.avg_duration_change_pct ?? 0;
  const low = result.improvement.avg_duration_change_pct_low;
  const high = result.improvement.avg_duration_change_pct_high;
  const noChange = Math.abs(durationChange) < 0.05;
  const isImprovement = !noChange && durationChange < 0;
  const caseChange = result.improvement.case_count_change;
  const replayed = result.simulated_cases ?? result.original.total_cases;

  const rows = [
    { label: 'Cases', orig: result.original.total_cases, sim: result.simulated.total_cases, fmt: (v: number) => v.toLocaleString('en-US'), lowerIsBetter: false },
    { label: 'Events', orig: result.original.total_events, sim: result.simulated.total_events, fmt: (v: number) => v.toLocaleString('en-US'), lowerIsBetter: true },
    { label: 'Average case duration', orig: result.original.avg_case_duration, sim: result.simulated.avg_case_duration, fmt: formatDuration, lowerIsBetter: true },
    { label: 'Median case duration', orig: result.original.median_case_duration, sim: result.simulated.median_case_duration, fmt: formatDuration, lowerIsBetter: true },
    { label: 'Events per case', orig: result.original.avg_events_per_case, sim: result.simulated.avg_events_per_case, fmt: (v: number) => v.toFixed(1), lowerIsBetter: true },
  ];

  return (
    <>
      <section
        aria-label="Result"
        className="flex flex-wrap items-center gap-x-8 gap-y-3 rounded-xl border border-line bg-surface-2 px-5 py-[18px]"
      >
        <div className="flex items-center gap-3">
          <span
            aria-hidden
            className={clsx(
              'flex h-10 w-10 items-center justify-center rounded-[10px]',
              noChange ? 'bg-tint text-fg-muted' : isImprovement ? 'bg-success/10 text-success' : 'bg-accent-soft text-accent-strong',
            )}
          >
            {noChange ? <Minus size={18} /> : isImprovement ? <TrendingDown size={18} /> : <TrendingUp size={18} />}
          </span>
          <div>
            <p
              className={clsx(
                'm-0 text-[34px] font-semibold leading-none tracking-[-0.03em] font-mono tabular-nums',
                noChange ? 'text-fg' : isImprovement ? 'text-success' : 'text-accent-strong',
              )}
            >
              {noChange ? 'No change' : formatPct(durationChange)}
            </p>
            <p className="m-0 mt-1 text-[13px] text-fg-secondary">average case duration</p>
          </div>
        </div>
        <div className="flex-[1_1_260px] text-[13px] leading-relaxed text-fg-secondary">
          {!noChange && low !== undefined && high !== undefined && (
            <p className="m-0">
              90% range <span className="font-mono">{formatPct(low)}</span> to{' '}
              <span className="font-mono">{formatPct(high)}</span> over the replayed cases.
            </p>
          )}
          <p className="m-0 text-fg-muted">
            Compared with the same <span className="font-mono">{replayed.toLocaleString('en-US')}</span> cases without
            changes
            {result.sampled && result.log_cases
              ? `, a random sample of the log's ${result.log_cases.toLocaleString('en-US')} cases.`
              : ', every case in the log.'}
            {caseChange !== 0 && ` ${caseChange > 0 ? '+' : ''}${caseChange.toLocaleString('en-US')} cases.`}
            {result.improvement.activities_removed.length > 0 &&
              ` ${result.improvement.activities_removed.length} step${result.improvement.activities_removed.length > 1 ? 's' : ''} removed.`}
          </p>
        </div>
      </section>

      <Card aria-labelledby="mc-kpi-h">
        <CardHeader id="mc-kpi-h" title="Before and after" />
        <Table minWidth={520}>
          <thead>
            <tr>
              <th scope="col">Measure</th>
              <th scope="col" className="!text-right">
                As it happened
              </th>
              <th scope="col" className="!text-right">
                With your changes
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => {
              const neutral = row.sim === row.orig;
              const improved = row.lowerIsBetter ? row.sim < row.orig : row.sim > row.orig;
              return (
                <tr key={row.label}>
                  <th scope="row">{row.label}</th>
                  <td className={clsx(num, 'text-fg-secondary')}>{row.fmt(row.orig)}</td>
                  <td
                    className={clsx(
                      num,
                      'font-medium',
                      neutral ? 'text-fg' : improved ? 'text-success' : 'text-accent-strong',
                    )}
                  >
                    {row.fmt(row.sim)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      </Card>

      {activityRows.length > 0 && (
        <Card aria-labelledby="mc-act-h">
          <CardHeader id="mc-act-h" title="Steps" subtitle="How often each step runs, and the time to the next event." />
          <div className="p-4">
            <DataTable
              data={activityRows}
              columns={activityColumns}
              searchable
              searchPlaceholder="Search steps"
              paginated
              pageSize={10}
              emptyMessage="No step data"
            />
          </div>
        </Card>
      )}

      {/* Editable cost table: price each step by hourly rate and
          automation share, and see the savings add up. */}
      {eventLogId && <ActivityCostTable eventLogId={eventLogId} />}
    </>
  );
}
