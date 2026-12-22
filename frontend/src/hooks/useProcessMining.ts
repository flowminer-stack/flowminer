import { useState, useEffect, useCallback, useRef } from 'react';
import type {
  EventLog,
  EventLogPreview,
  ProcessSummary,
  DiscoveryResponse,
  ProcessFilter,
  Dashboard,
  DashboardPatch,
  DriftResponse,
  QueueMiningResponse,
} from '@/types';
import { eventLogs as eventLogsApi, mining, dashboards } from '@/api/client';
import { getCached, setCached, checkVersion } from '@/store/analysisCache';
import { describeApiError } from '@/utils/apiError';

// ─── useEventLogData ─────────────────────────────────────────────────────────

interface EventLogDataState {
  eventLog: EventLog | null;
  preview: EventLogPreview | null;
  summary: ProcessSummary | null;
  loading: boolean;
  previewLoading: boolean;
  summaryLoading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function useEventLogData(eventLogId: string | undefined): EventLogDataState {
  const cachedLog = eventLogId ? getCached<EventLog>(eventLogId, 'eventLog') : null;
  const cachedPreview = eventLogId ? getCached<EventLogPreview>(eventLogId, 'preview') : null;
  const cachedSummary = eventLogId ? getCached<ProcessSummary>(eventLogId, 'summary') : null;

  const [eventLog, setEventLog] = useState<EventLog | null>(cachedLog);
  const [preview, setPreview] = useState<EventLogPreview | null>(cachedPreview);
  const [summary, setSummary] = useState<ProcessSummary | null>(cachedSummary);
  const [loading, setLoading] = useState(!cachedLog);
  const [previewLoading, setPreviewLoading] = useState(!cachedPreview);
  const [summaryLoading, setSummaryLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const forceRefresh = useRef(false);

  const fetchData = useCallback(async () => {
    if (!eventLogId) return;

    // Check cache (skip on explicit refresh)
    if (!forceRefresh.current) {
      const cl = getCached<EventLog>(eventLogId, 'eventLog');
      const cp = getCached<EventLogPreview>(eventLogId, 'preview');
      const cs = getCached<ProcessSummary>(eventLogId, 'summary');
      if (cl) {
        setEventLog(cl);
        setPreview(cp);
        setSummary(cs);
        setLoading(false);
        setPreviewLoading(false);
        return;
      }
    }
    forceRefresh.current = false;

    setLoading(true);
    setError(null);

    try {
      const log = await eventLogsApi.get(eventLogId);
      setEventLog(log);
      setCached(eventLogId, 'eventLog', log);
      // The log itself is here. Pages can show their shell now while the
      // preview and the summary, which are slow on large logs, still load.
      setLoading(false);

      // Detect column-mapping changes and clear stale analysis data
      const version = [log.case_id_column, log.activity_column, log.timestamp_column, log.resource_column, log.cost_column].join('|');
      checkVersion(eventLogId, version);

      // An object-centric log has no row preview or case summary; asking
      // for them only adds two 400s (its pages read the OCEL endpoints).
      if (log.log_type === 'ocel') {
        setPreviewLoading(false);
        return;
      }

      // Fetch preview in parallel
      setPreviewLoading(true);
      eventLogsApi
        .preview(eventLogId)
        .then((p) => {
          setPreview(p);
          setCached(eventLogId, 'preview', p);
          setPreviewLoading(false);
        })
        .catch(() => {
          setPreviewLoading(false);
        });

      // If the event log is ready, fetch the summary
      if (log.status === 'ready') {
        setSummaryLoading(true);
        try {
          const s = await mining.getSummary(eventLogId);
          setSummary(s);
          setCached(eventLogId, 'summary', s);
        } catch {
          // Summary may not be available yet
        } finally {
          setSummaryLoading(false);
        }
      }
    } catch (err) {
      setError(describeApiError(err, 'Failed to load event log data').message);
    } finally {
      setLoading(false);
    }
  }, [eventLogId]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  const refresh = useCallback(async () => {
    forceRefresh.current = true;
    await fetchData();
  }, [fetchData]);

  return {
    eventLog,
    preview,
    summary,
    loading,
    previewLoading,
    summaryLoading,
    error,
    refresh,
  };
}

// ─── useProcessMap ───────────────────────────────────────────────────────────

type DiscoveryAlgorithm = 'dfg' | 'alpha' | 'heuristic' | 'inductive' | 'split_miner';

interface ProcessMapState {
  discovery: DiscoveryResponse | null;
  loading: boolean;
  error: string | null;
  refetch: (algorithm?: DiscoveryAlgorithm) => Promise<void>;
}

function filterCacheKey(algorithm: string, filters?: ProcessFilter, parameters?: Record<string, unknown>): string {
  const base = `discovery:${algorithm}`;
  const filterPart = (!filters || Object.keys(filters).length === 0) ? '' : `:${JSON.stringify(filters)}`;
  const paramPart = (!parameters || Object.keys(parameters).length === 0) ? '' : `:${JSON.stringify(parameters)}`;
  return `${base}${filterPart}${paramPart}`;
}

export function useProcessMap(
  eventLogId: string | undefined,
  algorithm: DiscoveryAlgorithm = 'dfg',
  filters?: ProcessFilter,
  parameters?: Record<string, unknown>,
): ProcessMapState {
  const cacheKey = filterCacheKey(algorithm, filters, parameters);
  const cached = eventLogId ? getCached<DiscoveryResponse>(eventLogId, cacheKey) : null;
  const [discovery, setDiscovery] = useState<DiscoveryResponse | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState<string | null>(null);

  const fetchDiscovery = useCallback(
    async (algo?: DiscoveryAlgorithm) => {
      if (!eventLogId) return;

      const key = filterCacheKey(algo ?? algorithm, filters, parameters);
      const existing = getCached<DiscoveryResponse>(eventLogId, key);
      if (existing) {
        setDiscovery(existing);
        setLoading(false);
        return;
      }

      setLoading(true);
      setError(null);

      try {
        const hasFilters = filters && Object.keys(filters).length > 0;
        const hasParams = parameters && Object.keys(parameters).length > 0;
        const result = await mining.discover({
          event_log_id: eventLogId,
          algorithm: algo ?? algorithm,
          ...(hasFilters ? { filters } : {}),
          ...(hasParams ? { parameters } : {}),
        });
        setCached(eventLogId, key, result);
        setDiscovery(result);
      } catch (err) {
        const message =
          err instanceof Error ? err.message : 'Failed to discover process map';
        setError(message);
      } finally {
        setLoading(false);
      }
    },
    [eventLogId, algorithm, filters, parameters],
  );

  useEffect(() => {
    fetchDiscovery();
  }, [fetchDiscovery]);

  return { discovery, loading, error, refetch: fetchDiscovery };
}

// ─── useDashboard ────────────────────────────────────────────────────────────

interface DashboardState {
  dashboard: Dashboard | null;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
  // Refetch without flipping `loading`, so the page keeps rendering. Used
  // when a collaborator changes the dashboard.
  reload: () => Promise<void>;
  // Applies the change locally first, then saves it. On failure the local
  // copy is rolled back and the error is rethrown for the caller to report.
  // A failed save never sets `error`, which is reserved for the initial load.
  updateDashboard: (data: DashboardPatch) => Promise<void>;
}

export function useDashboard(dashboardId: string | undefined): DashboardState {
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dashboardRef = useRef<Dashboard | null>(null);
  dashboardRef.current = dashboard;
  // Only the newest save may write its server response back, so a slow
  // earlier save can't undo a later local change.
  const saveSeq = useRef(0);

  const fetchDashboard = useCallback(async () => {
    if (!dashboardId) return;

    setLoading(true);
    setError(null);

    try {
      const d = await dashboards.get(dashboardId);
      setDashboard(d);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : 'Failed to load dashboard';
      setError(message);
    } finally {
      setLoading(false);
    }
  }, [dashboardId]);

  const reload = useCallback(async () => {
    if (!dashboardId) return;
    try {
      const d = await dashboards.get(dashboardId);
      setDashboard(d);
    } catch {
      // Keep showing the copy we have.
    }
  }, [dashboardId]);

  const updateDashboard = useCallback(
    async (data: DashboardPatch) => {
      if (!dashboardId) return;
      const previous = dashboardRef.current;
      if (previous) {
        const { share_expiry: _expiry, ...fields } = data;
        const next = { ...previous, ...fields };
        dashboardRef.current = next;
        setDashboard(next);
      }
      const seq = ++saveSeq.current;
      try {
        const updated = await dashboards.update(dashboardId, data);
        if (seq === saveSeq.current) setDashboard(updated);
      } catch (err) {
        if (previous && seq === saveSeq.current) setDashboard(previous);
        throw err;
      }
    },
    [dashboardId],
  );

  useEffect(() => {
    fetchDashboard();
  }, [fetchDashboard]);

  return {
    dashboard,
    loading,
    error,
    refresh: fetchDashboard,
    reload,
    updateDashboard,
  };
}

// ─── useDrift ─────────────────────────────────────────────────────────────────

interface DriftState {
  data: DriftResponse | null;
  loading: boolean;
  error: string | null;
  refetch: () => void;
}

/**
 * Fetch concept-drift analysis for an event log.
 *
 * Re-fetches automatically when eventLogId, window, or sensitivity change.
 */
export function useDrift(
  eventLogId: string | undefined,
  window: string = 'auto',
  sensitivity: number = 0.15,
  filters?: ProcessFilter,
): DriftState {
  const fKey = filters && Object.keys(filters).length ? JSON.stringify(filters) : '';
  const [data, setData] = useState<DriftResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

  const refetch = useCallback(() => setTick((t) => t + 1), []);

  useEffect(() => {
    if (!eventLogId) return;

    let cancelled = false;
    setLoading(true);
    setError(null);

    mining
      .getDrift(eventLogId, { window, sensitivity }, filters)
      .then((result) => {
        if (!cancelled) {
          setData(result);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof Error ? err.message : 'Failed to load drift analysis',
          );
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
    // fKey stands in for filters (a new object per render).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, window, sensitivity, tick, fKey]);

  return { data, loading, error, refetch };
}

// ─── useQueueAnalysis ────────────────────────────────────────────────────────

interface QueueAnalysisState {
  data: QueueMiningResponse | null;
  loading: boolean;
  error: string | null;
  refresh: () => Promise<void>;
}

export function useQueueAnalysis(
  eventLogId: string | undefined,
  filters?: ProcessFilter,
): QueueAnalysisState {
  const fKey = filters && Object.keys(filters).length ? JSON.stringify(filters) : '';
  const [data, setData] = useState<QueueMiningResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fetch = useCallback(async () => {
    if (!eventLogId) return;
    setLoading(true);
    setError(null);
    try {
      const result = await mining.getQueueAnalysis(eventLogId, fKey ? (JSON.parse(fKey) as ProcessFilter) : undefined);
      setData(result);
    } catch (err) {
      const message =
        err instanceof Error ? err.message : 'Failed to load queue analysis';
      setError(message);
    } finally {
      setLoading(false);
    }
  }, [eventLogId, fKey]);

  useEffect(() => {
    fetch();
  }, [fetch]);

  return { data, loading, error, refresh: fetch };
}
