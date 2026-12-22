import { useEffect, useMemo, useState } from 'react';
import { Navigate, useParams, useSearchParams } from 'react-router-dom';
import clsx from 'clsx';
import type { EChartsOption } from 'echarts';
import { BarChart3, ChevronDown, GitCompareArrows } from 'lucide-react';
import { analytics as analyticsApi, ocel as ocelApi } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import EChart, { safeHtml } from '@/components/common/EChart';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { Button, ButtonLink, Card, CardHeader, EmptyState, SegmentedControl, Table } from '@/components/ui';
import { useUIStore } from '@/store';
import { useMediaQuery } from '@/hooks/useMediaQuery';
import { useWriteLock } from '@/store/authStore';
import DpBenchmarkPanel from '@/components/Scorecards/DpBenchmarkPanel';
import {
  LogChipPicker,
  useWorkspaceLogs,
  type ObjectSlice,
  type PickableLog,
} from '@/components/Benchmark/LogChipPicker';
import { pickDurationUnit, formatInUnit } from '@/components/Benchmark/units';

interface Kpis {
  cases: number;
  events: number;
  activities: number;
  variants: number;
  avg_case_duration_sec: number;
  median_case_duration_sec: number;
  p95_case_duration_sec: number;
  top_variant_share: number;
  duration_percentile: number | null;
}

interface ProcessRow {
  event_log_id: string;
  name: string | null;
  kpis?: Kpis;
  error?: string;
}

type View = 'kpis' | 'private';
type Measure = 'median_case_duration_sec' | 'avg_case_duration_sec' | 'p95_case_duration_sec';

const MEASURES: { value: Measure; label: string }[] = [
  { value: 'median_case_duration_sec', label: 'Median' },
  { value: 'avg_case_duration_sec', label: 'Average' },
  { value: 'p95_case_duration_sec', label: 'Slowest 5%' },
];

/** At most this many logs are picked on first load. */
const DEFAULT_PICK = 6;

// ─── KPI table ───────────────────────────────────────────────────────────────

interface Column {
  key: keyof Kpis;
  label: string;
  /** lower: the smallest value is best. higher: the largest is best. none: volume, no ranking. */
  better: 'lower' | 'higher' | 'none';
  kind: 'count' | 'duration' | 'share';
  title?: string;
}

const COLUMNS: Column[] = [
  { key: 'cases', label: 'Cases', better: 'none', kind: 'count' },
  { key: 'variants', label: 'Variants', better: 'none', kind: 'count' },
  { key: 'median_case_duration_sec', label: 'Median duration', better: 'lower', kind: 'duration' },
  { key: 'avg_case_duration_sec', label: 'Average duration', better: 'lower', kind: 'duration' },
  {
    key: 'p95_case_duration_sec',
    label: 'Slowest 5%',
    better: 'lower',
    kind: 'duration',
    title: '95th percentile of case duration. 5% of cases take longer than this.',
  },
  {
    key: 'top_variant_share',
    label: 'Top variant',
    better: 'higher',
    kind: 'share',
    title: 'Share of cases that follow the most common path. Higher means a more standard process.',
  },
];

function Cell({
  value,
  text,
  max,
  rank,
}: {
  value: number;
  text: string;
  max: number;
  rank: 'best' | 'worst' | null;
}) {
  const share = max > 0 ? value / max : 0;
  return (
    <div className="flex min-w-[96px] flex-col items-end gap-1">
      <span
        className={clsx(
          'font-mono tabular-nums',
          rank === 'worst' && 'font-semibold text-accent-strong',
          rank === 'best' && 'font-semibold text-success',
          rank === null && 'text-fg',
        )}
      >
        {text}
      </span>
      <span aria-hidden className="block h-1 w-full max-w-[96px] overflow-hidden rounded-full bg-tint">
        <span
          className={clsx(
            'block h-1 rounded-full',
            rank === 'worst' ? 'bg-accent' : rank === 'best' ? 'bg-success' : 'bg-fg-faint',
          )}
          style={{ width: `${Math.max(share > 0 ? 2 : 0, share * 100)}%` }}
        />
      </span>
    </div>
  );
}

