import { useState, useRef, useEffect, useMemo, useCallback, lazy, Suspense, type CSSProperties } from 'react';
import { Navigate, useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { type Core } from 'cytoscape';
import { FileCode2, Minus, Plus, Play, SlidersHorizontal, X } from 'lucide-react';
import clsx from 'clsx';
import { useEventLogData, useProcessMap } from '@/hooks/useProcessMining';
import { useFitHeight } from '@/hooks/useFitHeight';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { PageLoading } from '@/components/common/PageStates';
import Markdown from '@/components/common/Markdown';
import ProcessMap from '@/components/ProcessMap/ProcessMap';
// Lazy so the city code only loads when the City view is shown.
const ProcessCityCanvas = lazy(() => import('@/components/ProcessMap/ProcessCityCanvas'));
import MapToolbar from '@/components/ProcessMap/MapToolbar';
// Opt-in WebGL renderer, lazy so its sigma/graphology chunk only loads when used.
const ProcessMapSigma = lazy(() => import('@/components/ProcessMap/ProcessMapSigma'));
import NodeContextMenu from '@/components/ProcessMap/NodeContextMenu';
import CommentThread from '@/components/ProcessMap/CommentThread';
import ActivityTreemapDrawer from '@/components/ProcessMap/ActivityTreemapDrawer';
import LogVersionTree from '@/components/EventLog/LogVersionTree';
import LogScopeBar from '@/components/Filters/LogScopeBar';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { useFilterStore, chipsFromProcessFilter } from '@/store/filterStore';
import { useFilterUrlSync } from '@/hooks/useFilterUrlSync';
import { useEscapeKey } from '@/hooks/useEscapeKey';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import type { BottleneckResponse, ProcessEdge, ProcessNode, VariantCountResponse } from '@/types';
import CaseExplorer from '@/components/CaseExplorer/CaseExplorer';
import AnimationController from '@/components/ProcessMap/AnimationController';
import BPMNViewer from '@/components/BPMNViewer/BPMNViewer';
import ActivityDetailModal from '@/components/ActivityDetail/ActivityDetailModal';
import EdgeDetailModal from '@/components/ProcessMap/EdgeDetailModal';
import HappyPathView from '@/components/ProcessMap/HappyPathView';
import DataQualityCard from '@/components/DataQuality/DataQualityCard';
import AnalysisHub from '@/components/AnalysisHub/AnalysisHub';
import InsightsPanel from '@/components/InsightsPanel/InsightsPanel';
import ComplexityScoreBadge from '@/components/ProcessMap/ComplexityScoreBadge';
import MapHeaderActions from '@/components/ProcessMap/MapHeaderActions';
import type { ViewHeader } from '@/components/MapViz/ViewSlots';
import { StepInspector, PathInspector } from '@/components/ProcessMap/MapInspector';
import { stepSeverity, type MapMetric, type StepSeverity } from '@/components/ProcessMap/mapTheme';
import { algorithmOptions, detailLevels, DEFAULT_DETAIL, type Algorithm } from '@/components/ProcessMap/mapControlsConfig';
import { graphAtDetail } from '@/components/ProcessMap/mapDetail';
import { useLogHeaderActions } from '@/components/Layout/LogFrame';
import { Button, EmptyState, Input, Pill, SegmentedControl } from '@/components/ui';
import { useProcessFilters } from '@/hooks/useProcessFilters';
import { mining as miningApi, ai as aiApi, competitive as competitiveApi, governance } from '@/api/client';
import type { BpmnQResponse, HierarchyResponse } from '@/api/competitive';
import { formatDuration, plural } from '@/utils/format';
import { useTrackInitiative } from '@/components/Value/InitiativeDialog';
import JustBuiltNotice from '@/components/DataQuality/JustBuiltNotice';
import { bottleneckPrefill } from '@/components/Value/prefills';
import { isWebGLAvailable } from '@/utils/webgl';
import type { ProcessFilter } from '@/types';

type Tab = 'map' | 'city' | 'happy_path' | 'bpmn' | 'cases' | 'analysis';
type MapView = 'map' | 'city' | 'bpmn' | 'happy_path';

const MAP_VIEWS: { id: MapView; label: string }[] = [
  { id: 'map', label: 'Map' },
  { id: 'city', label: 'City view' },
  { id: 'bpmn', label: 'BPMN' },
  { id: 'happy_path', label: 'Happy path' },
];

// instead of a 2D hairball; smaller logs open on the flat map.
// is available) instead of a 2D hairball; smaller logs open on the flat map.
const LARGE_EDGE_THRESHOLD = 80;

// At/above this edge count the cytoscape canvas map gets sluggish, so the Sigma
// WebGL renderer auto-engages on the Map tab (still overridable in Options).
const SIGMA_EDGE_THRESHOLD = 600;

// The map stage: inset background with a 20px dot grid, as in the artboard.
const STAGE_STYLE: CSSProperties = {
  backgroundImage: 'radial-gradient(rgb(var(--c-s5)) 1px, transparent 1px)',
  backgroundSize: '20px 20px',
};

const PROCESS_FILTER_KEYS = [
  'time_start',
  'time_end',
  'time_mode',
  'variant_paths',
  'case_ids',
  'expressions',
  'resources',
  'attribute_ranges',
  'duration_min',
  'duration_max',
  'activities_include',
  'activities_exclude',
  'start_activities',
  'end_activities',
  'variants',
  'attributes',
  'required_edges',
  'forbidden_edges',
] as const;

/**
 * Read a ProcessFilter from the `filters` query param, as sent by dashboard
 * drill-downs. useFilterUrlSync writes the same param in its own chip format
 * ({eventLogId, chips, disabled}); that shape, and anything that isn't a JSON
 * object, returns null and is left to the hook.
 */
function filtersFromParam(raw: string | null): ProcessFilter | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || 'chips' in parsed) return null;
    const out: Record<string, unknown> = {};
    for (const key of PROCESS_FILTER_KEYS) {
      const value = (parsed as Record<string, unknown>)[key];
      if (value !== undefined && value !== null) out[key] = value;
    }
    return out as ProcessFilter;
  } catch {
    return null;
  }
}

function listNames(names: string[], max = 4): string {
  if (names.length <= max) return names.join(', ');
  return `${names.slice(0, max).join(', ')} and ${names.length - max} more`;
}

/* ── Small pieces ─────────────────────────────────────────────────────── */

function OptionRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[12px] font-medium text-fg-muted">{label}</span>
      {children}
    </div>
  );
}

function PanelCard({ title, onClose, children }: { title: React.ReactNode; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="border-b border-line-divider px-3.5 py-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[13px] font-semibold text-fg">{title}</span>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          className="flex h-7 w-7 items-center justify-center rounded-md text-fg-muted hover:bg-tint hover:text-fg"
        >
          <X size={14} aria-hidden />
        </button>
      </div>
      <div className="mt-2">{children}</div>
    </div>
  );
}

/* ── Page ─────────────────────────────────────────────────────────────── */

/**
 * An object-centric log has no process map here: a typed or old
 * /process/:id link to one goes to its OCEL view instead of failing with
 * 400s. The map's requests wait for the log's type, which is usually cached.
 */
