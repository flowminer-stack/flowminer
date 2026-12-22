import { useEffect, useRef, useState, useCallback } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Boxes, RefreshCw, ChevronDown, X, Check, Sparkles, FileSearch, ArrowRight } from 'lucide-react';
import clsx from 'clsx';
import { ocel, projects as projectsApi, eventLogs as logsApi } from '@/api/client';
import { useUIStore } from '@/store';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Button, Card, CardBody, CardHeader, EmptyState, Page, PageHeader, SegmentedControl, Select, controlClasses, useLockProps, LockNote } from '@/components/ui';
import { useWriteLock } from '@/store/authStore';
import ImprovementReport from '@/components/OCPM/ImprovementReport';
import OcelDropZone from '@/components/OCPM/OcelDropZone';
import MultiSelect from '@/components/OCPM/MultiSelect';
import SummaryCards from '@/components/OCPM/SummaryCards';
import OCDFGGraph from '@/components/OCPM/OCDFGGraph';
import OCELInsightsPanel from '@/components/OCPM/OCELInsightsPanel';
import NativeAnalysisHub from '@/components/OCPM/NativeAnalysisHub';
import AnalysisSection from '@/components/OCPM/AnalysisSection';
import { getTypeColor } from '@/components/OCPM/shared';
import type {
  OCELSummary,
  OCDFGResponse,
  EventLog,
  Project,
} from '@/types';
import { plural } from '@/utils/format';

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function OCPMPage() {
  const { eventLogId } = useParams<{ eventLogId?: string }>();
  const navigate = useNavigate();
  // ?tab=analysis&analysis=<id> opens the Analyses tab on one analysis.
  // ?project=<id>&upload=1 (from "Add a log") preselects the project and
  // brings the upload form into view.
  const [searchParams] = useSearchParams();
  const wantedProjectId = searchParams.get('project');
  const wantsUpload = searchParams.get('upload') === '1';
  const uploadFocused = useRef(false);
  const addNotification = useUIStore((s) => s.addNotification);
  // Upload, convert and flatten each create a new log, so the demo and
  // viewers can't use them.
  const lock = useWriteLock();
  const flattenLock = useLockProps(lock);

  // State
  const [uploadLoading, setUploadLoading] = useState(false);
  const [convertLoading, setConvertLoading] = useState(false);
  const [discoverLoading, setDiscoverLoading] = useState(false);

  const [summary, setSummary] = useState<OCELSummary | null>(null);
  // Object types that already have a flattened log open it directly, which
  // also works for demo visitors, who can't create a new one.
  const [flattened, setFlattened] = useState<Record<string, string>>({});
  const [dfg, setDfg] = useState<OCDFGResponse | null>(null);
  // Set when the OCEL in the URL can't be loaded (unknown id, no access).
  const [loadError, setLoadError] = useState<string | null>(null);

  // Top-level page tab: 'overview' | 'analysis' | 'improvements'
  const [pageTab, setPageTab] = useState<'overview' | 'analysis' | 'improvements'>('overview');

  // Projects (upload target, project names in the OCEL list) and every log
  // the user can open: OCEL logs for the list, standard logs to convert.
  const [projectList, setProjectList] = useState<Project[]>([]);
  const [uploadProjectId, setUploadProjectId] = useState('');
  const [allEventLogs, setAllEventLogs] = useState<EventLog[]>([]);
  const [eventLogsLoading, setEventLogsLoading] = useState(false);
  const [selectedEventLogId, setSelectedEventLogId] = useState('');
  const [selectedColumns, setSelectedColumns] = useState<string[]>([]);
  const [eventLogDropdownOpen, setEventLogDropdownOpen] = useState(false);
  const eventLogDropdownRef = useRef<HTMLDivElement>(null);

  // Load all event logs for the convert panel
  useEffect(() => {
    setEventLogsLoading(true);
    projectsApi.list().then(async (projs) => {
      setProjectList(projs);
      setUploadProjectId((cur) => cur || projs.find((p) => p.id === wantedProjectId)?.id || projs[0]?.id || '');
      const results = await Promise.allSettled(
        projs.map((p) => logsApi.list(p.id)),
      );
      const all = results.flatMap((r) => (r.status === 'fulfilled' ? r.value : []));
      setAllEventLogs(all);
      setEventLogsLoading(false);
    }).catch(() => setEventLogsLoading(false));
  }, []);

  // Bring the upload form into view once the projects are known.
  useEffect(() => {
    if (!wantsUpload || eventLogId || eventLogsLoading || uploadFocused.current) return;
    if (projectList.length === 0) return;
    uploadFocused.current = true;
    const select = document.getElementById('ocel-upload-project') as HTMLSelectElement | null;
    if (select && !select.disabled) select.focus();
    else document.getElementById('ocel-up-h')?.scrollIntoView({ block: 'center' });
  }, [wantsUpload, eventLogId, eventLogsLoading, projectList.length]);

  const logName = eventLogId ? allEventLogs.find((l) => l.id === eventLogId)?.name : undefined;
  const logProjectId = eventLogId ? allEventLogs.find((l) => l.id === eventLogId)?.project_id : undefined;
  const projectName = (id: string) => projectList.find((p) => p.id === id)?.name ?? '';
  const ocelLogs = allEventLogs.filter((l) => l.log_type === 'ocel');
  // Only standard logs can be converted; an OCEL log is already object-centric.
  const convertibleLogs = allEventLogs.filter((l) => l.log_type !== 'ocel' && l.status === 'ready');

  // Close event log dropdown on outside click
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (eventLogDropdownRef.current && !eventLogDropdownRef.current.contains(e.target as Node)) {
        setEventLogDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, []);

  const selectedLog = convertibleLogs.find((l) => l.id === selectedEventLogId);
  const columnOptions = selectedLog
    ? [
        selectedLog.case_id_column,
        selectedLog.activity_column,
        selectedLog.timestamp_column,
        selectedLog.resource_column,
        ...(selectedLog.additional_columns ?? []),
      ].filter((c): c is string => Boolean(c))
    : [];

  // ── Handlers ────────────────────────────────────────────────────────────────

  const handleSummaryLoaded = useCallback(async (s: OCELSummary) => {
    setSummary(s);
    setDfg(null);

    setDiscoverLoading(true);
    try {
      const g = await ocel.discover(s.ocel_id);
      setDfg(g);
    } catch (e) {
      addNotification({
        type: 'error',
        title: 'Discovery failed',
        message: e instanceof Error ? e.message : 'Could not discover OC-DFG',
      });
    } finally {
      setDiscoverLoading(false);
    }
  }, [addNotification]);

  // Load the OCEL named in the URL. Uploads and conversions navigate here
  // too, since both are saved as event logs now.
  useEffect(() => {
    setLoadError(null);
    if (!eventLogId) {
      setSummary(null);
      setDfg(null);
      return;
    }
    if (summary?.ocel_id === eventLogId) return;
    let cancelled = false;
    setSummary(null);
    setDfg(null);
    const wantedTab = searchParams.get('tab');
    setPageTab(wantedTab === 'analysis' || wantedTab === 'improvements' ? wantedTab : 'overview');
    setDiscoverLoading(true);
    ocel
      .getSummary(eventLogId)
      .then((s) => {
        if (!cancelled) return handleSummaryLoaded(s);
      })
      .catch((e) => {
        if (cancelled) return;
        const status = e?.response?.status;
        setLoadError(
          status === 404
            ? "This OCEL log doesn't exist, or you don't have access to it."
            : e?.response?.data?.detail ?? (e instanceof Error ? e.message : 'Could not load this OCEL log.'),
        );
        setDiscoverLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleUpload = useCallback(async (file: File) => {
    if (!uploadProjectId) {
      addNotification({ type: 'error', title: 'Choose a project', message: 'OCEL logs are saved in a project. Pick one first.' });
      return;
    }
    setUploadLoading(true);
    try {
      const uploadResult = await ocel.upload(file, uploadProjectId);
      addNotification({ type: 'success', title: 'OCEL uploaded', message: `${plural(uploadResult.event_count, 'event')} loaded` });
      navigate(`/ocpm/${uploadResult.id}`);
    } catch (e) {
      addNotification({
        type: 'error',
        title: 'Upload failed',
        message: e instanceof Error ? e.message : 'Could not upload OCEL file',
      });
    } finally {
      setUploadLoading(false);
    }
  }, [addNotification, navigate, uploadProjectId]);

  const handleConvert = useCallback(async () => {
    if (!selectedEventLogId || selectedColumns.length === 0) return;
    setConvertLoading(true);
    try {
      const convertResult = await ocel.convert(selectedEventLogId, selectedColumns);
      addNotification({
        type: 'success',
        title: 'Converted to OCEL',
        message: `${convertResult.object_types.length} object types. Saved as an OCEL log in the same project.`,
      });
      navigate(`/ocpm/${convertResult.ocel_id}`);
    } catch (e) {
      addNotification({
        type: 'error',
        title: 'Conversion failed',
        message: e instanceof Error ? e.message : 'Could not convert event log',
      });
    } finally {
      setConvertLoading(false);
    }
  }, [selectedEventLogId, selectedColumns, addNotification, navigate]);

  useEffect(() => {
    if (!summary?.ocel_id) {
      setFlattened({});
      return;
    }
    let live = true;
    ocel
      .listFlattened(summary.ocel_id)
      .then((rows) => {
        if (live) setFlattened(Object.fromEntries(rows.map((r) => [r.object_type, r.event_log_id])));
      })
      .catch(() => {
        if (live) setFlattened({});
      });
    return () => {
      live = false;
    };
  }, [summary?.ocel_id]);

  const handleFlatten = useCallback(async (objectType: string) => {
    if (!summary) return;
    const existing = flattened[objectType];
    if (existing) {
      navigate(`/process/${existing}`);
      return;
    }
    try {
      const result = await ocel.flatten(summary.ocel_id, objectType);
      if (result?.event_log_id) {
        navigate(`/process/${result.event_log_id}`);
      } else {
        addNotification({ type: 'info', title: 'Flatten complete', message: `Flattened for "${objectType}"` });
      }
    } catch (e) {
      addNotification({
        type: 'error',
        title: 'Flatten failed',
        message: e instanceof Error ? e.message : 'Could not flatten OCEL',
      });
    }
  }, [summary, flattened, navigate, addNotification]);

  // ── Render ───────────────────────────────────────────────────────────────────

  const typeTiles = summary && (
    <Card aria-labelledby="ocpm-types-h">
      <CardHeader
        id="ocpm-types-h"
        title="Open one object type"
        subtitle="Flattens the log to one case per object of that type and opens it with every analysis: map, variants, bottlenecks, conformance and more."
      />
      <CardBody>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(220px,1fr))] gap-2">
          {flattenLock.description}
          {summary.object_types.map((type) => {
            const count = summary.objects_per_type?.[type] ?? 0;
            return (
              <button
                key={type}
                type="button"
                onClick={() => handleFlatten(type)}
                title={`Open ${type} as its own log`}
                {...(flattened[type] ? {} : flattenLock.props)}
                className="group flex items-center gap-2.5 rounded-[10px] border border-line bg-surface-1 px-3.5 py-2.5 text-left transition-colors hover:border-line-strong hover:bg-surface-3 aria-disabled:cursor-not-allowed aria-disabled:opacity-60 aria-disabled:hover:bg-surface-1"
              >
                <span
                  aria-hidden
                  className="h-2.5 w-2.5 shrink-0 rounded-full"
                  style={{ backgroundColor: getTypeColor(summary.object_types, type) }}
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[14px] font-medium text-fg">{type}</span>
                  <span className="block font-mono text-[12px] text-fg-muted">{plural(count, 'object')}</span>
                </span>
                <ArrowRight size={14} className="shrink-0 text-fg-muted group-hover:text-fg" aria-hidden />
              </button>
            );
          })}
        </div>
        <LockNote reason={lock} className="mt-2.5" />
      </CardBody>
    </Card>
  );

  return (
    <Page>
      <PageHeader
        title={summary ? logName ?? 'Object-centric log' : 'Object-centric logs'}
        breadcrumb={
          summary
            ? logProjectId && projectName(logProjectId)
              ? [
                  { label: 'Projects', to: '/projects' },
                  { label: projectName(logProjectId), to: `/projects/${logProjectId}` },
                  { label: 'Object-centric logs', to: '/ocpm' },
                ]
              : [{ label: 'Object-centric logs', to: '/ocpm' }]
            : [{ label: 'Projects', to: '/projects' }, { label: 'Object-centric logs' }]
        }
        subtitle={
          summary ? (
            <>
              OCEL 2.0 · <span className="font-mono text-[13px]">{summary.object_types.length}</span> object{' '}
              {summary.object_types.length === 1 ? 'type' : 'types'} ·{' '}
              <span className="font-mono text-[13px]">{summary.activities.length}</span>{' '}
              {summary.activities.length === 1 ? 'activity' : 'activities'}
            </>
          ) : (
            <>
              <span className="font-mono text-[12px]">OCEL · OCPM</span> Orders, items and invoices move together. Mine
              them as one log instead of flattening each to its own case.
            </>
          )
        }
        actions={
          summary ? (
            <>
              <Button variant="secondary" size="lg" onClick={() => navigate('/ocpm')} icon={<X size={15} />}>
                Close
              </Button>
              <Button
                variant="primary"
                size="lg"
                icon={<Sparkles size={15} />}
                data-tour="ask-ai"
                onClick={() =>
                  useUIStore.getState().askAI(
                    `What are the most important findings for this OCEL log across its ${summary.object_types.length} object types?`,
                  )
                }
              >
                Ask about this log
              </Button>
            </>
          ) : undefined
        }
      />

      {/* Loading state when auto-loading from event log */}
      {!summary && eventLogId && !loadError && <LoadingSpinner size="lg" text="Loading the OCEL log…" fullPage />}

      {/* The OCEL in the URL couldn't be loaded */}
      {!summary && eventLogId && loadError && (
        <EmptyState
          icon={FileSearch}
          title="OCEL log not found"
          description={loadError}
          action={
            <Button variant="primary" onClick={() => navigate('/ocpm')}>
              Show my OCEL logs
            </Button>
          }
        />
      )}

      {/* Your OCEL logs, across every project you can open */}
      {!summary && !eventLogId && (
        <Card aria-labelledby="ocel-logs-h">
          <CardHeader
            id="ocel-logs-h"
            title="Your OCEL logs"
            subtitle="Object-centric logs in every project you can open."
          />
          {eventLogsLoading ? (
            <p className="m-0 px-5 py-4 text-[13px] text-fg-muted">Loading logs…</p>
          ) : ocelLogs.length === 0 ? (
            <EmptyState
              variant="inline"
              icon={Boxes}
              title="No OCEL logs yet"
              description="Upload an OCEL 2.0 file or convert an event log below."
            />
          ) : (
            <ul className="px-5 pb-1">
              {ocelLogs.map((log) => (
                <li key={log.id} className="border-b border-line-divider last:border-b-0">
                  <Link to={`/ocpm/${log.id}`} className="group flex items-center gap-3 py-3">
                    <Boxes size={15} className="shrink-0 text-fg-muted" aria-hidden />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-mono text-[14px] text-fg group-hover:text-accent-strong">{log.name}</span>
                      <span className="block truncate text-[12px] text-fg-muted">
                        {projectName(log.project_id)}
                        {log.status === 'ready'
                          ? ` · ${plural(log.total_events, 'event')} · ${plural(log.total_cases, 'object')}`
                          : ` · ${log.status}`}
                      </span>
                    </span>
                    <ArrowRight size={14} className="shrink-0 text-fg-muted" aria-hidden />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}

      {/* Entry panels */}
      {!summary && !eventLogId && (
        <div className="flex flex-wrap items-start gap-3.5">
          <Card aria-labelledby="ocel-up-h" className="flex-[1_1_380px]">
            <CardHeader id="ocel-up-h" title="Upload an OCEL file" subtitle="JSON, XML or SQLite in the OCEL 2.0 format." />
            <CardBody className="flex flex-col gap-3">
              <Select
                id="ocel-upload-project"
                label="Save in project"
                value={uploadProjectId}
                onChange={(e) => setUploadProjectId(e.target.value)}
                disabled={projectList.length === 0 || !!lock}
                title={lock ?? undefined}
                placeholder={projectList.length === 0 ? 'Create a project first' : undefined}
                options={projectList.map((p) => ({ value: p.id, label: p.name }))}
              />
              <OcelDropZone onFile={handleUpload} loading={uploadLoading} lock={lock} />
            </CardBody>
          </Card>

          <Card aria-labelledby="ocel-conv-h" className="flex-[1_1_380px]">
            <CardHeader
              id="ocel-conv-h"
              title="Convert an event log"
              subtitle="Pick the columns that name objects. Each one becomes an object type."
            />
            <CardBody className="flex flex-col gap-3">
              <div className="flex flex-col gap-1">
                <span id="ocel-conv-log" className="text-[12px] font-medium text-fg-secondary">Event log</span>
                <div className="relative" ref={eventLogDropdownRef}>
                  <button
                    type="button"
                    aria-labelledby="ocel-conv-log"
                    aria-expanded={eventLogDropdownOpen}
                    onClick={() => setEventLogDropdownOpen((o) => !o)}
                    disabled={eventLogsLoading}
                    className={controlClasses({ className: 'flex items-center justify-between text-left' })}
                  >
                    <span className={clsx('truncate', selectedLog ? 'text-fg' : 'text-fg-muted')}>
                      {eventLogsLoading ? 'Loading event logs…' : selectedLog ? selectedLog.name : 'Choose an event log'}
                    </span>
                    <ChevronDown
                      size={13}
                      className={clsx('ml-2 shrink-0 text-fg-muted transition-transform', eventLogDropdownOpen && 'rotate-180')}
                      aria-hidden
                    />
                  </button>
                  {eventLogDropdownOpen && (
                    <div className="absolute left-0 top-full z-50 mt-1 max-h-60 w-full animate-fade-in overflow-y-auto rounded-[10px] border border-line bg-surface-1 py-1 shadow-lg">
                      {convertibleLogs.length === 0 ? (
                        <p className="m-0 px-3 py-2 text-[12px] text-fg-muted">No ready event logs to convert.</p>
                      ) : (
                        convertibleLogs.map((log) => (
                          <button
                            key={log.id}
                            type="button"
                            onClick={() => {
                              setSelectedEventLogId(log.id);
                              setSelectedColumns([]);
                              setEventLogDropdownOpen(false);
                            }}
                            className={clsx(
                              'flex w-full items-center gap-2 px-3 py-2 text-left text-[13px] hover:bg-surface-3',
                              log.id === selectedEventLogId ? 'font-medium text-fg' : 'text-fg-secondary',
                            )}
                          >
                            {log.id === selectedEventLogId && <Check size={13} className="shrink-0" aria-hidden />}
                            <span className="truncate font-mono">{log.name}</span>
                            <span className="ml-auto shrink-0 text-[12px] text-fg-muted">{projectName(log.project_id)}</span>
                          </button>
                        ))
                      )}
                    </div>
                  )}
                </div>
              </div>

              <div className="flex flex-col gap-1">
                <span className="text-[12px] font-medium text-fg-secondary">Object type columns</span>
                <MultiSelect
                  options={columnOptions}
                  selected={selectedColumns}
                  onChange={setSelectedColumns}
                  placeholder={selectedLog ? 'Choose columns' : 'Choose an event log first'}
                />
                <span className="text-[12px] text-fg-muted">The new OCEL log is saved in the same project as the event log.</span>
              </div>

              <Button
                variant="primary"
                onClick={handleConvert}
                lockReason={lock}
                disabled={!selectedEventLogId || selectedColumns.length === 0 || convertLoading}
                icon={convertLoading ? <RefreshCw size={14} className="animate-spin" /> : undefined}
                className="w-full justify-center"
              >
                {convertLoading ? 'Converting…' : 'Convert to OCEL'}
              </Button>
            </CardBody>
          </Card>
        </div>
      )}

      {/* Results */}
      {summary && (
        <>
          <SummaryCards summary={summary} />

          <SegmentedControl
            label="View"
            variant="muted"
            value={pageTab}
            onChange={setPageTab}
            options={[
              { value: 'overview', label: 'Overview' },
              { value: 'analysis', label: 'Analyses' },
              { value: 'improvements', label: 'What to improve' },
            ]}
          />

          {pageTab === 'overview' && (
            <>
              <Card aria-label="Object-centric process map" className="h-[680px] bg-surface-1 max-sm:h-[520px]">
                {discoverLoading ? (
                  <div className="flex h-full items-center justify-center">
                    <LoadingSpinner size="lg" text="Drawing the object-centric map…" />
                  </div>
                ) : dfg ? (
                  <OCDFGGraph data={dfg} summary={summary} />
                ) : (
                  <EmptyState variant="inline" icon={Boxes} title="No map" description="The object-centric map didn't load for this log." />
                )}
              </Card>

              <OCELInsightsPanel ocelId={summary.ocel_id} />

              {typeTiles}

              <AnalysisSection ocelId={summary.ocel_id} objectTypes={summary.object_types} />
            </>
          )}

          {pageTab === 'analysis' && (
            <NativeAnalysisHub
              ocelId={summary.ocel_id}
              objectTypes={summary.object_types}
              initialId={searchParams.get('analysis') ?? undefined}
            />
          )}

          {pageTab === 'improvements' && <ImprovementReport ocelId={summary.ocel_id} />}
        </>
      )}
    </Page>
  );
}
