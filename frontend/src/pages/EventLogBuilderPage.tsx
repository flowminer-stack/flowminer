import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import {
  Upload,
  Plus,
  Trash2,
  ArrowRight,
  Wand2,
  Database,
  GitMerge,
  Link2,
  Info,
  Boxes,
  Package,
  X,
  Sparkles,
  Loader2,
} from 'lucide-react';
import { logBuilder } from '@/api/client';
import type { ProcessRecipe, SuggestMappingResponse } from '@/api/logBuilder';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Button, Card, CardBody, CardHeader, Input, Page, PageHeader, Pill, Select, Table } from '@/components/ui';
import { Callout, SetupFirst, SetupAsideCard, SetupBullets } from '@/components/patterns';
import { useWriteLock } from '@/store/authStore';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import { useUIStore } from '@/store';
import type {
  LogBuilderColumn,
  LogBuilderJoin,
  LogBuilderUploadResponse,
} from '@/types';
import { plural } from '@/utils/format';

type JoinHow = NonNullable<LogBuilderJoin['how']>;

// One uploaded staging table. The first source is the "primary" table; every
// later source carries the join that brings it onto the assembled wide table.
interface SourceTable {
  id: number;
  preview: LogBuilderUploadResponse & { file_name?: string };
  // Join config (ignored for the primary source, index 0).
  joinLeftOn: string;
  joinRightOn: string;
  joinHow: JoinHow;
}

// A column on the assembled wide table, tagged with the source it came from so
// the UI can show provenance. ``name`` already includes any pandas merge suffix.
interface WideColumn extends LogBuilderColumn {
  sourceId: number;
  sourceLabel: string;
  // Original (unsuffixed) column name on its own source. It is used to read sample
  // values when building the joined preview.
  originalName: string;
}

interface EventMapping {
  id: number;
  activity_name: string;
  timestamp_column: string;
}

// Standard = one row per case → a classic (case-centric) event log.
// OCEL = each chosen wide-table column becomes an object type → an
// object-centric event log, navigated to via /ocpm/:id.
type BuildMode = 'standard' | 'ocel';

const KIND_TONES: Record<string, 'info' | 'success' | 'neutral'> = {
  datetime: 'info',
  datetime_like: 'info',
  numeric: 'success',
  text: 'neutral',
};

/** Tag for one column, toned by its data kind. */
function ColumnTag({ name, kind, title }: { name: string; kind: string; title?: string }) {
  return (
    <Pill tone={KIND_TONES[kind] ?? 'neutral'} shape="tag" className="font-mono" title={title}>
      {name}
    </Pill>
  );
}

/** A column chip that toggles on and off. */
function ToggleChip({ on, onClick, title, children }: { on: boolean; onClick: () => void; title?: string; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={on}
      title={title}
      className={`rounded-[6px] border px-2 py-0.5 font-mono text-[12px] transition-colors ${
        on ? 'border-ink bg-ink text-ink-fg' : 'border-line-strong text-fg-secondary hover:bg-surface-3'
      }`}
    >
      {children}
    </button>
  );
}

const JOIN_HOWS: { value: JoinHow; label: string }[] = [
  { value: 'left', label: 'Left (keep all primary rows)' },
  { value: 'inner', label: 'Inner (only matched rows)' },
  { value: 'right', label: 'Right (keep all joined rows)' },
  { value: 'outer', label: 'Outer (keep everything)' },
];

const RIGHT_SUFFIX = '_right';

function sourceLabel(s: SourceTable, index: number): string {
  return s.preview.file_name || `Source ${index + 1}`;
}

