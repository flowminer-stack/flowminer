import { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import { logOptionLabel } from '@/utils/logLabel';
import { useParams, useSearchParams } from 'react-router-dom';
import { Plus, Target, RefreshCw, Trash2, Pencil, Play, ArrowDownRight, ArrowUpRight } from 'lucide-react';
import clsx from 'clsx';
import { formatDistanceToNow } from 'date-fns';
import { customKpis as kpisApi } from '@/api/customKpis';
import type { CustomKpi, KpiCreate, KpiUpdate, KpiStatus, KpiMetric } from '@/types/customKpi';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import Modal from '@/components/common/Modal';
import { Button, Card, EmptyState, Input, Page, PageHeader, Pill, SegmentedControl, Select, StatCard, Textarea, LockNote } from '@/components/ui';
import { TrendChart, readHistory } from '@/components/Value/TrendChart';
import { useUIStore, useProjectsStore, useEventLogsStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { formatDuration } from '@/utils/format';

// ─── Helpers ─────────────────────────────────────────────────────────────────

const METRIC_LABELS: Record<KpiMetric, string> = {
  avg_case_duration: 'Average case duration',
  case_count: 'Case count',
  event_count: 'Event count',
  activity_count: 'Activity count',
  rework_rate: 'Rework rate',
  variant_count: 'Variant count',
  conformance_fitness: 'Conformance fitness',
  bottleneck_count: 'Bottleneck count',
  median_case_duration: 'Median case duration',
  custom_expression: 'Custom expression',
};

const METRIC_OPTIONS = Object.keys(METRIC_LABELS) as KpiMetric[];

// What each metric means and which way is good. `higherIsBetter` is left out
// for metrics with no direction.
const METRIC_META: Record<KpiMetric, { description: string; higherIsBetter?: boolean }> = {
  avg_case_duration: { description: 'Mean time from the first to the last event in a case.', higherIsBetter: false },
  case_count: { description: 'Number of cases in the log (throughput).', higherIsBetter: true },
  event_count: { description: 'Total number of events recorded across all cases.' },
  activity_count: { description: 'Number of distinct activities. More means a more complex process.', higherIsBetter: false },
  rework_rate: { description: 'Share of cases that repeat at least one activity.', higherIsBetter: false },
  variant_count: { description: 'Number of distinct paths through the process.', higherIsBetter: false },
  conformance_fitness: { description: 'How well cases fit the reference model (replay fitness).', higherIsBetter: true },
  bottleneck_count: { description: 'Number of steps flagged as bottlenecks.', higherIsBetter: false },
  median_case_duration: { description: 'Median case duration. Like the average, but outliers move it less.', higherIsBetter: false },
  custom_expression: { description: 'Your own formula over the base metrics, or a case filter.' },
};

interface KpiTemplate {
  label: string;
  name: string;
  metric: KpiMetric;
  unit: string;
}

// Ready-made KPIs offered at the top of the create dialog. Thresholds stay
// blank so people set the bands that matter to them.
const KPI_TEMPLATES: KpiTemplate[] = [
  { label: 'Average cycle time', name: 'Average cycle time', metric: 'avg_case_duration', unit: 's' },
  { label: 'Median cycle time', name: 'Median cycle time', metric: 'median_case_duration', unit: 's' },
  { label: 'Throughput', name: 'Throughput', metric: 'case_count', unit: 'cases' },
  { label: 'Rework rate', name: 'Rework rate', metric: 'rework_rate', unit: '%' },
  { label: 'Conformance fitness', name: 'Conformance fitness', metric: 'conformance_fitness', unit: '%' },
  { label: 'Process variants', name: 'Process variants', metric: 'variant_count', unit: '' },
  { label: 'Bottlenecks', name: 'Bottlenecks', metric: 'bottleneck_count', unit: '' },
  { label: 'Custom formula', name: '', metric: 'custom_expression', unit: '' },
];

// Same rule as the backend's compute: a value at or above a threshold trips it.
function deriveStatus(kpi: CustomKpi): KpiStatus {
  if (kpi.last_value === null) return 'ok';
  const v = kpi.last_value;
  if (kpi.critical_threshold !== null && v >= kpi.critical_threshold) return 'critical';
  if (kpi.warning_threshold !== null && v >= kpi.warning_threshold) return 'warning';
  return 'ok';
}

type FilterKey = 'all' | KpiStatus | 'pending';
function filterKey(kpi: CustomKpi): FilterKey {
  return kpi.last_value === null ? 'pending' : deriveStatus(kpi);
}

const isSeconds = (unit: string | null) => unit === 's' || unit === 'sec' || unit === 'seconds';

/** The number alone, compact, with no unit. Durations in seconds read as "5d 8h". */
function formatNumber(value: number, unit: string | null): string {
  if (isSeconds(unit)) return formatDuration(value);
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  if (abs >= 10_000) return `${(value / 1_000).toFixed(1)}k`;
  return value.toLocaleString('en-US', { maximumFractionDigits: abs < 10 ? 2 : 1 });
}

/** The number with its unit, for targets and thresholds. */
function formatValue(value: number | null, unit: string | null): string {
  if (value === null) return 'not set';
  const n = formatNumber(value, unit);
  if (isSeconds(unit) || !unit) return n;
  return unit === '%' ? `${n}%` : `${n} ${unit}`;
}

function parseServerDate(iso: string): Date {
  return new Date(iso.includes('T') ? iso : iso.replace(' ', 'T'));
}

/** How far the value is from its target, and whether that is good. */
function gapToTarget(kpi: CustomKpi): { text: string; good: boolean | null; up: boolean } | null {
  if (kpi.last_value === null || kpi.target_value === null) return null;
  const diff = kpi.last_value - kpi.target_value;
  const up = diff > 0;
  const dir = METRIC_META[kpi.metric]?.higherIsBetter;
  if (diff === 0) return { text: 'On target', good: true, up };
  const size = isSeconds(kpi.unit)
    ? formatDuration(Math.abs(diff))
    : kpi.target_value !== 0
      ? `${Math.abs((diff / kpi.target_value) * 100).toFixed(0)}%`
      : formatValue(Math.abs(diff), kpi.unit);
  const good = dir === undefined ? null : dir ? up : !up;
  return { text: `${size} ${up ? 'above' : 'below'} target`, good, up };
}

// ─── Status pill ─────────────────────────────────────────────────────────────

function StatusPill({ kpi }: { kpi: CustomKpi }) {
  if (kpi.last_value === null) return <Pill tone="neutral">Not measured</Pill>;
  const s = deriveStatus(kpi);
  if (s === 'critical') return <Pill tone="critical" shape="tag">Critical</Pill>;
  if (s === 'warning') return <Pill tone="warning" dot>Warning</Pill>;
  return <Pill tone="success" dot>On track</Pill>;
}

// ─── KPI card ────────────────────────────────────────────────────────────────

interface KpiCardProps {
  kpi: CustomKpi;
  eventLogId: string | null;
  lock: string | null;
  onComputed: (updated: CustomKpi) => void;
  onEdit: (kpi: CustomKpi) => void;
  onDelete: (kpi: CustomKpi) => void;
  /** Set on the all-projects view, where no log is picked and the card names its project. */
  projectName?: string;
}

function KpiCard({ kpi, eventLogId, lock, onComputed, onEdit, onDelete, projectName }: KpiCardProps) {
  const addNotification = useUIStore((s) => s.addNotification);
  const [computing, setComputing] = useState(false);
  const status = deriveStatus(kpi);
  const history = useMemo(() => readHistory(kpi.filters), [kpi.filters]);
  const gap = gapToTarget(kpi);
  const measured = kpi.last_value !== null;
  const fmt = useCallback((v: number) => formatValue(v, kpi.unit), [kpi.unit]);

  const handleCompute = async () => {
    if (!eventLogId) {
      addNotification(
        projectName
          ? {
              type: 'error',
              title: 'Pick a project first',
              message: 'Choose the project above, then the log to measure against.',
            }
          : {
              type: 'error',
              title: 'Pick a log first',
              message: 'Choose the log to measure against in the bar above the cards.',
            },
      );
      return;
    }
    setComputing(true);
    try {
      const result = await kpisApi.compute(kpi.id, eventLogId);
      onComputed({ ...kpi, last_value: result.value, last_computed_at: new Date().toISOString() });
      addNotification({
        type: result.status === 'critical' ? 'error' : result.status === 'warning' ? 'warning' : 'success',
        title: `${kpi.name} is ${formatValue(result.value, result.unit)}`,
        message: result.expression_warnings.length > 0 ? `Warnings: ${result.expression_warnings.join('; ')}` : undefined,
      });
    } catch {
      addNotification({ type: 'error', title: `Couldn't measure "${kpi.name}"` });
    } finally {
      setComputing(false);
    }
  };

  const unitSuffix = kpi.unit && !isSeconds(kpi.unit) ? (kpi.unit === '%' ? '%' : kpi.unit) : null;

  return (
    <Card as="article" aria-label={kpi.name} className="flex flex-col">
      <div className="flex flex-col gap-3 px-5 pb-4 pt-[18px]">
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-0.5">
            <h3 className="m-0 truncate text-[14px] font-semibold text-fg">{kpi.name}</h3>
            <span className="truncate text-[12px] text-fg-muted">
              {METRIC_LABELS[kpi.metric] ?? kpi.metric}
              {projectName && <> · {projectName}</>}
            </span>
          </div>
          <StatusPill kpi={kpi} />
        </div>

        <div className="flex items-end justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-1.5">
            <div className="flex items-baseline gap-1.5">
              <span
                className={clsx(
                  'font-semibold leading-none tracking-[-0.03em] tabular-nums',
                  measured ? 'text-[30px]' : 'text-[20px]',
                  measured && status !== 'ok' ? 'text-accent-strong' : measured ? 'text-fg' : 'text-fg-muted',
                )}
              >
                {measured ? formatNumber(kpi.last_value as number, kpi.unit) : 'No value yet'}
              </span>
              {measured && unitSuffix && <span className="text-[13px] text-fg-muted">{unitSuffix}</span>}
            </div>
            <span className="text-[12px] text-fg-secondary">
              Target <span className="font-mono">{formatValue(kpi.target_value, kpi.unit)}</span>
            </span>
          </div>
          {history.length >= 2 && (
            <div className="w-[120px] shrink-0">
              <TrendChart
                compact
                points={history}
                target={kpi.target_value}
                format={fmt}
                height={44}
                tone={status === 'ok' ? 'ink' : 'accent'}
                label={`${kpi.name} over the last ${history.length} measurements`}
              />
            </div>
          )}
        </div>

        {gap && (
          <span
            className={clsx(
              'inline-flex items-center gap-1 text-[12px] font-medium',
              gap.good === true ? 'text-success' : gap.good === false ? 'text-accent-strong' : 'text-fg-secondary',
            )}
          >
            {gap.up ? <ArrowUpRight size={13} aria-hidden /> : <ArrowDownRight size={13} aria-hidden />}
            {gap.text}
          </span>
        )}
        {!measured && (
          <span className="text-[12px] text-fg-muted">Measure it against a log to see where it stands.</span>
        )}
      </div>

      <div className="mt-auto flex items-center justify-between gap-2 border-t border-line-divider px-3 py-2 pl-5">
        {kpi.warning_threshold !== null || kpi.critical_threshold !== null ? (
          <span className="min-w-0 truncate font-mono text-[11.5px] text-fg-muted">
            {kpi.warning_threshold !== null && `warn ≥ ${formatValue(kpi.warning_threshold, kpi.unit)}`}
            {kpi.warning_threshold !== null && kpi.critical_threshold !== null && ' · '}
            {kpi.critical_threshold !== null && `crit ≥ ${formatValue(kpi.critical_threshold, kpi.unit)}`}
          </span>
        ) : (
          <span className="min-w-0 truncate text-[12px] text-fg-muted">
            {kpi.last_computed_at
              ? `Measured ${formatDistanceToNow(parseServerDate(kpi.last_computed_at), { addSuffix: true })}`
              : 'No warning bands set'}
          </span>
        )}
        <div className="flex shrink-0 items-center">
          <Button
            variant="ghost"
            size="sm"
            iconOnly
            aria-label={`Measure ${kpi.name} now`}
            title="Measure now"
            lockReason={lock}
            disabled={computing}
            onClick={handleCompute}
            icon={computing ? <RefreshCw size={14} className="animate-spin" /> : <Play size={14} />}
          />
          <Button
            variant="ghost"
            size="sm"
            iconOnly
            aria-label={`Edit ${kpi.name}`}
            title="Edit"
            lockReason={lock}
            onClick={() => onEdit(kpi)}
            icon={<Pencil size={13} />}
          />
          <Button
            variant="ghost"
            size="sm"
            iconOnly
            aria-label={`Delete ${kpi.name}`}
            title="Delete"
            lockReason={lock}
            onClick={() => onDelete(kpi)}
            icon={<Trash2 size={13} />}
          />
        </div>
      </div>
    </Card>
  );
}

// ─── Create / edit form ──────────────────────────────────────────────────────

interface KpiFormData {
  name: string;
  description: string;
  metric: KpiMetric;
  expression: string;
  unit: string;
  target_value: string;
  warning_threshold: string;
  critical_threshold: string;
}

const EMPTY_FORM: KpiFormData = {
  name: '',
  description: '',
  metric: 'case_count',
  expression: '',
  unit: '',
  target_value: '',
  warning_threshold: '',
  critical_threshold: '',
};

function kpiToForm(kpi: CustomKpi): KpiFormData {
  return {
    name: kpi.name,
    description: kpi.description ?? '',
    metric: kpi.metric,
    expression: kpi.expression ?? '',
    unit: kpi.unit ?? '',
    target_value: kpi.target_value !== null ? String(kpi.target_value) : '',
    warning_threshold: kpi.warning_threshold !== null ? String(kpi.warning_threshold) : '',
    critical_threshold: kpi.critical_threshold !== null ? String(kpi.critical_threshold) : '',
  };
}


function KpiForm({
  form,
  onChange,
  mode,
}: {
  form: KpiFormData;
  onChange: (f: KpiFormData) => void;
  mode: 'create' | 'edit';
}) {
  const set = (key: keyof KpiFormData, val: string) => onChange({ ...form, [key]: val });
  const showExpression = mode === 'create' && (form.metric === 'custom_expression' || form.expression.trim() !== '');
  const meta = METRIC_META[form.metric];

  return (
    <div className="space-y-4">
      <Input
        id="kpi-name"
        label="Name"
        type="text"
        value={form.name}
        onChange={(e) => set('name', e.target.value)}
        placeholder="Weekly rework rate"
        autoFocus
      />

      <Textarea
        id="kpi-desc"
        label="Description (optional)"
        value={form.description}
        onChange={(e) => set('description', e.target.value)}
        placeholder="What does this KPI tell you?"
        rows={2}
        controlClassName="resize-none"
      />

      {mode === 'create' && (
        <Select
          id="kpi-metric"
          label="Metric"
          value={form.metric}
          onChange={(e) => set('metric', e.target.value as KpiMetric)}
          options={METRIC_OPTIONS.map((m) => ({ value: m, label: METRIC_LABELS[m] }))}
          help={
            <>
              {meta.description}
              {meta.higherIsBetter !== undefined && (
                <span className="ml-1 font-medium text-fg-secondary">
                  {meta.higherIsBetter ? 'Higher is better.' : 'Lower is better.'}
                </span>
              )}
            </>
          }
        />
      )}

      {showExpression && (
        <Textarea
          id="kpi-expr"
          label="Formula"
          value={form.expression}
          onChange={(e) => set('expression', e.target.value)}
          placeholder={'rework_rate * case_count\nor a filter such as\ncase.duration > 7d'}
          rows={3}
          controlClassName="resize-none font-mono text-[12px]"
          help={
            <>
              Use <span className="font-mono">avg_case_duration</span>, <span className="font-mono">case_count</span>,{' '}
              <span className="font-mono">event_count</span>, <span className="font-mono">activity_count</span>,{' '}
              <span className="font-mono">rework_rate</span>, <span className="font-mono">variant_count</span>,{' '}
              <span className="font-mono">conformance_fitness</span>, <span className="font-mono">bottleneck_count</span>{' '}
              and <span className="font-mono">median_case_duration</span>.
            </>
          }
        />
      )}

      <Input
        id="kpi-unit"
        className="w-32"
        label="Unit (optional, such as %, s or €)"
        type="text"
        value={form.unit}
        onChange={(e) => set('unit', e.target.value)}
        placeholder="s"
      />

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {(
          [
            ['target_value', 'Target'],
            ['warning_threshold', 'Warning at or above'],
            ['critical_threshold', 'Critical at or above'],
          ] as const
        ).map(([key, label]) => (
          <Input
            key={key}
            id={`kpi-${key}`}
            label={label}
            type="number"
            value={form[key]}
            onChange={(e) => set(key, e.target.value)}
            placeholder="Not set"
            step="any"
          />
        ))}
      </div>
      {mode === 'edit' && (
        <p className="rounded-lg bg-surface-1 px-3.5 py-2.5 text-[12px] text-fg-muted">
          The metric and formula are fixed once a KPI exists. Create a new KPI to measure something else.
        </p>
      )}
    </div>
  );
}

// ─── Empty state ─────────────────────────────────────────────────────────────

const EXAMPLES = [
  { name: 'Median cycle time', value: '6d 4h', target: '5d', pill: <Pill tone="warning" dot>Warning</Pill> },
  { name: 'Rework rate', value: '8.2%', target: '10%', pill: <Pill tone="success" dot>On track</Pill> },
  { name: 'Conformance fitness', value: '71%', target: '90%', pill: <Pill tone="critical" shape="tag">Critical</Pill> },
];

function KpisEmpty({ projectName, lock, onCreate }: { projectName?: string; lock: string | null; onCreate: () => void }) {
  return (
    <Card className="flex flex-wrap items-stretch">
      <div className="flex min-w-0 flex-[1_1_380px] flex-col gap-3 px-6 py-6 max-sm:px-4">
        <h2 className="m-0 text-[20px] font-semibold tracking-[-0.02em] text-fg">Track the numbers you report on</h2>
        <p className="m-0 max-w-[520px] text-[14px] leading-normal text-fg-secondary">
          A KPI watches one number from {projectName ? <span className="text-fg">{projectName}</span> : 'a project'},
          such as cycle time, rework or conformance. Give it a target and warning bands, and each card shows where it
          stands and how it moved since the last measurements.
        </p>
        <ol className="m-0 flex list-decimal flex-col gap-1 pl-5 text-[13px] text-fg-secondary">
          <li>Pick a ready-made KPI or write your own formula.</li>
          <li>Set a target, and the values that count as a warning or critical.</li>
          <li>Measure it against a log to get its value.</li>
        </ol>
        <div className="mt-1">
          <Button variant="primary" size="lg" icon={<Plus size={15} />} lockReason={lock} onClick={onCreate}>
            New KPI
          </Button>
        </div>
      </div>
      <div
        aria-hidden
        className="flex flex-[1_1_300px] flex-col justify-center gap-2 border-l border-line-divider bg-surface-1 px-5 py-6 max-[700px]:border-l-0 max-[700px]:border-t"
      >
        <span className="text-[12px] text-fg-muted">What a few KPIs look like</span>
        {EXAMPLES.map((e) => (
          <div key={e.name} className="flex items-center justify-between gap-3 rounded-[10px] border border-line bg-surface-2 px-3.5 py-2.5">
            <div className="flex min-w-0 flex-col">
              <span className="truncate text-[13px] font-medium text-fg">{e.name}</span>
              <span className="font-mono text-[11.5px] text-fg-muted">target {e.target}</span>
            </div>
            <div className="flex items-center gap-2.5">
              <span className="text-[18px] font-semibold tabular-nums text-fg">{e.value}</span>
              {e.pill}
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function KpisPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const addNotification = useUIStore((s) => s.addNotification);
  const { projects, fetchProjects } = useProjectsStore();
  const { eventLogs, fetchEventLogs } = useEventLogsStore();
  const lock = useWriteLock();

  // Without a project in the URL (/kpis), the page lists the KPIs of every
  // project and offers a project filter. An empty id means all projects.
  const [activeProjectId, setActiveProjectId] = useState<string>(projectId ?? '');
  const [createProjectId, setCreateProjectId] = useState<string>('');
  const loadSeq = useRef(0);
  const [kpis, setKpis] = useState<CustomKpi[]>([]);
  const [loading, setLoading] = useState(false);
  const [selectedLogId, setSelectedLogId] = useState<string>('');

  const [createOpen, setCreateOpen] = useState(false);
  const [createForm, setCreateForm] = useState<KpiFormData>(EMPTY_FORM);
  const [creating, setCreating] = useState(false);

  const [editKpi, setEditKpi] = useState<CustomKpi | null>(null);
  const [editForm, setEditForm] = useState<KpiFormData>(EMPTY_FORM);
  const [editing, setEditing] = useState(false);

  const [sortKey, setSortKey] = useState<'status' | 'name' | 'newest'>('status');
  const [filter, setFilter] = useState<FilterKey>('all');

  useEffect(() => {
    if (projectId) setActiveProjectId(projectId);
  }, [projectId]);

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  const loadKpis = useCallback(async () => {
    const seq = ++loadSeq.current;
    setLoading(true);
    try {
      let list: CustomKpi[];
      if (activeProjectId) {
        list = await kpisApi.list(activeProjectId);
      } else {
        const results = await Promise.allSettled(projects.map((p) => kpisApi.list(p.id)));
        list = results.flatMap((r) => (r.status === 'fulfilled' ? r.value : []));
        if (projects.length > 0 && results.every((r) => r.status === 'rejected')) throw new Error('all failed');
      }
      if (seq === loadSeq.current) setKpis(list);
    } catch {
      if (seq === loadSeq.current) addNotification({ type: 'error', title: "Couldn't load KPIs" });
    } finally {
      if (seq === loadSeq.current) setLoading(false);
    }
  }, [activeProjectId, projects, addNotification]);

  useEffect(() => {
    if (!activeProjectId) setKpis([]);
    loadKpis();
    if (activeProjectId) fetchEventLogs(activeProjectId);
  }, [activeProjectId, loadKpis, fetchEventLogs]);

  useEffect(() => {
    setSelectedLogId('');
  }, [activeProjectId]);

  // Measure against the only log without asking.
  useEffect(() => {
    if (!selectedLogId && eventLogs.length === 1) setSelectedLogId(eventLogs[0].id);
  }, [eventLogs, selectedLogId]);

  // ── CRUD ──────────────────────────────────────────────────────────────────

  const num = (s: string) => (s !== '' ? Number(s) : undefined);

  const handleCreate = async () => {
    const targetProjectId = activeProjectId || createProjectId;
    if (lock || !createForm.name.trim() || !targetProjectId) return;
    setCreating(true);
    try {
      const payload: KpiCreate = {
        project_id: targetProjectId,
        name: createForm.name.trim(),
        description: createForm.description.trim() || undefined,
        metric: createForm.metric,
        expression: createForm.expression.trim() || undefined,
        unit: createForm.unit.trim() || undefined,
        target_value: num(createForm.target_value),
        warning_threshold: num(createForm.warning_threshold),
        critical_threshold: num(createForm.critical_threshold),
      };
      const created = await kpisApi.create(payload);
      setKpis((prev) => [...prev, created]);
      setCreateOpen(false);
      setCreateForm(EMPTY_FORM);
      addNotification({ type: 'success', title: `Created "${created.name}"` });
    } catch {
      addNotification({ type: 'error', title: "Couldn't create the KPI" });
    } finally {
      setCreating(false);
    }
  };

  const openEdit = (kpi: CustomKpi) => {
    if (lock) return;
    setEditKpi(kpi);
    setEditForm(kpiToForm(kpi));
  };

  const handleEdit = async () => {
    if (lock || !editKpi || !editForm.name.trim()) return;
    setEditing(true);
    try {
      const payload: KpiUpdate = {
        name: editForm.name.trim(),
        description: editForm.description.trim() || undefined,
        unit: editForm.unit.trim() || undefined,
        target_value: num(editForm.target_value),
        warning_threshold: num(editForm.warning_threshold),
        critical_threshold: num(editForm.critical_threshold),
      };
      const updated = await kpisApi.update(editKpi.id, payload);
      setKpis((prev) => prev.map((k) => (k.id === updated.id ? updated : k)));
      setEditKpi(null);
      addNotification({ type: 'success', title: `Saved "${updated.name}"` });
    } catch {
      addNotification({ type: 'error', title: "Couldn't save the KPI" });
    } finally {
      setEditing(false);
    }
  };

  const handleDelete = async (kpi: CustomKpi) => {
    if (lock) return;
    const ok = await confirmDialog({
      title: `Delete "${kpi.name}"?`,
      message: 'The KPI and its measurements are removed for everyone in the project.',
      confirmLabel: 'Delete KPI',
      danger: true,
    });
    if (!ok) return;
    try {
      await kpisApi.delete(kpi.id);
      setKpis((prev) => prev.filter((k) => k.id !== kpi.id));
      addNotification({ type: 'success', title: 'KPI deleted' });
    } catch {
      addNotification({ type: 'error', title: "Couldn't delete the KPI" });
    }
  };

  const handleComputed = (updated: CustomKpi) => {
    setKpis((prev) => prev.map((k) => (k.id === updated.id ? updated : k)));
  };

  // ── Counts, filter, sort ─────────────────────────────────────────────────

  const counts = useMemo(() => {
    const c = { all: kpis.length, ok: 0, warning: 0, critical: 0, pending: 0 };
    for (const k of kpis) c[filterKey(k)] += 1;
    return c;
  }, [kpis]);

  const ORDER: Record<FilterKey, number> = { critical: 0, warning: 1, ok: 2, pending: 3, all: 4 };
  const displayed = useMemo(
    () =>
      kpis
        .filter((k) => filter === 'all' || filterKey(k) === filter)
        .sort((a, b) => {
          if (sortKey === 'name') return a.name.localeCompare(b.name);
          if (sortKey === 'newest') return (b.created_at ?? '').localeCompare(a.created_at ?? '');
          return ORDER[filterKey(a)] - ORDER[filterKey(b)] || a.name.localeCompare(b.name);
        }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [kpis, filter, sortKey],
  );

  const currentProject = projects.find((p) => p.id === activeProjectId);
  const allProjects = !activeProjectId;
  const projectNames = useMemo(() => new Map(projects.map((p) => [p.id, p.name])), [projects]);
  const lastMeasured = useMemo(() => {
    const ts = kpis.map((k) => k.last_computed_at).filter((t): t is string => !!t).sort();
    return ts.length ? ts[ts.length - 1] : null;
  }, [kpis]);

  const subtitle =
    kpis.length > 0 ? (
      <>
        <span className="font-mono">{kpis.length}</span> {kpis.length === 1 ? 'KPI' : 'KPIs'}
        {lastMeasured && <> · last measured {formatDistanceToNow(parseServerDate(lastMeasured), { addSuffix: true })}</>}
      </>
    ) : (
      'Targets and warning bands for the numbers you report on.'
    );

  const openCreate = () => {
    if (lock) return;
    setCreateForm(EMPTY_FORM);
    if (!activeProjectId) {
      const last = useUIStore.getState().lastProjectId;
      setCreateProjectId(projects.find((p) => p.id === last)?.id ?? projects[0]?.id ?? '');
    }
    setCreateOpen(true);
  };
  // ?new=1 (Ctrl K "New KPI") opens the form once the projects are in.
  const [searchParams, setSearchParams] = useSearchParams();
  useEffect(() => {
    if (searchParams.get('new') !== '1' || projects.length === 0) return;
    searchParams.delete('new');
    setSearchParams(searchParams, { replace: true });
    openCreate();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams, projects.length]);


  return (
    <Page width="default" gap="md">
      <PageHeader
        breadcrumb={
          currentProject && projectId
            ? [
                { label: 'Projects', to: '/projects' },
                { label: currentProject.name, to: `/projects/${currentProject.id}` },
              ]
            : undefined
        }
        title="KPIs"
        subtitle={subtitle}
        actions={
          <>
            {kpis.length > 0 && (
              <Button
                variant="secondary"
                size="lg"
                icon={<RefreshCw size={14} className={loading ? 'animate-spin' : ''} />}
                onClick={loadKpis}
                disabled={loading}
              >
                Refresh
              </Button>
            )}
            {kpis.length > 0 && (
              <Button
                variant="primary"
                size="lg"
                icon={<Plus size={15} />}
                onClick={openCreate}
                lockReason={lock}
                disabled={projects.length === 0}
              >
                New KPI
              </Button>
            )}
          </>
        }
      />

      <LockNote reason={lock} />
      {projectId && <ProjectSubnav projectId={projectId} active="kpis" className="" />}

      {!projectId && projects.length > 1 && (
        <div className="flex items-center gap-2">
          <label htmlFor="kpi-project" className="text-[13px] text-fg-secondary">
            Project
          </label>
          <Select
            id="kpi-project"
            aria-label="Project"
            className="min-w-[220px]"
            value={activeProjectId}
            onChange={(e) => setActiveProjectId(e.target.value)}
            placeholder="All projects"
            options={projects.map((p) => ({ value: p.id, label: p.name }))}
          />
        </div>
      )}

      {allProjects && projects.length === 0 ? (
        <EmptyState icon={Target} title="No project yet" description="KPIs belong to a project. Create a project and add a log first." />
      ) : loading && kpis.length === 0 ? (
        <LoadingSpinner size="lg" text="Loading KPIs…" />
      ) : kpis.length === 0 ? (
        <KpisEmpty projectName={currentProject?.name} lock={lock} onCreate={openCreate} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-3.5">
            <StatCard label="On track" value={counts.ok} unit={`of ${counts.all}`} footnote="Below every warning band." />
            <StatCard
              label="Warning"
              value={counts.warning}
              emphasis={counts.warning > 0}
              footnote="Past the warning value."
            />
            <StatCard
              label="Critical"
              value={counts.critical}
              emphasis={counts.critical > 0}
              footnote="Past the critical value."
            />
            <StatCard label="Not measured" value={counts.pending} footnote="No value yet." />
          </div>

          <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
            <SegmentedControl
              label="Show"
              variant="muted"
              value={filter}
              onChange={setFilter}
              options={[
                { value: 'all', label: `All ${counts.all}` },
                { value: 'critical', label: `Critical ${counts.critical}` },
                { value: 'warning', label: `Warning ${counts.warning}` },
                { value: 'ok', label: `On track ${counts.ok}` },
                ...(counts.pending > 0 ? [{ value: 'pending' as const, label: `Not measured ${counts.pending}` }] : []),
              ]}
            />
            <SegmentedControl
              label="Sort"
              showLabel
              variant="muted"
              size="sm"
              value={sortKey}
              onChange={setSortKey}
              options={[
                { value: 'status', label: 'Worst first' },
                { value: 'name', label: 'Name' },
                { value: 'newest', label: 'Newest' },
              ]}
            />
            {allProjects ? (
              <span className="ml-auto text-[12px] text-fg-muted">Pick a project to measure a KPI against one of its logs.</span>
            ) : (
              <div className="ml-auto flex items-center gap-2">
                <label htmlFor="kpi-log" className="text-[13px] text-fg-secondary">
                  Measure against
                </label>
                <Select
                  id="kpi-log"
                  aria-label="Measure against"
                  size="sm"
                  className="min-w-[180px] max-w-[260px]"
                  value={selectedLogId}
                  onChange={(e) => setSelectedLogId(e.target.value)}
                  disabled={!!lock}
                  title={lock ?? undefined}
                  placeholder="Pick a log…"
                  options={eventLogs.map((el) => ({ value: el.id, label: logOptionLabel(el, eventLogs) }))}
                />
              </div>
            )}
          </div>

          {displayed.length === 0 ? (
            <EmptyState
              title="No KPIs in this group"
              description="Pick another group above to see the rest."
              action={
                <Button size="sm" onClick={() => setFilter('all')}>
                  Show all
                </Button>
              }
            />
          ) : (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-3.5 max-[400px]:grid-cols-1">
              {displayed.map((kpi) => (
                <KpiCard
                  key={kpi.id}
                  kpi={kpi}
                  eventLogId={selectedLogId || null}
                  projectName={allProjects ? projectNames.get(kpi.project_id) : undefined}
                  lock={lock}
                  onComputed={handleComputed}
                  onEdit={openEdit}
                  onDelete={handleDelete}
                />
              ))}
            </div>
          )}
        </>
      )}

      <Modal
        isOpen={createOpen}
        onClose={() => setCreateOpen(false)}
        title="New KPI"
        size="lg"
        footer={
          <>
            <Button onClick={() => setCreateOpen(false)}>Cancel</Button>
            <Button
              variant="primary"
              onClick={handleCreate}
              disabled={creating || !createForm.name.trim() || !(activeProjectId || createProjectId)}
            >
              {creating ? 'Creating…' : 'Create KPI'}
            </Button>
          </>
        }
      >
        <div className="mb-5">
          <p className="text-[12px] font-medium text-fg-secondary">Start from a common KPI</p>
          <p className="mt-0.5 text-[12px] text-fg-muted">This fills in the fields. You set the thresholds.</p>
          <div className="mt-2.5 flex flex-wrap gap-2">
            {KPI_TEMPLATES.map((tpl) => {
              const active = createForm.metric === tpl.metric && createForm.name === tpl.name;
              return (
                <button
                  key={tpl.label}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setCreateForm((f) => ({
                      ...f,
                      name: tpl.name,
                      metric: tpl.metric,
                      unit: tpl.unit,
                      description: METRIC_META[tpl.metric].description,
                    }))
                  }
                  className={clsx(
                    'rounded-full border px-3 py-1 text-[12.5px] transition-colors',
                    active
                      ? 'border-ink bg-ink font-medium text-ink-fg'
                      : 'border-line-strong bg-surface-2 text-fg-secondary hover:bg-surface-3 hover:text-fg',
                  )}
                >
                  {tpl.label}
                </button>
              );
            })}
          </div>
        </div>
        {allProjects && projects.length > 1 && (
          <Select
            label="Project"
            className="mb-4"
            value={createProjectId}
            onChange={(e) => setCreateProjectId(e.target.value)}
            options={projects.map((p) => ({ value: p.id, label: p.name }))}
          />
        )}
        <KpiForm form={createForm} onChange={setCreateForm} mode="create" />
      </Modal>

      <Modal
        isOpen={editKpi !== null}
        onClose={() => setEditKpi(null)}
        title="Edit KPI"
        size="lg"
        footer={
          <>
            <Button onClick={() => setEditKpi(null)}>Cancel</Button>
            <Button variant="primary" onClick={handleEdit} disabled={editing || !editForm.name.trim()}>
              {editing ? 'Saving…' : 'Save changes'}
            </Button>
          </>
        }
      >
        <KpiForm form={editForm} onChange={setEditForm} mode="edit" />
      </Modal>
    </Page>
  );
}
