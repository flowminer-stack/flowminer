import { useCallback, useEffect, useMemo, useState } from 'react';
import { useTrackInitiative } from '@/components/Value/InitiativeDialog';
import { Link } from 'react-router-dom';
import { Download, FileText, SlidersHorizontal } from 'lucide-react';
import { blueprint as blueprintApi, tasks as tasksApi } from '@/api/client';
import type {
  BlueprintFactorKey,
  BlueprintInputs,
  BlueprintItem,
  BlueprintResponse,
} from '@/api/blueprint';
import { isFilteredToZero } from '@/api/mining';
import { useActiveProcessFilter, filterKey } from '@/store/filterStore';
import { useEventLogData } from '@/hooks/useProcessMining';
import { useUIStore } from '@/store';
import ErrorState from '@/components/common/ErrorState';
import { describeApiError } from '@/utils/apiError';
import { csvCell } from '@/utils/csv';
import { triggerDownload } from '@/utils/processMapExport';
import { Button, ButtonLink, EmptyState, Input, LockNote, Pill, Table, num } from '@/components/ui';
import type { PillTone } from '@/components/ui';
import {
  Callout,
  DetailActions,
  DetailFacts,
  DetailHeader,
  DetailInset,
  RankBar,
  RankedListCard,
  RankedListDetail,
  RowSelectButton,
  SummaryStrip,
  calloutButtonClass,
  rankedRowClass,
} from '@/components/patterns';
import { RequestProgress } from './analysisKit';
import { AnalysisHeaderActions } from './analysisHeader';
import { useWriteLock } from '@/store/authStore';
import { plural, pluralWord } from '@/utils/format';

// Blueprint: what to fix or automate first, ranked by what it could save in
// a year. The rates and factors are kept per project in this browser, since
// FlowMiner has no project cost setting to read them from.

interface Props {
  eventLogId: string;
}

const TYPE_LABEL: Record<BlueprintItem['type'], string> = {
  process_fix: 'Process fix',
  automation: 'Automation',
  policy_conformance: 'Policy',
};
const TYPE_TONE: Record<BlueprintItem['type'], PillTone> = {
  process_fix: 'accent',
  automation: 'info',
  policy_conformance: 'warning',
};
const EFFORT_TONE: Record<BlueprintItem['effort'], PillTone> = {
  low: 'success',
  medium: 'neutral',
  high: 'warning',
};
const FACTOR_KEYS: BlueprintFactorKey[] = ['wait_reduction', 'rework_reduction', 'automation_share', 'conformance_reduction'];

interface Stored {
  hourly_cost: string;
  delay_cost_per_day: string;
  minutes_per_run: string;
  currency: string;
  factors: Partial<Record<BlueprintFactorKey, string>>;
}

const EMPTY: Stored = { hourly_cost: '', delay_cost_per_day: '', minutes_per_run: '', currency: '', factors: {} };

function useStoredInputs(projectId: string | undefined) {
  const key = `flowminer-blueprint::${projectId ?? 'none'}`;
  const [value, setValue] = useState<Stored>(EMPTY);
  useEffect(() => {
    try {
      setValue({ ...EMPTY, ...JSON.parse(localStorage.getItem(key) ?? '{}') });
    } catch {
      setValue(EMPTY);
    }
  }, [key]);
  const save = useCallback(
    (next: Stored) => {
      setValue(next);
      if (projectId) localStorage.setItem(key, JSON.stringify(next));
    },
    [key, projectId],
  );
  return [value, save] as const;
}

function toNumber(s: string | undefined): number | null {
  if (s == null || s.trim() === '') return null;
  const n = Number(s);
  return Number.isFinite(n) && n >= 0 ? n : null;
}

/** Why a typed value can't be used, or null when it can (empty is fine). */
function fieldError(s: string | undefined, max?: number): string | null {
  if (s == null || s.trim() === '') return null;
  const n = Number(s);
  if (!Number.isFinite(n) || n < 0) return max != null ? `Enter a number from 0 to ${max}.` : 'Enter a number of 0 or more.';
  if (max != null && n > max) return `Enter a number from 0 to ${max}.`;
  return null;
}

