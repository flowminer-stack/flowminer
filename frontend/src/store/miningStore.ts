import { create } from 'zustand';
import type {
  DiscoveryResponse,
  VariantResponse,
  BottleneckResponse,
  ConformanceResponse,
  RootCauseResponse,
  ProcessStatistics,
  ProcessSummary,
  ProcessFilter,
  ConformanceModelChoice,
} from '@/types';
import { mining as miningApi } from '@/api/client';

type FilteredSlice = 'variants' | 'bottlenecks' | 'rootCause' | 'statistics' | 'summary' | 'conformance';

function detailOf(error: unknown): string | null {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : null;
}

function keyOf(filters?: ProcessFilter): string {
  return filters && Object.keys(filters).length ? JSON.stringify(filters) : '';
}

// ─── Mining Slice ────────────────────────────────────────────────────────────

interface MiningSlice {
  _cachedEventLogId: string | null;
  // The filter each slice was fetched with, so a chip change refetches it.
  _filterKeys: Partial<Record<FilteredSlice, string>>;
  discoveryResult: DiscoveryResponse | null;
  variants: VariantResponse | null;
  bottlenecks: BottleneckResponse | null;
  conformance: ConformanceResponse | null;
  rootCause: RootCauseResponse | null;
  statistics: ProcessStatistics | null;
  summary: ProcessSummary | null;
  discoveryLoading: boolean;
  variantsLoading: boolean;
  bottlenecksLoading: boolean;
  conformanceLoading: boolean;
  rootCauseLoading: boolean;
  statisticsLoading: boolean;
  summaryLoading: boolean;
  error: string | null;
  fetchDiscovery: (
    eventLogId: string,
    algorithm?: 'dfg' | 'alpha' | 'heuristic' | 'inductive' | 'split_miner',
  ) => Promise<void>;
  fetchVariants: (eventLogId: string, filters?: ProcessFilter) => Promise<void>;
  fetchBottlenecks: (eventLogId: string, filters?: ProcessFilter) => Promise<void>;
  /** Conformance for the cases ``filters`` keeps, against the model
   *  ``model`` picks (the stored reference model by default). */
  fetchConformance: (
    eventLogId: string,
    filters?: ProcessFilter,
    model?: ConformanceModelChoice,
  ) => Promise<void>;
  fetchRootCause: (eventLogId: string, filters?: ProcessFilter) => Promise<void>;
  fetchStatistics: (eventLogId: string, filters?: ProcessFilter) => Promise<void>;
  fetchSummary: (eventLogId: string, filters?: ProcessFilter) => Promise<void>;
  clearMining: () => void;
}

const _miningDefaults = {
  _filterKeys: {} as Partial<Record<FilteredSlice, string>>,
  discoveryResult: null as DiscoveryResponse | null,
  variants: null as VariantResponse | null,
  bottlenecks: null as BottleneckResponse | null,
  conformance: null as ConformanceResponse | null,
  rootCause: null as RootCauseResponse | null,
  statistics: null as ProcessStatistics | null,
  summary: null as ProcessSummary | null,
  error: null as string | null,
};

