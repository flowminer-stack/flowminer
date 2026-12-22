import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { connectors as connectorsApi, projects as projectsApi } from '@/api/client';
import type { Connector, Project } from '@/types';
import { Button, ButtonLink, LockNote, Page, PageHeader, useLockProps } from '@/components/ui';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { PageError } from '@/components/common/PageStates';
import { useCanWrite, useUIStore } from '@/store';
import { describeApiError, apiErrorMessage } from '@/utils/apiError';
import { formatDistanceToNow } from 'date-fns';
import { SourceCard } from '@/components/Connectors/SourceCard';
import { useRegistry } from '@/components/Connectors/flow/useFlowData';
import { serverTime } from '@/components/Connectors/catalog';
import { useWriteLock } from '@/store/authStore';

// A project's data (ConnEmpty and ConnSources): the ways to get data in when
// there is none, and the list of connected sources once there are some.

const CHIPS = ['Jira', 'GitHub', 'Zendesk', 'SAP', 'PostgreSQL'];

function GetDataIn({ project, total }: { project: Project; total: number }) {
  const navigate = useNavigate();
  const writeLock = useWriteLock();
  const dropLock = useLockProps(writeLock);
  const sampleLock = useLockProps(writeLock);
  const addNotification = useUIStore((s) => s.addNotification);
  const fileRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [loadingSample, setLoadingSample] = useState(false);

  const sendFile = (file: File | undefined) => {
    if (!file || writeLock) return;
    navigate(`/upload/${project.id}`, { state: { file } });
  };

  const loadSample = async () => {
    if (writeLock) return;
    setLoadingSample(true);
    try {
      const p = await projectsApi.seedSample();
      addNotification({ type: 'success', title: 'Sample loaded', message: `Opened as the project ${p.name}.` });
      navigate(`/projects/${p.id}`);
    } catch (e) {
      addNotification({ type: 'error', title: 'Could not load the sample', message: apiErrorMessage(e, 'Try again.') });
      setLoadingSample(false);
    }
  };

  const more = Math.max(0, total - CHIPS.length);

  return (
    <>
      <section aria-labelledby="in-h" className="flex flex-col gap-3.5 pt-2.5">
        <div className="flex flex-col gap-1">
          <h2 id="in-h" className="m-0 text-[22px] font-semibold tracking-[-0.02em]">
            Get your data in
          </h2>
          <p className="m-0 text-[14px] text-fg-secondary">Pick one way to start. You can add more sources to this project later.</p>
        </div>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(260px,1fr))] gap-3.5">
          <Link
            to={`/projects/${project.id}/connect`}
            className="flex flex-col gap-3 rounded-[14px] border-[1.5px] border-fg bg-surface-2 p-[22px] text-fg no-underline hover:text-fg"
          >
            <span className="flex items-center justify-between gap-2">
              <span className="text-[17px] font-semibold">Connect a system</span>
              <span className="rounded-full bg-success/10 px-2 py-0.5 text-[11px] font-semibold text-success">Stays up to date</span>
            </span>
            <span className="text-[14px] leading-normal text-fg-secondary">
              Pull history straight from Jira, Zendesk, SAP, a database and more. With a ready-made template it takes about three screens.
            </span>
            <span className="flex flex-wrap gap-1.5">
              {CHIPS.map((c) => (
                <span key={c} className="rounded-md bg-tint px-2 py-[3px] text-[12px]">
                  {c}
                </span>
              ))}
              {more > 0 && <span className="rounded-md px-2 py-[3px] text-[12px] text-fg-secondary">+ {more} more</span>}
            </span>
            <span className="mt-auto flex h-[38px] items-center self-start rounded-[9px] bg-ink px-4 text-[14px] font-medium text-ink-fg">
              Choose a system
            </span>
          </Link>

          <div className="flex flex-col gap-3 rounded-[14px] border border-line bg-surface-2 p-[22px]">
            <span className="text-[17px] font-semibold">Upload a file</span>
            <span className="text-[14px] leading-normal text-fg-secondary">A one-off export works fine. CSV, Excel, XES or OCEL.</span>
            <input
              ref={fileRef}
              type="file"
              className="sr-only"
              tabIndex={-1}
              aria-hidden
              accept=".csv,.xes,.xmlocel,.json,.jsonocel,.xlsx,.parquet,.sqlite,.db,.gz"
              onChange={(e) => sendFile(e.target.files?.[0])}
            />
            <button
              type="button"
              {...dropLock.props}
              onClick={() => fileRef.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragging(false);
                sendFile(e.dataTransfer.files?.[0]);
              }}
              className={
                'mt-auto flex flex-col items-center gap-1 rounded-[10px] border-[1.5px] border-dashed px-3 py-[22px] text-fg-secondary transition-colors aria-disabled:opacity-50 ' +
                (dragging ? 'border-fg bg-surface-3' : 'border-fg-faint bg-surface-1 hover:border-fg-muted')
              }
            >
              <span className="text-[14px] font-medium text-fg">Drop a file here</span>
              <span className="text-[12.5px]">or click to browse</span>
              {dropLock.description}
            </button>
          </div>

          <div className="flex flex-col gap-3 rounded-[14px] border border-line bg-surface-2 p-[22px]">
            <span className="text-[17px] font-semibold">Try sample data</span>
            <span className="text-[14px] leading-normal text-fg-secondary">
              Explore first, connect later. The sample opens as its own project, so this one stays empty.
            </span>
            <div className="mt-auto flex flex-col gap-2">
              <button
                type="button"
                disabled={loadingSample}
                {...sampleLock.props}
                onClick={loadSample}
                className="flex h-10 items-center justify-between rounded-[9px] border border-line-strong bg-surface-2 px-3 text-[13.5px] text-fg hover:bg-surface-3 disabled:opacity-50 aria-disabled:opacity-50"
              >
                <span>Order handling (running example)</span>
                <span className="text-fg-muted">{loadingSample ? 'Loading…' : 'Load'}</span>
                {sampleLock.description}
              </button>
            </div>
          </div>
        </div>
      </section>

      <section aria-labelledby="ev-h" className="flex flex-wrap items-center gap-x-8 gap-y-5 rounded-[14px] border border-line bg-surface-2 px-[22px] py-5">
        <div className="flex flex-[1_1_320px] flex-col gap-1.5">
          <h2 id="ev-h" className="m-0 text-[15px] font-semibold">
            What FlowMiner needs: an event log
          </h2>
          <p className="m-0 text-[14px] leading-[1.55] text-fg-secondary">
            Each row says that something happened to a case at a time. That's all: a case ID, an activity and a timestamp. Who did it and what it
            cost are nice extras.
          </p>
        </div>
        <div className="min-w-0 flex-[1_1_440px] overflow-x-auto">
          <table className="w-full min-w-[360px] border-separate border-spacing-0 overflow-hidden rounded-[10px] border border-line-divider text-[13px]">
            <thead>
              <tr className="bg-surface-0 text-left text-[12px]">
                <th scope="col" className="w-[22%] px-3 py-2 font-semibold">Case ID</th>
                <th scope="col" className="w-[38%] px-3 py-2 font-semibold">Activity</th>
                <th scope="col" className="w-[40%] px-3 py-2 font-semibold">Timestamp</th>
              </tr>
            </thead>
            <tbody>
              {[
                ['T-1042', 'Ticket opened', '2026-03-02 09:14'],
                ['T-1042', 'Assigned', '2026-03-02 09:40'],
                ['T-1042', 'Resolved', '2026-03-03 16:02'],
              ].map(([a, b, c]) => (
                <tr key={b}>
                  <td className="border-t border-line-divider px-3 py-[7px] font-mono">{a}</td>
                  <td className="border-t border-line-divider px-3 py-[7px]">{b}</td>
                  <td className="border-t border-line-divider px-3 py-[7px] font-mono">{c}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

export default function ProjectDataPage() {
  const { projectId = '' } = useParams();
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
  const { registry } = useRegistry();
  const [project, setProject] = useState<Project | null>(null);
  const [list, setList] = useState<Connector[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [p, cs] = await Promise.all([projectsApi.get(projectId), connectorsApi.list(projectId)]);
      setProject(p);
      setList(cs);
    } catch (e) {
      setError(describeApiError(e, 'Could not load this project.').message);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  // Keep the list fresh while anything syncs (a scheduled sync can start too).
  const anySyncing = list?.some((c) => c.sync_status === 'syncing');
  useEffect(() => {
    if (!anySyncing) return;
    const t = window.setInterval(() => {
      connectorsApi.list(projectId).then(setList).catch(() => undefined);
    }, 5000);
    return () => window.clearInterval(t);
  }, [anySyncing, projectId]);

  const update = useCallback((c: Connector) => setList((l) => (l ?? []).map((x) => (x.id === c.id ? c : x))), []);
  const removed = useCallback((id: string) => setList((l) => (l ?? []).filter((x) => x.id !== id)), []);

  if (error) return <PageError title="Project data" backTo="/projects" backLabel="Projects" message={error} />;
  if (!project || !list) {
    return (
      <Page width="narrow">
        <LoadingSpinner text="Loading project data…" />
      </Page>
    );
  }

  const empty = list.length === 0;
  const attention = list.filter((c) => c.sync_status === 'failing').length;
  const logs = project.event_log_count ?? 0;
  const subtitle = empty
    ? logs
      ? `${logs} ${logs === 1 ? 'log' : 'logs'} uploaded · no connected sources yet`
      : `Created ${formatDistanceToNow(serverTime(project.created_at), { addSuffix: true })} · no data yet`
    : undefined;

  return (
    <Page width="narrow" gap="md">
      <PageHeader
        breadcrumb={[{ label: 'Projects', to: '/projects' }]}
        title={project.name}
        subtitle={subtitle}
        actions={
          !empty && (
            <>
              {writeLock ? (
                <Button variant="secondary" size="lg" lockReason={writeLock}>
                  Upload a file
                </Button>
              ) : (
                <ButtonLink to={`/upload/${projectId}`} variant="secondary" size="lg" aria-disabled={!canWrite || undefined}>
                  Upload a file
                </ButtonLink>
              )}
              <ButtonLink to={`/projects/${projectId}/discover`} variant="secondary" size="lg">
                Find my process
              </ButtonLink>
              {/* The chooser stays open to locked visitors: it shows what can
                  be connected and says why saving is off. */}
              <ButtonLink to={`/projects/${projectId}/connect`} variant="primary" size="lg">
                Connect a system
              </ButtonLink>
            </>
          )
        }
      />
      <ProjectSubnav projectId={projectId} active="data" />
      {!empty && <LockNote reason={writeLock} />}

      {empty ? (
        <GetDataIn project={project} total={registry?.length ?? 20} />
      ) : (
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="m-0 text-[16px] font-semibold">
              Sources <span className="font-normal text-fg-muted">· each one keeps one event log up to date</span>
            </h2>
            {attention > 0 && (
              <span className="text-[13px] text-fg-secondary">
                {attention} {attention === 1 ? 'needs' : 'need'} attention
              </span>
            )}
          </div>
          <section aria-label="Sources" className="flex flex-col gap-2.5">
            {list.map((c) => (
              <SourceCard key={c.id} connector={c} entry={registry?.find((r) => r.id === c.connector_type)} onChange={update} onDeleted={removed} />
            ))}
          </section>
          <p className="m-0 text-[13px] text-fg-muted">
            Looking for Power BI or Tableau? Sending FlowMiner data out to BI tools lives on the{' '}
            <Link to="/connectors#bi-export" className="text-fg-secondary underline underline-offset-2">
              Connectors page
            </Link>
            .
          </p>
        </>
      )}
      {empty && !canWrite && writeLock && <p className="m-0 text-[13px] text-fg-muted">{writeLock}</p>}
    </Page>
  );
}
