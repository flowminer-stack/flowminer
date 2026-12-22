import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import clsx from 'clsx';
import { ArrowRight, Check, Eye, EyeOff, Loader2, Sparkles, Upload, X } from 'lucide-react';
import { connectors as connectorsApi, discovery, logBuilder } from '@/api/client';
import type { Connector, DiscoveryPlan, DiscoveryRun } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Button, ButtonLink, Card, CardBody, CardHeader, Input, Page, PageHeader, Pill, Textarea } from '@/components/ui';
import { Callout } from '@/components/patterns';
import { nextStep, useRegistry, stepPath } from '@/components/Connectors/flow/useFlowData';
import { stepsFor } from '@/components/Connectors/catalog';
import { SourceMark } from '@/components/Connectors/WizardShell';
import { useWriteLock } from '@/store/authStore';
import { useUIStore } from '@/store';
import { apiErrorMessage } from '@/utils/apiError';
import { plural } from '@/utils/format';

// Find the process: pick a source, watch the agent look through it, check
// what it suggests against a real case, and build the log.

const POLL_MS = 1500;
const ACCEPT = '.csv,.parquet,.xlsx,.xls,.db,.sqlite,.sqlite3';

const RUN_STATE: Record<DiscoveryRun['status'], string> = {
  queued: 'Working',
  running: 'Working',
  ready: 'Ready to check',
  failed: 'Not found',
  cancelled: 'Stopped',
};

interface Picked {
  connector?: Connector;
  files: { path: string; name: string }[];
}

export default function DiscoverPage() {
  const { projectId = '', runId } = useParams();
  return runId ? <RunView key={runId} projectId={projectId} runId={runId} /> : <StartView projectId={projectId} />;
}

// ─── Start ──────────────────────────────────────────────────────────────────

