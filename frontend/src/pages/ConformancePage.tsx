import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { useTrackInitiative } from '@/components/Value/InitiativeDialog';
import { useParams } from 'react-router-dom';
import { AlertTriangle, Download, Target } from 'lucide-react';
import clsx from 'clsx';
import type { ColumnDef } from '@tanstack/react-table';
import ComplianceMatrix from '@/components/Conformance/ComplianceMatrix';
import SideBySideConformance from '@/components/Conformance/SideBySideConformance';
import StochasticConformancePanel from '@/components/Conformance/StochasticConformancePanel';
import ConformanceDeviationHeatmap from '@/components/Conformance/ConformanceDeviationHeatmap';
import { useAlignmentJob, type ConformanceView } from '@/components/Conformance/AlignmentPanel';
import ReferenceModelPanel, { ReferenceModelDropZone } from '@/components/Conformance/ReferenceModelPanel';
import { useLogHeaderActions } from '@/components/Layout/LogFrame';
import LogExportShare from '@/components/Filters/LogExportShare';
import { Button, ButtonLink, Card, CardHeader, Pill, SegmentedControl } from '@/components/ui';
import { Callout, calloutButtonClass } from '@/components/patterns';
import { useActiveProcessFilter } from '@/store/filterStore';
import ExplainButton from '@/components/AI/ExplainButton';
import DataTable from '@/components/common/DataTable';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import HintTooltip from '@/components/common/Tooltip';
import { mining as miningApi } from '@/api/client';
import { useMiningStore, useUIStore } from '@/store';
import { useEventLogData } from '@/hooks/useProcessMining';
import type { ConformanceModelChoice, ConformanceResponse, Deviation, ReferenceModelInfo } from '@/types';
import { useWriteLock } from '@/store/authStore';
import { plural } from '@/utils/format';

// ─── What to check against ──────────────────────────────────────────────────

type CheckOption = 'designed' | 'rules' | 'disc';

