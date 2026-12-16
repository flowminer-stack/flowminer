import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Lock, Search } from 'lucide-react';
import clsx from 'clsx';
import type { ConnectorRegistryEntry } from '@/types';
import { Pill } from '@/components/ui';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { COMING_NEXT, GROUP_COPY, GROUP_ORDER, TEMPLATE_NEEDS } from '../catalog';
import { SourceMark, StepList, WizardShell } from '../WizardShell';
import { dataPath, useFlowData } from './useFlowData';
import { FlowError } from './FlowError';
import { useWriteLock } from '@/store/authStore';
import { Callout } from '@/components/patterns';

// Step 1, ConnChoose: templates on top, then every source by group.

const TILE =
  'flex items-center gap-2.5 rounded-[10px] border border-line bg-surface-1 px-3 py-2.5 text-fg no-underline transition-colors hover:border-fg-faint hover:bg-surface-2';

export default function ChooseStep() {
  const writeLock = useWriteLock();
  const { projectId = '' } = useParams();
  const { project, registry, error } = useFlowData(projectId, undefined);
  const [q, setQ] = useState('');
  const query = q.trim().toLowerCase();

  const matches = (text: string) => !query || text.toLowerCase().includes(query);

  const templates = useMemo(
    () => (registry ?? []).filter((r) => r.template && matches(`${r.template.label} ${r.template.description} ${r.label}`)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [registry, query],
  );

  const groups = useMemo(() => {
    const out: { key: string; title: string; tag?: string; tagTone?: 'success' | 'warning' | 'neutral'; note: string; items: ConnectorRegistryEntry[] }[] = [];
    for (const g of GROUP_ORDER) {
      const copy = GROUP_COPY[g];
      const items = (registry ?? []).filter((r) => (r.group ?? 'generic') === g && matches(`${r.label} ${r.description ?? ''} ${copy.title}`));
      if (items.length) out.push({ key: g, ...copy, items });
    }
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [registry, query]);

  const soon = COMING_NEXT.filter((n) => matches(`${n} coming next`));
  const none = registry && !templates.length && !groups.length && !soon.length;

  return (
    <WizardShell
      projectName={project?.name}
      closeTo={dataPath(projectId)}
      stepList={<StepList steps={['source', 'connect']} current="source" more />}
    >
      <div className="mx-auto flex max-w-[1040px] flex-col gap-[22px]">
        <div className="flex flex-col gap-3">
          <h1 className="m-0 text-[26px] font-semibold tracking-[-0.02em]">Where does your process live?</h1>
          <label className="flex h-12 items-center gap-2.5 rounded-xl border border-line-strong bg-surface-2 px-4 text-[15px] text-fg-muted focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent">
            <Search size={18} aria-hidden />
            <input
              type="text"
              aria-label="Search systems"
              placeholder="Search, e.g. Jira, Postgres, invoices…"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              className="min-w-0 flex-1 border-0 bg-transparent text-[15px] text-fg outline-none placeholder:text-fg-muted"
            />
          </label>
        </div>

        {writeLock && (
          <Callout icon={<Lock size={15} />}>
            {writeLock} You can still look through the sources and their setup steps.
          </Callout>
        )}
        {error && <FlowError message={error} />}
        {!registry && !error && <LoadingSpinner text="Loading sources…" />}

        {templates.length > 0 && (
          <section aria-labelledby="tp-h" className="flex flex-col gap-2.5">
            <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1">
              <h2 id="tp-h" className="m-0 text-[15px] font-semibold">
                Fastest: ready-made templates
              </h2>
              <span className="text-[13px] text-fg-secondary">
                Just sign in. Columns are mapped for you, so it's three screens to your map.
              </span>
            </div>
            <div className="grid grid-cols-[repeat(auto-fit,minmax(230px,1fr))] gap-2.5">
              {templates.map((t) => (
                <Link
                  key={t.id}
                  to={`/projects/${projectId}/connect/${t.id}?template=${t.template!.id}`}
                  className="flex flex-col gap-2 rounded-xl border border-line bg-surface-2 p-4 text-fg no-underline transition-colors hover:border-fg-faint"
                >
                  <span className="flex items-center gap-2.5">
                    <SourceMark type={t.id} label={t.label} />
                    <span className="text-[14.5px] font-semibold">{t.template!.label}</span>
                  </span>
                  <span className="text-[13px] leading-[1.45] text-fg-secondary">{t.template!.description}</span>
                  <span className="text-[12px] text-success">{TEMPLATE_NEEDS[t.id] ?? 'Needs: an address and a token'}</span>
                </Link>
              ))}
            </div>
          </section>
        )}

        {groups.map((g) => (
          <section key={g.key} aria-labelledby={`g-${g.key}`} className="flex flex-col gap-2.5">
            <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1.5">
              <h2 id={`g-${g.key}`} className="m-0 text-[15px] font-semibold">
                {g.title}
              </h2>
              {g.tag && (
                <Pill tone={g.tagTone ?? 'neutral'} className="!text-[11px] !font-semibold">
                  {g.tag}
                </Pill>
              )}
              <span className="text-[13px] text-fg-secondary">{g.note}</span>
            </div>
            <div className="grid grid-cols-[repeat(auto-fill,minmax(190px,1fr))] gap-2">
              {g.items.map((i) => (
                <Link key={i.id} to={`/projects/${projectId}/connect/${i.id}`} className={TILE}>
                  <SourceMark type={i.id} label={i.label} />
                  <span className="flex min-w-0 flex-col gap-px">
                    <span className="text-[14px] font-medium">{i.label}</span>
                    <span className="truncate text-[12px] text-fg-muted">{i.description}</span>
                  </span>
                </Link>
              ))}
            </div>
          </section>
        ))}

        {registry && soon.length > 0 && (
          <section aria-labelledby="g-soon" className="flex flex-col gap-2.5">
            <div className="flex flex-wrap items-baseline gap-x-2.5 gap-y-1.5">
              <h2 id="g-soon" className="m-0 text-[15px] font-semibold">
                Coming next
              </h2>
              <Pill className="!bg-surface-4 !text-[11px] !font-semibold">Not yet available</Pill>
            </div>
            <ul className="m-0 grid list-none grid-cols-[repeat(auto-fill,minmax(190px,1fr))] gap-2 p-0">
              {soon.map((n) => (
                <li
                  key={n}
                  aria-disabled="true"
                  className={clsx(TILE, 'border-dashed border-line-strong bg-transparent text-fg-muted hover:border-line-strong hover:bg-transparent')}
                >
                  <span aria-hidden className="flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-lg bg-fg-faint text-[13px] font-bold text-surface-2">
                    {n.charAt(0)}
                  </span>
                  <span className="flex min-w-0 flex-col gap-px">
                    <span className="text-[14px] font-medium">{n}</span>
                    <span className="text-[12px]">Not yet available</span>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {none && (
          <div className="rounded-xl border border-dashed border-fg-faint p-7 text-center text-[14px] text-fg-secondary">
            No system called "{q.trim()}" yet. Try <b className="font-semibold">REST API</b> or{' '}
            <b className="font-semibold">a database</b>, or export a file and{' '}
            <Link to={`/upload/${projectId}`}>upload it</Link>.
          </div>
        )}
      </div>
    </WizardShell>
  );
}