function StartView({ projectId }: { projectId: string }) {
  const [params] = useSearchParams();
  const wanted = params.get('connector');
  const navigate = useNavigate();
  const lock = useWriteLock();
  const { registry } = useRegistry();
  const [connectors, setConnectors] = useState<Connector[] | null>(null);
  const [model, setModel] = useState<{ configured: boolean; local: boolean } | null>(null);
  const [business, setBusiness] = useState('');
  const [earlier, setEarlier] = useState<DiscoveryRun[]>([]);
  const [picked, setPicked] = useState<Picked>({ files: [] });
  const [goal, setGoal] = useState('');
  const [share, setShare] = useState(true);
  const [busy, setBusy] = useState<'upload' | 'start' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    connectorsApi.list(projectId).then(setConnectors).catch(() => setConnectors([]));
    discovery.list(projectId).then(setEarlier).catch(() => undefined);
    discovery.status(projectId).then((s) => {
      setModel(s);
      setBusiness((b) => b || s.business || '');
    }).catch(() => setModel({ configured: true, local: false }));
  }, [projectId]);

  const usable = (connectors ?? []).filter((c) => registry?.find((r) => r.id === c.connector_type)?.supports_discovery);
  // The page was opened for one connection, or there is only one to look at.
  const connector = picked.files.length
    ? undefined
    : (picked.connector ?? usable.find((c) => c.id === wanted) ?? (usable.length === 1 ? usable[0] : undefined));

  const entry = connector && registry?.find((r) => r.id === connector.connector_type);
  const known = !!entry?.known_plan;
  const byHand = connector
    ? stepPath(projectId, connector.connector_type, connector.id, nextStep(stepsFor(entry || undefined, connector.connector_type), 'connect'))
    : `/builder/${projectId}`;

  const upload = async (list: FileList | null) => {
    if (!list?.length) return;
    setBusy('upload');
    setError(null);
    try {
      for (const file of Array.from(list)) {
        const r = await logBuilder.uploadRaw(file);
        const path = 'tables' in r ? r.database : r.staging_path;
        setPicked((p) => ({ files: [...p.files, { path, name: file.name }] }));
      }
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not read this file.'));
    } finally {
      setBusy(null);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const start = async () => {
    setBusy('start');
    setError(null);
    try {
      const run = await discovery.start({
        project_id: projectId,
        ...(connector ? { connector_id: connector.id } : { files: picked.files }),
        goal: goal.trim() || undefined,
        business: known ? undefined : business.trim(),
        share_values: share,
      });
      navigate(`/projects/${projectId}/discover/${run.id}`);
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not start.'));
      setBusy(null);
    }
  };

  const ready = !!connector || picked.files.length > 0;

  // Straight from connecting a system whose steps are known: nothing to ask.
  const started = useRef(false);
  useEffect(() => {
    if (!params.has('new') || !known || lock || started.current) return;
    started.current = true;
    void start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [known, lock]);

  return (
    <Page width="narrow" gap="md">
      <PageHeader
        breadcrumb={[{ label: 'Project data', to: `/projects/${projectId}/data` }]}
        title="Find my process"
        subtitle="AI looks through your tables, works out how they fit together and shows you the process. You check it before anything is saved."
      />
      {model && !model.configured && !known && (
        <Callout tone="warning" action={<ButtonLink to="/settings" size="sm" variant="secondary">Open settings</ButtonLink>}>
          No AI model is set up yet. Add one in settings, or{' '}
          <Link to={byHand} className="underline underline-offset-2">map the tables yourself</Link>.
        </Callout>
      )}
      {error && <Callout tone="warning">{error}</Callout>}

      <Card aria-labelledby="source-h">
        <CardHeader id="source-h" title="Where should it look?" />
        <CardBody className="flex flex-col gap-2">
          {!connectors || !registry ? (
            <LoadingSpinner text="Loading your connections…" />
          ) : (
            usable.map((c) => (
              <button
                key={c.id}
                type="button"
                aria-pressed={connector?.id === c.id}
                onClick={() => setPicked({ connector: c, files: [] })}
                className={clsx(
                  'flex items-center gap-3 rounded-[10px] border p-3 text-left',
                  connector?.id === c.id ? 'border-fg bg-tint' : 'border-line bg-surface-1 hover:bg-surface-3',
                )}
              >
                <SourceMark type={c.connector_type} label={c.name} />
                <span className="flex-1 text-[14px] font-medium text-fg">{c.name}</span>
                {connector?.id === c.id && <Check size={16} aria-hidden />}
              </button>
            ))
          )}
          {picked.files.map((f) => (
            <div key={f.path} className="flex items-center gap-3 rounded-[10px] border border-fg bg-tint p-3">
              <span className="flex-1 truncate font-mono text-[13px] text-fg">{f.name}</span>
              <Button
                variant="ghost"
                size="sm"
                iconOnly
                aria-label={`Remove ${f.name}`}
                icon={<X size={14} />}
                onClick={() => setPicked((p) => ({ files: p.files.filter((x) => x.path !== f.path) }))}
              />
            </div>
          ))}
          <div className="flex flex-wrap gap-2 pt-1">
            <input ref={fileRef} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => void upload(e.target.files)} />
            <Button variant="secondary" lockReason={lock} disabled={!!busy} icon={<Upload size={14} />} onClick={() => fileRef.current?.click()}>
              {busy === 'upload' ? 'Uploading…' : 'Upload files or a SQLite database'}
            </Button>
            <ButtonLink variant="ghost" to={`/projects/${projectId}/connect`}>Connect a system</ButtonLink>
          </div>
        </CardBody>
      </Card>

      {known && <Callout tone="info">{entry?.label} already keeps its history as steps. You get your process to check in a few seconds.</Callout>}
      {!known && <Card>
        <CardBody className="flex flex-col gap-3">
          <label htmlFor="business" className="text-[14px] font-medium text-fg">
            What does your company do? <span className="font-normal text-fg-muted">Optional, a sentence is enough</span>
          </label>
          <Textarea
            id="business"
            rows={2}
            maxLength={2000}
            value={business}
            onChange={(e) => setBusiness(e.target.value)}
            placeholder="For example: we are a mid-size logistics company shipping shoes from suppliers to retail stores"
          />
          <span className="-mt-1.5 text-[12.5px] text-fg-muted">It helps the AI pick the right process and name the steps in your words. Saved for next time.</span>
          <label htmlFor="goal" className="text-[14px] font-medium text-fg">
            What would you like to see? <span className="font-normal text-fg-muted">Optional</span>
          </label>
          <Textarea
            id="goal"
            rows={2}
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="For example: how orders get from the quote to the payment, and where they wait"
          />
          <label className="flex items-start gap-2.5 text-[13.5px] text-fg">
            <input type="checkbox" className="mt-1" checked={share} onChange={(e) => setShare(e.target.checked)} />
            <span>
              Let the AI see example values
              <span className="block text-[12.5px] text-fg-muted">
                {model?.local ? 'The model runs on your own server. ' : 'They go to your AI provider. '}
                Columns that look like emails, phone numbers, names or addresses are always hidden. Without values it can&rsquo;t explain codes.
              </span>
            </span>
          </label>
        </CardBody>
      </Card>}

      <div className="flex flex-wrap items-center justify-end gap-3">
        <span className="text-[13px] text-fg-muted">
          It only reads{!known && ', and usually takes a few minutes'}.{' '}
          {connector && <Link to={byHand} className="underline underline-offset-2">Set it up by hand</Link>}
        </span>
        <Button variant="primary" size="lg" lockReason={lock} disabled={!ready || !!busy || (model?.configured === false && !known)} icon={<Sparkles size={15} />} onClick={start}>
          {busy === 'start' ? 'Starting…' : known ? 'Show my process' : 'Find my process'}
        </Button>
      </div>

      {earlier.length > 0 && (
        <Card aria-labelledby="earlier-h">
          <CardHeader id="earlier-h" title="Earlier searches" />
          <CardBody className="flex flex-col gap-1">
            {earlier.map((e) => (
              <Link
                key={e.id}
                to={`/projects/${projectId}/discover/${e.id}`}
                className="flex items-center gap-3 rounded-lg px-2.5 py-2 text-[13.5px] text-fg no-underline hover:bg-tint"
              >
                <span className="min-w-0 flex-1 truncate">
                  {e.proposal?.plan.name ?? e.goal ?? 'No goal given'}
                  <span className="text-fg-muted">
                    {' · '}
                    {e.connector_id ? (connectors?.find((c) => c.id === e.connector_id)?.name ?? 'Connection') : e.source_names.join(', ')}
                  </span>
                </span>
                <span className="text-[12.5px] text-fg-muted">{RUN_STATE[e.status]}</span>
              </Link>
            ))}
          </CardBody>
        </Card>
      )}
    </Page>
  );
}

// ─── A run ──────────────────────────────────────────────────────────────────

function RunView({ projectId, runId }: { projectId: string; runId: string }) {
  const navigate = useNavigate();
  const lock = useWriteLock();
  const addNotification = useUIStore((s) => s.addNotification);
  const [run, setRun] = useState<DiscoveryRun | null>(null);
  const [plan, setPlan] = useState<DiscoveryPlan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState<'build' | 'ask' | null>(null);

  const take = useCallback((r: DiscoveryRun) => {
    setRun(r);
    setError(null);
    if (r.status !== 'queued' && r.status !== 'running') setPlan(r.proposal?.plan ?? null);
  }, []);

  useEffect(() => {
    discovery.get(runId).then(take).catch((e) => setError(apiErrorMessage(e, 'Could not load this search.')));
  }, [runId, take]);

  const working = run?.status === 'queued' || run?.status === 'running';
  useEffect(() => {
    if (!working) return;
    // A failed request is no reason to stop: the agent works on the server.
    const t = window.setInterval(() => void discovery.get(runId).then(take).catch(() => undefined), POLL_MS);
    return () => window.clearInterval(t);
  }, [working, runId, take]);

  const ask = async (text: string) => {
    if (!text.trim()) return;
    setBusy('ask');
    try {
      take(await discovery.refine(runId, text.trim(), plan ?? undefined));
      setMessage('');
      window.scrollTo({ top: 0 });
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not send this.'));
    } finally {
      setBusy(null);
    }
  };

  const build = async () => {
    if (!plan) return;
    setBusy('build');
    setError(null);
    try {
      const r = await discovery.build(runId, plan);
      if (r.connector_id && r.connector_type) navigate(stepPath(projectId, r.connector_type, r.connector_id, 'sync'));
      else if (r.event_log_id) {
        addNotification({ type: 'success', title: `Built ${plan.name}: ${plural(r.total_events ?? 0, 'event')}` });
        navigate(`/process/${r.event_log_id}`);
      }
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not build the log.'));
      setBusy(null);
    }
  };

  const crumbs = [
    { label: 'Project data', to: `/projects/${projectId}/data` },
    { label: 'Find my process', to: `/projects/${projectId}/discover` },
  ];

  if (!run) {
    return (
      <Page width="narrow">
        <PageHeader breadcrumb={crumbs} title="Find my process" />
        {error ? <Callout tone="warning">{error}</Callout> : <LoadingSpinner text="Loading…" />}
      </Page>
    );
  }

  if (working || !plan || !run.report) {
    return (
      <Page width="narrow" gap="md">
        <PageHeader
          breadcrumb={crumbs}
          title={working ? 'Looking for your process' : run.status === 'cancelled' ? 'Stopped' : 'No process found'}
          subtitle={working ? 'You can leave this page. The search goes on and you find it again under Find my process.' : undefined}
          actions={
            working ? (
              <Button variant="secondary" size="lg" lockReason={lock} onClick={() => void discovery.cancel(runId).then(take)}>Stop</Button>
            ) : (
              <Button variant="primary" size="lg" lockReason={lock} disabled={!!busy} onClick={() => void ask(run.goal || 'Try again.')}>Try again</Button>
            )
          }
        />
        {run.error && (
          <Callout tone="warning" action={<ButtonLink size="sm" variant="secondary" to={`/builder/${projectId}`}>Map it myself</ButtonLink>}>
            {run.error}
          </Callout>
        )}
        <Activity run={run} working={working} />
      </Page>
    );
  }

  return (
    <Page width="default" gap="md">
      <PageHeader breadcrumb={crumbs} title={plan.name} subtitle={plan.summary} />
      {error && <Callout tone="warning">{error}</Callout>}
      {run.error && <Callout tone="warning">{run.error} This is the suggestion from before.</Callout>}
      <Review run={run} plan={plan} onChange={setPlan} onAsk={(t) => void ask(t)} busy={!!busy} />
      <div className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-3 border-t border-line bg-surface-0 px-1 py-3.5">
        <form
          className="flex min-w-[280px] flex-1 gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void ask(message);
          }}
        >
          <Input
            controlClassName="flex-1"
            aria-label="Ask for a change"
            placeholder="Ask for a change, such as: use the invoice as the case"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
          />
          <Button type="submit" variant="secondary" size="lg" lockReason={lock} disabled={!message.trim() || !!busy}>
            {busy === 'ask' ? 'Sending…' : 'Ask'}
          </Button>
        </form>
        <Button variant="primary" size="lg" lockReason={lock} disabled={!!busy} onClick={build}>
          {busy === 'build' ? 'Building…' : 'Looks right, build it'}
        </Button>
      </div>
    </Page>
  );
}

