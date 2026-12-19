import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams, useNavigate, useLocation, useSearchParams } from 'react-router-dom';
import { Plus, Trash2, RefreshCw, ArrowRight } from 'lucide-react';
import clsx from 'clsx';
import { formatDistanceToNow } from 'date-fns';
import { initiatives as initiativesApi } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { useProjectsStore, useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { Button, Card, Page, PageHeader, Pill, StatBar, StatCard, Table, LockNote, num } from '@/components/ui';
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
import { InitiativeDialog, type InitiativePrefill } from '@/components/Value/InitiativeDialog';
import { formatMetricValue, metricName } from '@/components/Value/initiativeMetrics';
import { apiErrorMessage } from '@/utils/apiError';

interface Initiative {
  id: string;
  name: string;
  description: string | null;
  metric: string;
  /** Readable metric name from the API. */
  metric_label?: string;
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

export type { InitiativePrefill };

// ─── Formatting ──────────────────────────────────────────────────────────────

function parseServerDate(iso: string): Date {
  return new Date(iso.includes('T') ? iso : iso.replace(' ', 'T'));
}

const money = (v: number) =>
  `$${Math.round(v).toLocaleString('en-US')}`;

/** A metric value with its unit: "3d 4h", "12.5%", "82%". */
function formatMetric(init: Pick<Initiative, 'metric' | 'unit'>, v: number | null | undefined): string {
  return formatMetricValue(init.metric, init.unit, v);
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
  // The API's label names the step or group of cases the same way.
  const metricLabel = init.metric_label || metricName(init.metric, init.scope);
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
      <DetailHeader eyebrow={<span className="flex items-center gap-2">{statusPill(init.status)} {metricLabel}</span>} title={init.name}>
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
              label={`${metricLabel} for ${init.name}, ${history.length} measurements from ${fmt(history[0].value)} to ${fmt(history[history.length - 1].value)}, target ${fmt(init.target_value)}`}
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
              lockReason={lock}
              disabled={measuring}
              title="Measure again from the linked log"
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
            lockReason={lock}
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
          <Button variant="primary" size="lg" icon={<Plus size={15} />} lockReason={lock} onClick={onCreate}>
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
  const [searchParams, setSearchParams] = useSearchParams();
  const [selectedId, setSelectedId] = useState<string | null>(searchParams.get('initiative'));
  const [measuringId, setMeasuringId] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [prefill, setPrefill] = useState<InitiativePrefill | null>(null);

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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectId]);

  // ?initiative=<id> (the link after saving one from an analysis page)
  // selects it.
  useEffect(() => {
    const id = searchParams.get('initiative');
    if (id) setSelectedId(id);
  }, [searchParams]);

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

  // Older links navigate here with a prefill in the route state. Analysis
  // pages now open the dialog in place (useTrackInitiative).
  useEffect(() => {
    const p = (location.state as { prefill?: InitiativePrefill } | null)?.prefill;
    if (!p) return;
    setPrefill(p);
    if (!lock) setShowCreate(true);
    navigate(location.pathname + location.search, { replace: true, state: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [location.state]);

  const handleMeasure = async (id: string) => {
    if (lock) return;
    setMeasuringId(id);
    try {
      await initiativesApi.measure(id);
      addNotification({ type: 'success', title: 'Measured again' });
      await load();
    } catch (e) {
      addNotification({ type: 'error', title: "Couldn't measure the initiative", message: apiErrorMessage(e, 'Try again in a moment.') });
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
      if (selectedId === id) {
        setSelectedId(null);
        if (searchParams.get('initiative')) setSearchParams({}, { replace: true });
      }
      await load();
    } catch {
      addNotification({ type: 'error', title: "Couldn't delete the initiative" });
    }
  };

  const openCreate = () => {
    if (lock) return;
    setPrefill(null);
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
            <Button variant="primary" size="lg" icon={<Plus size={15} />} lockReason={lock} onClick={openCreate}>
              New initiative
            </Button>
          )
        }
      />
      <LockNote reason={lock} />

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
                                {i.metric_label || metricName(i.metric, i.scope)}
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

      {projectId && (
        <InitiativeDialog
          open={showCreate}
          onClose={() => setShowCreate(false)}
          projectId={projectId}
          prefill={prefill}
          stayInPlace={false}
          onCreated={(init) => {
            setSelectedId(init.id);
            void load();
          }}
        />
      )}
    </Page>
  );
}