export default function ProcessViewPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const { eventLog, loading, error } = useEventLogData(eventLogId);
  if (eventLog?.log_type === 'ocel' && eventLogId) return <Navigate to={`/ocpm/${eventLogId}`} replace />;
  if (!eventLog && loading && !error) {
    return (
      <div role="status" className="flex min-h-[40vh] items-center justify-center">
        <LoadingSpinner size="md" text="Opening the log…" />
      </div>
    );
  }
  return <ProcessView />;
}

function ProcessView() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const navigate = useNavigate();

  const { eventLog, loading: eventLogLoading } = useEventLogData(eventLogId);
  const [algorithm, setAlgorithm] = useState<Algorithm>('dfg');
  const [searchParams, setSearchParams] = useSearchParams();
  // `?filters=<url-encoded ProcessFilter JSON>` opens the view pre-filtered,
  // e.g. from a dashboard drill-down. It becomes chips (below).
  const [urlFilters] = useState(() => filtersFromParam(searchParams.get('filters')));
  const [noiseThreshold, setNoiseThreshold] = useState(0.0);

  // The chip bar is the one filter state. The scope bar's filter panel and
  // the inspector edit it, and every chip reaches the map, the Cases tab and
  // the analysis views.
  const { stableFilters, hasFilters, setPanelFilters } = useProcessFilters(eventLogId);
  const supportsNoise = algorithm === 'inductive' || algorithm === 'heuristic';
  const stableParams = useMemo(
    () => (supportsNoise && noiseThreshold > 0 ? { threshold: noiseThreshold } : undefined),
    [supportsNoise, noiseThreshold],
  );
  const { discovery, loading: mapLoading, error: mapError, refetch } = useProcessMap(
    eventLogId,
    algorithm,
    stableFilters,
    stableParams,
  );

  const gatewayCount = useMemo(() => {
    if (!discovery?.nodes || !discovery?.edges) return 0;
    const inDeg: Record<string, number> = {};
    const outDeg: Record<string, number> = {};
    discovery.edges.forEach((e) => {
      outDeg[e.source] = (outDeg[e.source] ?? 0) + 1;
      inDeg[e.target] = (inDeg[e.target] ?? 0) + 1;
    });
    return discovery.nodes.filter((n) => (inDeg[n.id] ?? 0) > 1 || (outDeg[n.id] ?? 0) > 1).length;
  }, [discovery]);

  const tabParam = searchParams.get('tab') as Tab | null;
  const initialAnalysisId = searchParams.get('analysis') ?? undefined;
  const initialCaseId = searchParams.get('case') ?? undefined;
  const [tab, setTab] = useState<Tab>(tabParam ?? 'map');
  const stageRef = useRef<HTMLDivElement>(null);
  const stageHeight = useFitHeight(stageRef, [tab, eventLogLoading, !!discovery, !!mapError]);

  // Only force the tab from the URL when a `?tab=` param is present. A
  // no-param landing is left free to default to the City view (below).
  useEffect(() => {
    if (tabParam) setTab(tabParam);
  }, [tabParam]);

  // A view picked on the page also goes into the URL, so the log tabs in the
  // header (LogFrame) mark the right tab and links to ?tab= keep working.
  const selectTab = useCallback(
    (next: Tab) => {
      setTab(next);
      setSearchParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          p.set('tab', next);
          return p;
        },
        { replace: true },
      );
    },
    [setSearchParams],
  );

  // Default large logs to the City instead of a 2D hairball, once per log,
  // when no tab was requested. Decided during render
  // (guarded by a ref) so there is no flash of the dense flat map.
  const landedLogIdRef = useRef<string | null>(null);
  if (discovery && eventLogId && landedLogIdRef.current !== eventLogId) {
    landedLogIdRef.current = eventLogId;
    if (
      !tabParam &&
      tab !== 'city' &&
      discovery.edges.length >= LARGE_EDGE_THRESHOLD &&
      // Genuine scale only: a small but dense log (sepsis has 16 activities
      // and 100+ edges) reads better on the 2D map than as a 3D skyline.
      discovery.nodes.length >= 30
    ) {
      setTab('city');
    }
  }

  const [selectedNode, setSelectedNode] = useState<string | null>(null);
  const [selectedEdge, setSelectedEdge] = useState<{ source: string; target: string } | null>(null);
  const [edgeModalOpen, setEdgeModalOpen] = useState(false);
  const [metric, setMetric] = useState<MapMetric>('frequency');
  const [detail, setDetail] = useState(DEFAULT_DETAIL);
  const [mapLayout, setMapLayout] = useState<'dagre' | 'breadthfirst' | 'circle' | 'concentric' | 'grid'>('dagre');
  const [animationOpen, setAnimationOpen] = useState(false);
  // DOM nodes the City, BPMN and Happy path views portal their controls into.
  const [toolbarSlot, setToolbarSlot] = useState<HTMLElement | null>(null);
  const [asideSlot, setAsideSlot] = useState<HTMLElement | null>(null);
  // What the current map view adds to the log header (BPMN's downloads).
  const [viewHeader, setViewHeader] = useState<ViewHeader | null>(null);
  const [activityDetailOpen, setActivityDetailOpen] = useState(false);
  const [qualityOpen, setQualityOpen] = useState(false);
  const [versionsOpen, setVersionsOpen] = useState(false);
  const [optionsOpen, setOptionsOpen] = useState(false);
  useEscapeKey(() => setOptionsOpen(false), optionsOpen);

  // ── Path search (bpmn-q structural query) ────────────────────────
  const [pathQuery, setPathQuery] = useState('');
  const [pathResults, setPathResults] = useState<BpmnQResponse | null>(null);
  const [pathLoading, setPathLoading] = useState(false);
  const [pathError, setPathError] = useState<string | null>(null);

  // ── Activity grouping (hierarchy buckets) ────────────────────────
  const [groupOpen, setGroupOpen] = useState(false);
  const [groupPattern, setGroupPattern] = useState('');
  const [groupLabel, setGroupLabel] = useState('');
  const [groupRules, setGroupRules] = useState<{ pattern: string; bucket: string }[]>([]);
  const [groupResults, setGroupResults] = useState<HierarchyResponse | null>(null);
  const [groupLoading, setGroupLoading] = useState(false);
  const [groupError, setGroupError] = useState<string | null>(null);

  // ── "What does this map mean?" narration ──────────────────────────
  const [narration, setNarration] = useState<string | null>(null);
  const [narrationLoading, setNarrationLoading] = useState(false);
  const [narrationError, setNarrationError] = useState<string | null>(null);
  const [narrationLlmConfigured, setNarrationLlmConfigured] = useState(true);

  const [labelMode, setLabelMode] = useState<'absolute' | 'relative'>('absolute');
  // Opt-in renderer. Cytoscape by default; 'sigma' is WebGL for very large DFGs.
  const [renderEngine, setRenderEngine] = useState<'cytoscape' | 'sigma'>('cytoscape');

  // Auto-engage Sigma for very large graphs, once per log. A manual toggle
  // afterward sticks because the ref blocks re-evaluation for the same log.
  const autoEngineLogRef = useRef<string | null>(null);
  useEffect(() => {
    if (!discovery || !eventLogId || autoEngineLogRef.current === eventLogId) return;
    autoEngineLogRef.current = eventLogId;
    const large = discovery.edges.length >= SIGMA_EDGE_THRESHOLD && isWebGLAvailable();
    setRenderEngine(large ? 'sigma' : 'cytoscape');
  }, [discovery, eventLogId]);

  const [hiddenActivities, setHiddenActivities] = useState<Set<string>>(new Set());
  const [contextMenu, setContextMenu] = useState<{ node: ProcessNode; x: number; y: number } | null>(null);
  const [treemapActivity, setTreemapActivity] = useState<string | null>(null);
  const addChip = useFilterStore((s) => s.addChip);
  useFilterUrlSync(eventLogId);

  // A drill-down's ProcessFilter becomes chips once, after useFilterUrlSync
  // bound the store to this log.
  useEffect(() => {
    if (!urlFilters || !eventLogId) return;
    const store = useFilterStore.getState();
    store.setEventLog(eventLogId);
    store.clearChips();
    for (const chip of chipsFromProcessFilter(urlFilters)) store.addChip(chip);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlFilters, eventLogId]);

  // Bottleneck ratings colour the steps in Time mode, label the inspector and
  // give the Performance tab its badge. Cached per filter set.
  const { data: bottleneckData } = useAnalysisData<BottleneckResponse>(
    eventLogId ?? '',
    'bottlenecks',
    miningApi.getBottlenecks,
    undefined,
    { applyFilters: true },
  );
  const { track: trackInitiative, dialog: trackDialog } = useTrackInitiative(eventLog?.project_id);
  const bottleneckByActivity = useMemo(() => {
    const m = new Map<string, NonNullable<BottleneckResponse['bottlenecks']>[number]>();
    for (const b of bottleneckData?.bottlenecks ?? []) m.set(b.activity, b);
    return m;
  }, [bottleneckData]);
  const severities = useMemo(() => {
    const out: Record<string, StepSeverity> = {};
    bottleneckByActivity.forEach((b, k) => {
      out[k] = stepSeverity(b.severity, b.is_bottleneck && !b.too_few_events);
    });
    return out;
  }, [bottleneckByActivity]);
  const flaggedCount = useMemo(
    () => (bottleneckData?.bottlenecks ?? []).filter((b) => b.is_bottleneck && !b.too_few_events).length,
    [bottleneckData],
  );

  // Variant count for the scope bar. The count endpoint skips the variant
  // list, and it waits for the map: on a cold cache the map's own calls go
  // first instead of competing with a call that only feeds a header number.
  const {
    data: variantCountData,
    error: variantCountError,
    retry: retryVariantCount,
  } = useAnalysisData<VariantCountResponse>(
    eventLogId ?? '',
    'variant-count',
    miningApi.getVariantCount,
    'Could not count the variants',
    { applyFilters: true, enabled: !mapLoading },
  );

  // Saved views (log versions) for the inspector's summary line.
  const [savedViews, setSavedViews] = useState<number | null>(null);
  const loadSavedViews = useCallback(() => {
    if (!eventLogId) return;
    governance
      .listLogVersions(eventLogId)
      .then((v) => setSavedViews(v.length))
      .catch(() => setSavedViews(null));
  }, [eventLogId]);
  useEffect(loadSavedViews, [loadSavedViews]);

  useLogHeaderActions(
    eventLogId ? <MapHeaderActions eventLogId={eventLogId} hasFilters={hasFilters} view={viewHeader} /> : null,
    [eventLogId, hasFilters, flaggedCount, viewHeader],
    flaggedCount > 0
      ? {
          performance: (
            <Pill tone="critical" shape="count" aria-label={`${plural(flaggedCount, 'bottleneck')}`}>
              {flaggedCount}
            </Pill>
          ),
        }
      : undefined,
  );

  const cyRef = useRef<Core | null>(null);
  // Imperative handle the Sigma renderer fills, so AnimationController can
  // drive replay flashing there (cyRef is null in sigma mode).
  const sigmaAnimRef = useRef<{ flash: (n: string, e: string | null) => void; reset: () => void } | null>(null);
  const handleSigmaFlash = useCallback((n: string, e: string | null) => sigmaAnimRef.current?.flash(n, e), []);
  const handleSigmaReset = useCallback(() => sigmaAnimRef.current?.reset(), []);

  // Bring a step into view when it is selected from outside the canvas (a
  // finding, a deep link). Clicks on the canvas frame themselves.
  const [focusRequest, setFocusRequest] = useState<{ id: string; n: number } | null>(null);
  const centerOn = useCallback((id: string) => setFocusRequest((prev) => ({ id, n: (prev?.n ?? 0) + 1 })), []);

  const handleAlgorithmChange = (algo: Algorithm) => {
    setAlgorithm(algo);
    setNoiseThreshold(0.0);
    refetch(algo);
  };

  const runPathSearch = async () => {
    if (!eventLogId) return;
    const pattern = pathQuery.trim();
    if (!pattern) return;
    setPathLoading(true);
    setPathError(null);
    try {
      setPathResults(await competitiveApi.bpmnQ(eventLogId, pattern));
      setOptionsOpen(false);
    } catch (e) {
      const ax = e as { response?: { data?: { detail?: string } } };
      setPathError(ax?.response?.data?.detail ?? "Pattern must be 'A -> B' (or 'A -> ?' / 'A -> <end>').");
      setPathResults(null);
      setOptionsOpen(false);
    } finally {
      setPathLoading(false);
    }
  };

  const addGroupRule = () => {
    const pattern = groupPattern.trim();
    const bucket = groupLabel.trim();
    if (!pattern || !bucket) return;
    setGroupRules((prev) => [...prev, { pattern, bucket }]);
    setGroupPattern('');
    setGroupLabel('');
  };

  const runGrouping = async (rules: { pattern: string; bucket: string }[]) => {
    if (!eventLogId || rules.length === 0) return;
    setGroupLoading(true);
    setGroupError(null);
    try {
      setGroupResults(await competitiveApi.hierarchy(eventLogId, rules));
    } catch (e) {
      const ax = e as { response?: { data?: { detail?: string } } };
      setGroupError(ax?.response?.data?.detail ?? 'Failed to group activities. Check your regex rules.');
      setGroupResults(null);
    } finally {
      setGroupLoading(false);
    }
  };

  // What the map shows: the same simplification ProcessMap runs, after the
  // user's hidden steps are dropped, so the counts and the "hidden at this
  // detail" line match the canvas.
  const visible = useMemo(() => {
    if (!discovery) return { nodes: 0, edges: 0, hiddenNames: [] as string[] };
    const keptNodes = discovery.nodes.filter((n) => !hiddenActivities.has(n.id) && !hiddenActivities.has(n.label));
    const kept = new Set(keptNodes.map((n) => n.id));
    const keptEdges = discovery.edges.filter((e) => kept.has(e.source) && kept.has(e.target));
    const { nodes, edges } = graphAtDetail(keptNodes, keptEdges, detail);
    const shown = new Set(nodes.map((n) => n.id));
    return {
      nodes: nodes.length,
      edges: edges.length,
      hiddenNames: keptNodes.filter((n) => !shown.has(n.id)).map((n) => n.label),
    };
  }, [discovery, hiddenActivities, detail]);

  // `?activity=<name>` (from "Show on map" elsewhere) selects that step once.
  const activityParam = searchParams.get('activity');
  const pickedParamRef = useRef<string | null>(null);
  useEffect(() => {
    if (!discovery || !activityParam || pickedParamRef.current === activityParam) return;
    const node = discovery.nodes.find((n) => n.label === activityParam);
    if (node) {
      pickedParamRef.current = activityParam;
      setSelectedNode(node.id);
      setSelectedEdge(null);
      // Wait for the first layout to settle.
      centerOn(node.id);
    }
  }, [discovery, activityParam, centerOn]);

  const explainMap = async () => {
    if (!eventLogId) return;
    setOptionsOpen(false);
    setSelectedNode(null);
    setSelectedEdge(null);
    setNarrationLoading(true);
    setNarrationError(null);
    try {
      const r = await aiApi.narrate(eventLogId, {
        algorithm,
        noise_threshold: supportsNoise ? noiseThreshold : 0,
        complexity: detailLevels[detail].value,
        visible_nodes: visible.nodes,
        visible_edges: visible.edges,
      });
      if (r.markdown) {
        setNarration(r.markdown);
        setNarrationLlmConfigured(r.llm_configured);
      } else {
        setNarrationError(r.unavailable?.message ?? 'The AI did not answer. Try again.');
      }
    } catch {
      setNarrationError('Could not generate an explanation. Try again.');
    } finally {
      setNarrationLoading(false);
    }
  };

  const zoomBy = (factor: number) => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.stop();
    cy.animate(
      {
        zoom: {
          level: Math.max(cy.minZoom(), Math.min(cy.maxZoom(), cy.zoom() * factor)),
          renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 },
        },
      },
      { duration: 150, easing: 'ease-out' },
    );
  };

  const pickActivity = useCallback(
    (label: string) => {
      const node = discovery?.nodes.find((n) => n.label === label);
      if (node) {
        setSelectedNode(node.id);
        setSelectedEdge(null);
        centerOn(node.id);
      }
    },
    [discovery, centerOn],
  );

  const handleNodeClick = useCallback((node: ProcessNode) => {
    setSelectedNode(node.id);
    setSelectedEdge(null);
  }, []);
  const handleEdgeClick = useCallback((edge: ProcessEdge) => {
    setSelectedEdge({ source: edge.source, target: edge.target });
    setSelectedNode(null);
  }, []);
  const handleBackgroundTap = useCallback(() => {
    setSelectedNode(null);
    setSelectedEdge(null);
  }, []);
  const handleContextMenu = useCallback(
    (node: ProcessNode, pos: { x: number; y: number }) => setContextMenu({ node, x: pos.x, y: pos.y }),
    [],
  );

  if (eventLogLoading) {
    return <PageLoading title="Process view" backTo="/projects" backLabel="Projects" what="the event log" />;
  }

  if (!eventLog) {
    return (
      <EmptyState
        title="Event log not found"
        description="It may have been deleted, or you may not have access."
        action={
          <Button onClick={() => navigate('/projects')} icon={<FileCode2 size={14} />}>
            Back to projects
          </Button>
        }
      />
    );
  }

  const labelOf = (id: string) => discovery?.nodes.find((n) => n.id === id)?.label ?? id;
  const selectedNodeData = discovery?.nodes.find((n) => n.id === selectedNode) ?? null;
  const selectedEdgeData = selectedEdge
    ? discovery?.edges.find((e) => e.source === selectedEdge.source && e.target === selectedEdge.target) ?? null
    : null;
  const edgeLabels = selectedEdge ? { source: labelOf(selectedEdge.source), target: labelOf(selectedEdge.target) } : null;
  const algorithmName = algorithmOptions.find((a) => a.value === algorithm)?.label ?? algorithm;

  const isMapView = tab === 'map' || tab === 'city' || tab === 'bpmn' || tab === 'happy_path';
  const sigma = renderEngine === 'sigma';

  // Opens the create dialog in place; the baseline is measured from the log.
  const trackFix = (activity: string) => {
    if (!eventLog?.project_id) return;
    const b = bottleneckByActivity.get(activity);
    const node = discovery?.nodes.find((n) => n.label === activity);
    const avg = b?.avg_duration ?? node?.avg_duration ?? null;
    trackInitiative(
      avg != null
        ? bottleneckPrefill({ activity, avg_duration: avg, median_duration: b?.median_duration ?? node?.median_duration, frequency: b?.frequency }, eventLogId)
        : { name: `Reduce the wait before "${activity}"`, metric: 'activity_wait', scope: { activity }, event_log_id: eventLogId },
    );
  };

  /* ── Cases and All analyses keep their own layouts ─────────────────── */
  if (tab === 'cases' && eventLogId) {
    return (
      <div className="flex flex-col gap-3">
        {/* The chips scope the case list; say so, with a way out (P2-6). */}
        <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />
        <div>
          <CaseExplorer
            eventLogId={eventLogId}
            isOpen={true}
            onClose={() => selectTab('map')}
            embedded
            initialCaseId={initialCaseId}
            filters={stableFilters}
            totalCases={eventLog.total_cases}
          />
        </div>
      </div>
    );
  }
  if (tab === 'analysis' && eventLogId) {
    return (
      <div>
        <AnalysisHub eventLogId={eventLogId} initialAnalysisId={initialAnalysisId} />
      </div>
    );
  }

  const viewSwitch = (
  <div role="group" aria-label="Map views" className="flex gap-0.5 rounded-[9px] border border-line p-[3px]">
    {MAP_VIEWS.map((v) => (
      <button
        key={v.id}
        type="button"
        onClick={() => selectTab(v.id)}
        aria-pressed={tab === v.id}
        className={clsx(
          'flex h-[26px] items-center whitespace-nowrap rounded-md px-[9px] text-[12.5px] transition-colors',
          tab === v.id ? 'bg-tint font-medium text-fg' : 'text-fg-secondary hover:text-fg',
        )}
      >
        {/* The bold copy reserves the active width, so picking a view never
            changes the group's size and the switcher stays put. */}
        <span className="grid justify-items-center">
          <span aria-hidden className="invisible col-start-1 row-start-1 font-medium">
            {v.label}
          </span>
          <span className="col-start-1 row-start-1">{v.label}</span>
        </span>
      </button>
    ))}
  </div>
  );

  /* ── Map toolbar ───────────────────────────────────────────────────── */
  const detailIndex = detail;
  // One toolbar row for all four map views. The view switcher sits in its
  // own fixed slot on the right (aligned to the top, so a wrapping row never
  // moves it); each view's controls fill the left part. City, BPMN and Happy
  // path portal theirs into toolbarSlot (see components/MapViz/ViewSlots).
  // On a phone the switcher takes the top row and the view's controls go
  // under it, so neither is squeezed.
  const toolbar = (
    <div
      data-tour="process-map-toolbar"
      className="flex flex-col-reverse gap-2.5 border-b border-line-divider px-3 py-2.5 sm:flex-row sm:items-start sm:gap-3"
    >
    <div className="flex min-h-[34px] min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2.5">
      {tab !== 'map' && <div ref={setToolbarSlot} className="contents" />}
      {tab === 'map' && (
        <>
          <SegmentedControl
            label="Show on map"
            variant="muted"
            value={metric}
            onChange={setMetric}
            options={[
              { value: 'frequency', label: 'Frequency' },
              { value: 'time', label: 'Time' },
            ]}
          />
          <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
            Detail
            <input
              type="range"
              min={1}
              max={detailLevels.length}
              step={1}
              value={detailIndex + 1}
              onChange={(e) => {
                setDetail(Number(e.target.value) - 1);
              }}
              aria-label="Map detail"
              aria-valuetext={detailLevels[detailIndex].label}
              className="h-6 w-24 cursor-pointer touch:h-10"
              style={{ accentColor: 'rgb(var(--c-ink))' }}
            />
          </label>
          {discovery && (
            <span className="text-[12px] text-fg-muted">
              <span className="font-mono">{visible.nodes}</span> of{' '}
              <span className="font-mono">{discovery.nodes.length}</span> activities ·{' '}
              <span className="font-mono">{visible.edges}</span> of{' '}
              <span className="font-mono">{discovery.edges.length}</span> paths
            </span>
          )}
        </>
      )}
      {tab === 'map' && (
      <div className="ml-auto flex flex-wrap items-center gap-1.5">
        {!sigma && discovery && (
          <>
            <Button size="sm" iconOnly aria-label="Zoom out" icon={<Minus size={15} />} onClick={() => zoomBy(1 / 1.3)} />
            <Button size="sm" iconOnly aria-label="Zoom in" icon={<Plus size={15} />} onClick={() => zoomBy(1.3)} />
          </>
        )}
        {tab === 'map' && discovery && (
          <Button
            size="sm"
            icon={<Play size={12} />}
            aria-pressed={animationOpen}
            onClick={() => setAnimationOpen((o) => !o)}
            className={clsx('px-2.5', animationOpen && 'bg-tint')}
          >
            Replay
          </Button>
        )}
        {tab === 'map' && (
          <div className="relative">
            <Button
              size="sm"
              iconOnly
              aria-label="Map options"
              aria-expanded={optionsOpen}
              aria-haspopup="dialog"
              title="Map options: algorithm, layout, labels, hidden steps and more"
              icon={<SlidersHorizontal size={15} />}
              onClick={() => setOptionsOpen((o) => !o)}
              className={clsx(optionsOpen && 'bg-tint')}
            />
            {optionsOpen && (
              <>
                <div className="fixed inset-0 z-20" onClick={() => setOptionsOpen(false)} aria-hidden="true" />
                <div
                  role="dialog"
                  aria-label="Map options"
                  className="absolute right-0 top-full z-30 mt-1.5 flex max-h-[70vh] w-[320px] max-w-[calc(100vw-32px)] flex-col gap-4 overflow-y-auto rounded-xl border border-line bg-surface-2 p-4 shadow-lg"
                >
                  <OptionRow label="Algorithm">
                    <SegmentedControl
                      label="Algorithm"
                      variant="muted"
                      size="sm"
                      value={algorithm}
                      onChange={handleAlgorithmChange}
                      options={algorithmOptions.map((o) => ({ value: o.value, label: o.short, title: o.help }))}
                    />
                  </OptionRow>
                  {supportsNoise && (
                    <OptionRow label="Noise filter">
                      <div className="flex items-center gap-2">
                        <input
                          type="range"
                          min={0}
                          max={0.5}
                          step={0.05}
                          value={noiseThreshold}
                          onChange={(e) => setNoiseThreshold(parseFloat(e.target.value))}
                          className="flex-1 cursor-pointer"
                          style={{ accentColor: 'rgb(var(--c-ink))' }}
                          aria-label="Noise filter"
                        />
                        <span className="w-9 text-right font-mono text-[12px] text-fg-muted">
                          {(noiseThreshold * 100).toFixed(0)}%
                        </span>
                      </div>
                    </OptionRow>
                  )}
                  <OptionRow label="Layout">
                    <SegmentedControl
                      label="Layout"
                      variant="muted"
                      size="sm"
                      value={mapLayout}
                      onChange={setMapLayout}
                      options={[
                        { value: 'dagre', label: 'Hierarchy' },
                        { value: 'breadthfirst', label: 'Tree' },
                        { value: 'circle', label: 'Circle' },
                        { value: 'concentric', label: 'Rings' },
                        { value: 'grid', label: 'Grid' },
                      ]}
                    />
                  </OptionRow>
                  <OptionRow label="Renderer">
                    <SegmentedControl
                      label="Renderer"
                      variant="muted"
                      size="sm"
                      value={renderEngine}
                      onChange={setRenderEngine}
                      options={[
                        { value: 'cytoscape', label: 'Graph', title: 'Classic renderer with minimap, replay and export' },
                        { value: 'sigma', label: 'WebGL', title: 'Stays smooth on very large maps' },
                      ]}
                    />
                  </OptionRow>
                  {discovery && (
                    <MapToolbar
                      nodes={discovery.nodes}
                      labelMode={labelMode}
                      setLabelMode={setLabelMode}
                      hiddenActivities={hiddenActivities}
                      setHiddenActivities={setHiddenActivities}
                    />
                  )}
                  {discovery && discovery.nodes.length > 0 && (
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-[13px] text-fg-secondary">Readability</span>
                      <ComplexityScoreBadge
                        activityCount={discovery.nodes.length}
                        edgeCount={discovery.edges.length}
                        gatewayCount={gatewayCount}
                      />
                    </div>
                  )}
                  <OptionRow label="Find paths">
                    <div className="flex items-center gap-1.5">
                      <Input
                        size="sm"
                        label="Find paths, for example A -> B"
                        hideLabel
                        value={pathQuery}
                        onChange={(e) => setPathQuery(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') runPathSearch();
                        }}
                        placeholder="A -> B"
                        title="A -> B (A directly followed by B), A -> ? (anything after A), A -> <end> (cases that end with A)"
                        className="min-w-0 flex-1"
                        controlClassName="font-mono text-[12px]"
                      />
                      <Button size="sm" onClick={runPathSearch} disabled={pathLoading || !pathQuery.trim()}>
                        {pathLoading ? 'Finding…' : 'Find'}
                      </Button>
                    </div>
                  </OptionRow>
                  <div className="flex flex-col gap-1 border-t border-line-divider pt-3">
                    {[
                      {
                        label: groupRules.length > 0 ? `Group activities (${groupRules.length})` : 'Group activities',
                        run: () => setGroupOpen(true),
                      },
                      { label: 'Data quality', run: () => setQualityOpen(true) },
                      { label: narrationLoading ? 'Reading the map…' : 'What does this map mean?', run: explainMap },
                    ].map((a) => (
                      <button
                        key={a.label}
                        type="button"
                        onClick={() => {
                          setOptionsOpen(false);
                          a.run();
                        }}
                        className="rounded-md px-2 py-1.5 text-left text-[13px] text-fg hover:bg-surface-3"
                      >
                        {a.label}
                      </button>
                    ))}
                  </div>
                </div>
              </>
            )}
          </div>
        )}
      </div>
      )}
    </div>
    <div className="shrink-0 self-start">{viewSwitch}</div>
    </div>
  );

  /* ── Inspector ─────────────────────────────────────────────────────── */
  const inspector = (
    <aside
      aria-label="Inspector"
      className="flex min-w-0 flex-col gap-4 rounded-xl border border-line bg-surface-2 p-[18px] xl:w-[320px] xl:shrink-0"
    >
      {selectedNodeData && eventLogId ? (
        <StepInspector
          node={selectedNodeData}
          nodes={discovery?.nodes ?? []}
          edges={discovery?.edges ?? []}
          bottleneck={bottleneckByActivity.get(selectedNodeData.label)}
          eventLogId={eventLogId}
          onClose={() => setSelectedNode(null)}
          onScope={() =>
            addChip({
              type: 'activity',
              label: `activity: ${selectedNodeData.label}`,
              payload: { activity: selectedNodeData.label },
            })
          }
          onTrackFix={eventLog.project_id ? () => trackFix(selectedNodeData.label) : undefined}
          onDetails={() => setActivityDetailOpen(true)}
          footer={
            eventLog.project_id ? (
              <div className="border-t border-line-divider pt-3">
                <CommentThread
                  eventLogId={eventLogId}
                  projectId={eventLog.project_id}
                  activityName={selectedNodeData.label}
                />
              </div>
            ) : null
          }
        />
      ) : selectedEdgeData && edgeLabels ? (
        <PathInspector
          edge={selectedEdgeData}
          sourceLabel={edgeLabels.source}
          targetLabel={edgeLabels.target}
          onClose={() => setSelectedEdge(null)}
          onScope={() =>
            setPanelFilters((prev) => ({
              ...prev,
              required_edges: [...(prev.required_edges ?? []), [edgeLabels.source, edgeLabels.target]],
            }))
          }
          onExclude={() =>
            setPanelFilters((prev) => ({
              ...prev,
              forbidden_edges: [...(prev.forbidden_edges ?? []), [edgeLabels.source, edgeLabels.target]],
            }))
          }
          onDetails={() => setEdgeModalOpen(true)}
        />
      ) : (
        <>
          {eventLogId && <InsightsPanel eventLogId={eventLogId} onPick={pickActivity} />}

          {(narrationLoading || narration || narrationError) && (
            <section aria-label="What this map shows" className="flex flex-col gap-2 border-t border-line-divider pt-3.5">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-[13px] font-semibold text-fg">What this map shows</h3>
                {!narrationLoading && (
                  <button
                    type="button"
                    onClick={() => {
                      setNarration(null);
                      setNarrationError(null);
                    }}
                    aria-label="Dismiss"
                    className="flex h-7 w-7 items-center justify-center rounded-md text-fg-muted hover:bg-tint hover:text-fg"
                  >
                    <X size={14} aria-hidden />
                  </button>
                )}
              </div>
              {narrationLoading ? (
                <p className="text-[13px] text-fg-muted">Reading the current map…</p>
              ) : narrationError ? (
                <p className="text-[13px] text-danger">{narrationError}</p>
              ) : narration ? (
                <>
                  {!narrationLlmConfigured && (
                    <p className="rounded-md bg-warning/10 px-2 py-1 text-[12px] text-warning">
                      No AI provider is set up, so this is a rule-based summary.
                    </p>
                  )}
                  <Markdown text={narration} variant="compact" />
                </>
              ) : null}
            </section>
          )}

          <dl className="m-0 flex flex-col gap-2 border-t border-line-divider pt-3.5 text-[13px]">
            <div className="flex justify-between gap-3">
              <dt className="text-fg-muted">Algorithm</dt>
              <dd className="m-0 text-right">{algorithmName}</dd>
            </div>
            <div className="flex items-center justify-between gap-3">
              <dt className="text-fg-muted">Saved views</dt>
              <dd className="m-0 text-right">
                <button
                  type="button"
                  onClick={() => setVersionsOpen((o) => !o)}
                  aria-expanded={versionsOpen}
                  className="inline-flex min-h-6 items-center hover:text-accent-strong touch:min-h-10"
                >
                  {savedViews == null || savedViews === 0 ? 'None yet' : `${savedViews} saved`}
                </button>
              </dd>
            </div>
            {discovery && Array.isArray(discovery.statistics?.concurrent_pairs) &&
              (discovery.statistics.concurrent_pairs as unknown[]).length > 0 && (
                <div className="flex justify-between gap-3">
                  <dt className="text-fg-muted">Parallel pairs</dt>
                  <dd className="m-0 font-mono">{(discovery.statistics.concurrent_pairs as unknown[]).length}</dd>
                </div>
              )}
            {discovery && Array.isArray(discovery.statistics?.model_only_edges) &&
              (discovery.statistics.model_only_edges as unknown[]).length > 0 && (
                <div className="flex justify-between gap-3">
                  <dt className="text-fg-muted">Model paths never seen</dt>
                  <dd className="m-0 font-mono">{(discovery.statistics.model_only_edges as unknown[]).length}</dd>
                </div>
              )}
          </dl>
          {discovery?.edges.some((e) => e.relation === 'parallel') && (
            <p className="text-[12px] text-fg-muted">Dashed lines join activities the model runs in parallel.</p>
          )}
          {typeof discovery?.statistics?.concurrency_check === 'string' &&
            (discovery.statistics.concurrency_check as string).startsWith('not checked') && (
              <p className="text-[12px] text-fg-muted">
                Parallel activities are not marked:{' '}
                {(discovery.statistics.concurrency_check as string).replace(/^not checked: /, '')}.
              </p>
            )}
          {versionsOpen && eventLogId && <LogVersionTree eventLogId={eventLogId} />}
        </>
      )}
    </aside>
  );

  /* ── Stage contents for the flat map ───────────────────────────────── */
  const mapStage = mapLoading ? (
    <div className="flex h-full items-center justify-center">
      <LoadingSpinner size="lg" text="Discovering the process…" />
    </div>
  ) : discovery && discovery.nodes.length === 0 ? (
    // Filtered to nothing is not "no data": say which, and how out (U-019).
    <div className="flex h-full items-center justify-center p-6">
      {hasFilters ? (
        <EmptyState
          variant="inline"
          title="No cases match these filters"
          description={`The log has ${plural(eventLog.total_cases, 'case')}, but none passes every active filter. Remove a filter in the scope bar, or clear them all.`}
          action={<Button onClick={() => useFilterStore.getState().clearChips()}>Clear filters</Button>}
        />
      ) : (
        <EmptyState variant="inline" title="Nothing to draw" description="This log has no events to draw." />
      )}
    </div>
  ) : discovery ? (
    sigma ? (
      <Suspense
        fallback={
          <div className="flex h-full items-center justify-center">
            <LoadingSpinner size="lg" text="Loading the WebGL renderer…" />
          </div>
        }
      >
        <ProcessMapSigma
          nodes={discovery.nodes}
          edges={discovery.edges}
          labelMode={labelMode}
          hiddenActivities={hiddenActivities}
          onNodeClick={handleNodeClick}
          selectedNode={selectedNode ?? undefined}
          animationRef={sigmaAnimRef}
        />
      </Suspense>
    ) : (
      <ProcessMap
        nodes={discovery.nodes}
        edges={discovery.edges}
        complexity={detailLevels[detail].value}
        detail={detail}
        layoutName={mapLayout}
        labelMode={labelMode}
        metric={metric}
        severities={severities}
        hideZoomControls
        hiddenActivities={hiddenActivities}
        onNodeClick={handleNodeClick}
        onContextMenu={handleContextMenu}
        onEdgeClick={handleEdgeClick}
        onBackgroundTap={handleBackgroundTap}
        selectedNode={selectedNode ?? undefined}
        focusRequest={focusRequest}
        cyRef={cyRef}
      />
    )
  ) : mapError ? (
    // Failure must look like failure. Discovery can time out on big logs.
    <div className="flex h-full items-center justify-center p-6">
      <EmptyState
        variant="inline"
        title="Process discovery failed"
        description={mapError}
        action={<Button onClick={() => refetch(algorithm)}>Retry discovery</Button>}
      />
    </div>
  ) : (
    <div className="flex h-full items-center justify-center p-6">
      <EmptyState variant="inline" title="No map yet" description="Pick an algorithm in the map options to discover the process." />
    </div>
  );

  const legend =
    metric === 'frequency'
      ? 'Line weight and labels: how many cases take each path. Bar under a step: how often it runs.'
      : 'Colour: average wait before a step. Orange paths take more than a day; the darkest, more than a week.';

  const slots = { toolbar: toolbarSlot, aside: asideSlot, setHeader: setViewHeader };
  const otherView =
    tab === 'happy_path' && eventLogId ? (
      <HappyPathView eventLogId={eventLogId} filters={stableFilters} slots={slots} />
    ) : tab === 'bpmn' && eventLogId ? (
      <BPMNViewer eventLogId={eventLogId} filters={stableFilters} slots={slots} />
    ) : tab === 'city' && eventLogId ? (
      discovery ? (
        <Suspense fallback={<LoadingSpinner size="lg" text="Building the city…" />}>
          <ProcessCityCanvas
            nodes={discovery.nodes}
            edges={discovery.edges}
            eventLogId={eventLogId}
            filters={stableFilters}
            slots={slots}
          />
        </Suspense>
      ) : mapError ? (
        <EmptyState
          title="Process discovery failed"
          description={mapError}
          action={<Button onClick={() => refetch(algorithm)}>Retry discovery</Button>}
        />
      ) : (
        <div className="flex min-h-[40vh] items-center justify-center">
          <LoadingSpinner size="lg" text="Discovering the process…" />
        </div>
      )
    ) : null;

  return (
    // No height or overflow here. The document is the page's one scroller.
    <div className="flex flex-col gap-3.5">
      {trackDialog}
      {eventLogId && isMapView && (
        <JustBuiltNotice eventLogId={eventLogId} cases={eventLog.total_cases} events={eventLog.total_events} />
      )}
      {eventLogId && isMapView && (
        <LogScopeBar
          eventLogId={eventLogId}
          totalCases={eventLog.total_cases}
          attributeColumns={eventLog.additional_columns ?? []}
          variantCount={variantCountData ? variantCountData.total_variants : null}
          variantError={variantCountError}
          onRetryVariants={retryVariantCount}
          onSaved={loadSavedViews}
        />
      )}

      {qualityOpen && eventLogId && (
        <div>
          {/* Quality checks run on the cases the chips keep. */}
          <FilterScopeNotice eventLogId={eventLogId} applied className="mb-2" />
          <DataQualityCard eventLogId={eventLogId} className="mt-0" onClose={() => setQualityOpen(false)} />
        </div>
      )}

      {/* The canvas has its own height (.h-canvas) and the card around it
          grows with its toolbar and panels. The side panel grows with the
          page too, so nothing in this row scrolls on its own. */}
      <div className="flex flex-col gap-3.5 xl:flex-row xl:items-start">
        <section
          aria-label="Process map"
          className="flex min-w-0 flex-col overflow-hidden rounded-xl border border-line bg-surface-2 xl:flex-1"
        >
          {toolbar}

          {tab === 'map' && groupOpen && (
            <PanelCard title="Group activities" onClose={() => setGroupOpen(false)}>
              <p className="text-[12px] text-fg-muted">
                Add rules that map activity names (regular expressions) to a group. The first matching rule wins;
                activities nothing matches go to <span className="font-mono">other</span>.
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-1.5">
                <Input
                  size="sm"
                  label="Activity name pattern (regex)"
                  hideLabel
                  value={groupPattern}
                  onChange={(e) => setGroupPattern(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') addGroupRule();
                  }}
                  placeholder="^(Create|Submit)"
                  className="w-48"
                  controlClassName="font-mono text-[12px]"
                />
                <span className="text-[12px] text-fg-muted" aria-hidden>
                  →
                </span>
                <Input
                  size="sm"
                  label="Group name"
                  hideLabel
                  value={groupLabel}
                  onChange={(e) => setGroupLabel(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') addGroupRule();
                  }}
                  placeholder="Group name"
                  className="w-36"
                />
                <Button size="sm" onClick={addGroupRule} disabled={!groupPattern.trim() || !groupLabel.trim()}>
                  Add rule
                </Button>
                <Button size="sm" onClick={() => runGrouping(groupRules)} disabled={groupLoading || groupRules.length === 0}>
                  {groupLoading ? 'Grouping…' : 'Apply grouping'}
                </Button>
                {(groupRules.length > 0 || groupResults) && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => {
                      setGroupRules([]);
                      setGroupResults(null);
                      setGroupError(null);
                    }}
                  >
                    Clear
                  </Button>
                )}
              </div>
              {groupRules.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {groupRules.map((r, i) => (
                    <span
                      key={`${r.pattern}-${i}`}
                      className="inline-flex items-center gap-1 rounded-full bg-tint py-0.5 pl-2 pr-1 text-[12px] text-fg-secondary"
                    >
                      <span className="font-mono">{r.pattern}</span>
                      <span aria-hidden>→</span>
                      <span className="font-medium text-fg">{r.bucket}</span>
                      <button
                        type="button"
                        onClick={() => setGroupRules((prev) => prev.filter((_, j) => j !== i))}
                        aria-label={`Remove rule ${r.pattern}`}
                        className="flex h-5 w-5 items-center justify-center rounded-full hover:bg-surface-4"
                      >
                        <X size={11} aria-hidden />
                      </button>
                    </span>
                  ))}
                </div>
              )}
              {groupError && <p className="mt-2 text-[12px] text-danger">{groupError}</p>}
              {groupResults && (
                <div className="mt-2 overflow-x-auto">
                  <table className="fm-table min-w-[360px]">
                    <thead>
                      <tr>
                        <th scope="col">Group</th>
                        <th scope="col" className="!text-right">Activities</th>
                        <th scope="col" className="!text-right">Events</th>
                        <th scope="col" className="!text-right">Avg time</th>
                      </tr>
                    </thead>
                    <tbody>
                      {groupResults.buckets.map((b) => (
                        <tr key={b.bucket}>
                          <th scope="row">{b.bucket}</th>
                          <td className="text-right font-mono">{b.activity_count}</td>
                          <td className="text-right font-mono">{b.total_events.toLocaleString()}</td>
                          <td className="text-right font-mono">
                            {b.avg_duration_seconds > 0 ? formatDuration(b.avg_duration_seconds) : '–'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </PanelCard>
          )}

          {tab === 'map' && (pathResults || pathError) && (
            <PanelCard
              title={
                <>
                  Path matches{' '}
                  {pathResults && <span className="font-mono text-[12px] font-normal text-fg-muted">{pathResults.pattern}</span>}
                </>
              }
              onClose={() => {
                setPathResults(null);
                setPathError(null);
              }}
            >
              {pathError ? (
                <p className="text-[12px] text-danger">{pathError}</p>
              ) : pathResults && pathResults.matches.length === 0 ? (
                <p className="text-[12px] text-fg-muted">No paths in the log match this pattern.</p>
              ) : pathResults ? (
                <>
                  <p className="text-[12px] text-fg-muted">
                    {pathResults.matches.length === 1 && pathResults.matches[0].target === '<end>'
                      ? `${pathResults.matches[0].count.toLocaleString()} case${pathResults.matches[0].count === 1 ? '' : 's'} end with ${pathResults.matches[0].source}`
                      : `${pathResults.matches.length} matching transition${pathResults.matches.length === 1 ? '' : 's'}, ${pathResults.matches.reduce((s, m) => s + m.count, 0).toLocaleString()} times in all`}
                  </p>
                  <div className="mt-2 flex max-h-28 flex-wrap gap-1.5 overflow-y-auto">
                    {pathResults.matches
                      .slice()
                      .sort((a, b) => b.count - a.count)
                      .slice(0, 24)
                      .map((m) => (
                        <span
                          key={`${m.source}->${m.target}`}
                          className="inline-flex items-center gap-1 rounded-full bg-tint px-2 py-0.5 text-[12px]"
                        >
                          {m.source} <span aria-hidden>→</span> {m.target}
                          <span className="font-mono text-fg-secondary">{m.count.toLocaleString()}</span>
                        </span>
                      ))}
                  </div>
                </>
              ) : null}
            </PanelCard>
          )}

          {/* The stage. Its height is the room left below its top, so the
              controls at its bottom are in view on load (E1, UX evaluation 3). */}
          {tab === 'map' ? (
            <div
              ref={stageRef}
              className="relative h-canvas bg-surface-1"
              style={stageHeight ? { ...STAGE_STYLE, height: stageHeight } : STAGE_STYLE}
            >
              {mapStage}
            </div>
          ) : tab === 'city' || tab === 'bpmn' ? (
            // City and BPMN zoom inside their stage, so they get its height
            // exactly and their controls stay in view.
            <div
              ref={stageRef}
              className="relative flex h-canvas flex-col overflow-hidden"
              style={stageHeight ? { height: stageHeight } : undefined}
            >
              {otherView}
            </div>
          ) : (
            // Happy path is a drawing you read, not zoom. It grows with the
            // page and scrolls sideways only.
            <div
              ref={stageRef}
              className="relative flex min-h-canvas flex-col"
              style={stageHeight ? { minHeight: stageHeight } : undefined}
            >
              {otherView}
            </div>
          )}

          {tab === 'map' && animationOpen && discovery && eventLogId && (
            <div className="relative border-t border-line-divider">
              <button
                type="button"
                onClick={() => setAnimationOpen(false)}
                aria-label="Close replay"
                className="absolute right-2 top-1/2 z-10 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md text-fg-muted hover:bg-tint hover:text-fg"
              >
                <X size={13} aria-hidden />
              </button>
              <AnimationController
                eventLogId={eventLogId}
                cyRef={cyRef}
                isReady={!!cyRef.current}
                onFlash={handleSigmaFlash}
                onReset={handleSigmaReset}
                filters={stableFilters}
              />
            </div>
          )}

          {tab === 'map' && discovery && discovery.nodes.length > 0 && (
            <div className="flex flex-wrap items-center gap-x-[18px] gap-y-2 border-t border-line-divider px-3.5 py-2.5 text-[12px] text-fg-secondary">
              <span>{sigma ? 'Line weight: how many cases take each path.' : legend}</span>
              {visible.hiddenNames.length > 0 && (
                <span className="ml-auto text-fg-muted" title={visible.hiddenNames.join(', ')}>
                  Hidden at this detail: {listNames(visible.hiddenNames)}
                </span>
              )}
            </div>
          )}
        </section>

        {tab === 'map' ? (
          inspector
        ) : (
          <div ref={setAsideSlot} className="flex min-w-0 flex-col gap-3.5 xl:w-[320px] xl:shrink-0" />
        )}
      </div>

      {/* Activity detail modal. `selectedNode` is the DFG node's sanitized id;
          the backend resolves activities by their original name, so pass the
          label (falling back to the id). */}
      {eventLogId && selectedNode && (
        <ActivityDetailModal
          eventLogId={eventLogId}
          activityName={selectedNodeData?.label ?? selectedNode}
          filters={stableFilters}
          isOpen={activityDetailOpen}
          onClose={() => setActivityDetailOpen(false)}
        />
      )}

      {eventLogId && edgeLabels && (
        <EdgeDetailModal
          eventLogId={eventLogId}
          source={edgeLabels.source}
          target={edgeLabels.target}
          filters={stableFilters}
          open={edgeModalOpen}
          onClose={() => setEdgeModalOpen(false)}
          onFilterWith={() =>
            setPanelFilters((prev) => ({
              ...prev,
              required_edges: [...(prev.required_edges ?? []), [edgeLabels.source, edgeLabels.target]],
            }))
          }
          onFilterWithout={() =>
            setPanelFilters((prev) => ({
              ...prev,
              forbidden_edges: [...(prev.forbidden_edges ?? []), [edgeLabels.source, edgeLabels.target]],
            }))
          }
        />
      )}
      {contextMenu && (
        <NodeContextMenu
          node={contextMenu.node}
          pos={{ x: contextMenu.x, y: contextMenu.y }}
          onClose={() => setContextMenu(null)}
          onIncludeActivity={(activity) =>
            addChip({ type: 'activity', label: `activity: ${activity}`, payload: { activity } })
          }
          onExcludeActivity={(activity) =>
            addChip({ type: 'activity_exclude', label: `exclude: ${activity}`, payload: { activity } })
          }
          onFocusActivity={(activity) => {
            addChip({ type: 'activity', label: `focus: ${activity}`, payload: { activity } });
          }}
          onShowDetails={(node) => {
            setSelectedNode(node.id);
            setActivityDetailOpen(true);
          }}
          onShowTreemap={(activity) => setTreemapActivity(activity)}
        />
      )}
      {treemapActivity && eventLogId && (
        <ActivityTreemapDrawer eventLogId={eventLogId} activity={treemapActivity} onClose={() => setTreemapActivity(null)} />
      )}
    </div>
  );
}