export default function EventLogBuilderPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const addNotification = useUIStore((s) => s.addNotification);
  // Uploads and builds write staging files and new logs, so the demo and
  // viewers see the builder with those buttons off.
  const lock = useWriteLock();
  const project = useActiveContextStore((s) => (s.project && s.project.id === projectId ? s.project : null));
  const fileInputRef = useRef<HTMLInputElement>(null);
  const addSourceInputRef = useRef<HTMLInputElement>(null);

  const [sources, setSources] = useState<SourceTable[]>([]);
  const [uploading, setUploading] = useState(false);
  const [building, setBuilding] = useState(false);
  const [logName, setLogName] = useState('Built log');
  const [buildMode, setBuildMode] = useState<BuildMode>('standard');
  const [caseIdColumn, setCaseIdColumn] = useState('');
  // OCEL mode: each selected wide-table column becomes one OCEL object type.
  const [objectTypeColumns, setObjectTypeColumns] = useState<string[]>([]);
  const [resourceColumn, setResourceColumn] = useState<string>('');
  const [events, setEvents] = useState<EventMapping[]>([]);
  const [passthrough, setPassthrough] = useState<string[]>([]);
  const [nextId, setNextId] = useState(1);
  const [nextSourceId, setNextSourceId] = useState(1);

  // ── AI mapping suggestion ────────────────────────────────────────────────────
  const [aiSuggesting, setAiSuggesting] = useState(false);
  const [aiSuggestion, setAiSuggestion] = useState<SuggestMappingResponse | null>(null);
  const [aiSuggestError, setAiSuggestError] = useState<string | null>(null);

  // ── Process content packs (recipes) ─────────────────────────────────────────
  // A recipe pre-fills the builder's process scaffold (events, case id, joins,
  // passthrough columns) using the recipe's *logical* table/column names. The
  // user then maps those onto the columns of their actual uploaded data and the
  // selected recipe id is sent to the backend so it provisions the pack's
  // alerts / KPIs / reference model on a successful build.
  const [recipes, setRecipes] = useState<ProcessRecipe[]>([]);
  const [recipesLoaded, setRecipesLoaded] = useState(false);
  const [selectedRecipeId, setSelectedRecipeId] = useState<string>('');

  const selectedRecipe = useMemo(
    () => recipes.find((r) => r.id === selectedRecipeId) ?? null,
    [recipes, selectedRecipeId],
  );

  useEffect(() => {
    let cancelled = false;
    logBuilder
      .getTemplates()
      .then((rs) => {
        if (!cancelled) setRecipes(rs);
      })
      .catch(() => {
        // Recipes are a best-effort onboarding aid; manual building still works.
      })
      .finally(() => {
        if (!cancelled) setRecipesLoaded(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const isMultiSource = sources.length > 1;

  // Assemble the wide-table column list by sequentially "merging" each source's
  // columns onto the accumulator, mirroring pandas' default ["", "_right"]
  // suffixing so the names match what the backend produces after the joins.
  const wideColumns = useMemo<WideColumn[]>(() => {
    const out: WideColumn[] = [];
    const seen = new Set<string>();
    sources.forEach((s, idx) => {
      const label = sourceLabel(s, idx);
      s.preview.columns.forEach((c) => {
        // Primary source keeps original names; later sources get _right on collision.
        const name = idx > 0 && seen.has(c.name) ? `${c.name}${RIGHT_SUFFIX}` : c.name;
        seen.add(name);
        out.push({ ...c, name, originalName: c.name, sourceId: s.id, sourceLabel: label });
      });
    });
    return out;
  }, [sources]);

  const datetimeColumns = useMemo(
    () => wideColumns.filter((c) => c.kind === 'datetime' || c.kind === 'datetime_like'),
    [wideColumns],
  );

  // Build a client-side preview of the joined wide table from each source's
  // sample rows. This is a best-effort, in-memory left/inner join purely for
  // the UI. the real join happens server-side at build time.
  // NOTE: preview assumes a unique right-hand key (first match wins). When the
  // right key is non-unique, the build step will validate/handle it; this
  // preview does NOT reflect that fan-out.
  const joinedSample = useMemo<{ rows: Record<string, unknown>[]; nonUniqueKeys: boolean }>(() => {
    if (sources.length === 0) return { rows: [], nonUniqueKeys: false };
    let rows: Record<string, unknown>[] = (sources[0].preview.sample_rows || []).map((r) => ({
      ...r,
    }));
    let nonUniqueKeys = false;
    for (let i = 1; i < sources.length; i++) {
      const src = sources[i];
      const leftKey = src.joinLeftOn;
      const rightKey = src.joinRightOn;
      const rightRows = src.preview.sample_rows || [];
      const rightColumns = src.preview.columns.map((c) => c.name);
      // Index right rows by the join key (first match per key, preview only).
      const index = new Map<string, Record<string, unknown>>();
      if (rightKey) {
        for (const rr of rightRows) {
          const k = String((rr as Record<string, unknown>)[rightKey] ?? '');
          if (index.has(k)) {
            nonUniqueKeys = true;
          } else {
            index.set(k, rr as Record<string, unknown>);
          }
        }
      }
      rows = rows.map((lr) => {
        const merged: Record<string, unknown> = { ...lr };
        const match = leftKey && rightKey ? index.get(String(lr[leftKey] ?? '')) : undefined;
        for (const col of rightColumns) {
          const target = col in merged ? `${col}${RIGHT_SUFFIX}` : col;
          merged[target] = match ? (match as Record<string, unknown>)[col] : null;
        }
        return merged;
      });
    }
    return { rows, nonUniqueKeys };
  }, [sources]);

  const resetAll = () => {
    setSources([]);
    setEvents([]);
    setPassthrough([]);
    setCaseIdColumn('');
    setObjectTypeColumns([]);
    setResourceColumn('');
    setNextId(1);
    setNextSourceId(1);
    setLogName('Built log');
    setSelectedRecipeId('');
    setAiSuggestion(null);
    setAiSuggestError(null);
  };

  // Apply a content pack: pre-fill the editable process scaffold from the
  // recipe. The recipe uses logical column names (e.g. "case_id", "po_created_at")
  // which the user re-points to their own uploaded columns. Recipes are
  // case-centric, so applying one also switches to standard build mode.
  const applyRecipe = (recipe: ProcessRecipe) => {
    setSelectedRecipeId(recipe.id);
    setBuildMode('standard');
    setLogName(recipe.process_name || 'Built log');
    setCaseIdColumn(recipe.case_id_column || '');
    const mappedEvents = recipe.events.map((e, i) => ({
      id: i + 1,
      activity_name: e.activity_name,
      timestamp_column: e.timestamp_column,
    }));
    setEvents(mappedEvents);
    setNextId(mappedEvents.length + 1);
    // additional_columns is a {column: role} map of extra fields the pack carries
    // through to the log; seed them as passthrough columns.
    setPassthrough(Object.keys(recipe.additional_columns || {}));
    // First event with a resource column hints the resource designation.
    const resHint = recipe.events.find((e) => e.resource_column)?.resource_column;
    if (resHint) setResourceColumn(resHint);
  };

  const clearRecipe = () => {
    setSelectedRecipeId('');
  };

  // Apply an AI suggestion's output: pre-fill case_id, resource, and event rows.
  // Called both automatically (after primary upload, standard mode, no recipe)
  // and manually via the "Suggest mapping with AI" button.
  const applySuggestion = (s: SuggestMappingResponse, currentWideColumns: WideColumn[]) => {
    const colNames = new Set(currentWideColumns.map((c) => c.name));
    if (s.case_id_column && colNames.has(s.case_id_column)) {
      setCaseIdColumn(s.case_id_column);
    }
    if (s.resource_column && colNames.has(s.resource_column)) {
      setResourceColumn(s.resource_column);
    }
    // Timestamp-ish columns suggested by the AI as event timestamps.
    // activity_column from the AI maps to the activity_name label; timestamp to
    // the timestamp column. If the AI only named a timestamp column we fall back
    // to using the datetime columns (same as the manual heuristic).
    const tsColName = s.timestamp_column && colNames.has(s.timestamp_column)
      ? s.timestamp_column
      : null;
    const actColName = s.activity_column && colNames.has(s.activity_column)
      ? s.activity_column
      : null;

    if (tsColName) {
      const mapped: EventMapping[] = [
        {
          id: 1,
          activity_name: actColName ? humanize(actColName) : humanize(tsColName),
          timestamp_column: tsColName,
        },
      ];
      // Supplement with remaining datetime columns (up to 6 total).
      const dtCols = currentWideColumns.filter(
        (c) => (c.kind === 'datetime' || c.kind === 'datetime_like') && c.name !== tsColName,
      );
      dtCols.slice(0, 5).forEach((c, i) => {
        mapped.push({ id: i + 2, activity_name: humanize(c.name), timestamp_column: c.name });
      });
      setEvents(mapped);
      setNextId(mapped.length + 1);
    }
  };

  // Call /log-builder/suggest-mapping and, if in standard mode with no recipe,
  // auto-apply the result. Otherwise just store it so the user can apply it.
  const callSuggestMapping = async (
    stagingPath: string,
    currentWideColumns: WideColumn[],
    autoApply: boolean,
  ) => {
    setAiSuggesting(true);
    setAiSuggestError(null);
    try {
      const suggestion = await logBuilder.suggestMapping({ staging_path: stagingPath });
      setAiSuggestion(suggestion);
      if (autoApply) {
        applySuggestion(suggestion, currentWideColumns);
      }
    } catch (err: unknown) {
      setAiSuggestError(errMsg(err));
    } finally {
      setAiSuggesting(false);
    }
  };

  // Upload the very first (primary) source and auto-suggest a mapping.
  const handleUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    // Clear any previous AI suggestion state when a new file is uploaded.
    setAiSuggestion(null);
    setAiSuggestError(null);
    try {
      const r = await logBuilder.uploadRaw(file);
      const sid = nextSourceId;
      const newSource: SourceTable = { id: sid, preview: r, joinLeftOn: '', joinRightOn: '', joinHow: 'left' };
      setSources([newSource]);
      setNextSourceId(sid + 1);

      // When a content pack is active its process scaffold takes precedence.
      // Don't overwrite the recipe's events/case-id with auto-detection.
      if (selectedRecipeId) return;

      // Build the wide-column list for the new single source (mirrors wideColumns memo).
      const initialWideColumns: WideColumn[] = r.columns.map((c) => ({
        ...c,
        sourceId: sid,
        sourceLabel: file.name || `Source 1`,
        originalName: c.name,
      }));

      if (buildMode === 'standard') {
        // Fire AI suggestion and auto-apply in standard mode (no recipe).
        // The heuristic fallback is handled server-side; we never block the upload.
        void callSuggestMapping(r.staging_path, initialWideColumns, true);
      } else {
        // OCEL mode: still seed a simple heuristic so the user has something to start with.
        const tsCols = r.columns.filter((c) => c.kind === 'datetime' || c.kind === 'datetime_like');
        const mapped = tsCols.slice(0, 6).map((c, i) => ({
          id: i + 1,
          activity_name: humanize(c.name),
          timestamp_column: c.name,
        }));
        setEvents(mapped);
        setNextId(mapped.length + 1);
      }
    } catch (err: unknown) {
      addNotification({ type: 'error', title: 'Upload failed', message: errMsg(err) });
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  // Upload an additional source to join onto the assembled table.
  const handleAddSource = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploading(true);
    try {
      const r = await logBuilder.uploadRaw(file);
      const sid = nextSourceId;
      // Auto-suggest join keys: find a column the new source shares with the
      // current assembled table (matched by original/unsuffixed name). The
      // left key must use the wide-table name (which may carry a _right suffix
      // from a previous join), not the original source name.
      const sharedRight = r.columns.find((c) =>
        wideColumns.some((wc) => wc.originalName === c.name),
      );
      const sharedLeftWide = sharedRight
        ? wideColumns.find((wc) => wc.originalName === sharedRight.name)
        : undefined;
      setSources((prev) => [
        ...prev,
        {
          id: sid,
          preview: r,
          joinLeftOn: sharedLeftWide?.name ?? '',
          joinRightOn: sharedRight?.name ?? '',
          joinHow: 'left',
        },
      ]);
      setNextSourceId(sid + 1);
    } catch (err: unknown) {
      addNotification({ type: 'error', title: 'Upload failed', message: errMsg(err) });
    } finally {
      setUploading(false);
      if (addSourceInputRef.current) addSourceInputRef.current.value = '';
    }
  };

  const removeSource = (id: number) => {
    setSources((prev) => {
      const next = prev.filter((s) => s.id !== id);
      // If the primary was removed, fall back to a full reset for simplicity.
      if (next.length === 0) return [];
      return next;
    });
  };

  const updateJoin = (id: number, field: 'joinLeftOn' | 'joinRightOn' | 'joinHow', value: string) =>
    setSources((prev) =>
      prev.map((s) =>
        s.id === id
          ? { ...s, [field]: field === 'joinHow' ? (value as JoinHow) : value }
          : s,
      ),
    );

  const addEvent = () => {
    setEvents([...events, { id: nextId, activity_name: '', timestamp_column: '' }]);
    setNextId(nextId + 1);
  };

  const removeEvent = (id: number) => setEvents(events.filter((e) => e.id !== id));

  const updateEvent = (id: number, field: keyof EventMapping, value: string) =>
    setEvents(events.map((e) => (e.id === id ? { ...e, [field]: value } : e)));

  const togglePassthrough = (col: string) =>
    setPassthrough((p) => (p.includes(col) ? p.filter((c) => c !== col) : [...p, col]));

  const toggleObjectType = (col: string) =>
    setObjectTypeColumns((p) => (p.includes(col) ? p.filter((c) => c !== col) : [...p, col]));

  // Every additional source must have valid join keys before we can build.
  const joinsConfigured = sources
    .slice(1)
    .every((s) => s.joinLeftOn && s.joinRightOn);

  const isOcel = buildMode === 'ocel';

  // Designation differs by mode: standard needs a single case id, OCEL needs at
  // least one object-type column. Activity + timestamp (events) are required in
  // both modes.
  const designationReady = isOcel ? objectTypeColumns.length > 0 : !!caseIdColumn;

  const canBuild =
    sources.length > 0 &&
    joinsConfigured &&
    designationReady &&
    events.length > 0 &&
    events.every((e) => e.activity_name && e.timestamp_column) &&
    !!logName;

  const handleBuild = async () => {
    if (!canBuild || !projectId || sources.length === 0) return;
    setBuilding(true);
    try {
      const primary = sources[0];
      const additional = sources.slice(1);
      // additional_sources is indexed 0-based; join.right_source references it.
      const additional_sources = additional.map((s) => s.preview.staging_path);
      const joins: LogBuilderJoin[] = additional.map((s, i) => ({
        right_source: i,
        left_on: [s.joinLeftOn],
        right_on: [s.joinRightOn],
        how: s.joinHow,
      }));

      const r = await logBuilder.build({
        project_id: projectId,
        name: logName,
        staging_path: primary.preview.staging_path,
        events: events.map((e) => ({
          activity_name: e.activity_name,
          timestamp_column: e.timestamp_column,
        })),
        resource_column: resourceColumn || null,
        passthrough_columns: passthrough,
        ...(isMultiSource ? { additional_sources, joins } : {}),
        ...(isOcel
          ? // OCEL mode: case_id is ignored server-side; designate object types.
            { ocel_mode: true, object_type_columns: objectTypeColumns }
          : {
              case_id_column: caseIdColumn,
              // Recipes are case-centric; only attach in standard mode.
              ...(selectedRecipeId ? { recipe_id: selectedRecipeId } : {}),
            }),
      });

      if (isOcel) {
        const ocelId = r.ocel_id;
        if (!ocelId) throw new Error('Build succeeded but no OCEL id was returned');
        addNotification({
          type: 'success',
          title: `Built OCEL: ${plural(r.event_count ?? 0, 'event')} · ${plural(r.object_count ?? 0, 'object')}`,
        });
        navigate(`/ocpm/${ocelId}`);
      } else {
        addNotification({ type: 'success', title: `Built event log: ${plural(r.total_events ?? 0, 'event')}` });
        // Surface what the content pack provisioned, if anything.
        if (r.recipe_applied) {
          const { alerts_created, kpis_created, reference_model_attached } = r.recipe_applied;
          const packName = selectedRecipe?.process_name ?? 'content pack';
          const parts = [`${alerts_created} alert${alerts_created === 1 ? '' : 's'}`, `${kpis_created} KPI${kpis_created === 1 ? '' : 's'}`];
          addNotification({
            type: 'success',
            title: `Applied ${packName}`,
            message: `Created ${parts.join(' + ')}${reference_model_attached ? ' · reference model attached for conformance' : ''}.`,
            duration: 8000,
          });
        }
        navigate(`/process/${r.event_log_id}`);
      }
    } catch (err: unknown) {
      addNotification({ type: 'error', title: 'Build failed', message: errMsg(err) });
    } finally {
      setBuilding(false);
    }
  };

  if (uploading) return <LoadingSpinner size="lg" text="Uploading…" fullPage />;

  const primary = sources[0];
  const breadcrumb = project
    ? [{ label: 'Projects', to: '/projects' }, { label: project.name, to: `/projects/${project.id}` }]
    : undefined;

  return (
    <Page gap="md">
      <PageHeader
        breadcrumb={breadcrumb}
        title="Log builder"
        subtitle="Turn wide tables with a timestamp column per step into a standard or object-centric (OCEL) event log."
        actions={
          primary ? (
            <Button variant="secondary" size="lg" onClick={resetAll}>
              Start over
            </Button>
          ) : undefined
        }
      />
      {projectId && <ProjectSubnav projectId={projectId} active="builder" className="" />}

      {!primary ? (
        <SetupFirst
          id="builder-h"
          title="Build a log from a wide table"
          description="Use this when your data has one row per case and a column for each step's time, like an orders export with created at, approved at and shipped at columns."
          steps={[
            {
              title: 'Upload the main table',
              hint: 'CSV, Parquet or Excel. One row per case.',
              children: (
                <div className="flex flex-col items-start">
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept=".csv,.parquet,.xlsx,.xls"
                    onChange={handleUpload}
                    className="hidden"
                  />
                  <Button
                    variant="primary"
                    onClick={() => fileInputRef.current?.click()}
                    lockReason={lock}
                    icon={<Upload size={14} />}
                  >
                    Choose file
                  </Button>
                  {lock && <p className="m-0 mt-2 text-[12px] text-fg-muted">{lock}</p>}
                </div>
              ),
            },
            { title: 'Join more tables', hint: 'Optional. Add line items, invoices or users and pick the key to join on.' },
            { title: 'Map the steps', hint: 'Name each event and pick its timestamp column, or let the AI suggest a mapping.' },
            { title: 'Build', hint: 'FlowMiner writes a new event log into this project and opens it.' },
          ]}
          aside={
            <SetupAsideCard title="What you get">
              <SetupBullets
                items={[
                  'A standard log with one case id, or an OCEL log with an object type per column',
                  'Resource and extra columns carried over as attributes',
                  'Optional content pack with ready-made alerts, KPIs and a reference model',
                ]}
              />
            </SetupAsideCard>
          }
        />
      ) : (
        <>
          {/* ── Step 1: Sources ─────────────────────────────────────────── */}
          <Card aria-labelledby="src-h">
            <CardHeader
              id="src-h"
              title={
                <span className="inline-flex items-center gap-2">
                  Source tables
                  {isMultiSource && <Pill shape="count">{sources.length}</Pill>}
                </span>
              }
              subtitle="The first table is the primary one. Each table after it joins onto what came before."
              action={
                <>
                  <input
                    ref={addSourceInputRef}
                    type="file"
                    accept=".csv,.parquet,.xlsx,.xls"
                    onChange={handleAddSource}
                    className="hidden"
                  />
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => addSourceInputRef.current?.click()}
                    lockReason={lock}
                    icon={<Plus size={13} />}
                  >
                    Add a table
                  </Button>
                </>
              }
            />

            <CardBody className="flex flex-col gap-3">
              {sources.map((s, idx) => (
                <div key={s.id}>
                  {idx > 0 && (
                    <JoinEditor
                      source={s}
                      // Columns available on the left (assembled-so-far) table.
                      leftColumns={wideColumns.filter((c) =>
                        sources.slice(0, idx).some((ps) => ps.id === c.sourceId),
                      )}
                      onChange={(field, value) => updateJoin(s.id, field, value)}
                    />
                  )}
                  <div className="rounded-[10px] border border-line bg-surface-1 p-3.5">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2.5">
                        <Pill shape="tag">{idx === 0 ? 'Primary' : `Table ${idx + 1}`}</Pill>
                        <div className="min-w-0">
                          <div className="truncate font-mono text-[13px] text-fg">{sourceLabel(s, idx)}</div>
                          <div className="text-[12px] text-fg-muted">
                            <span className="font-mono">{s.preview.total_rows.toLocaleString()}</span> rows ·{' '}
                            <span className="font-mono">{s.preview.columns.length}</span> columns
                          </div>
                        </div>
                      </div>
                      {idx > 0 && (
                        <Button
                          variant="ghost"
                          size="sm"
                          iconOnly
                          aria-label={`Remove ${sourceLabel(s, idx)}`}
                          title="Remove this table"
                          onClick={() => removeSource(s.id)}
                          icon={<Trash2 size={14} />}
                        />
                      )}
                    </div>
                    <div className="mt-2.5 flex flex-wrap gap-1">
                      {s.preview.columns.slice(0, 16).map((c) => (
                        <ColumnTag key={c.name} name={c.name} kind={c.kind} title={`${c.kind} · ${c.nunique} unique`} />
                      ))}
                      {s.preview.columns.length > 16 && (
                        <Pill shape="tag">+{s.preview.columns.length - 16} more</Pill>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </CardBody>
          </Card>

          {/* ── Step 2: Wide-table preview ──────────────────────────────── */}
          <Card aria-labelledby="wide-h">
            <CardHeader
              id="wide-h"
              title={isMultiSource ? 'Joined table' : 'Table preview'}
              subtitle={
                <>
                  <span className="font-mono">{wideColumns.length}</span> columns
                  {isMultiSource && ' · joined from sample rows, the full join runs when you build'}
                </>
              }
            />
            {isMultiSource && joinedSample.nonUniqueKeys && (
              <Callout tone="warning" className="mx-5 mt-3">
                The join key on the right is not unique in the sample, so the preview shows only the first match per key.
              </Callout>
            )}
            <Table minWidth={Math.min(14, wideColumns.length) * 130}>
              <thead>
                <tr>
                  {wideColumns.slice(0, 14).map((c) => (
                    <th key={c.name} scope="col" className="align-top">
                      <div className="font-mono text-[12px] font-medium text-fg">{c.name}</div>
                      <div className="mt-1 flex items-center gap-1 font-normal">
                        <Pill tone={KIND_TONES[c.kind] ?? 'neutral'} shape="tag">{c.kind}</Pill>
                        <span className="font-mono text-[11px]">{c.nunique} unique</span>
                      </div>
                      {isMultiSource && <div className="mt-0.5 truncate text-[11px] font-normal">{c.sourceLabel}</div>}
                    </th>
                  ))}
                  {wideColumns.length > 14 && <th scope="col">+{wideColumns.length - 14}</th>}
                </tr>
              </thead>
              <tbody>
                {joinedSample.rows.slice(0, 6).map((row, i) => (
                  <tr key={i}>
                    {wideColumns.slice(0, 14).map((c) => (
                      <td key={c.name} className="whitespace-nowrap font-mono text-[12px]">
                        {String(row[c.name] ?? '').slice(0, 40)}
                      </td>
                    ))}
                    {wideColumns.length > 14 && <td>…</td>}
                  </tr>
                ))}
              </tbody>
            </Table>
          </Card>

          {/* ── Content pack (recipe) picker ────────────────────────────── */}
          {recipesLoaded && recipes.length > 0 && (
            <Card aria-labelledby="pack-h">
              <CardHeader
                id="pack-h"
                title={
                  <span className="inline-flex items-center gap-2">
                    <Package size={15} className="text-fg-muted" aria-hidden />
                    Start from a content pack
                    {selectedRecipe && <Pill tone="info">{selectedRecipe.category}</Pill>}
                  </span>
                }
                subtitle="A pack fills in the events, case id and extra columns below with its own column names. Point each one at your columns. The pack's alerts, KPIs and reference model are added when you build."
              />
              <CardBody>
              <div className="flex flex-wrap items-center gap-2">
                <Select
                  aria-label="Content pack"
                  className="min-w-[260px] flex-1"
                  value={selectedRecipeId}
                  onChange={(e) => {
                    const next = recipes.find((r) => r.id === e.target.value);
                    if (next) applyRecipe(next);
                    else clearRecipe();
                  }}
                >
                  <option value="">No pack, map it myself</option>
                  {recipes.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.process_name}
                      {r.connector_type ? ` · ${r.connector_type}` : ''}
                    </option>
                  ))}
                </Select>
                {selectedRecipe && (
                  <Button variant="ghost" size="sm" onClick={clearRecipe} title="Drop the pack and map it yourself" icon={<X size={13} />}>
                    Clear pack
                  </Button>
                )}
              </div>

              {selectedRecipe && (
                <div className="mt-3 flex flex-col gap-2 rounded-[10px] border border-line bg-surface-1 p-3.5">
                  {selectedRecipe.description && (
                    <p className="m-0 text-[13px] text-fg-secondary">{selectedRecipe.description}</p>
                  )}
                  <div>
                    <div className="mb-1 text-[12px] font-medium text-fg-muted">Tables this pack expects</div>
                    <div className="flex flex-wrap gap-1.5">
                      {selectedRecipe.required_tables.map((t) => (
                        <Pill
                          key={t.name}
                          shape="tag"
                          className="font-mono"
                          title={`${t.role}${t.description ? `: ${t.description}` : ''}${t.source_hint ? ` · ${t.source_hint}` : ''}`}
                        >
                          {t.name}
                        </Pill>
                      ))}
                    </div>
                    <p className="m-0 mt-1.5 flex items-start gap-1.5 text-[12px] text-fg-muted">
                      <Info size={13} className="mt-0.5 shrink-0" aria-hidden /> Upload these tables above, then point the case
                      id, events and join keys below at your own column names.
                    </p>
                  </div>
                  {selectedRecipe.sample_kpis.length > 0 && (
                    <p className="m-0 text-[12px] text-fg-muted">KPIs in the pack: {selectedRecipe.sample_kpis.join(', ')}</p>
                  )}
                  {selectedRecipe.notes && (
                    <p className="m-0 text-[12px] text-fg-muted">{selectedRecipe.notes}</p>
                  )}
                </div>
              )}
              </CardBody>
            </Card>
          )}

          {/* ── Step 3: Mapping + events ────────────────────────────────── */}
          <div className="flex flex-wrap items-start gap-3.5">
            <Card aria-labelledby="cfg-h" className="flex-[1_1_420px]">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-divider px-5 py-3.5">
                <h2 id="cfg-h" className="m-0 text-[16px] font-semibold text-fg">Settings</h2>
                {/* AI suggest button, standard mode only, no active recipe */}
                {!isOcel && !selectedRecipeId && sources.length > 0 && (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => callSuggestMapping(sources[0].preview.staging_path, wideColumns, true)}
                    disabled={aiSuggesting}
                    title="Let the AI fill in the column mapping"
                    icon={aiSuggesting ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
                  >
                    {aiSuggesting ? 'Suggesting…' : 'Suggest a mapping'}
                  </Button>
                )}
              </div>

              {/* AI suggestion feedback strip */}
              {!isOcel && !selectedRecipeId && (aiSuggestion || aiSuggestError) && (
                <Callout
                  tone={aiSuggestError ? 'warning' : 'info'}
                  icon={aiSuggestError ? <Info size={14} /> : <Sparkles size={14} />}
                  className="mx-5 mt-3"
                >
                  {aiSuggestError
                    ? `The suggestion didn't work. ${aiSuggestError}`
                    : aiSuggestion
                      ? `${aiSuggestion.source === 'llm' ? 'The AI' : 'A rule of thumb'} suggested this, ${Math.round((aiSuggestion.confidence ?? 0) * 100)}% sure. ${aiSuggestion.rationale}`
                      : null}
                </Callout>
              )}

              <div className="flex flex-col gap-3.5 px-5 py-4">
                <Field label="Log type">
                  <div className="grid grid-cols-2 gap-2">
                    {(
                      [
                        { mode: 'standard' as const, icon: Database, label: 'Standard log', hint: 'One case id' },
                        { mode: 'ocel' as const, icon: Boxes, label: 'Object-centric (OCEL)', hint: 'Several object types' },
                      ]
                    ).map(({ mode, icon: Icon, label, hint }) => {
                      const active = buildMode === mode;
                      return (
                        <button
                          key={mode}
                          type="button"
                          onClick={() => setBuildMode(mode)}
                          aria-pressed={active}
                          className={`flex flex-col items-start gap-0.5 rounded-[10px] border px-3 py-2.5 text-left transition-colors ${
                            active
                              ? 'border-ink bg-tint text-fg'
                              : 'border-line-strong text-fg-secondary hover:bg-surface-3'
                          }`}
                        >
                          <span className="flex items-center gap-1.5 text-[13px] font-medium">
                            <Icon size={14} aria-hidden /> {label}
                          </span>
                          <span className="text-[12px] text-fg-muted">{hint}</span>
                        </button>
                      );
                    })}
                  </div>
                </Field>
                <Field label="Name of the new log">
                  <Input aria-label="Name of the new log" value={logName} onChange={(e) => setLogName(e.target.value)} />
                </Field>
                {isOcel ? (
                  <Field label="Object types" help="Each column you pick becomes one object type. OCEL logs have no single case id.">
                    <div className="flex flex-wrap gap-1">
                      {wideColumns.map((c) => {
                        const sel = objectTypeColumns.includes(c.name);
                        return (
                          <ToggleChip
                            key={c.name}
                            on={sel}
                            onClick={() => toggleObjectType(c.name)}
                            title={isMultiSource ? c.sourceLabel : undefined}
                          >
                            {c.name}
                          </ToggleChip>
                        );
                      })}
                    </div>
                    {objectTypeColumns.length > 0 && (
                      <p className="m-0 mt-1.5 text-[12px] text-fg-muted">
                        {objectTypeColumns.length} object type
                        {objectTypeColumns.length === 1 ? '' : 's'} selected
                      </p>
                    )}
                  </Field>
                ) : (
                  <Field
                    label="Case id column"
                    hint={
                      aiSuggestion?.case_id_column === caseIdColumn && caseIdColumn
                        ? 'AI suggested'
                        : undefined
                    }
                  >
                    <Select
                      aria-label="Case id column"
                      value={caseIdColumn}
                      onChange={(e) => setCaseIdColumn(e.target.value)}
                    >
                      <option value="">Choose a column</option>
                      {wideColumns.map((c) => (
                        <option key={c.name} value={c.name}>
                          {c.name}
                          {isMultiSource ? ` (${c.sourceLabel})` : ''}
                        </option>
                      ))}
                    </Select>
                  </Field>
                )}
                <Field
                  label="Resource column"
                  help="Optional. Who or what did the step."
                  hint={
                    aiSuggestion?.resource_column === resourceColumn && resourceColumn
                      ? 'AI suggested'
                      : undefined
                  }
                >
                  <Select
                    aria-label="Resource column"
                    value={resourceColumn}
                    onChange={(e) => setResourceColumn(e.target.value)}
                  >
                    <option value="">None</option>
                    {wideColumns.map((c) => (
                      <option key={c.name} value={c.name}>
                        {c.name}
                        {isMultiSource ? ` (${c.sourceLabel})` : ''}
                      </option>
                    ))}
                  </Select>
                </Field>
                <Field label="Extra columns" help="Optional. Carried over to every event as attributes.">
                  <div className="flex flex-wrap gap-1">
                    {wideColumns
                      .filter(
                        (c) => c.name !== caseIdColumn && !events.find((e) => e.timestamp_column === c.name),
                      )
                      .map((c) => {
                        const sel = passthrough.includes(c.name);
                        return (
                          <ToggleChip key={c.name} on={sel} onClick={() => togglePassthrough(c.name)}>
                            {c.name}
                          </ToggleChip>
                        );
                      })}
                  </div>
                </Field>
              </div>
            </Card>

            <Card aria-labelledby="ev-h" className="flex-[1_1_420px]">
              <CardHeader
                id="ev-h"
                title="Events"
                subtitle="One per step: its name and the column with its time."
                action={
                  <Button variant="secondary" size="sm" onClick={addEvent} icon={<Plus size={13} />}>
                    Add event
                  </Button>
                }
              />
              <div className="flex flex-col gap-2 px-5 py-4">
                {events.length === 0 && (
                  <p className="m-0 py-4 text-center text-[13px] text-fg-muted">No events yet. Add one for each step.</p>
                )}
                {events.map((ev) => (
                  <div key={ev.id} className="flex flex-wrap items-center gap-2 rounded-[10px] border border-line bg-surface-1 p-2">
                    <Input
                      controlClassName="min-w-[140px] flex-1"
                      aria-label="Activity name"
                      placeholder="Activity name"
                      value={ev.activity_name}
                      onChange={(e) => updateEvent(ev.id, 'activity_name', e.target.value)}
                    />
                    <ArrowRight size={14} className="text-fg-muted" aria-hidden />
                    <Select
                      className="min-w-[140px] flex-1"
                      aria-label="Timestamp column"
                      value={ev.timestamp_column}
                      onChange={(e) => updateEvent(ev.id, 'timestamp_column', e.target.value)}
                    >
                      <option value="">Timestamp column</option>
                      {datetimeColumns.map((c) => (
                        <option key={c.name} value={c.name}>
                          {c.name}
                          {isMultiSource ? ` (${c.sourceLabel})` : ''}
                        </option>
                      ))}
                    </Select>
                    <Button
                      variant="ghost"
                      size="sm"
                      iconOnly
                      aria-label={`Remove ${ev.activity_name || 'event'}`}
                      onClick={() => removeEvent(ev.id)}
                      icon={<Trash2 size={14} />}
                    />
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <div className="flex flex-wrap items-center justify-end gap-3">
            {!joinsConfigured && (
              <span className="text-[13px] text-warning">Set the join keys for every added table.</span>
            )}
            {joinsConfigured && isOcel && objectTypeColumns.length === 0 && (
              <span className="text-[13px] text-warning">Pick at least one object type column.</span>
            )}
            <Button
              variant="primary"
              size="lg"
              onClick={handleBuild}
              lockReason={lock}
              disabled={!canBuild || building}
              icon={isOcel ? <Boxes size={15} /> : <Wand2 size={15} />}
            >
              {building ? 'Building…' : isOcel ? 'Build OCEL log' : 'Build event log'}
            </Button>
          </div>
        </>
      )}
    </Page>
  );
}

// Visual join editor: left table.column = right table.column, with join type.
function JoinEditor({
  source,
  leftColumns,
  onChange,
}: {
  source: SourceTable;
  leftColumns: WideColumn[];
  onChange: (field: 'joinLeftOn' | 'joinRightOn' | 'joinHow', value: string) => void;
}) {
  return (
    <div className="relative mb-2 ml-3 rounded-[10px] border border-dashed border-line-strong bg-surface-1 p-3">
      <div className="mb-2 flex items-center gap-1.5 text-[12px] font-medium text-fg-secondary">
        <GitMerge size={13} aria-hidden /> Join on
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-1">
          <span className="text-[12px] text-fg-muted">Tables above</span>
          <Select
            size="sm"
            aria-label="Join column on the tables above"
            value={source.joinLeftOn}
            onChange={(e) => onChange('joinLeftOn', e.target.value)}
          >
            <option value="">Column</option>
            {leftColumns.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </Select>
        </div>
        <Link2 size={14} className="text-fg-muted" aria-hidden />
        <div className="flex items-center gap-1">
          <span className="max-w-[140px] truncate font-mono text-[12px] text-fg-muted">
            {source.preview.file_name || 'New table'}
          </span>
          <Select
            size="sm"
            aria-label="Join column on this table"
            value={source.joinRightOn}
            onChange={(e) => onChange('joinRightOn', e.target.value)}
          >
            <option value="">Column</option>
            {source.preview.columns.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name}
              </option>
            ))}
          </Select>
        </div>
        <Select
          size="sm"
          className="ml-auto"
          aria-label="Join type"
          value={source.joinHow}
          onChange={(e) => onChange('joinHow', e.target.value)}
        >
          {JOIN_HOWS.map((h) => (
            <option key={h.value} value={h.value}>
              {h.label}
            </option>
          ))}
        </Select>
      </div>
    </div>
  );
}

function Field({
  label,
  hint,
  help,
  children,
}: {
  label: string;
  /** Short badge after the label, such as "AI suggested". */
  hint?: string;
  /** Help line under the control. */
  help?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <div className="flex items-center gap-1.5">
        <span className="text-[12px] font-medium text-fg-secondary">{label}</span>
        {hint && (
          <Pill tone="info" shape="tag" className="gap-1">
            <Sparkles size={10} aria-hidden />
            {hint}
          </Pill>
        )}
      </div>
      {children}
      {help && <p className="m-0 text-[12px] text-fg-muted">{help}</p>}
    </div>
  );
}

function errMsg(err: unknown): string {
  if (err && typeof err === 'object' && 'response' in err) {
    const resp = (err as { response?: { data?: { detail?: unknown } } }).response;
    const detail = resp?.data?.detail;
    if (typeof detail === 'string') return detail;
  }
  return String(err);
}

function humanize(col: string): string {
  return (
    col
      .replace(/_at$|_ts$|_time$|_date$|_timestamp$/i, '')
      .replace(/_/g, ' ')
      .replace(/\b\w/g, (l) => l.toUpperCase())
      .trim() || col
  );
}
