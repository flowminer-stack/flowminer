import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Calculator, Check, Loader2, RefreshCw } from 'lucide-react';
import { initiatives as initiativesApi, eventLogs as eventLogsApi } from '@/api/client';
import { Button, Dialog, Input, Select } from '@/components/ui';
import { useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';
import { apiErrorMessage } from '@/utils/apiError';
import type { ValueCalculator } from '@/types/analytics';
import { logOptionLabel } from '@/utils/logLabel';
import {
  METRICS,
  formatMetricValue,
  inputUnit,
  metricDef,
  metricName,
  storedUnit,
  type InitiativeScope,
} from './initiativeMetrics';

/** What an analysis page knows when it offers "Track as initiative". */
export interface InitiativePrefill {
  name?: string;
  description?: string;
  metric?: string;
  /** In the metric's stored unit: seconds for durations, 0-1 for fitness. */
  baseline_value?: number;
  target_value?: number;
  event_log_id?: string;
  unit?: string;
  /** The metric's subject: { activity } or { attribute, value }, plus conformance settings. */
  scope?: Record<string, unknown>;
}

export interface CreatedInitiative {
  id: string;
  name: string;
  project_id: string;
}

interface LogOption {
  id: string;
  name: string;
  total_cases?: number;
  created_at?: string;
}

// Fields that say which step, group or model the metric is about.
const SUBJECT_KEYS = ['activity', 'attribute', 'value', 'conformance_model', 'conformance_method'] as const;

function subjectReady(metric: string, scope: InitiativeScope): boolean {
  const subject = metricDef(metric)?.subject;
  const has = (k: string) => typeof scope?.[k] === 'string' && (scope[k] as string).trim() !== '';
  if (subject === 'activity') return has('activity');
  if (subject === 'segment') return has('attribute') && has('value');
  return true;
}

function toNumber(text: string): number | null {
  if (text.trim() === '') return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
}

/**
 * Create an initiative. Analysis pages open it in place with a prefill, so
 * the user stays where they were; after saving it says what was saved and
 * links to the new initiative. On the Initiatives page it closes on save.
 *
 * When a log is linked the baseline is measured from the whole log, the
 * same way "Measure again" measures it later, so the first measurement
 * never shows a fake regression (P1-1).
 */
export function InitiativeDialog({
  open,
  onClose,
  projectId,
  prefill,
  onCreated,
  stayInPlace = true,
}: {
  open: boolean;
  onClose: () => void;
  projectId: string;
  prefill?: InitiativePrefill | null;
  onCreated?: (init: CreatedInitiative) => void;
  /** Show a "saved" step with a link instead of closing at once. */
  stayInPlace?: boolean;
}) {
  const navigate = useNavigate();
  const lock = useWriteLock();
  const addNotification = useUIStore((s) => s.addNotification);

  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [metric, setMetric] = useState('avg_case_duration');
  const [scope, setScope] = useState<Record<string, unknown>>({});
  const [logId, setLogId] = useState('');
  const [baseline, setBaseline] = useState('');
  const [target, setTarget] = useState('');
  const [valuePerUnit, setValuePerUnit] = useState('');
  const [logs, setLogs] = useState<LogOption[]>([]);
  const [calculators, setCalculators] = useState<ValueCalculator[]>([]);
  const [calc, setCalc] = useState<ValueCalculator | null>(null);
  const [calcInputs, setCalcInputs] = useState<Record<string, number>>({});
  const [measuring, setMeasuring] = useState(false);
  const [measureNote, setMeasureNote] = useState<ReactNode>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [created, setCreated] = useState<CreatedInitiative | null>(null);
  const measureSeq = useRef(0);
  const autoMeasure = useRef(false);

  const unit = inputUnit(metric);
  const def = metricDef(metric);

  // Each open starts from the prefill.
  useEffect(() => {
    if (!open) return;
    const m = metricDef(prefill?.metric ?? '')?.value ?? 'avg_case_duration';
    const u = inputUnit(m);
    setName(prefill?.name ?? '');
    setDescription(prefill?.description ?? '');
    setMetric(m);
    setScope({ ...(prefill?.scope ?? {}) });
    setLogId(prefill?.event_log_id ?? '');
    setBaseline(prefill?.baseline_value != null ? String(u.toInput(prefill.baseline_value)) : '');
    setTarget(prefill?.target_value != null ? String(u.toInput(prefill.target_value)) : '');
    setValuePerUnit('');
    setCalc(null);
    setCalcInputs({});
    setMeasureNote(null);
    setNameError(null);
    setSaveError(null);
    setCreated(null);
    autoMeasure.current = !!(prefill?.event_log_id && prefill.metric);
  }, [open, prefill]);

  useEffect(() => {
    if (!open || !projectId) return;
    eventLogsApi
      .list(projectId)
      .then((list: LogOption[]) => setLogs(list))
      .catch(() => setLogs([]));
    initiativesApi
      .listValueCalculators()
      .then((res) => setCalculators(res.calculators))
      .catch(() => setCalculators([]));
  }, [open, projectId]);

  // Measure the baseline from the linked log. The prefill's numbers came
  // from the page, which may be filtered; the initiative is measured on the
  // whole log, so the baseline has to be too. The target keeps its ratio to
  // the baseline.
  const measureBaseline = useCallback(
    async (opts: { fromPrefill: boolean }) => {
      if (!logId || !subjectReady(metric, scope)) return;
      const seq = ++measureSeq.current;
      setMeasuring(true);
      setMeasureNote(null);
      try {
        const subject: Record<string, unknown> = {};
        for (const k of SUBJECT_KEYS) if (scope[k] != null) subject[k] = scope[k];
        const r = await initiativesApi.measurePreview({ event_log_id: logId, metric, scope: subject });
        if (seq !== measureSeq.current) return;
        const measured = r.value as number;
        const u = inputUnit(metric);
        const pageBaseline = opts.fromPrefill ? prefill?.baseline_value : toNumber(baseline) != null ? u.fromInput(toNumber(baseline)!) : undefined;
        const pageTarget = opts.fromPrefill ? prefill?.target_value : toNumber(target) != null ? u.fromInput(toNumber(target)!) : undefined;
        setBaseline(String(u.toInput(measured)));
        if (pageBaseline != null && pageTarget != null && pageBaseline !== 0) {
          setTarget(String(u.toInput(Math.max(0, measured * (pageTarget / pageBaseline)))));
        } else if (pageTarget == null) {
          setTarget(String(u.toInput(measured)));
        }
        const differs = pageBaseline != null && Math.abs(measured - pageBaseline) > Math.max(1e-9, Math.abs(pageBaseline) * 0.01);
        setMeasureNote(
          differs
            ? `Measured on the whole log: ${formatMetricValue(metric, null, measured)}. The page showed ${formatMetricValue(metric, null, pageBaseline)}, probably with filters on. The target keeps the same ratio.`
            : `Measured on the whole log: ${formatMetricValue(metric, null, measured)}. "Measure again" reads it the same way.`,
        );
      } catch (e) {
        if (seq !== measureSeq.current) return;
        setMeasureNote(<span className="text-danger">{apiErrorMessage(e, 'The baseline could not be measured from the log.')}</span>);
      } finally {
        if (seq === measureSeq.current) setMeasuring(false);
      }
    },
    // baseline and target are read at call time on purpose.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [logId, metric, scope, prefill],
  );

  // A prefill with a log measures once on open, after the form state has
  // taken the prefill (the flag is set by the reset effect above).
  useEffect(() => {
    if (!open || !autoMeasure.current || lock) return;
    if (logId !== (prefill?.event_log_id ?? '')) return;
    autoMeasure.current = false;
    void measureBaseline({ fromPrefill: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, logId, metric, scope, measureBaseline]);

  const changeMetric = (next: string) => {
    const from = inputUnit(metric);
    const to = inputUnit(next);
    const b = toNumber(baseline);
    const t = toNumber(target);
    // Same kind of value: keep the numbers. Otherwise clear them.
    if (metricDef(next)?.kind === def?.kind) {
      if (b != null) setBaseline(String(to.toInput(from.fromInput(b))));
      if (t != null) setTarget(String(to.toInput(from.fromInput(t))));
    } else {
      setBaseline('');
      setTarget('');
    }
    setMetric(next);
    setMeasureNote(null);
  };

  const handleCalc = (id: string) => {
    const c = calculators.find((x) => x.id === id) ?? null;
    setCalc(c);
    if (c) {
      const d: Record<string, number> = {};
      c.inputs.forEach((inp) => {
        d[inp.key] = inp.default;
      });
      setCalcInputs(d);
      if (c.inputs.length > 0) setValuePerUnit(String(c.inputs[0].default));
    } else {
      setCalcInputs({});
    }
  };

  const b = toNumber(baseline);
  const t = toNumber(target);
  const subjectMissing = !subjectReady(metric, scope);
  const canSave = !saving && b != null && t != null && !subjectMissing;

  const save = async () => {
    if (lock) return;
    if (!name.trim()) {
      setNameError('Give it a name');
      return;
    }
    if (!canSave || b == null || t == null) return;
    setSaving(true);
    setSaveError(null);
    try {
      const out: Record<string, unknown> = {};
      for (const k of SUBJECT_KEYS) if (scope[k] != null && scope[k] !== '') out[k] = scope[k];
      if (calc) {
        out.calculator_id = calc.id;
        out.calculator_inputs = calcInputs;
      }
      const vpu = toNumber(valuePerUnit);
      // The form asks per hour or per point; savings use the stored unit.
      const perStored = vpu == null ? null : def?.kind === 'duration' ? vpu / 3600 : def?.kind === 'ratio' ? vpu * 100 : vpu;
      const res = await initiativesApi.create({
        project_id: projectId,
        event_log_id: logId || null,
        name: name.trim(),
        description: description || undefined,
        metric,
        unit: storedUnit(metric),
        baseline_value: unit.fromInput(b),
        target_value: unit.fromInput(t),
        value_per_unit_improvement: perStored || null,
        scope: Object.keys(out).length > 0 ? out : null,
      });
      const init = { id: res.id as string, name: res.name as string, project_id: projectId };
      onCreated?.(init);
      if (stayInPlace) {
        setCreated(init);
      } else {
        addNotification({ type: 'success', title: 'Initiative created' });
        onClose();
      }
    } catch (e) {
      setSaveError(apiErrorMessage(e, "Couldn't create the initiative."));
    } finally {
      setSaving(false);
    }
  };

  const logOptions = useMemo(() => logs.map((l) => ({ value: l.id, label: logOptionLabel(l, logs) })), [logs]);
  const linkedLog = logs.find((l) => l.id === logId);
  const fmtTyped = (typed: number | null) => (typed == null ? null : formatMetricValue(metric, null, unit.fromInput(typed)));

  if (created) {
    return (
      <Dialog
        open={open}
        onClose={onClose}
        title="Initiative saved"
        footer={
          <>
            <Button onClick={onClose}>Stay here</Button>
            <Button
              variant="primary"
              icon={<ArrowRight size={14} />}
              onClick={() => {
                onClose();
                navigate(`/initiatives/${created.project_id}?initiative=${encodeURIComponent(created.id)}`);
              }}
            >
              Open the initiative
            </Button>
          </>
        }
      >
        <div className="flex items-start gap-3">
          <span aria-hidden className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-success/10 text-success">
            <Check size={16} />
          </span>
          <div className="flex flex-col gap-1.5 text-[14px] leading-normal text-fg-secondary">
            <p className="m-0 font-medium text-fg">{created.name}</p>
            <p className="m-0">
              {metricName(metric, scope)}, from {fmtTyped(b)} to {fmtTyped(t)}.
            </p>
            <p className="m-0 text-[13px] text-fg-muted">
              {linkedLog
                ? `Press "Measure again" on the initiative to read the latest value from ${linkedLog.name}.`
                : 'No log is linked, so you update the value by hand.'}
            </p>
          </div>
        </div>
      </Dialog>
    );
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="New initiative"
      description="A change you are making, with a baseline, a target and what each unit of improvement is worth."
      disableBackdropClose
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" lockReason={lock} disabled={!canSave} onClick={() => void save()}>
            {saving ? 'Creating…' : 'Create initiative'}
          </Button>
        </>
      }
    >
      <form
        className="flex flex-col gap-3.5"
        noValidate
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <Input
          label="Name"
          value={name}
          error={nameError}
          placeholder="Cut approval wait time"
          maxLength={120}
          onChange={(e) => {
            setName(e.target.value);
            if (e.target.value.trim()) setNameError(null);
          }}
        />
        <Input label="Description" value={description} placeholder="What are you changing?" maxLength={500} onChange={(e) => setDescription(e.target.value)} />
        <Select
          label="Metric"
          value={metric}
          options={METRICS.map((m) => ({ value: m.value, label: m.label }))}
          onChange={(e) => changeMetric(e.target.value)}
        />
        {def?.subject === 'activity' && (
          <Input
            label="Step"
            help="The activity name as it appears in the log."
            value={typeof scope.activity === 'string' ? scope.activity : ''}
            error={subjectMissing ? 'Name the step to measure' : undefined}
            onChange={(e) => setScope((s) => ({ ...s, activity: e.target.value }))}
          />
        )}
        {def?.subject === 'segment' && (
          <div className="grid grid-cols-2 gap-3">
            <Input
              label="Column"
              value={typeof scope.attribute === 'string' ? scope.attribute : ''}
              onChange={(e) => setScope((s) => ({ ...s, attribute: e.target.value }))}
            />
            <Input
              label="Value"
              value={typeof scope.value === 'string' ? scope.value : ''}
              onChange={(e) => setScope((s) => ({ ...s, value: e.target.value }))}
            />
          </div>
        )}
        <Select
          label="Linked event log"
          help="FlowMiner measures the metric again from this log."
          placeholder="None, I'll update it by hand"
          value={logId}
          options={logOptions}
          onChange={(e) => {
            setLogId(e.target.value);
            setMeasureNote(null);
          }}
        />
        <div className="grid grid-cols-2 gap-3">
          <Input
            label={`Baseline (${unit.label})`}
            type="number"
            step="any"
            controlClassName="font-mono"
            value={baseline}
            help={fmtTyped(b) ?? undefined}
            onChange={(e) => setBaseline(e.target.value)}
          />
          <Input
            label={`Target (${unit.label})`}
            type="number"
            step="any"
            controlClassName="font-mono"
            value={target}
            help={fmtTyped(t) ?? undefined}
            onChange={(e) => setTarget(e.target.value)}
          />
        </div>
        {logId && !subjectMissing && (
          <div className="-mt-1 flex flex-wrap items-start gap-2 text-[12.5px] leading-normal text-fg-muted">
            <Button
              size="sm"
              variant="ghost"
              lockReason={lock}
              disabled={measuring}
              icon={measuring ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />}
              onClick={() => void measureBaseline({ fromPrefill: false })}
            >
              {measuring ? 'Measuring' : 'Measure the baseline from the log'}
            </Button>
            {measureNote && <span className="min-w-0 flex-1 basis-[220px] pt-1">{measureNote}</span>}
          </div>
        )}

        <div className="rounded-[10px] bg-surface-1 p-3.5">
          <div className="mb-2 flex items-center gap-1.5">
            <Calculator size={13} className="text-fg-muted" aria-hidden />
            <span className="text-[12px] font-semibold text-fg">Value calculator</span>
            <span className="text-[12px] text-fg-muted">(optional)</span>
          </div>
          <Select
            label="Start from a savings formula"
            value={calc?.id ?? ''}
            onChange={(e) => handleCalc(e.target.value)}
            placeholder="None, I'll enter the value below"
            options={calculators.map((c) => ({ value: c.id, label: `${c.category}: ${c.name}` }))}
          />
          {calc && (
            <div className="mt-2.5 space-y-2">
              <p className="text-[12px] text-fg-muted">{calc.description}</p>
              <div className="grid grid-cols-2 gap-2">
                {calc.inputs.map((inp) => (
                  <Input
                    key={inp.key}
                    label={`${inp.label} (${inp.unit})`}
                    type="number"
                    step="any"
                    controlClassName="font-mono"
                    value={calcInputs[inp.key] ?? inp.default}
                    onChange={(e) => setCalcInputs((prev) => ({ ...prev, [inp.key]: Number(e.target.value) }))}
                  />
                ))}
              </div>
              <p className="rounded-md bg-tint px-2 py-1 font-mono text-[11.5px] text-fg-secondary">{calc.formula}</p>
            </div>
          )}
        </div>

        <Input
          label={`Value of one ${def?.kind === 'duration' ? 'hour' : def?.kind === 'percent' || def?.kind === 'ratio' ? 'percentage point' : 'unit'} of improvement, in $`}
          help="Savings are the improvement times this value."
          type="number"
          step="any"
          controlClassName="font-mono"
          value={valuePerUnit}
          onChange={(e) => setValuePerUnit(e.target.value)}
        />
        {saveError && (
          <p className="m-0 text-[13px] text-danger" role="alert">
            {saveError}
          </p>
        )}
        {/* Enter in a field submits. */}
        <button type="submit" hidden aria-hidden tabIndex={-1} />
      </form>
    </Dialog>
  );
}

/**
 * "Track as initiative" for an analysis page: `track(prefill)` opens the
 * create dialog in place, and `dialog` is the element to render.
 */
export function useTrackInitiative(projectId: string | null | undefined) {
  const [prefill, setPrefill] = useState<InitiativePrefill | null>(null);
  const [open, setOpen] = useState(false);
  const track = useCallback((p: InitiativePrefill) => {
    setPrefill(p);
    setOpen(true);
  }, []);
  const dialog = projectId ? (
    <InitiativeDialog open={open} onClose={() => setOpen(false)} projectId={projectId} prefill={prefill} />
  ) : null;
  return { track, dialog };
}