function Activity({ run, working }: { run: DiscoveryRun; working: boolean }) {
  const steps = run.steps.slice(-14);
  return (
    <Card aria-label="What the AI is doing">
      <CardBody>
        <ol className="m-0 flex list-none flex-col gap-2.5 p-0" aria-live="polite">
          {run.steps.length > steps.length && (
            <li className="pl-[26px] text-[12.5px] text-fg-muted">{plural(run.steps.length - steps.length, 'earlier step')}</li>
          )}
          {steps.map((s, i) => (
            <li key={`${s.at}-${i}`} className={clsx('flex items-start gap-2.5 text-[13.5px]', s.by ? 'font-medium text-fg' : 'text-fg-secondary')}>
              <Check size={16} className="mt-0.5 shrink-0 text-success" aria-hidden />
              <span className="min-w-0 break-words">{s.by ? `You asked: ${s.text}` : s.text}</span>
            </li>
          ))}
          {working && (
            <li className="flex items-center gap-2.5 text-[13.5px] text-fg">
              <Loader2 size={16} className="shrink-0 animate-spin" aria-hidden />
              {steps.length ? 'Thinking about what to look at next' : 'Opening the source'}
            </li>
          )}
        </ol>
      </CardBody>
    </Card>
  );
}

// ─── The suggestion ─────────────────────────────────────────────────────────

