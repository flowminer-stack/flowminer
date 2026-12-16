import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams, useNavigate, useLocation } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { Plus, Trash2, RefreshCw, Calculator, ArrowRight } from 'lucide-react';
import clsx from 'clsx';
import { formatDistanceToNow } from 'date-fns';
import { initiatives as initiativesApi, eventLogs as eventLogsApi } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import { useProjectsStore, useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import type { ValueCalculator } from '@/types/analytics';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { Button, Card, Page, PageHeader, Pill, StatBar, StatCard, Table, num } from '@/components/ui';
import {
  RankedListDetail,
  RankedListCard,
  RowSelectButton,
  rankedRowClass,
  RankBar,
  DetailHeader,
  DetailFacts,
  DetailActions,
} from '@/components/patterns';
import { TrendChart, readHistory } from '@/components/Value/TrendChart';
import { formatDuration } from '@/utils/format';

// Validation runs on submit and on blur. Number fields stay plain numbers
// (not coerce) so the output type matches the default values.
const initiativeSchema = z.object({
  name: z.string().min(1, 'Give it a name').max(120),
  description: z.string().max(500).optional(),
  metric: z.string().min(1),
  unit: z.string().optional(),
  baseline_value: z.number(),
  target_value: z.number(),
  value_per_unit_improvement: z.number().optional(),
  event_log_id: z.string().optional(),
  // Stored in the scope JSON with the calculator inputs.
  calculator_id: z.string().optional(),
});

type InitiativeFormValues = z.infer<typeof initiativeSchema>;

interface Initiative {
  id: string;
  name: string;
  description: string | null;
  metric: string;
  unit: string | null;
  baseline_value: number;
  baseline_at?: string | null;
  target_value: number;
  current_value: number | null;
  realized_savings: number;
  estimated_annual_savings: number | null;
  value_per_unit_improvement?: number | null;
  progress: number;
  status: string;
  event_log_id: string | null;
  last_measured_at: string | null;
  scope?: Record<string, unknown> | null;
  created_at?: string;
}

interface Summary {
  total_initiatives: number;
  active: number;
  achieved: number;
  avg_progress: number;
  total_realized_savings: number;
}

const METRIC_OPTIONS = [
  { value: 'avg_case_duration', label: 'Average case duration (seconds)' },
  { value: 'rework_rate', label: 'Rework rate (%)' },
  { value: 'throughput', label: 'Throughput (cases)' },
  { value: 'fitness', label: 'Conformance fitness' },
  { value: 'cost_per_case', label: 'Cost per case' },
];

const METRIC_NAMES: Record<string, string> = {
  avg_case_duration: 'Average case duration',
  rework_rate: 'Rework rate',
  throughput: 'Throughput',
  fitness: 'Conformance fitness',
  cost_per_case: 'Cost per case',
};

export interface InitiativePrefill {
  name?: string;
  description?: string;
  metric?: string;
  baseline_value?: number;
  target_value?: number;
  event_log_id?: string;
  unit?: string;
}

// ─── Formatting ──────────────────────────────────────────────────────────────

function parseServerDate(iso: string): Date {
  return new Date(iso.includes('T') ? iso : iso.replace(' ', 'T'));
}

const money = (v: number) =>
  `$${Math.round(v).toLocaleString('en-US')}`;

/** A metric value with its unit: "3d 4h", "12.5%", "0.82". */
function formatMetric(init: Pick<Initiative, 'metric' | 'unit'>, v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return 'not measured';
  const unit = (init.unit ?? '').trim();
  if (init.metric === 'avg_case_duration' || ['s', 'sec', 'seconds'].includes(unit)) return formatDuration(v);
  if (init.metric === 'fitness' && Math.abs(v) <= 1 && !unit) return `${(v * 100).toFixed(0)}%`;
  const n = v.toLocaleString('en-US', { maximumFractionDigits: Math.abs(v) < 10 ? 2 : 1 });
  if (!unit) return n;
  return unit === '%' ? `${n}%` : unit === '$' ? `$${n}` : `${n} ${unit}`;
}

function statusPill(status: string) {
  if (status === 'achieved') return <Pill tone="success" dot>Achieved</Pill>;
  if (status === 'active') return <Pill tone="info" dot>Active</Pill>;
  return <Pill tone="neutral">{status.charAt(0).toUpperCase() + status.slice(1)}</Pill>;
}

// ─── Detail panel ───────────────────────────────────────────────────────────

function InitiativeDetail({
  init,
  lock,
  measuring,
  onMeasure,
  onDelete,
}: {
  init: Initiative;
  lock: string | null;
  measuring: boolean;
  onMeasure: () => void;
  onDelete: () => void;
}) {
  const history = useMemo(() => readHistory(init.scope ?? null), [init.scope]);
  const fmt = useCallback((v: number) => formatMetric(init, v), [init]);
  const pct = Math.round((init.progress || 0) * 100);
  const metricName = METRIC_NAMES[init.metric] ?? init.metric;
  const measuredAgo = init.last_measured_at
    ? formatDistanceToNow(parseServerDate(init.last_measured_at), { addSuffix: true })
    : null;

  // Without a stored history, compare the three numbers side by side.
  const span = Math.max(init.baseline_value, init.target_value, init.current_value ?? 0, 1e-9);
  const bars = [
    { label: 'Baseline', value: init.baseline_value, tone: 'muted' as const },
    { label: 'Now', value: init.current_value, tone: 'ink' as const },
    { label: 'Target', value: init.target_value, tone: 'info' as const },
  ];

  return (
    <>
      <DetailHeader eyebrow={<span className="flex items-center gap-2">{statusPill(init.status)} {metricName}</span>} title={init.name}>
        {init.description}
      </DetailHeader>

      <div className="flex flex-col gap-2">
        <div className="flex items-baseline justify-between gap-2">
          <span className="text-[13px] font-semibold text-fg">{history.length >= 2 ? 'Measured over time' : 'Baseline, now and target'}</span>
          {history.length >= 2 && (
            <span className="font-mono text-[11.5px] text-fg-muted">{history.length} measurements</span>
          )}
        </div>
        {history.length >= 2 ? (
          <>
            <TrendChart
              points={history}
              target={init.target_value}
              baseline={init.baseline_value}
              format={fmt}
              height={150}
              tone={init.status === 'achieved' ? 'success' : 'ink'}
              label={`${metricName} for ${init.name}, ${history.length} measurements from ${fmt(history[0].value)} to ${fmt(history[history.length - 1].value)}, target ${fmt(init.target_value)}`}
            />
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11.5px] text-fg-muted">
              <span className="flex items-center gap-1.5">
                <span aria-hidden className="h-0.5 w-3.5 bg-fg" /> Measured
              </span>
              <span className="flex items-center gap-1.5">
                <span aria-hidden className="w-3.5 border-t border-dashed border-fg-muted" /> Target
              </span>
              <span className="flex items-center gap-1.5">
                <span aria-hidden className="w-3.5 border-t border-dotted border-fg-muted" /> Baseline
              </span>
            </div>
          </>
        ) : (
          <div className="flex flex-col gap-2 rounded-[10px] bg-surface-0 p-3.5">
            {bars.map((b) => (
              <div key={b.label} className="grid grid-cols-[64px_1fr_auto] items-center gap-2.5">
                <span className="text-[12px] text-fg-muted">{b.label}</span>
                {b.value == null ? (
                  <span className="h-2 rounded-[3px] border border-dashed border-line-strong" aria-hidden />
                ) : (
                  <RankBar share={b.value / span} tone={b.tone} />
                )}
                <span className="font-mono text-[12px] text-fg">{fmt(b.value as number)}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="flex flex-col gap-1.5">
        <div className="flex items-baseline justify-between text-[12px]">
          <span className="text-fg-secondary">Progress to target</span>
          <span className="font-mono font-medium text-fg">{pct}%</span>
        </div>
        <StatBar value={pct / 100} tone={init.status === 'achieved' ? 'ink' : 'accent'} />
      </div>

      <DetailFacts
        facts={[
          { label: 'Tracked savings', value: init.realized_savings > 0 ? money(init.realized_savings) : '$0' },
          {
            label: 'Per unit improved',
            value: init.value_per_unit_improvement ? `$${init.value_per_unit_improvement.toLocaleString('en-US')}` : 'not set',
          },
        ]}
      />

      <div className="flex flex-col gap-1 text-[12px] text-fg-muted">
        {measuredAgo ? <span>Last measured {measuredAgo}.</span> : <span>Not measured yet.</span>}
        {init.event_log_id ? (
          <Link
            to={`/process/${init.event_log_id}`}
            className="inline-flex items-center gap-1 font-medium text-fg-secondary hover:text-accent-strong"
          >
            Open the linked log <ArrowRight size={12} aria-hidden />
          </Link>
        ) : (
          <span>No log linked, so it is measured by hand.</span>
        )}
      </div>

      <DetailActions
        primary={
          init.event_log_id ? (
            <Button
              variant="primary"
              icon={<RefreshCw size={14} className={measuring ? 'animate-spin' : ''} />}
              disabled={!!lock || measuring}
              title={lock ?? 'Measure again from the linked log'}
              onClick={onMeasure}
              className="w-full justify-center"
            >
              {measuring ? 'Measuring…' : 'Measure again'}
            </Button>
          ) : undefined
        }
        secondary={[
          <Button
            key="delete"
            variant="secondary"
            icon={<Trash2 size={14} />}
            disabled={!!lock}
            title={lock ?? undefined}
            onClick={onDelete}
          >
            Delete
          </Button>,
        ]}
      />
    </>
  );
}

// ─── Empty state ────────────────────────────────────────────────────────────

const EXAMPLES = [
  { name: 'Cut approval wait time', from: '6d', to: '3d', saved: '$41,200', pill: <Pill tone="info" dot>Active</Pill> },
  { name: 'Reduce invoice rework', from: '24%', to: '10%', saved: '$16,800', pill: <Pill tone="success" dot>Achieved</Pill> },
];

function InitiativesEmpty({ lock, onCreate }: { lock: string | null; onCreate: () => void }) {
  return (
    <Card className="flex flex-wrap items-stretch">
      <div className="flex min-w-0 flex-[1_1_380px] flex-col gap-3 px-6 py-6 max-sm:px-4">
        <h2 className="m-0 text-[20px] font-semibold tracking-[-0.02em] text-fg">Put a number on each improvement</h2>
        <p className="m-0 max-w-[540px] text-[14px] leading-normal text-fg-secondary">
          An initiative is a change you are making to the process, with a baseline, a target and what each unit of
          improvement is worth. FlowMiner measures it again from the linked log and adds up the savings so far.
        </p>
        <p className="m-0 max-w-[540px] text-[13px] leading-normal text-fg-muted">
          You can also start one from an analysis. Bottlenecks, Conformance and Blueprint each have a "Track
          as initiative" button that fills in the baseline for you.
        </p>
        <div className="mt-1">
          <Button variant="primary" size="lg" icon={<Plus size={15} />} disabled={!!lock} title={lock ?? undefined} onClick={onCreate}>
            New initiative
          </Button>
        </div>
      </div>
      <div
        aria-hidden
        className="flex flex-[1_1_300px] flex-col justify-center gap-2 border-l border-line-divider bg-surface-1 px-5 py-6 max-[700px]:border-l-0 max-[700px]:border-t"
      >
        <span className="text-[12px] text-fg-muted">What an initiative looks like</span>
        {EXAMPLES.map((e) => (
          <div key={e.name} className="flex flex-col gap-1.5 rounded-[10px] border border-line bg-surface-2 px-3.5 py-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-[13px] font-medium text-fg">{e.name}</span>
              {e.pill}
            </div>
            <div className="flex items-center justify-between gap-2 font-mono text-[12px] text-fg-muted">
              <span>
                {e.from} → {e.to}
              </span>
              <span className="text-success">{e.saved} saved</span>
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

// ─── Page ───────────────────────────────────────────────────────────────────

export default function InitiativesPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const location = useLocation();
  const addNotification = useUIStore((s) => s.addNotification);
  const projects = useProjectsStore((s) => s.projects);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);
  const lock = useWriteLock();

  const [items, setItems] = useState<Initiative[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [measuringId, setMeasuringId] = useState<string | null>(null);
  const [eventLogOptions, setEventLogOptions] = useState<{ id: string; name: string }[]>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [calculators, setCalculators] = useState<ValueCalculator[]>([]);
  const [selectedCalc, setSelectedCalc] = useState<ValueCalculator | null>(null);
  const [calcInputs, setCalcInputs] = useState<Record<string, number>>({});

  const {
    register,
    handleSubmit,
    reset,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<InitiativeFormValues>({
    resolver: zodResolver(initiativeSchema),
    defaultValues: {
      name: '',
      description: '',
      metric: 'avg_case_duration',
      unit: 'seconds',
      baseline_value: 0,
      target_value: 0,
      value_per_unit_improvement: 0,
      event_log_id: '',
      calculator_id: '',
    },
  });

  useEffect(() => {
    if (projects.length === 0) fetchProjects();
  }, [projects.length, fetchProjects]);

  const load = async () => {
    if (!projectId) return;
    setLoading(true);
    try {
      const [list, sum] = await Promise.all([initiativesApi.list(projectId), initiativesApi.summary(projectId)]);
      setItems(list as Initiative[]);
      setSummary(sum as Summary);
    } catch {
      addNotification({ type: 'error', title: "Couldn't load initiatives" });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    if (projectId) {
      eventLogsApi
        .list(projectId)
        .then((logs: Array<{ id: string; name: string }>) => setEventLogOptions(logs.map((l) => ({ id: l.id, name: l.name }))))
        .catch(() => {});
    }
    initiativesApi
      .listValueCalculators()
      .then((res) => setCalculators(res.calculators))
      .catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // Active ones first, then by savings.
  const sorted = useMemo(
    () =>
      [...items].sort(
        (a, b) =>
          Number(b.status === 'active') - Number(a.status === 'active') || (b.realized_savings ?? 0) - (a.realized_savings ?? 0),
      ),
    [items],
  );
  const selected = sorted.find((i) => i.id === selectedId) ?? sorted[0] ?? null;

  const handleCalcChange = (calcId: string) => {
    const calc = calculators.find((c) => c.id === calcId) ?? null;
    setSelectedCalc(calc);
    setValue('calculator_id', calcId);
    if (calc) {
      const defaults: Record<string, number> = {};
      calc.inputs.forEach((inp) => {
        defaults[inp.key] = inp.default;
      });
      setCalcInputs(defaults);
      // The first input's default is a starting value per unit; people can change it.
      if (calc.inputs.length > 0) setValue('value_per_unit_improvement', calc.inputs[0].default);
    } else {
      setCalcInputs({});
    }
  };

  // "Track as initiative" on Bottlenecks, Conformance and Blueprint navigates
  // here with a prefill. Open the form with it, unless writes are off.
  useEffect(() => {
    const prefill = (location.state as { prefill?: InitiativePrefill } | null)?.prefill;
    if (!prefill) return;
    reset({
      name: prefill.name ?? '',
      description: prefill.description ?? '',
      metric: prefill.metric ?? 'avg_case_duration',
      unit: prefill.unit ?? 'seconds',
      baseline_value: prefill.baseline_value ?? 0,
      target_value: prefill.target_value ?? 0,
      value_per_unit_improvement: 0,
      event_log_id: prefill.event_log_id ?? '',
    });
    if (!lock) setShowCreate(true);
    navigate(location.pathname, { replace: true, state: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state]);

  const onSubmit = handleSubmit(async (values) => {
    if (!projectId || lock) return;
    try {
      const scope: Record<string, unknown> = {};
      if (values.calculator_id) {
        scope.calculator_id = values.calculator_id;
        scope.calculator_inputs = calcInputs;
      }
      await initiativesApi.create({
        project_id: projectId,
        event_log_id: values.event_log_id || null,
        name: values.name,
        description: values.description,
        metric: values.metric,
        unit: values.unit,
        baseline_value: values.baseline_value,
        target_value: values.target_value,
        value_per_unit_improvement: values.value_per_unit_improvement || null,
        scope: Object.keys(scope).length > 0 ? scope : null,
      });
      addNotification({ type: 'success', title: 'Initiative created' });
      setShowCreate(false);
      reset();
      setSelectedCalc(null);
      setCalcInputs({});
      await load();
    } catch {
      addNotification({ type: 'error', title: "Couldn't create the initiative" });
    }
  });

  const handleMeasure = async (id: string) => {
    if (lock) return;
    setMeasuringId(id);
    try {
      await initiativesApi.measure(id);
      addNotification({ type: 'success', title: 'Measured again' });
      await load();
    } catch {
      addNotification({ type: 'error', title: "Couldn't measure the initiative" });
    } finally {
      setMeasuringId(null);
    }
  };

  const handleDelete = async (id: string) => {
    if (lock) return;
    const ok = await confirmDialog({
      title: 'Delete this initiative?',
      message: 'The initiative and its measurements are removed for everyone in the project.',
      confirmLabel: 'Delete initiative',
      danger: true,
    });
    if (!ok) return;
    try {
      await initiativesApi.delete(id);
      if (selectedId === id) setSelectedId(null);
      await load();
    } catch {
      addNotification({ type: 'error', title: "Couldn't delete the initiative" });
    }
  };

  const openCreate = () => {
    if (lock) return;
    setShowCreate(true);
  };

  const project = projects.find((p) => p.id === projectId);

  if (loading && items.length === 0) return <LoadingSpinner size="lg" text="Loading initiatives…" fullPage />;

  const hasItems = items.length > 0;
  const subtitle = hasItems ? (
    <>
      <span className="font-mono">{items.length}</span> {items.length === 1 ? 'initiative' : 'initiatives'} ·{' '}
      <span className="font-mono">{money(summary?.total_realized_savings ?? 0)}</span> saved so far
    </>
  ) : (
    'Changes you are making to the process, and what they have saved.'
  );

  return (
    <Page width="default" gap="md">
      <PageHeader
        breadcrumb={[
          { label: 'Projects', to: '/projects' },
          ...(project ? [{ label: project.name, to: `/projects/${project.id}` }] : []),
        ]}
        title="Initiatives"
        subtitle={subtitle}
        actions={
          hasItems && (
            <Button variant="primary" size="lg" icon={<Plus size={15} />} disabled={!!lock} title={lock ?? undefined} onClick={openCreate}>
              New initiative
            </Button>
          )
        }
      />

      {!hasItems ? (
        <InitiativesEmpty lock={lock} onCreate={openCreate} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-3.5">
            <StatCard label="Tracked savings" value={money(summary?.total_realized_savings ?? 0)} footnote="From the latest measurement of each one." />
            <StatCard label="Active" value={summary?.active ?? 0} footnote="Still working toward the target." />
            <StatCard label="Achieved" value={summary?.achieved ?? 0} unit={`of ${summary?.total_initiatives ?? items.length}`} footnote="Reached the target." />
            <StatCard
              label="Average progress"
              value={`${Math.round((summary?.avg_progress ?? 0) * 100)}%`}
              meter={<StatBar value={summary?.avg_progress ?? 0} tone="ink" />}
              footnote="Across active initiatives."
            />
          </div>

          <RankedListDetail
            detailLabel="Selected initiative"
            list={
              <RankedListCard
                id="init-list-h"
                title="All initiatives"
                subtitle="Active first, then by savings. Pick one to see its trend."
              >
                <Table minWidth={720}>
                  <thead>
                    <tr>
                      <th scope="col">Initiative</th>
                      <th scope="col" className="text-right">Baseline</th>
                      <th scope="col" className="text-right">Target</th>
                      <th scope="col" className="text-right">Now</th>
                      <th scope="col" className="w-[120px]">Progress</th>
                      <th scope="col" className="text-right">Saved</th>
                      <th scope="col">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sorted.map((i) => {
                      const isSel = selected?.id === i.id;
                      const pct = Math.round((i.progress || 0) * 100);
                      return (
                        <tr key={i.id} className={rankedRowClass(isSel)}>
                          <th scope="row" className="max-w-[240px]">
                            <RowSelectButton selected={isSel} onSelect={() => setSelectedId(i.id)}>
                              <span className="block truncate">{i.name}</span>
                              <span className="block truncate text-[12px] font-normal text-fg-muted">
                                {METRIC_NAMES[i.metric] ?? i.metric}
                              </span>
                            </RowSelectButton>
                          </th>
                          <td className={num}>{formatMetric(i, i.baseline_value)}</td>
                          <td className={num}>{formatMetric(i, i.target_value)}</td>
                          <td className={clsx(num, i.current_value == null && 'text-fg-muted')}>
                            {i.current_value == null ? 'not yet' : formatMetric(i, i.current_value)}
                          </td>
                          <td>
                            <span className="flex items-center gap-2">
                              <RankBar share={pct / 100} tone={i.status === 'achieved' ? 'muted' : 'accent'} />
                              <span className="w-9 text-right font-mono text-[12px] text-fg-secondary">{pct}%</span>
                            </span>
                          </td>
                          <td className={clsx(num, i.realized_savings > 0 ? 'text-success' : 'text-fg-muted')}>
                            {money(i.realized_savings ?? 0)}
                          </td>
                          <td>{statusPill(i.status)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </Table>
              </RankedListCard>
            }
            detail={
              selected && (
                <InitiativeDetail
                  init={selected}
                  lock={lock}
                  measuring={measuringId === selected.id}
                  onMeasure={() => handleMeasure(selected.id)}
                  onDelete={() => handleDelete(selected.id)}
                />
              )
            }
          />
        </>
      )}

      <Modal isOpen={showCreate} onClose={() => setShowCreate(false)} title="New initiative">
        <form className="space-y-3.5" onSubmit={onSubmit} noValidate>
          <Field label="Name" error={errors.name?.message}>
            <input className="input w-full" placeholder="Cut approval wait time" {...register('name')} />
          </Field>
          <Field label="Description" error={errors.description?.message}>
            <input className="input w-full" placeholder="What are you changing?" {...register('description')} />
          </Field>
          <Field label="Metric" error={errors.metric?.message}>
            <select className="select w-full" {...register('metric')}>
              {METRIC_OPTIONS.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Linked event log" hint="FlowMiner measures the metric again from this log.">
            <select className="select w-full" {...register('event_log_id')}>
              <option value="">None, I'll update it by hand</option>
              {eventLogOptions.map((el) => (
                <option key={el.id} value={el.id}>
                  {el.name}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Baseline" error={errors.baseline_value?.message}>
              <input type="number" step="any" className="input w-full font-mono" {...register('baseline_value', { valueAsNumber: true })} />
            </Field>
            <Field label="Target" error={errors.target_value?.message}>
              <input type="number" step="any" className="input w-full font-mono" {...register('target_value', { valueAsNumber: true })} />
            </Field>
          </div>

          <div className="rounded-[10px] bg-surface-1 p-3.5">
            <div className="mb-2 flex items-center gap-1.5">
              <Calculator size={13} className="text-fg-muted" aria-hidden />
              <span className="text-[12px] font-semibold text-fg">Value calculator</span>
              <span className="text-[12px] text-fg-muted">(optional)</span>
            </div>
            <Field label="Start from a savings formula">
              <select className="select w-full" value={selectedCalc?.id ?? ''} onChange={(e) => handleCalcChange(e.target.value)}>
                <option value="">None, I'll enter the value below</option>
                {calculators.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.category}: {c.name}
                  </option>
                ))}
              </select>
            </Field>
            {selectedCalc && (
              <div className="mt-2.5 space-y-2">
                <p className="text-[12px] text-fg-muted">{selectedCalc.description}</p>
                <div className="grid grid-cols-2 gap-2">
                  {selectedCalc.inputs.map((inp) => (
                    <label key={inp.key} className="block">
                      <span className="text-[12px] text-fg-secondary">
                        {inp.label} <span className="text-fg-muted">({inp.unit})</span>
                      </span>
                      <input
                        type="number"
                        step="any"
                        className="input mt-1 w-full font-mono"
                        value={calcInputs[inp.key] ?? inp.default}
                        onChange={(e) => setCalcInputs((prev) => ({ ...prev, [inp.key]: Number(e.target.value) }))}
                      />
                    </label>
                  ))}
                </div>
                <p className="rounded-md bg-tint px-2 py-1 font-mono text-[11.5px] text-fg-secondary">{selectedCalc.formula}</p>
              </div>
            )}
          </div>

          <Field label="Value of one unit of improvement, in $" hint="Savings are the improvement times this value.">
            <input
              type="number"
              step="any"
              className="input w-full font-mono"
              {...register('value_per_unit_improvement', { valueAsNumber: true })}
            />
          </Field>
          <div className="flex justify-end gap-2 pt-2">
            <Button onClick={() => setShowCreate(false)}>Cancel</Button>
            <Button type="submit" variant="primary" disabled={isSubmitting || !!lock} title={lock ?? undefined}>
              {isSubmitting ? 'Creating…' : 'Create initiative'}
            </Button>
          </div>
        </form>
      </Modal>
    </Page>
  );
}

function Field({
  label,
  hint,
  children,
  error,
}: {
  label: string;
  hint?: string;
  children: React.ReactNode;
  error?: string;
}) {
  return (
    <div>
      <label className="mb-1.5 block text-[12px] font-medium text-fg-secondary">{label}</label>
      {children}
      {hint && !error && <p className="mt-1 text-[12px] text-fg-muted">{hint}</p>}
      {error && <p className="mt-1 text-[12px] text-accent-strong">{error}</p>}
    </div>
  );
}