export const useMiningStore = create<MiningSlice>()((set, get) => ({
  _cachedEventLogId: null,
  ...(_miningDefaults),
  discoveryLoading: false,
  variantsLoading: false,
  bottlenecksLoading: false,
  conformanceLoading: false,
  rootCauseLoading: false,
  statisticsLoading: false,
  summaryLoading: false,

  fetchDiscovery: async (eventLogId, algorithm = 'dfg') => {
    const s = get();
    if (s._cachedEventLogId !== eventLogId) {
      set({ _cachedEventLogId: eventLogId, ..._miningDefaults });
    } else if (s.discoveryResult !== null) {
      return;
    }
    set({ discoveryLoading: true, error: null });
    try {
      const result = await miningApi.discover({
        event_log_id: eventLogId,
        algorithm: algorithm as 'dfg' | 'alpha' | 'heuristic' | 'inductive' | 'split_miner',
      });
      set({ discoveryResult: result, discoveryLoading: false });
    } catch (error) {
      const message =
        detailOf(error) ??
        (error instanceof Error ? error.message : 'Failed to discover process');
      set({ discoveryLoading: false, error: message });
    }
  },

  fetchVariants: async (eventLogId, filters) => {
    const s = get();
    const key = keyOf(filters);
    if (s._cachedEventLogId !== eventLogId) {
      set({ _cachedEventLogId: eventLogId, ..._miningDefaults });
    } else if (s.variants !== null && (s._filterKeys.variants ?? '') === key) {
      return;
    }
    set((st) => ({ _filterKeys: { ...st._filterKeys, variants: key } }));
    set({ variantsLoading: true, error: null });
    try {
      const variants = await miningApi.getVariants(eventLogId, filters);
      // A newer request (another filter) owns the slice now.
      if ((get()._filterKeys.variants ?? '') !== key) return;
      set({ variants, variantsLoading: false });
    } catch (error) {
      const message =
        detailOf(error) ??
        (error instanceof Error ? error.message : 'Failed to fetch variants');
      set({ variantsLoading: false, error: message });
    }
  },

  fetchBottlenecks: async (eventLogId, filters) => {
    const s = get();
    const key = keyOf(filters);
    if (s._cachedEventLogId !== eventLogId) {
      set({ _cachedEventLogId: eventLogId, ..._miningDefaults });
    } else if (s.bottlenecks !== null && (s._filterKeys.bottlenecks ?? '') === key) {
      return;
    }
    set((st) => ({ _filterKeys: { ...st._filterKeys, bottlenecks: key } }));
    set({ bottlenecksLoading: true, error: null });
    try {
      const bottlenecks = await miningApi.getBottlenecks(eventLogId, filters);
      // A newer request (another filter) owns the slice now.
      if ((get()._filterKeys.bottlenecks ?? '') !== key) return;
      set({ bottlenecks, bottlenecksLoading: false });
    } catch (error) {
      const message =
        detailOf(error) ??
        (error instanceof Error
          ? error.message
          : 'Failed to fetch bottlenecks');
      set({ bottlenecksLoading: false, error: message });
    }
  },

  fetchConformance: async (eventLogId, filters, model = 'auto') => {
    const s = get();
    const key = `${model}|${keyOf(filters)}`;
    if (s._cachedEventLogId !== eventLogId) {
      set({ _cachedEventLogId: eventLogId, ..._miningDefaults });
    } else if (s.conformance !== null && (s._filterKeys.conformance ?? '') === key) {
      return;
    }
    set((st) => ({ _filterKeys: { ...st._filterKeys, conformance: key } }));
    set({ conformanceLoading: true, error: null });
    try {
      const conformance = await miningApi.getConformance(eventLogId, { filters, model });
      // A newer request (another filter or model) owns the slice now.
      if ((get()._filterKeys.conformance ?? '') !== key) return;
      set({ conformance, conformanceLoading: false });
    } catch (error) {
      if ((get()._filterKeys.conformance ?? '') !== key) return;
      const message =
        detailOf(error) ??
        (error instanceof Error ? error.message : 'Failed to check conformance');
      set({ conformanceLoading: false, error: message });
    }
  },

  fetchRootCause: async (eventLogId, filters) => {
    const s = get();
    const key = keyOf(filters);
    if (s._cachedEventLogId !== eventLogId) {
      set({ _cachedEventLogId: eventLogId, ..._miningDefaults });
    } else if (s.rootCause !== null && (s._filterKeys.rootCause ?? '') === key) {
      return;
    }
    set((st) => ({ _filterKeys: { ...st._filterKeys, rootCause: key } }));
    set({ rootCauseLoading: true, error: null });
    try {
      const rootCause = await miningApi.getRootCause(eventLogId, filters);
      // A newer request (another filter) owns the slice now.
      if ((get()._filterKeys.rootCause ?? '') !== key) return;
      set({ rootCause, rootCauseLoading: false });
    } catch (error) {
      const message =
        detailOf(error) ??
        (error instanceof Error
          ? error.message
          : 'Failed to fetch root cause analysis');
      set({ rootCauseLoading: false, error: message });
    }
  },

  fetchStatistics: async (eventLogId, filters) => {
    const s = get();
    const key = keyOf(filters);
    if (s._cachedEventLogId !== eventLogId) {
      set({ _cachedEventLogId: eventLogId, ..._miningDefaults });
    } else if (s.statistics !== null && (s._filterKeys.statistics ?? '') === key) {
      return;
    }
    set((st) => ({ _filterKeys: { ...st._filterKeys, statistics: key } }));
    set({ statisticsLoading: true, error: null });
    try {
      const statistics = await miningApi.getStatistics(eventLogId, filters);
      // A newer request (another filter) owns the slice now.
      if ((get()._filterKeys.statistics ?? '') !== key) return;
      set({ statistics, statisticsLoading: false });
    } catch (error) {
      const message =
        detailOf(error) ??
        (error instanceof Error
          ? error.message
          : 'Failed to fetch statistics');
      set({ statisticsLoading: false, error: message });
    }
  },

  fetchSummary: async (eventLogId, filters) => {
    const s = get();
    const key = keyOf(filters);
    if (s._cachedEventLogId !== eventLogId) {
      set({ _cachedEventLogId: eventLogId, ..._miningDefaults });
    } else if (s.summary !== null && (s._filterKeys.summary ?? '') === key) {
      return;
    }
    set((st) => ({ _filterKeys: { ...st._filterKeys, summary: key } }));
    set({ summaryLoading: true, error: null });
    try {
      const summary = await miningApi.getSummary(eventLogId, filters);
      // A newer request (another filter) owns the slice now.
      if ((get()._filterKeys.summary ?? '') !== key) return;
      set({ summary, summaryLoading: false });
    } catch (error) {
      const message =
        detailOf(error) ??
        (error instanceof Error ? error.message : 'Failed to fetch summary');
      set({ summaryLoading: false, error: message });
    }
  },

  clearMining: () =>
    set({
      _cachedEventLogId: null,
      ..._miningDefaults,
    }),
}));