function Review({ run, plan, onChange, onAsk, busy }: {
  run: DiscoveryRun;
  plan: DiscoveryPlan;
  onChange: (p: DiscoveryPlan) => void;
  onAsk: (text: string) => void;
  busy: boolean;
}) {
  const report = run.report!;
  const [at, setAt] = useState(0);
  const example = report.examples[Math.min(at, report.examples.length - 1)];
  const label = (step: string) => plan.labels[step] || step;
  const hidden = new Set(plan.hidden_steps);
  const events = example?.events.filter((e) => !hidden.has(e.step)) ?? [];
  const questions = run.proposal?.questions ?? [];
  const others = run.proposal?.other_processes ?? [];
  const left = plan.hidden_steps.filter((s) => !report.steps.some((x) => x.step === s));

  const guessed = Object.keys(plan.guessed ?? {}).filter((c) => plan.labels[c] && !hidden.has(c));

  const rename = (step: string, name: string) => {
    const labels = { ...plan.labels };
    if (!name || name === step) delete labels[step];
    else labels[step] = name;
    // A name the user typed is no guess.
    const { [step]: _named, ...rest } = plan.guessed ?? {};
    onChange({ ...plan, labels, guessed: rest });
  };
  const toggle = (step: string) =>
    onChange({ ...plan, hidden_steps: hidden.has(step) ? plan.hidden_steps.filter((s) => s !== step) : [...plan.hidden_steps, step] });

  return (
    <>
      {questions.length > 0 && (
        <Card aria-labelledby="q-h">
          <CardHeader id="q-h" title={questions.length === 1 ? 'One thing only you know' : 'A few things only you know'} subtitle="Optional. The suggestion below works without an answer." />
          <CardBody className="flex flex-col gap-4">
            {questions.map((q) => (
              <div key={q.question} className="flex flex-col gap-2">
                <span className="text-[14px] text-fg">{q.question}</span>
                <div className="flex flex-wrap gap-2">
                  {q.options.map((o) => (
                    <Button key={o} size="sm" variant="secondary" disabled={busy} onClick={() => onAsk(`${q.question} ${o}`)}>{o}</Button>
                  ))}
                </div>
              </div>
            ))}
          </CardBody>
        </Card>
      )}
      {guessed.length > 0 && (
        <Callout
          tone="warning"
          action={<Button size="sm" variant="secondary" onClick={() => onChange({ ...plan, guessed: {} })}>The names are right</Button>}
        >
          {guessed.length === 1 ? 'One step name is a guess' : `${guessed.length} step names are guesses`}. Your data only has codes for them. Check the ones marked below.
        </Callout>
      )}
      {report.warnings.map((w) => <Callout key={w} tone="warning">{w}</Callout>)}

      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card aria-labelledby="case-h">
          <CardHeader
            id="case-h"
            title={`One real ${plan.case_label}`}
            subtitle="Does this look like what really happened?"
            action={
              report.examples.length > 1 && (
                <Button size="sm" variant="secondary" onClick={() => setAt((i) => (i + 1) % report.examples.length)}>Show another</Button>
              )
            }
          />
          <CardBody>
            {example && (
              <>
                <p className="m-0 mb-3 font-mono text-[13px] text-fg-secondary">{example.case_id}</p>
                <ol className="m-0 flex list-none flex-col p-0">
                  {events.map((e, i) => (
                    <li key={`${e.time}-${i}`} className="flex gap-3">
                      <span aria-hidden className="flex flex-col items-center">
                        <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full bg-fg" />
                        {i < events.length - 1 && <span className="w-px flex-1 bg-line-strong" />}
                      </span>
                      <span className="flex min-w-0 flex-1 flex-col pb-3">
                        <span className="text-[14px] font-medium text-fg">{label(e.step)}</span>
                        <span className="text-[12.5px] text-fg-muted">
                          {e.time.replace(/ 00:00:00$/, '').slice(0, 16)}{e.resource && ` · ${e.resource}`} · {e.table}
                        </span>
                      </span>
                    </li>
                  ))}
                </ol>
                {example.total > example.events.length && <p className="m-0 text-[12.5px] text-fg-muted">and {plural(example.total - example.events.length, 'more step')}</p>}
              </>
            )}
          </CardBody>
        </Card>

        <div className="flex flex-col gap-4">
          <Card aria-labelledby="steps-h">
            <CardHeader
              id="steps-h"
              title={<span className="inline-flex items-center gap-2">Steps <Pill shape="count">{report.step_count - report.steps.filter((s) => hidden.has(s.step)).length}</Pill></span>}
              subtitle={`Seen in ${plural(report.cases_found, 'case')} tried. Rename a step or leave it out.`}
            />
            <CardBody className="flex max-h-[560px] flex-col gap-1.5 overflow-y-auto">
              {report.steps.map((s) => {
                const off = hidden.has(s.step);
                return (
                  <div key={s.step} className={clsx('flex items-center gap-2', off && 'opacity-50')}>
                    <Input
                      controlClassName="flex-1"
                      aria-label={`Name of step ${s.step}`}
                      title={s.step}
                      disabled={off}
                      placeholder={s.step}
                      value={plan.labels[s.step] ?? s.step}
                      onChange={(e) => rename(s.step, e.target.value)}
                    />
                    {plan.labels[s.step] && plan.labels[s.step] !== s.step && (
                      <span className="max-w-[90px] truncate font-mono text-[12px] text-fg-muted" title={`In your data: ${s.step}`}>{s.step}</span>
                    )}
                    {guessed.includes(s.step) && (
                      <Pill tone="warning" title={`Because ${plan.guessed![s.step].column} is ${plan.guessed![s.step].value}`}>Guess</Pill>
                    )}
                    <span className="w-[96px] whitespace-nowrap text-right text-[12.5px] tabular-nums text-fg-muted">{Math.round((100 * s.cases) / report.cases_found)}% of cases</span>
                    <Button
                      variant="ghost"
                      size="sm"
                      iconOnly
                      aria-label={off ? `Put ${label(s.step)} back` : `Leave out ${label(s.step)}`}
                      icon={off ? <EyeOff size={14} /> : <Eye size={14} />}
                      onClick={() => toggle(s.step)}
                    />
                  </div>
                );
              })}
              {left.length > 0 && <p className="m-0 pt-2 text-[12.5px] text-fg-muted">Left out: {left.map(label).join(', ')}</p>}
            </CardBody>
          </Card>

          <Card aria-labelledby="from-h">
            <CardHeader id="from-h" title="Where it comes from" subtitle={`${plural(plan.tables.length, 'table')}, tied together by the ${plan.case_label}`} />
            <CardBody className="flex flex-col gap-3">
              {plan.tables.map((t, i) => {
                const seen = report.tables[i];
                return (
                  <div key={`${t.table}-${i}`} className="flex flex-col gap-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[13px] font-medium text-fg">{t.table}</span>
                      {seen && <span className="text-[12.5px] text-fg-muted">{seen.cases_found} of {report.cases_tried} cases</span>}
                    </span>
                    {t.why && <span className="text-[13px] text-fg-secondary">{t.why}</span>}
                    <span className="text-[12.5px] text-fg-muted">Case: <span className="font-mono">{t.case_id_column}</span></span>
                    {t.joins.map((j) => (
                      <span key={j.table} className="flex flex-wrap items-center gap-1.5 text-[12.5px] text-fg-muted">
                        <ArrowRight size={12} aria-hidden /> looks up <span className="font-mono">{j.table}</span> by{' '}
                        <span className="font-mono">{j.left_on.join(', ')}</span>
                        {seen && ` (${Math.round(100 * (seen.joins.find((x) => x.table === j.table)?.matched ?? 0))}% found)`}
                      </span>
                    ))}
                  </div>
                );
              })}
            </CardBody>
          </Card>

          {others.length > 0 && (
            <Card aria-labelledby="other-h">
              <CardHeader id="other-h" title="Also in this source" />
              <CardBody className="flex flex-col gap-2.5">
                {others.map((o) => (
                  <div key={o.name} className="flex items-start gap-3">
                    <span className="min-w-0 flex-1 text-[13.5px] text-fg">{o.name}<span className="block text-[12.5px] text-fg-muted">{o.description}</span></span>
                    <OtherButton run={run} goal={`${o.name}. ${o.description}`} />
                  </div>
                ))}
              </CardBody>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}

/** Another process is a search of its own, so this suggestion stays. */
function OtherButton({ run, goal }: { run: DiscoveryRun; goal: string }) {
  const navigate = useNavigate();
  const lock = useWriteLock();
  const addNotification = useUIStore((s) => s.addNotification);
  const [busy, setBusy] = useState(false);
  return (
    <Button
      size="sm"
      variant="secondary"
      lockReason={lock}
      disabled={busy}
      onClick={async () => {
        setBusy(true);
        try {
          const next = await discovery.again(run.id, goal);
          navigate(`/projects/${run.project_id}/discover/${next.id}`);
        } catch (e) {
          addNotification({ type: 'error', title: 'Could not start', message: apiErrorMessage(e, 'Try again.') });
          setBusy(false);
        }
      }}
    >
      Find this one
    </Button>
  );
}