function KpiTable({ rows, nameFor }: { rows: (ProcessRow & { kpis: Kpis })[]; nameFor: (r: ProcessRow) => string }) {
  // One unit per duration column group, so the numbers read against each other.
  const unit = pickDurationUnit(
    rows.flatMap((r) => [r.kpis.median_case_duration_sec, r.kpis.avg_case_duration_sec, r.kpis.p95_case_duration_sec]),
  );
  const ranked = rows.length >= 2;

  const stats = COLUMNS.map((c) => {
    const vals = rows.map((r) => Number(r.kpis[c.key] ?? 0));
    return { max: Math.max(...vals, 0), min: Math.min(...vals), maxV: Math.max(...vals) };
  });

  const format = (c: Column, v: number) =>
    c.kind === 'count'
      ? v.toLocaleString('en-US')
      : c.kind === 'share'
        ? `${Math.round(v * 100)}%`
        : formatInUnit(v, unit);

  return (
    <Table minWidth={820}>
      <thead>
        <tr>
          <th scope="col">Log</th>
          {COLUMNS.map((c) => (
            <th key={c.key} scope="col" className="!text-right" title={c.title}>
              {c.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.event_log_id}>
            <th scope="row" className="max-w-[260px]">
              <span className="block truncate font-mono text-[13px] font-normal text-fg" title={nameFor(r)}>
                {nameFor(r)}
              </span>
            </th>
            {COLUMNS.map((c, i) => {
              const v = Number(r.kpis[c.key] ?? 0);
              const s = stats[i];
              let rank: 'best' | 'worst' | null = null;
              if (ranked && c.better !== 'none' && s.min !== s.maxV) {
                const best = c.better === 'lower' ? s.min : s.maxV;
                const worst = c.better === 'lower' ? s.maxV : s.min;
                if (v === best) rank = 'best';
                else if (v === worst) rank = 'worst';
              }
              return (
                <td key={c.key} className="text-right align-top">
                  <Cell value={v} text={format(c, v)} max={s.max} rank={rank} />
                </td>
              );
            })}
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

// ─── Duration chart ──────────────────────────────────────────────────────────

function DurationChart({ rows, nameFor }: { rows: (ProcessRow & { kpis: Kpis })[]; nameFor: (r: ProcessRow) => string }) {
  const [measure, setMeasure] = useState<Measure>('median_case_duration_sec');
  const narrow = useMediaQuery('(max-width: 640px)');
  const [accent, bar, tick, grid, tipBg, tipBorder, tipText] = useResolvedColors([
    'rgb(var(--c-accent))',
    'rgb(var(--c-fgf))',
    'var(--chart-tick)',
    'var(--chart-grid)',
    'var(--chart-tooltip-bg)',
    'var(--chart-tooltip-border)',
    'var(--chart-tooltip-text)',
  ]);

  const sorted = useMemo(
    () => [...rows].sort((a, b) => Number(a.kpis[measure]) - Number(b.kpis[measure])),
    [rows, measure],
  );
  const unit = pickDurationUnit(sorted.map((r) => Number(r.kpis[measure])));

  const option = useMemo<EChartsOption>(() => {
    const names = sorted.map((r) => nameFor(r));
    const vals = sorted.map((r) => +(Number(r.kpis[measure]) / unit.seconds).toFixed(1));
    const slowest = vals.length - 1;
    return {
      animation: false,
      grid: { left: 8, right: 56, top: 8, bottom: 8, containLabel: true },
      xAxis: {
        type: 'value',
        axisLabel: { color: tick, fontSize: 11 },
        splitLine: { lineStyle: { color: grid } },
      },
      yAxis: {
        type: 'category',
        data: names,
        inverse: true,
        axisTick: { show: false },
        axisLine: { lineStyle: { color: grid } },
        axisLabel: {
          color: tick,
          fontSize: 12,
          fontFamily: 'Geist Mono, ui-monospace, monospace',
          width: narrow ? 96 : 180,
          overflow: 'truncate',
        },
      },
      tooltip: {
        trigger: 'item',
        backgroundColor: tipBg,
        borderColor: tipBorder,
        textStyle: { color: tipText, fontSize: 12 },
        formatter: (p: unknown) => {
          const item = p as { name: string; value: number };
          return safeHtml`${item.name}<br/>${item.value} ${unit.label}`;
        },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 18,
          data: vals.map((v, i) => ({
            value: v,
            itemStyle: { color: i === slowest && vals.length > 1 ? accent : bar, borderRadius: [0, 3, 3, 0] },
          })),
          label: {
            show: true,
            position: 'right',
            color: tick,
            fontSize: 11,
            fontFamily: 'Geist Mono, ui-monospace, monospace',
            formatter: `{c} ${unit.label}`,
          },
        },
      ],
    };
  }, [sorted, measure, unit, nameFor, narrow, accent, bar, tick, grid, tipBg, tipBorder, tipText]);

  return (
    <Card aria-labelledby="bm-chart-h">
      <CardHeader
        id="bm-chart-h"
        title="Case duration"
        subtitle={`Fastest at the top. The slowest log is marked. In ${unit.long}.`}
        action={
          <SegmentedControl
            label="Measure"
            variant="muted"
            size="sm"
            value={measure}
            onChange={setMeasure}
            options={MEASURES}
          />
        }
      />
      <div className="px-3 py-2">
        <EChart option={option} height={Math.max(140, sorted.length * 38 + 24)} />
      </div>
    </Card>
  );
}

// ─── Page ────────────────────────────────────────────────────────────────────

/** Old /benchmark URLs land on the merged page. */
export default function BenchmarkPage() {
  const { projectId } = useParams<{ projectId: string }>();
  return <Navigate to={projectId ? `/compare/${projectId}` : '/compare'} replace />;
}

/**
 * The side by side table, without a page frame. ComparePage supplies the
 * header, the project tabs and the mode switch around it.
 */
export function BenchmarkView({ projectId }: { projectId?: string }) {
  const [params, setParams] = useSearchParams();
  const view: View = params.get('view') === 'private' ? 'private' : 'kpis';
  const setView = (v: View) => {
    const next = new URLSearchParams(params);
    if (v === 'private') next.set('view', 'private');
    else next.delete('view');
    setParams(next, { replace: true });
  };

  const addNotification = useUIStore((s) => s.addNotification);
  const lock = useWriteLock();
  const { logs, loading, error: logsError } = useWorkspaceLogs(projectId);

  const [selected, setSelected] = useState<string[] | null>(null);
  const [result, setResult] = useState<{ processes: ProcessRow[] } | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [slices, setSlices] = useState<Record<string, ObjectSlice>>({});
  const [howOpen, setHowOpen] = useState(false);

  // Start with every ready case-based log, this project's first.
  useEffect(() => {
    if (loading || selected !== null) return;
    setSelected(
      logs
        .filter((l) => l.objectTypes.length === 0)
        .slice(0, DEFAULT_PICK)
        .map((l) => l.id),
    );
  }, [loading, logs, selected]);

  const picked = useMemo(() => selected ?? [], [selected]);
  const pickedKey = picked.join(',');

  const runBenchmark = async () => {
    if (picked.length === 0) {
      setResult(null);
      return;
    }
    setRunning(true);
    setError(null);
    try {
      setResult(await analyticsApi.benchmark(picked));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load benchmark data');
      setResult(null);
    } finally {
      setRunning(false);
    }
  };

  useEffect(() => {
    if (view === 'kpis' && selected !== null) runBenchmark();
  }, [pickedKey, view, selected === null]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (id: string) =>
    setSelected((s) => ((s ?? []).includes(id) ? (s ?? []).filter((x) => x !== id) : [...(s ?? []), id]));

  // An object type becomes a hidden flat log on first use, then toggles like any log.
  const toggleSlice = async (log: PickableLog, objectType: string) => {
    const key = `${log.id}:${objectType}`;
    const cached = slices[key]?.flatId;
    if (cached) {
      toggle(cached);
      return;
    }
    if (lock) return;
    setSlices((m) => ({ ...m, [key]: { key, logId: log.id, objectType, busy: true } }));
    try {
      const r = await ocelApi.flatten(log.id, objectType);
      setSlices((m) => ({ ...m, [key]: { key, logId: log.id, objectType, flatId: r.event_log_id, busy: false } }));
      setSelected((s) => ((s ?? []).includes(r.event_log_id) ? s : [...(s ?? []), r.event_log_id]));
    } catch (e: any) {
      setSlices((m) => ({ ...m, [key]: { key, logId: log.id, objectType, busy: false } }));
      addNotification({
        type: 'error',
        title: `Could not use ${objectType} as the case`,
        message: e?.response?.data?.detail || e?.message || `Flattening ${log.name} failed.`,
      });
    }
  };

  const sliceNames = useMemo(() => {
    const m: Record<string, string> = {};
    for (const s of Object.values(slices)) {
      const log = logs.find((l) => l.id === s.logId);
      if (s.flatId) m[s.flatId] = `${log?.name ?? 'OCEL'} · ${s.objectType}`;
    }
    return m;
  }, [slices, logs]);

  const nameFor = useMemo(
    () => (r: { event_log_id: string; name?: string | null }) =>
      sliceNames[r.event_log_id] || r.name || logs.find((l) => l.id === r.event_log_id)?.name || 'Unknown log',
    [sliceNames, logs],
  );

  const rows = (result?.processes ?? []).filter((p): p is ProcessRow & { kpis: Kpis } => !!p.kpis);
  const failed = (result?.processes ?? []).filter((p) => !p.kpis);

  // "Compare two logs" opens the detailed diff of the first two picks.
  const caseLogIds = new Set(logs.filter((l) => l.objectTypes.length === 0).map((l) => l.id));
  const pickedCase = picked.filter((id) => caseLogIds.has(id));
  const compareA = pickedCase[0] ?? logs.find((l) => l.objectTypes.length === 0)?.id;
  const compareB = pickedCase[1];

  const compareUrl = compareA
    ? `${projectId ? `/compare/${projectId}` : '/compare'}?mode=logs&a=${compareA}${compareB ? `&b=${compareB}` : ''}`
    : null;

  if (loading) {
    return (
      <LoadingSpinner size="md" text="Loading your logs…" />
    );
  }

  if (logsError) {
    return (
      <ErrorState message={logsError} />
    );
  }

  if (logs.length === 0) {
    return (
      <EmptyState
        icon={BarChart3}
        title="No logs to compare yet"
        description="Add an event log to a project. Every ready log you can open shows up here."
      />
    );
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          label="View"
          value={view}
          onChange={setView}
          options={[
            { value: 'kpis', label: 'Key numbers' },
            { value: 'private', label: 'Privacy-preserving' },
          ]}
        />
        <div className="flex flex-wrap items-center gap-4">
          <button
            type="button"
            aria-expanded={howOpen}
            onClick={() => setHowOpen((o) => !o)}
            className="inline-flex items-center gap-1 text-[13px] text-fg-secondary hover:text-fg"
          >
            How it works
            <ChevronDown size={14} className={clsx('transition-transform', howOpen && 'rotate-180')} aria-hidden />
          </button>
          {compareUrl && (
            <ButtonLink
              to={compareUrl}
              icon={<GitCompareArrows size={15} />}
              title="Maps, variants and numbers of two logs"
            >
              Compare two in detail
            </ButtonLink>
          )}
        </div>
      </div>

      {howOpen && (
        <Card padding="md" className="text-[13px] leading-relaxed text-fg-secondary">
          {view === 'kpis' ? (
            <ol className="m-0 list-decimal space-y-1 pl-5">
              <li>Pick the logs to put side by side. They can come from different projects.</li>
              <li>
                FlowMiner works out the same numbers for each log. Green marks the best value in a column and orange
                the worst. Cases and variants are volumes, so they get no ranking.
              </li>
              <li>Open the slowest log, or compare two in detail to see where their paths differ.</li>
            </ol>
          ) : (
            <p className="m-0">
              Each figure gets random Laplace noise sized by the privacy budget (epsilon) before it leaves the log. A
              lower epsilon adds more noise and hides more. Use this view when the logs belong to teams that may not
              see each other's exact numbers.
            </p>
          )}
        </Card>
      )}

      <Card aria-labelledby="bm-pick-h">
        <CardHeader
          id="bm-pick-h"
          title="Logs"
          subtitle={
            <span>
              <span className="font-mono">{picked.length}</span> of <span className="font-mono">{logs.length}</span>{' '}
              picked
            </span>
          }
          action={
            <>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setSelected(logs.filter((l) => l.objectTypes.length === 0).map((l) => l.id))}
              >
                All
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setSelected([])} disabled={picked.length === 0}>
                Clear
              </Button>
            </>
          }
        />
        <div className="px-5 py-4">
          <LogChipPicker
            logs={logs}
            selected={picked}
            onToggle={toggle}
            slices={view === 'kpis' ? slices : undefined}
            onToggleSlice={view === 'kpis' ? toggleSlice : undefined}
            sliceLock={lock}
          />
        </div>
      </Card>

      {view === 'private' ? (
        <DpBenchmarkPanel selected={picked.filter((id) => caseLogIds.has(id))} nameFor={(id) => nameFor({ event_log_id: id })} />
      ) : picked.length === 0 ? (
        <EmptyState
          icon={BarChart3}
          title="Pick at least one log"
          description="Choose logs above. Two or more add a chart and mark the best and worst values."
        />
      ) : error ? (
        <ErrorState message={error} onRetry={runBenchmark} compact />
      ) : running && !result ? (
        <LoadingSpinner size="md" text="Working out the numbers…" />
      ) : (
        <>
          <Card aria-labelledby="bm-kpi-h" className={clsx(running && 'opacity-60 transition-opacity')}>
            <CardHeader
              id="bm-kpi-h"
              title="Key numbers"
              subtitle={
                rows.length >= 2
                  ? 'Green is the best value in a column, orange the worst.'
                  : 'Pick a second log to rank the values.'
              }
            />
            {rows.length > 0 ? (
              <KpiTable rows={rows} nameFor={nameFor} />
            ) : (
              <EmptyState variant="inline" title="No numbers came back" description="None of the picked logs could be read." />
            )}
            {failed.length > 0 && (
              <p className="m-0 border-t border-line-divider px-5 py-3 text-[12px] text-fg-muted">
                Left out because they could not be read:{' '}
                <span className="font-mono">{failed.map((f) => nameFor(f)).join(', ')}</span>
              </p>
            )}
          </Card>
          {rows.length >= 2 && <DurationChart rows={rows} nameFor={nameFor} />}
        </>
      )}
    </>
  );
}
