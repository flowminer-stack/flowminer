/**
 * DpBenchmarkPanel
 *
 * Privacy-preserving benchmark. Takes the logs picked on the benchmark page
 * and an epsilon budget, calls POST /scorecards/dp-benchmark and shows the
 * noised per-log figures (average case duration, case count) with the noise
 * scale applied. Every value carries calibrated Laplace noise, so no exact
 * figure leaves a log.
 */

import { useEffect, useState } from 'react';
import { Play, ShieldCheck } from 'lucide-react';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import { Button, Card, CardHeader, EmptyState, SegmentedControl, Table, num } from '@/components/ui';
import { dpBenchmark } from '@/api/scorecards';
import type { DpBenchmarkResult } from '@/types/scorecards';
import { formatInUnit, pickDurationUnit } from '@/components/Benchmark/units';

interface Props {
  /** Case-based logs picked on the page. */
  selected: string[];
  nameFor: (id: string) => string;
}

// Lower epsilon = more privacy, more noise.
const EPSILON_PRESETS = [
  { value: '0.5', label: '0.5 · more privacy' },
  { value: '1', label: '1 · balanced' },
  { value: '2', label: '2 · more accuracy' },
];

function errMessage(e: unknown): string {
  const ax = e as { response?: { data?: { detail?: string } }; message?: string };
  return ax?.response?.data?.detail || ax?.message || 'Benchmark failed.';
}

export default function DpBenchmarkPanel({ selected, nameFor }: Props) {
  const [epsilon, setEpsilon] = useState('1');
  const [result, setResult] = useState<DpBenchmarkResult | null>(null);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  const run = async () => {
    if (selected.length === 0) return;
    setRunning(true);
    setRunError(null);
    try {
      setResult(await dpBenchmark({ event_log_ids: selected, epsilon: Number(epsilon) }));
    } catch (e) {
      setRunError(errMessage(e));
      setResult(null);
    } finally {
      setRunning(false);
    }
  };

  // Run on open and whenever the logs or the budget change. It only computes.
  const key = `${selected.join(',')}|${epsilon}`;
  useEffect(() => {
    setResult(null);
    setRunError(null);
    if (selected.length > 0) run();
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  const unit = pickDurationUnit(result?.results.map((r) => r.dp_avg_case_duration_seconds) ?? []);
  const noiseUnit = pickDurationUnit(result?.results.map((r) => r.noise_scale_mean) ?? []);

  return (
    <Card aria-labelledby="dp-h">
      <CardHeader
        id="dp-h"
        title="Privacy-preserving benchmark"
        subtitle="Average duration and case count with random noise added, so no log's exact figures are shared."
        action={
          <>
            <SegmentedControl
              label="Privacy budget"
              showLabel
              variant="muted"
              size="sm"
              value={epsilon}
              onChange={setEpsilon}
              options={EPSILON_PRESETS}
            />
            <Button
              variant="secondary"
              size="sm"
              icon={<Play size={13} />}
              onClick={run}
              disabled={running || selected.length === 0}
              title="Draw new noise"
            >
              {running ? 'Running…' : 'Run again'}
            </Button>
          </>
        }
      />

      {selected.length === 0 ? (
        <EmptyState
          variant="inline"
          icon={ShieldCheck}
          title="Pick at least one log"
          description="Only logs with a case id take part. Object types of an object-centric log don't."
        />
      ) : runError ? (
        <div className="p-4">
          <ErrorState message={runError} onRetry={run} compact />
        </div>
      ) : running ? (
        <LoadingSpinner size="md" text="Adding noise…" />
      ) : !result ? (
        <EmptyState
          variant="inline"
          icon={ShieldCheck}
          title={`Ready to run on ${selected.length} log${selected.length === 1 ? '' : 's'}`}
          description="Press Run again. Each run draws new noise, so the figures move a little every time."
        />
      ) : result.results.length === 0 ? (
        <EmptyState
          variant="inline"
          title="No results came back"
          description="None of the picked logs could be read, or they are empty."
        />
      ) : (
        <>
          <Table minWidth={620}>
            <thead>
              <tr>
                <th scope="col">Log</th>
                <th scope="col" className="!text-right">
                  Average duration
                </th>
                <th scope="col" className="!text-right">
                  Cases
                </th>
                <th scope="col" className="!text-right" title="Scale of the noise added to the duration">
                  Duration noise
                </th>
                <th scope="col" className="!text-right" title="Scale of the noise added to the case count">
                  Count noise
                </th>
              </tr>
            </thead>
            <tbody>
              {result.results.map((r) => (
                <tr key={r.event_log_id}>
                  <th scope="row" className="max-w-[260px]">
                    <span className="block truncate font-mono text-[13px] font-normal text-fg">{nameFor(r.event_log_id)}</span>
                  </th>
                  <td className={num}>{formatInUnit(r.dp_avg_case_duration_seconds, unit)}</td>
                  <td className={num}>{Math.round(r.dp_case_count).toLocaleString('en-US')}</td>
                  <td className={`${num} text-fg-muted`}>±{formatInUnit(r.noise_scale_mean, noiseUnit)}</td>
                  <td className={`${num} text-fg-muted`}>±{Math.round(r.noise_scale_count).toLocaleString('en-US')}</td>
                </tr>
              ))}
            </tbody>
          </Table>
          <p className="m-0 border-t border-line-divider px-5 py-3 text-[12px] text-fg-muted">
            Epsilon <span className="font-mono">{result.epsilon}</span> on{' '}
            <span className="font-mono">{result.count}</span> log{result.count === 1 ? '' : 's'}. Each run draws new noise, so the figures move a little.{' '}
            {result.note}
          </p>
        </>
      )}
    </Card>
  );
}