function draftErrors(s: Stored): Record<string, string> {
  const out: Record<string, string> = {};
  for (const k of ['hourly_cost', 'delay_cost_per_day', 'minutes_per_run'] as const) {
    const e = fieldError(s[k]);
    if (e) out[k] = e;
  }
  for (const k of FACTOR_KEYS) {
    const e = fieldError(s.factors[k], 100);
    if (e) out[k] = e;
  }
  return out;
}

function toInputs(s: Stored): BlueprintInputs {
  const factors: BlueprintInputs['factors'] = {};
  for (const k of FACTOR_KEYS) {
    const pct = toNumber(s.factors[k]);
    // The panel refuses values over 100; one saved before that is ignored.
    if (pct != null && pct <= 100) factors[k] = pct / 100;
  }
  return {
    hourly_cost: toNumber(s.hourly_cost),
    delay_cost_per_day: toNumber(s.delay_cost_per_day),
    minutes_per_run: toNumber(s.minutes_per_run),
    currency: s.currency.trim() || undefined,
    factors,
  };
}

const int = (n: number) => Math.round(n).toLocaleString('en-GB');

function hoursText(n: number): string {
  return `${int(n)} h`;
}

function moneyText(n: number, currency: string | null): string {
  const abs = Math.abs(n);
  const v = abs >= 1_000_000 ? `${(n / 1_000_000).toFixed(2)}M` : abs >= 10_000 ? `${Math.round(n / 1_000)}k` : int(n);
  return currency ? `${currency} ${v}` : v;
}

function dateText(iso: string | null): string {
  if (!iso) return 'unknown';
  return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
}

function evidenceHref(item: { evidence: BlueprintItem['evidence'] }): string {
  const q = new URLSearchParams(item.evidence.query).toString();
  return q ? `${item.evidence.route}?${q}` : item.evidence.route;
}

/** The log name without its file extension ("orders.csv.gz" gives "orders"),
 * made safe for a file name. */
function fileStem(logName: string): string {
  const stem = logName.replace(/(\.(csv|tsv|txt|xes|xlsx?|json|jsonocel|xmlocel|sqlite|parquet))+(\.(gz|zip))?$/i, '');
  return (stem || logName).replace(/[^A-Za-z0-9._-]+/g, '_');
}

function downloadCsv(data: BlueprintResponse, logName: string) {
  const cur = data.rates.currency ?? '';
  const header = [
    'rank', 'title', 'type', 'cases_affected', 'case_share_pct', 'hours_per_year', 'hours_kind',
    `saving_per_year${cur ? `_${cur}` : ''}`, 'effort', 'why', 'hours_formula', 'saving_formula', 'assumptions', 'evidence',
  ];
  const rows = data.items.map((i) =>
    [
      i.rank,
      i.title,
      TYPE_LABEL[i.type],
      i.cases_affected,
      (i.case_share * 100).toFixed(1),
      i.hours_per_year.toFixed(1),
      i.hours_kind,
      i.saving_per_year != null ? i.saving_per_year.toFixed(0) : '',
      i.effort,
      i.why,
      i.hours_formula,
      i.saving_formula ?? i.saving_missing ?? '',
      i.assumptions.map((a) => `${a.label}: ${a.value} (${a.source})`).join('; '),
      evidenceHref(i),
    ].map(csvCell).join(','),
  );
  const meta = [
    `# Blueprint for ${logName}`,
    `# Log span ${dateText(data.span.start)} to ${dateText(data.span.end)}, ${int(data.span.days)} ${pluralWord(data.span.days, 'day')}. ${data.span.note}`,
    `# Factors: ${data.factors.map((f) => `${f.label} ${Math.round(f.value * 100)}% (${f.source})`).join('; ')}`,
  ].map((l) => csvCell(l));
  triggerDownload([...meta, header.join(','), ...rows].join('\n'), `blueprint_${fileStem(logName)}.csv`, 'text/csv;charset=utf-8');
}