function OptionCards({
  value,
  onChange,
  stored,
}: {
  value: CheckOption;
  onChange: (v: CheckOption) => void;
  stored: boolean;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const options: { id: CheckOption; title: string; tag: string; good?: boolean; text: string }[] = [
    {
      id: 'designed',
      title: 'Your designed process',
      tag: stored ? 'Current' : 'Recommended',
      good: true,
      text: stored
        ? 'Cases are checked against the BPMN or PNML model you uploaded. This is the real compliance check.'
        : 'Upload the BPMN or PNML model you expect cases to follow. This is the real compliance check.',
    },
    {
      id: 'rules',
      title: 'Rules, no model needed',
      tag: '5 rule types',
      text: 'SLA and timing rules, must-happen and order rules, or rules found automatically.',
    },
    {
      id: 'disc',
      title: 'Model mined from this log',
      tag: stored ? 'Quick check' : 'Current',
      text: 'A quick sanity check of how well a discovered model explains your cases.',
    },
  ];

  // Arrow keys move between the options, as in any radio group.
  const onKey = (e: KeyboardEvent<HTMLButtonElement>, i: number) => {
    const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = (i + step + options.length) % options.length;
    onChange(options[next].id);
    refs.current[next]?.focus();
  };

  return (
    <section aria-labelledby="cmp-h" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="cmp-h" className="m-0 text-[18px] font-semibold tracking-[-0.01em] text-fg">
          What should cases follow?
        </h2>
        <span className="text-[13px] text-fg-secondary">Pick what to check every case against.</span>
      </div>
      <div role="radiogroup" aria-label="Check against" className="grid grid-cols-[repeat(auto-fit,minmax(260px,1fr))] gap-3">
        {options.map((o, i) => {
          const on = o.id === value;
          return (
            <button
              key={o.id}
              ref={(el) => (refs.current[i] = el)}
              type="button"
              role="radio"
              aria-checked={on}
              tabIndex={on ? 0 : -1}
              onClick={() => onChange(o.id)}
              onKeyDown={(e) => onKey(e, i)}
              className={clsx(
                'flex flex-col gap-1.5 rounded-xl border bg-surface-2 p-4 text-left text-fg transition-colors',
                on ? 'border-ink shadow-[0_0_0_1px_rgb(var(--c-ink))]' : 'border-line hover:border-line-strong',
              )}
            >
              <span className="flex w-full items-center justify-between gap-2">
                <span className="text-[15px] font-semibold">{o.title}</span>
                <Pill tone={o.good ? 'success' : 'neutral'} className="!text-[11px]">
                  {o.tag}
                </Pill>
              </span>
              <span className="text-[13px] leading-normal text-fg-secondary">{o.text}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

// ─── Results ────────────────────────────────────────────────────────────────

function fmtPct(v: number): string {
  return v >= 0.9995 ? '100%' : `${(v * 100).toFixed(1)}%`;
}

function fitnessText(v: number): string {
  if (v >= 0.995) return 'Every case can be replayed on the model.';
  if (v >= 0.9) return 'Almost every case can be replayed on the model.';
  if (v >= 0.5) return 'Many cases need steps the model does not allow.';
  return 'Most cases do not run the way the model says.';
}

function precisionText(v: number | null): string {
  if (v == null) return 'Not measured by this method.';
  if (v < 0.5) return 'The model allows far more paths than cases actually take.';
  if (v < 0.8) return 'The model allows some paths cases never take.';
  return 'The model allows little beyond what cases actually do.';
}

function generalizationText(v: number | null): string {
  if (v == null) return 'Not measured by this method.';
  if (v >= 0.8) return 'New cases would likely fit too.';
  if (v >= 0.5) return 'Some new cases may not fit.';
  return 'The model is tailored to these cases and may not fit new ones.';
}

function MetricCell({
  label,
  value,
  text,
  poor,
  hint,
}: {
  label: string;
  value: ReactNode;
  text: string;
  poor?: boolean;
  hint?: string;
}) {
  return (
    <div
      className={clsx(
        'flex flex-col gap-1.5 border-line-divider p-[18px] [&:not(:last-child)]:border-r max-[520px]:[&:not(:last-child)]:border-b max-[520px]:[&:not(:last-child)]:border-r-0',
        poor && 'bg-accent-soft',
      )}
    >
      <span className="text-[12px] text-fg-muted">
        {hint ? <HintTooltip text={hint}>{label}</HintTooltip> : label}
      </span>
      <span
        className={clsx(
          'text-[28px] font-semibold tabular-nums tracking-[-0.02em]',
          poor ? 'text-accent-strong' : 'text-fg',
        )}
      >
        {value}
      </span>
      <span className="text-[12px] leading-[1.45] text-fg-secondary">{text}</span>
    </div>
  );
}

function ResultsCard({
  title,
  result,
  loading,
  error,
  onRetry,
  method,
}: {
  title: ReactNode;
  result: ConformanceResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  method: ReactNode;
}) {
  const deviating = result ? result.total_cases - result.conformant_cases : 0;
  const share = result && result.total_cases > 0 ? result.conformant_cases / result.total_cases : 1;
  return (
    <section aria-label="Results" className="overflow-hidden rounded-xl border border-line bg-surface-2">
      <div className="flex flex-col gap-1 border-b border-line-divider px-[18px] py-3.5">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
          <h2 className="m-0 text-[15px] font-semibold text-fg">{title}</h2>
          <div className="ml-auto">{method}</div>
        </div>
      </div>
      {loading ? (
        <div role="status" className="flex flex-col items-center gap-3 py-14 text-center">
          <LoadingSpinner size="md" />
          <p className="text-[13px] text-fg-secondary">Checking every case against the model</p>
          <p className="max-w-sm text-[12px] text-fg-muted">Large logs can take a minute. The rest of the page stays usable.</p>
        </div>
      ) : error ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 px-[18px] py-6">
          <p className="flex-[1_1_300px] text-[13px] text-fg-secondary">{error}</p>
          <Button size="sm" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : result ? (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))]">
          <MetricCell
            label="Fitness"
            value={fmtPct(result.fitness)}
            text={fitnessText(result.fitness)}
            poor={result.fitness < 0.5}
            hint="How well the cases fit the model. 100% means every case can be replayed on it exactly."
          />
          <MetricCell
            label="Precision"
            value={result.precision == null ? 'n/a' : fmtPct(result.precision)}
            text={precisionText(result.precision)}
            poor={result.precision != null && result.precision < 0.5}
            hint="Escaping edges (ETC). The share of the model's options that cases actually use. A model that allows anything has fitness 100% and precision near 0."
          />
          <MetricCell
            label="Generalization"
            value={result.generalization == null ? 'n/a' : fmtPct(result.generalization)}
            text={generalizationText(result.generalization)}
            poor={result.generalization != null && result.generalization < 0.5}
          />
          <MetricCell
            label="Conformant cases"
            value={
              <>
                {result.conformant_cases.toLocaleString()}
                <span className="text-[14px] font-normal text-fg-muted"> of {result.total_cases.toLocaleString()}</span>
              </>
            }
            text={
              deviating === 0
                ? 'No deviations found.'
                : `${deviating.toLocaleString()} ${deviating === 1 ? 'case deviates' : 'cases deviate'} from the model.`
            }
            poor={share < 0.5}
          />
        </div>
      ) : (
        <p className="px-[18px] py-6 text-[13px] text-fg-secondary">No conformance result for this log yet.</p>
      )}
    </section>
  );
}

function MeterRow({ label, share, value, tone }: { label: string; share: number; value: string; tone: 'ink' | 'muted' }) {
  return (
    <div className="flex items-center gap-2.5 text-[13px]">
      <span className="w-[120px] shrink-0 text-fg-secondary">{label}</span>
      <span aria-hidden className="h-2 flex-1 overflow-hidden rounded-[3px] bg-tint">
        <span
          className={clsx('block h-2', tone === 'ink' ? 'bg-ink' : 'bg-fg-faint')}
          style={{ width: `${Math.max(0, Math.min(1, share)) * 100}%` }}
        />
      </span>
      <span className="min-w-[92px] shrink-0 whitespace-nowrap text-right font-mono">{value}</span>
    </div>
  );
}

const deviationColumns: ColumnDef<Deviation, unknown>[] = [
  {
    accessorKey: 'case_id',
    header: 'Case',
    cell: ({ getValue }) => <span className="font-mono text-[13px]">{getValue<string>()}</span>,
  },
  {
    accessorKey: 'deviation_type',
    header: 'Type',
    cell: ({ getValue, row }) => {
      const type = getValue<string>();
      const unexpected = type === 'unexpected' || type === 'unexpected_activity';
      const missing = type === 'missing' || type === 'missing_activity';
      const hint = missing
        ? 'A step the model expects was skipped'
        : unexpected
          ? "A step happened that the model doesn't expect"
          : null;
      const pill = (
        <Pill shape="tag" tone={unexpected ? 'accent' : missing ? 'warning' : 'neutral'}>
          {row.original.deviation_label ?? type}
        </Pill>
      );
      return hint ? <HintTooltip text={hint}>{pill}</HintTooltip> : pill;
    },
  },
  { accessorKey: 'activity', header: 'Activity', cell: ({ getValue }) => getValue<string>() ?? '-' },
  { accessorKey: 'expected', header: 'Expected', cell: ({ getValue }) => getValue<string>() ?? '-' },
  { accessorKey: 'actual', header: 'Actual', cell: ({ getValue }) => getValue<string>() ?? '-' },
  {
    id: 'explain',
    header: '',
    cell: ({ row }) => (
      <ExplainButton
        kind="conformance"
        context={{
          case_id: row.original.case_id,
          deviation_type: row.original.deviation_type,
          activity: row.original.activity ?? '',
          expected: row.original.expected ?? null,
          actual: row.original.actual ?? null,
        }}
        size="xs"
      />
    ),
  },
];

/** A card that mounts a heavy panel only when asked to. */
function OnDemand({ id, title, subtitle, label, children }: { id: string; title: string; subtitle: string; label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Card aria-labelledby={id}>
      <CardHeader
        id={id}
        title={title}
        subtitle={subtitle}
        divider={open}
        action={
          <Button size="sm" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            {open ? 'Hide' : label}
          </Button>
        }
      />
      {open && <div className="p-4">{children}</div>}
    </Card>
  );
}

// ─── Rules ──────────────────────────────────────────────────────────────────

function RuleChecks({ eventLogId, hasResource }: { eventLogId: string; hasResource: boolean }) {
  const rules: { name: string; text: string; id: string; needsResource?: boolean }[] = [
    { name: 'SLA and timing', text: 'Time limits between steps, for example a release within 7 days of registration.', id: 'timed-compliance' },
    { name: 'Order and must-happen', text: 'A step that must happen, or must come before another, in every case.', id: 'ltl-check' },
    { name: 'Discover rules automatically', text: 'Find the rules your cases already follow (DECLARE).', id: 'declare' },
    { name: 'Always / never ordering', text: 'Spot pairs of steps that always or never happen together (log skeleton).', id: 'log-skeleton' },
    { name: 'Separation of duties', text: 'The same person must not do both of two steps (four-eyes).', id: 'four-eyes', needsResource: true },
  ];
  return (
    <section aria-label="Rule checks" className="rounded-xl border border-line bg-surface-2 p-2">
      {rules.map((r) => {
        const locked = !!r.needsResource && !hasResource;
        return (
          <div key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-2.5 rounded-lg px-3 py-3.5 hover:bg-row-hover">
            <span className="flex flex-[1_1_360px] flex-col gap-[3px]">
              <span className="text-[14px] font-medium text-fg">{r.name}</span>
              <span className="text-[13px] text-fg-secondary">{r.text}</span>
            </span>
            {locked && <span className="text-[12px] text-fg-muted">Needs a resource column</span>}
            {locked ? (
              <Button size="sm" disabled aria-disabled="true">
                Unavailable
              </Button>
            ) : (
              <ButtonLink size="sm" to={`/process/${eventLogId}?tab=analysis&analysis=${r.id}`}>
                Set up
              </ButtonLink>
            )}
          </div>
        );
      })}
    </section>
  );
}

// ─── Page ───────────────────────────────────────────────────────────────────

export default function ConformancePage() {
  const writeLock = useWriteLock();
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const addNotification = useUIStore((s) => s.addNotification);
  const { eventLog } = useEventLogData(eventLogId);
  const { track, dialog: trackDialog } = useTrackInitiative(eventLog?.project_id);
  const filters = useActiveProcessFilter(eventLogId);

  const [refInfo, setRefInfo] = useState<ReferenceModelInfo | null>(null);
  const [refLoading, setRefLoading] = useState(true);
  const [modelVersion, setModelVersion] = useState(0);
  // Null until the user picks: the default follows whether a model is stored.
  const [picked, setPicked] = useState<CheckOption | null>(null);
  const [view, setView] = useState<ConformanceView>('token_replay');
  const [exportingPdf, setExportingPdf] = useState(false);
  const [showSideBySide, setShowSideBySide] = useState(false);
  const sideBySideRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    setRefLoading(true);
    miningApi
      .getReferenceModel(eventLogId)
      .then((info) => !cancelled && setRefInfo(info))
      .catch(() => !cancelled && setRefInfo(null))
      .finally(() => !cancelled && setRefLoading(false));
    return () => {
      cancelled = true;
    };
  }, [eventLogId]);

  const stored = !!refInfo?.stored;
  const option: CheckOption = picked ?? (stored ? 'designed' : 'disc');
  const modelChoice: ConformanceModelChoice = option === 'designed' && stored ? 'auto' : 'discovered';
  // Results show for the mined model, and for the designed process once one is stored.
  const showsResults = !refLoading && (option === 'disc' || (option === 'designed' && stored));
  const scope = useMemo(() => ({ model: modelChoice, filters }), [modelChoice, filters]);

  const { conformance: tokenReplay, conformanceLoading, error, fetchConformance } = useMiningStore();

  useEffect(() => {
    if (!eventLogId || !showsResults) return;
    if (modelVersion > 0) useMiningStore.setState({ conformance: null });
    fetchConformance(eventLogId, filters, modelChoice);
    setView('token_replay');
  }, [eventLogId, fetchConformance, filters, modelChoice, modelVersion, showsResults]);

  const pageResult = showsResults && !conformanceLoading ? tokenReplay : null;
  const alignment = useAlignmentJob({
    eventLogId: eventLogId ?? '',
    scope,
    pageResult,
    tokenReplayShown: view === 'token_replay',
  });
  const showingAlignment = view === 'alignment' && alignment.result !== null;
  const conformance = showingAlignment ? alignment.result : pageResult;

  const onModelChanged = (info: ReferenceModelInfo) => {
    setRefInfo(info);
    setPicked(info.stored ? 'designed' : 'disc');
    // The stored model changed: results for the old model are stale.
    setModelVersion((v) => v + 1);
  };

  const exportPdf = async () => {
    if (!eventLogId) return;
    setExportingPdf(true);
    try {
      // The PDF reports the same result as the one on screen.
      await miningApi.downloadConformancePdf(eventLogId, showingAlignment ? 'alignment' : 'auto', scope);
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'PDF export failed',
        message: err instanceof Error ? err.message : 'Unknown error',
      });
    } finally {
      setExportingPdf(false);
    }
  };

  const trackAsInitiative = () => {
    if (!eventLog?.project_id || !conformance) return;
    // Measure again checks against the same model with the same method.
    const method = conformance.method === 'alignment' || conformance.method === 'footprints' ? conformance.method : 'token_replay';
    track({
      name: `Improve conformance of ${eventLog.name ?? 'this process'}`,
      description: `Current fitness is ${(conformance.fitness * 100).toFixed(1)}%. ${conformance.total_cases - conformance.conformant_cases} of ${plural(conformance.total_cases, 'case')} deviate from the model.`,
      metric: 'fitness',
      baseline_value: conformance.fitness,
      target_value: Math.min(1, conformance.fitness + (1 - conformance.fitness) / 2),
      event_log_id: eventLogId,
      scope: {
        conformance_model: conformance.model_source === 'reference_model' ? 'reference' : 'discovered',
        conformance_method: method,
      },
    });
  };

  // Export and Share as on every log tab. The PDF report is one of the
  // downloads; Track as initiative sits on the results card.
  useLogHeaderActions(
    eventLogId ? (
      <LogExportShare
        eventLogId={eventLogId}
        items={
          conformance
            ? [{ label: 'PDF report', icon: Download, onSelect: exportPdf, disabled: exportingPdf, busy: exportingPdf }]
            : []
        }
      />
    ) : null,
    [eventLogId, conformance, exportingPdf, showingAlignment, scope],
  );

  if (!eventLogId) return null;

  const hasResource = !!eventLog?.resource_column;
  const logActivities = eventLog?.total_activities ?? 0;
  const notInModel = refInfo?.log_activities_not_in_model ?? [];

  const methodControl = conformance || alignment.pageAligned ? (
    <SegmentedControl<ConformanceView>
      label="Method"
      variant="muted"
      size="sm"
      value={alignment.pageAligned ? 'alignment' : showingAlignment ? 'alignment' : 'token_replay'}
      onChange={(v) => {
        if (v === 'token_replay') setView('token_replay');
        else if (alignment.result) setView('alignment');
        else if (alignment.canStart) alignment.start();
      }}
      options={[
        {
          value: 'token_replay',
          label: 'Token replay · fast',
          disabled: alignment.pageAligned,
          title: alignment.pageAligned ? 'This log is small enough to align while the page loads' : undefined,
        },
        {
          value: 'alignment',
          label: alignment.busy ? 'Alignment · running' : alignment.starting ? 'Alignment · starting' : 'Alignment · exact',
          disabled: !alignment.pageAligned && !alignment.result && !alignment.canStart,
          title: alignment.result || alignment.pageAligned ? undefined : alignment.canStart ? 'Starts exact alignment in the background' : alignment.status,
        },
      ]}
    />
  ) : null;

  const resultsTitle =
    option === 'designed' ? (
      <>
        How well cases fit <span className="font-mono font-medium">{refInfo?.name ?? 'your process'}</span>
      </>
    ) : (
      'How well cases fit the discovered model'
    );

  return (
    <div className="flex flex-col gap-3.5">
      {trackDialog}
      <OptionCards value={option} onChange={setPicked} stored={stored} />

      {refLoading && (
        <div className="flex justify-center py-10">
          <LoadingSpinner size="md" />
        </div>
      )}

      {!refLoading && option === 'designed' && !stored && (
        <ReferenceModelDropZone
          eventLogId={eventLogId}
          maxUploadBytes={refInfo?.max_upload_bytes}
          onModelChanged={onModelChanged}
        />
      )}

      {!refLoading && option === 'designed' && stored && refInfo && (
        <ReferenceModelPanel eventLogId={eventLogId} info={refInfo} onModelChanged={onModelChanged} />
      )}

      {option === 'rules' && <RuleChecks eventLogId={eventLogId} hasResource={hasResource} />}

      {showsResults && (
        <>
          {option === 'disc' && (
            <Callout
              tone="warning"
              icon={<AlertTriangle size={16} />}
              action={
                <button type="button" className={calloutButtonClass('warning')} onClick={() => setPicked('designed')}>
                  {stored ? 'Use your process' : 'Upload your process'}
                </button>
              }
            >
              This is a sanity check, not compliance. The model was mined from these same cases, so a fitness near 100% is
              expected.
            </Callout>
          )}

          <ResultsCard
            title={resultsTitle}
            result={conformance}
            loading={conformanceLoading}
            error={error}
            onRetry={() => fetchConformance(eventLogId, filters, modelChoice)}
            method={
              <div className="flex flex-wrap items-center gap-2">
                {methodControl}
                {conformance && eventLog?.project_id && (
                  <Button size="sm" icon={<Target size={14} />} onClick={trackAsInitiative} lockReason={writeLock} title="Create an initiative to track conformance">
                    Track as initiative
                  </Button>
                )}
              </div>
            }
          />
          {(alignment.status || conformance?.note) && !conformanceLoading && (
            <p className="-mt-1.5 px-1 text-[12px] leading-relaxed text-fg-muted">
              {alignment.status}
              {conformance?.note && <span className="text-warning"> {conformance.note}</span>}
            </p>
          )}

          <div className="flex flex-wrap gap-3.5">
            <section
              aria-labelledby="mvl-h"
              className="flex flex-[1_1_420px] flex-col gap-2.5 rounded-xl border border-line bg-surface-2 px-[18px] py-4"
            >
              <h2 id="mvl-h" className="m-0 text-[15px] font-semibold text-fg">
                Model vs. log
              </h2>
              {option === 'designed' && refInfo ? (
                <>
                  <MeterRow
                    label="Your model"
                    share={logActivities ? (refInfo.visible_transitions ?? 0) / Math.max(logActivities, refInfo.visible_transitions ?? 0) : 0}
                    value={plural(refInfo.visible_transitions ?? 0, 'activity', 'activities')}
                    tone="ink"
                  />
                  <MeterRow
                    label="This log"
                    share={logActivities / Math.max(logActivities, refInfo.visible_transitions ?? 0, 1)}
                    value={`${plural(logActivities, 'activity', 'activities')}`}
                    tone="muted"
                  />
                  <p className="m-0 text-[13px] leading-normal text-fg-secondary">
                    {notInModel.length === 0
                      ? 'Every activity in the log is in your model.'
                      : `${notInModel.length} ${notInModel.length === 1 ? 'activity occurs' : 'activities occur'} in the log but not in your model. Each run of one counts as a deviation.`}
                  </p>
                </>
              ) : (
                <>
                  <MeterRow label="Mined log" share={1} value={`${plural(logActivities, 'activity', 'activities')}`} tone="muted" />
                  <p className="m-0 text-[13px] leading-normal text-fg-secondary">
                    The check doesn't report how many activities the discovered model kept, so only the log side is
                    shown. Compare the two maps to see what the miner left out.
                  </p>
                </>
              )}
              <Button
                size="sm"
                className="self-start"
                aria-expanded={showSideBySide}
                onClick={() => {
                  setShowSideBySide(true);
                  requestAnimationFrame(() => sideBySideRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
                }}
              >
                Compare side by side
              </Button>
            </section>

            {hasResource ? (
              <div className="min-w-0 flex-[1_1_360px]">
                <ComplianceMatrix eventLogId={eventLogId} />
              </div>
            ) : (
              <section
                aria-labelledby="cbt-h"
                className="flex flex-[1_1_360px] flex-col gap-2.5 rounded-xl border border-line bg-surface-2 px-[18px] py-4"
              >
                <div className="flex items-center gap-2">
                  <h2 id="cbt-h" className="m-0 text-[15px] font-semibold text-fg">
                    Compliance by team
                  </h2>
                  <Pill shape="tag">Locked</Pill>
                </div>
                <p className="m-0 text-[13px] leading-normal text-fg-secondary">
                  See which teams or resources break which rules. This log has no resource column mapped yet.
                </p>
                {eventLog && (
                  <ButtonLink size="sm" className="self-start" to={`/upload/${eventLog.project_id}`}>
                    Map a resource column
                  </ButtonLink>
                )}
              </section>
            )}
          </div>

          {showSideBySide && (
            <div ref={sideBySideRef} className="scroll-mt-4">
              <SideBySideConformance
                eventLogId={eventLogId}
                reference={modelChoice !== 'discovered' && refInfo?.stored ? refInfo : null}
              />
            </div>
          )}

          {conformance && conformance.deviations.length > 0 && (
            <>
              <Card aria-labelledby="dev-h">
                <CardHeader
                  id="dev-h"
                  title="Deviations"
                  subtitle={`${conformance.deviations.length.toLocaleString()} found. Each row is one step a case did differently from the model.`}
                />
                <div className="p-4">
                  <DataTable
                    data={conformance.deviations}
                    columns={deviationColumns}
                    searchable
                    searchPlaceholder="Search deviations"
                    paginated
                    pageSize={10}
                    emptyMessage="No deviations"
                    emptyDescription="All cases conform to the model."
                  />
                </div>
              </Card>
              <ConformanceDeviationHeatmap conformance={conformance} />
            </>
          )}

          <OnDemand
            id="emd-h"
            title="Do paths happen as often as the model expects?"
            subtitle="Compares how often each path happens in the log with how likely the model makes it. Also known as stochastic conformance (earth mover's distance)."
            label="Run"
          >
            <StochasticConformancePanel key={modelVersion} eventLogId={eventLogId} model={modelChoice} filters={filters} />
          </OnDemand>
        </>
      )}
    </div>
  );
}