export default function Blueprint({ eventLogId }: Props) {
  const addNotification = useUIStore((s) => s.addNotification);
  const { eventLog } = useEventLogData(eventLogId);
  const projectId = eventLog?.project_id;
  const { track, dialog: trackDialog } = useTrackInitiative(projectId);
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);

  const [stored, save] = useStoredInputs(projectId);
  const [draft, setDraft] = useState<Stored>(stored);
  const [showInputs, setShowInputs] = useState(false);
  useEffect(() => setDraft(stored), [stored]);
  // Time between visits (a case that ends and later comes back) is not a
  // queue, so it stays out of the ranking unless the user asks for it.
  const [includeReturns, setIncludeReturns] = useState(false);
  // Steps repeated by design (regular lab tests) are not rework either.
  const [includeRoutine, setIncludeRoutine] = useState(false);
  // Nor is the stay before the step that ends the case (a hospital release).
  const [includeEndings, setIncludeEndings] = useState(false);
  const inputs = useMemo(
    () => ({
      ...toInputs(stored),
      include_return_visits: includeReturns,
      include_routine_repeats: includeRoutine,
      include_case_endings: includeEndings,
    }),
    [stored, includeReturns, includeRoutine, includeEndings],
  );
  const inputsKey = JSON.stringify(inputs);

  const [data, setData] = useState<BlueprintResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<{ message: string; zero: boolean } | null>(null);
  const [version, setVersion] = useState(0);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [pdfBusy, setPdfBusy] = useState(false);
  const [taskBusy, setTaskBusy] = useState(false);

  useEffect(() => {
    let ignore = false;
    setLoading(true);
    setError(null);
    setElapsedSec(0);
    const started = Date.now();
    const tick = setInterval(() => setElapsedSec(Math.round((Date.now() - started) / 1000)), 1000);
    blueprintApi
      .get(eventLogId, inputs, filters)
      .then((d) => !ignore && setData(d))
      .catch((e) => !ignore && setError({ message: describeApiError(e, 'Could not build the blueprint').message, zero: isFilteredToZero(e) }))
      .finally(() => {
        clearInterval(tick);
        if (!ignore) setLoading(false);
      });
    return () => {
      ignore = true;
      clearInterval(tick);
    };
    // inputs and filters are folded into their keys.
  }, [eventLogId, inputsKey, fKey, version]); // eslint-disable-line react-hooks/exhaustive-deps

  const items = data?.items ?? [];
  const current = items.find((i) => i.id === selected) ?? items[0] ?? null;
  const currency = data?.rates.currency ?? null;
  const rankedByMoney = data?.summary.ranked_by === 'money';
  const maxBasis = Math.max(1, ...items.map((i) => (rankedByMoney ? i.saving_per_year ?? 0 : i.hours_per_year)));

  // On a phone the detail sits under the list, so bring it into view.
  const selectItem = (id: string) => {
    setSelected(id);
    if (window.matchMedia('(max-width: 767px)').matches) {
      requestAnimationFrame(() =>
        document.querySelector('aside[aria-label="Selected item"]')?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
      );
    }
  };

  const openInputs = () => {
    setShowInputs(true);
    requestAnimationFrame(() => document.getElementById('bp-inputs')?.scrollIntoView({ block: 'nearest' }));
  };

  const errors = useMemo(() => draftErrors(draft), [draft]);
  const hasErrors = Object.keys(errors).length > 0;
  const applyInputs = () => {
    if (hasErrors) return;
    save(draft);
    setShowInputs(false);
  };

  const exportPdf = async () => {
    setPdfBusy(true);
    try {
      await blueprintApi.downloadPdf(eventLogId, inputs, filters);
    } catch (e) {
      addNotification({ type: 'error', title: 'PDF export failed', message: describeApiError(e, 'Unknown error').message });
    } finally {
      setPdfBusy(false);
    }
  };

  // Opens the create dialog in place. Each item's initiative block says
  // which metric matches its baseline.
  const trackAsInitiative = (item: BlueprintItem) => {
    if (!projectId) return;
    track({
      name: item.title,
      description: `${item.why} ${item.hours_formula}.${item.saving_formula ? ` ${item.saving_formula}.` : ''}`,
      metric: item.initiative.metric,
      unit: item.initiative.unit,
      baseline_value: item.initiative.baseline_value,
      target_value: item.initiative.target_value,
      event_log_id: eventLogId,
    });
  };

  const createTask = async (item: BlueprintItem) => {
    if (!projectId) return;
    setTaskBusy(true);
    try {
      await tasksApi.create({
        project_id: projectId,
        event_log_id: eventLogId,
        title: item.title.slice(0, 200),
        description: `${item.why}\n\n${item.hours_formula}.${item.saving_formula ? `\n${item.saving_formula}.` : ''}\n\nEvidence: ${evidenceHref(item)}`,
        priority: item.rank <= 3 ? 'high' : 'medium',
        context: { source: 'blueprint', item_id: item.id, type: item.type, rank: item.rank, evidence: evidenceHref(item) },
      });
      addNotification({ type: 'success', title: 'Task created', message: 'It is in your inbox.' });
    } catch (e) {
      addNotification({ type: 'error', title: 'Could not create the task', message: describeApiError(e, 'Unknown error').message });
    } finally {
      setTaskBusy(false);
    }
  };

  const header = (
    <AnalysisHeaderActions>
      <Button
        size="sm"
        icon={<SlidersHorizontal size={14} />}
        aria-expanded={showInputs}
        aria-controls="bp-inputs"
        onClick={() => (showInputs ? setShowInputs(false) : openInputs())}
      >
        Rates and factors
      </Button>
      <Button size="sm" icon={<Download size={14} />} disabled={!data || items.length === 0} onClick={() => data && downloadCsv(data, eventLog?.name ?? 'log')}>
        CSV
      </Button>
      <Button size="sm" icon={<FileText size={14} />} disabled={!data || items.length === 0 || pdfBusy} onClick={exportPdf}>
        {pdfBusy ? 'Making PDF…' : 'Client report'}
      </Button>
    </AnalysisHeaderActions>
  );

  const inputsPanel = showInputs && (
    <section id="bp-inputs" aria-labelledby="bp-inputs-h" className="flex flex-col gap-4 rounded-xl border border-line bg-surface-2 p-4">
      <div className="flex flex-col gap-1">
        <h3 id="bp-inputs-h" className="m-0 text-[16px] font-semibold text-fg">
          Rates and factors
        </h3>
        <p className="m-0 text-[13px] text-fg-secondary">
          Saved for this project in this browser. Leave a rate empty to see hours only. FlowMiner never fills in a rate for you.
        </p>
      </div>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3">
        <NumberField
          label="Staff cost per hour"
          hint="Prices hands-on work, so automation items."
          value={draft.hourly_cost}
          error={errors.hourly_cost}
          onChange={(v) => setDraft({ ...draft, hourly_cost: v })}
        />
        <NumberField
          label="Cost of delay per case per day"
          hint="Prices time cases spend waiting, so wait, repeat and policy items."
          value={draft.delay_cost_per_day}
          error={errors.delay_cost_per_day}
          onChange={(v) => setDraft({ ...draft, delay_cost_per_day: v })}
        />
        <Input
          label="Currency label"
          value={draft.currency}
          maxLength={8}
          placeholder="EUR, GBP, $"
          help="Shown next to money. It doesn't convert anything."
          onChange={(e) => setDraft({ ...draft, currency: e.target.value })}
        />
        <NumberField
          label="Hands-on minutes per run"
          hint="Only for steps whose work time the log doesn't record."
          value={draft.minutes_per_run}
          error={errors.minutes_per_run}
          onChange={(v) => setDraft({ ...draft, minutes_per_run: v })}
        />
      </div>
      <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3">
        {(data?.factors ?? []).map((f) => (
          <NumberField
            key={f.key}
            label={`${f.label} (%)`}
            hint={`Default ${Math.round(f.default * 100)}%.`}
            value={draft.factors[f.key] ?? ''}
            placeholder={String(Math.round(f.default * 100))}
            max={100}
            error={errors[f.key]}
            onChange={(v) => setDraft({ ...draft, factors: { ...draft.factors, [f.key]: v } })}
          />
        ))}
      </div>
      {hasErrors && (
        <p role="alert" className="m-0 text-[13px] text-danger">
          Fix the values marked above. Nothing changes until they are valid.
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={applyInputs} disabled={hasErrors}>
          Apply
        </Button>
        <Button variant="ghost" onClick={() => setDraft({ ...EMPTY, currency: draft.currency })}>
          Clear rates and use default factors
        </Button>
      </div>
    </section>
  );

  if (loading && !data) return (
    <>
      {header}
      {inputsPanel}
      <RequestProgress label="Ranking what to fix first" elapsedSec={elapsedSec} />
    </>
  );
  if (error && !data)
    return (
      <>
        {header}
        {error.zero ? (
          <EmptyState title="No cases match the filters" description="Remove or change a filter to build the blueprint." />
        ) : (
          <ErrorState compact message={error.message} onRetry={() => setVersion((v) => v + 1)} />
        )}
      </>
    );
  if (!data) return null;

  const s = data.summary;
  const spanLine = `${dateText(data.span.start)} to ${dateText(data.span.end)}, ${int(data.span.days)} ${pluralWord(data.span.days, 'day')}, ${data.total_cases.toLocaleString('en-GB')} ${pluralWord(data.total_cases, 'case')}`;

  return (
    <div className="flex flex-col gap-3.5" aria-busy={loading}>
      {trackDialog}
      {header}
      {inputsPanel}

      {!data.rates.configured && items.length > 0 && (
        <Callout
          tone="warning"
          action={
            <button type="button" className={calloutButtonClass('warning')} onClick={openInputs}>
              Set a cost rate
            </button>
          }
        >
          Hours only. No cost rate is set for this project and the log has no cost column. Add a staff cost per hour or a
          cost of delay to see money a year.
        </Callout>
      )}

      {data.cases_at_risk && data.cases_at_risk.at_risk > 0 && (
        <Callout
          action={
            <Link to={evidenceHref(data.cases_at_risk)} className={calloutButtonClass()}>
              See cases at risk
            </Link>
          }
        >
          {data.cases_at_risk.at_risk.toLocaleString('en-GB')} of {data.cases_at_risk.open_cases.toLocaleString('en-GB')} open
          cases are likely to miss the SLA, by the model already trained for this log. They are not in the ranking because
          they are a watch list, not a saving.
        </Callout>
      )}

      {(data.return_visits?.length ?? 0) > 0 && (
        <Callout
          action={
            <button
              type="button"
              className={calloutButtonClass()}
              aria-pressed={includeReturns}
              onClick={() => setIncludeReturns((v) => !v)}
            >
              {includeReturns ? 'Leave them out' : 'Include them in the ranking'}
            </button>
          }
        >
          <span className="block font-medium">Time until cases come back, not a queue</span>
          <span className="block">
            {includeReturns
              ? 'These gaps start after the case had ended, for example a patient released and later coming back. They are in the ranking because you included them, so shortening them is not a real saving.'
              : 'These gaps start after the case had ended, for example a patient released and later coming back. Shortening them means cases come back sooner, so they are not in the ranking or the totals.'}
          </span>
          <ul className="m-0 mt-1.5 flex list-disc flex-col gap-0.5 pl-5">
            {data.return_visits!.map((v) => (
              <li key={v.id}>
                <span className="font-medium">
                  {v.source_activity} to {v.activity}
                </span>
                . {v.why}
              </li>
            ))}
          </ul>
        </Callout>
      )}

      {(data.case_endings?.length ?? 0) > 0 && (
        <Callout
          action={
            <button
              type="button"
              className={calloutButtonClass()}
              aria-pressed={includeEndings}
              onClick={() => setIncludeEndings((v) => !v)}
            >
              {includeEndings ? 'Leave them out' : 'Include them in the ranking'}
            </button>
          }
        >
          <span className="block font-medium">{data.case_ending_label ?? 'Time until the case ends'}, not a wait to cut</span>
          <span className="block">
            {includeEndings
              ? 'These waits lead into the step that ends most cases, like a patient staying until release. They are in the ranking and the totals because you included them. Part of that time is treatment or work, so only some of it could be saved.'
              : 'These waits lead into the step that ends most cases, like a patient staying until release. Part of that time is treatment or work, and the rest is the case staying open until it is done, so they are not in the ranking or the totals.'}
          </span>
          <ul className="m-0 mt-1.5 flex list-disc flex-col gap-0.5 pl-5">
            {data.case_endings!.map((v) => (
              <li key={v.id}>
                <span className="font-medium">
                  {v.source_activity} to {v.activity}
                </span>
                . {v.why}
              </li>
            ))}
          </ul>
        </Callout>
      )}

      {(data.routine_repeats?.length ?? 0) > 0 && (
        <Callout
          action={
            <button
              type="button"
              className={calloutButtonClass()}
              aria-pressed={includeRoutine}
              onClick={() => setIncludeRoutine((v) => !v)}
            >
              {includeRoutine ? 'Leave them out' : 'Count them as rework'}
            </button>
          }
        >
          <span className="block font-medium">Repeated by design, like regular lab tests</span>
          <span className="block">
            {includeRoutine
              ? 'These steps happen several times in most cases, spread over the case. They are in the ranking as rework because you included them.'
              : 'These steps happen several times in most cases, spread over the case, like a measurement taken at intervals. That looks planned, so they are not in the ranking, the totals or the rework rate.'}
          </span>
          <ul className="m-0 mt-1.5 flex list-disc flex-col gap-0.5 pl-5">
            {data.routine_repeats!.map((r) => (
              <li key={r.id}>
                <span className="font-medium">{r.activity}</span>. {r.why}
              </li>
            ))}
          </ul>
        </Callout>
      )}

      {items.length === 0 ? (
        <EmptyState
          title="Nothing to rank yet"
          description={
            data.skipped[0]?.reason ??
            'No wait, repeat, automation candidate or deviation in this log is big enough to list. Try a longer log or fewer filters.'
          }
          action={
            data.skipped.length > 0 ? (
              <Button variant="primary" onClick={openInputs}>
                Enter minutes per run
              </Button>
            ) : undefined
          }
        />
      ) : (
        <RankedListDetail
          detailLabel="Selected item"
          summary={
            <SummaryStrip
              ariaLabel="Blueprint summary"
              value={
                <span className="whitespace-nowrap">
                  {s.total_saving_per_year != null ? moneyText(s.total_saving_per_year, currency) : hoursText(s.total_hours_per_year)}
                </span>
              }
              label={s.total_saving_per_year != null ? 'a year to win back' : 'a year to win back, in hours'}
              sub={`${plural(s.items, 'item')}, top 3 are ${s.top3_share != null ? Math.round(s.top3_share * 100) : 0}%`}
            >
              <p className="m-0">
                {s.total_saving_per_year != null && (
                  <>
                    {s.priced_items} of {plural(s.items, 'item')} {s.items === 1 ? 'has' : 'have'} a price.{' '}
                  </>
                )}
                {s.staff_hours_per_year > 0 && s.case_hours_per_year > 0
                  ? `That is ${hoursText(s.case_hours_per_year)} of case time and ${hoursText(s.staff_hours_per_year)} of staff time a year. `
                  : s.staff_hours_per_year > 0
                    ? `All of it is staff time. `
                    : `All of it is case time, so cases finish sooner rather than staff working less. `}
                Ranked by {rankedByMoney ? 'money' : 'hours'}. The log runs{' '}
                <span className="font-mono text-[13px]">{spanLine}</span>, scaled to a year.
              </p>
            </SummaryStrip>
          }
          list={
            <RankedListCard
              id="bp-h"
              title="Fix or automate these first"
              subtitle="Select a row to see the maths and the evidence."
              footer={
                <div className="flex flex-col gap-1">
                  {data.skipped.map((sk) => (
                    <span key={sk.type}>{sk.reason}</span>
                  ))}
                  <span>Policy items can include waits listed above, so read the total as an upper bound.</span>
                </div>
              }
            >
              <Table minWidth={760} className="[&_tr>:first-child]:!pl-2.5">
                <thead>
                  <tr>
                    <th scope="col" className="w-[40%] !pl-4">
                      Item
                    </th>
                    <th scope="col" className="w-[12%]">
                      Type
                    </th>
                    <th scope="col" className="w-[10%] !text-right">
                      Cases
                    </th>
                    <th scope="col" className="w-[16%]">
                      Hours a year
                    </th>
                    <th scope="col" className="w-[12%] !text-right">
                      Saving a year
                    </th>
                    <th scope="col" className="w-[10%]">
                      Effort
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((i) => {
                    const isSel = current?.id === i.id;
                    const basis = rankedByMoney ? i.saving_per_year ?? 0 : i.hours_per_year;
                    return (
                      <tr key={i.id} className={rankedRowClass(isSel)}>
                        <th scope="row" className="!py-1.5">
                          <RowSelectButton selected={isSel} onSelect={() => selectItem(i.id)} className="flex items-start gap-2 py-1.5">
                            <span className="min-w-[20px] font-mono text-[12px] leading-5 text-fg-muted">{i.rank}</span>
                            <span className="flex flex-col leading-5">
                              {i.title}
                              <span className="font-mono text-[12px] font-normal text-fg-muted sm:hidden">
                                {hoursText(i.hours_per_year)} a year
                                {i.saving_per_year != null ? `, ${moneyText(i.saving_per_year, currency)}` : ''}
                              </span>
                            </span>
                          </RowSelectButton>
                        </th>
                        <td className="!py-1.5">
                          <Pill shape="tag" tone={TYPE_TONE[i.type]}>
                            {TYPE_LABEL[i.type]}
                          </Pill>
                        </td>
                        <td className={`${num} !py-1.5 text-fg-secondary`}>
                          {i.cases_affected.toLocaleString('en-GB')}
                          <span className="block text-[11px] text-fg-muted">{Math.round(i.case_share * 100)}%</span>
                        </td>
                        <td className="!py-1.5">
                          <div className="flex items-center gap-2">
                            <span className="min-w-[64px] whitespace-nowrap font-mono">{hoursText(i.hours_per_year)}</span>
                            <RankBar share={basis / maxBasis} tone={i.hours_kind === 'staff' ? 'info' : 'accent'} className="min-w-[40px]" />
                          </div>
                          <span className="text-[11px] text-fg-muted">{i.hours_kind === 'staff' ? 'staff time' : 'case time'}</span>
                        </td>
                        <td className={`${num} !py-1.5`}>
                          {i.saving_per_year != null ? (
                            <span className="whitespace-nowrap">{moneyText(i.saving_per_year, currency)}</span>
                          ) : (
                            <span className="text-[12px] text-fg-muted">no rate</span>
                          )}
                        </td>
                        <td className="!py-1.5">
                          <Pill shape="tag" tone={EFFORT_TONE[i.effort]}>
                            {i.effort[0].toUpperCase() + i.effort.slice(1)}
                          </Pill>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            </RankedListCard>
          }
          detail={current && <ItemDetail item={current} currency={currency} projectId={projectId} taskBusy={taskBusy} onSetRate={openInputs} onTrack={trackAsInitiative} onTask={createTask} />}
        />
      )}

      {items.length > 0 && (
        <details className="rounded-xl border border-line bg-surface-2 px-4 py-3 text-[13px] text-fg-secondary">
          <summary className="cursor-pointer font-medium text-fg">How the numbers work</summary>
          <ul className="m-0 mt-2 flex list-disc flex-col gap-1.5 pl-5">
            {data.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
            {data.factors.map((f) => (
              <li key={f.key}>
                {f.label} is {Math.round(f.value * 100)}% ({f.source}).
              </li>
            ))}
            <li>
              Effort is low, medium or high by simple rules. Waits and repeats go by how many cases they touch (under 20%,
              20% to 60%, more). Automation is medium with a readiness of 70 or more, otherwise high. Policy items are low.
            </li>
          </ul>
        </details>
      )}
    </div>
  );
}

function ItemDetail({
  item,
  currency,
  projectId,
  taskBusy,
  onSetRate,
  onTrack,
  onTask,
}: {
  item: BlueprintItem;
  currency: string | null;
  projectId: string | undefined;
  taskBusy: boolean;
  onSetRate: () => void;
  onTrack: (item: BlueprintItem) => void;
  onTask: (item: BlueprintItem) => void;
}) {
  const writeLock = useWriteLock();
  return (
    <>
      <DetailHeader eyebrow={`${item.rank}. ${TYPE_LABEL[item.type]}`} title={item.title}>
        {item.why}
        {item.sample_label && <span className="mt-1 block text-fg-muted">{item.sample_label}</span>}
      </DetailHeader>
      <DetailFacts
        facts={[
          { label: item.hours_kind === 'staff' ? 'Staff hours a year' : 'Case hours a year', value: hoursText(item.hours_per_year) },
          { label: 'Saving a year', value: item.saving_per_year != null ? moneyText(item.saving_per_year, currency) : 'no rate' },
          { label: 'Cases affected', value: `${item.cases_affected.toLocaleString('en-GB')} (${Math.round(item.case_share * 100)}%)` },
          { label: 'Effort', value: item.effort[0].toUpperCase() + item.effort.slice(1) },
        ]}
      />
      <DetailInset title="The maths">
        <p className="m-0 text-[12.5px] leading-[1.5] text-fg-secondary">{item.hours_formula}.</p>
        {item.saving_formula ? (
          <p className="m-0 text-[12.5px] leading-[1.5] text-fg-secondary">{item.saving_formula}.</p>
        ) : (
          <p className="m-0 flex flex-wrap items-center gap-x-2 text-[12.5px] leading-[1.5] text-fg-secondary">
            {item.saving_missing}
            <button
              type="button"
              onClick={onSetRate}
              className="inline-flex min-h-6 items-center text-accent-strong underline underline-offset-2 touch:min-h-10"
            >
              Set a cost rate
            </button>
          </p>
        )}
        <p className="m-0 text-[12.5px] leading-[1.5] text-fg-secondary">Effort is {item.effort}. {item.effort_reason}</p>
      </DetailInset>
      <DetailInset title="Assumptions">
        <dl className="m-0 flex flex-col gap-1.5 text-[12.5px] leading-[1.45]">
          {item.assumptions.map((a) => (
            <div key={a.label} className="flex flex-col">
              <dt className="text-fg">{a.label}</dt>
              <dd className="m-0 text-fg-secondary">
                {a.value} <span className="text-fg-muted">({a.source})</span>
              </dd>
            </div>
          ))}
        </dl>
      </DetailInset>
      <DetailActions
        primary={
          <ButtonLink to={evidenceHref(item)} variant="primary" className="justify-center">
            See the evidence
          </ButtonLink>
        }
        secondary={[
          <Button key="track" variant="secondary" lockReason={writeLock} disabled={!projectId} onClick={() => onTrack(item)}>
            Track as initiative
          </Button>,
          <Button key="task" variant="secondary" lockReason={writeLock} disabled={!projectId || taskBusy} onClick={() => onTask(item)}>
            {taskBusy ? 'Creating…' : 'Create a task'}
          </Button>,
        ]}
        note={<LockNote reason={writeLock} />}
      />
    </>
  );
}

function NumberField({
  label,
  hint,
  value,
  onChange,
  placeholder,
  max,
  error,
}: {
  label: string;
  hint: string;
  value: string;
  onChange: (v: string) => void;
  placeholder?: string;
  max?: number;
  /** Shown under the field in place of the hint. */
  error?: string | null;
}) {
  return (
    <Input
      label={label}
      help={hint}
      error={error ?? undefined}
      controlClassName="font-mono"
      type="number"
      inputMode="decimal"
      min={0}
      max={max}
      step="any"
      value={value}
      placeholder={placeholder ?? 'Not set'}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}
