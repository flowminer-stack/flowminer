// Dashboard-wide state that every widget reads: the filters, the refresh
// counter, whether this is the live or the shared view, and the drill-down
// handler. Also the hook that fetches one widget's data.

import { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { dashboardData } from '@/api/dashboardData';
import type { ProcessFilter } from '@/types';
import type { DataSourceLog, WidgetDataEnvelope } from '@/types/dashboardData';
import type { ResolvedWidget } from './registry';

export interface DrillTarget {
  eventLogId: string;
  /** Narrowing added on top of the dashboard filters. */
  filters: ProcessFilter;
  /** Process view tab to open. */
  tab?: 'cases';
  /** Case to open in the Cases tab. */
  caseId?: string;
}

export interface EnvelopeSummary {
  eventLogId: string;
  eventLogName: string;
  totalCases: number;
  filteredCases: number;
  at: number;
}

export interface DashboardRuntimeValue {
  mode: 'live' | 'shared';
  shareToken?: string;
  /** null for a cross-project dashboard. */
  projectId: string | null;
  filters: ProcessFilter | null;
  /** Bumped by manual and automatic refresh. */
  refreshNonce: number;
  /** Logs by id, from /dashboard-data/sources. Used for project names. */
  sources: Map<string, DataSourceLog>;
  showProjectNames: boolean;
  onDrill?: (target: DrillTarget) => void;
  onEnvelope?: (widgetId: string, summary: EnvelopeSummary) => void;
}

const DashboardRuntimeContext = createContext<DashboardRuntimeValue>({
  mode: 'live',
  projectId: null,
  filters: null,
  refreshNonce: 0,
  sources: new Map(),
  showProjectNames: false,
});

export function DashboardRuntimeProvider({
  value,
  children,
}: {
  value: DashboardRuntimeValue;
  children: ReactNode;
}) {
  return (
    <DashboardRuntimeContext.Provider value={value}>{children}</DashboardRuntimeContext.Provider>
  );
}

export function useDashboardRuntime(): DashboardRuntimeValue {
  return useContext(DashboardRuntimeContext);
}

/** Drop empty keys so `{}` and `null` mean the same thing. */
/**
 * JSON with object keys sorted and null/undefined dropped, so two filter or
 * param objects that mean the same thing give the same string. Used for
 * request keys: the server returns stored filters with a different key order
 * and with defaults filled in, and a plain JSON.stringify would treat that
 * as a new request and refetch every widget.
 */
export function stableKey(value: unknown): string {
  const canonical = (v: unknown): unknown => {
    if (Array.isArray(v)) return v.map(canonical);
    if (v && typeof v === 'object') {
      const out: Record<string, unknown> = {};
      for (const k of Object.keys(v as Record<string, unknown>).sort()) {
        const item = (v as Record<string, unknown>)[k];
        if (item !== undefined && item !== null) out[k] = canonical(item);
      }
      return out;
    }
    return v;
  };
  return JSON.stringify(canonical(value) ?? null);
}

export function normalizeFilters(f: ProcessFilter | null | undefined): ProcessFilter | null {
  if (!f) return null;
  const out: ProcessFilter = {};
  if (f.time_start) out.time_start = f.time_start;
  if (f.time_end) out.time_end = f.time_end;
  if (f.duration_min != null) out.duration_min = f.duration_min;
  if (f.duration_max != null) out.duration_max = f.duration_max;
  if (f.activities_include?.length) out.activities_include = f.activities_include;
  if (f.activities_exclude?.length) out.activities_exclude = f.activities_exclude;
  if (f.start_activities?.length) out.start_activities = f.start_activities;
  if (f.end_activities?.length) out.end_activities = f.end_activities;
  if (f.variants?.length) out.variants = f.variants;
  // One shape for attribute filters whether they come from the filter bar or
  // back from the server (which fills in exclude: false).
  const attrs = (f.attributes ?? [])
    .filter((a) => a.column && a.values.length > 0)
    .map((a) => ({ column: a.column, values: a.values, exclude: !!a.exclude }));
  if (attrs.length) out.attributes = attrs;
  if (f.required_edges?.length) out.required_edges = f.required_edges;
  if (f.forbidden_edges?.length) out.forbidden_edges = f.forbidden_edges;
  return Object.keys(out).length ? out : null;
}

/** Combine the dashboard filters with a drill-down narrowing. */
export function mergeFilters(base: ProcessFilter | null, extra: ProcessFilter): ProcessFilter {
  const out: ProcessFilter = { ...(base ?? {}) };
  if (extra.activities_include?.length) {
    out.activities_include = Array.from(
      new Set([...(out.activities_include ?? []), ...extra.activities_include]),
    );
  }
  if (extra.variants) out.variants = extra.variants;
  if (extra.attributes?.length) {
    out.attributes = [...(out.attributes ?? []), ...extra.attributes];
  }
  if (extra.time_start) out.time_start = extra.time_start;
  if (extra.time_end) out.time_end = extra.time_end;
  return out;
}

export function errorMessage(err: unknown): string {
  const anyErr = err as { response?: { status?: number; data?: { detail?: unknown } } };
  const detail = anyErr?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail[0] && typeof detail[0].msg === 'string') return detail[0].msg;
  const status = anyErr?.response?.status;
  if (status === 404) return 'The event log was not found or you no longer have access to it.';
  if (status && status >= 500) return 'The server could not compute this widget.';
  if (err instanceof Error && err.message) return err.message;
  return 'Could not load data.';
}

export interface WidgetDataState<T> {
  envelope: WidgetDataEnvelope<T> | null;
  /** True on first load and when the request changes. */
  loading: boolean;
  /** True while a refresh runs and older data is still on screen. */
  refreshing: boolean;
  error: string | null;
  /** The widget has no event log bound. */
  unbound: boolean;
  retry: () => void;
}

/**
 * Fetch one widget's data. The live view posts the request built from the
 * widget config plus the dashboard filters. The shared view only names the
 * widget; the server reads everything else from the stored dashboard.
 */
// Recent widget responses, keyed by request key and refresh count. A widget
// remounts when the grid switches between its stacked and grid layouts (the
// container width crossing 720px, even for a moment) or when the user comes
// back to the dashboard; without this, every remount refetched every widget.
// A manual or automatic refresh bumps the refresh count, so it still fetches.
const RESPONSE_TTL_MS = 60_000;
const responseCache = new Map<string, { envelope: WidgetDataEnvelope<unknown>; at: number }>();

function cachedResponse<T>(cacheKey: string): { envelope: WidgetDataEnvelope<T>; at: number } | null {
  const hit = responseCache.get(cacheKey);
  if (!hit) return null;
  if (Date.now() - hit.at > RESPONSE_TTL_MS) {
    responseCache.delete(cacheKey);
    return null;
  }
  return hit as { envelope: WidgetDataEnvelope<T>; at: number };
}

export function useWidgetData<T>(widgetId: string, resolved: ResolvedWidget): WidgetDataState<T> {
  const runtime = useDashboardRuntime();
  const { mode, shareToken, filters, refreshNonce, onEnvelope } = runtime;
  const { kind, params, eventLogId } = resolved;
  const [retryTick, setRetryTick] = useState(0);

  const key = useMemo(
    () =>
      mode === 'shared'
        ? stableKey(['shared', shareToken, widgetId, kind, params, eventLogId])
        : stableKey(['live', eventLogId, kind, params, filters]),
    [mode, shareToken, widgetId, kind, params, eventLogId, filters],
  );

  const unbound = mode === 'live' && !eventLogId;
  const cacheKey = `${key}#${refreshNonce}`;
  const [state, setState] = useState<{
    key: string | null;
    envelope: WidgetDataEnvelope<T> | null;
    loading: boolean;
    error: string | null;
  }>(() => {
    // Start from a recent response for the same request, if there is one.
    const hit = !unbound && kind ? cachedResponse<T>(cacheKey) : null;
    return hit
      ? { key, envelope: hit.envelope, loading: false, error: null }
      : { key: null, envelope: null, loading: !unbound && !!kind, error: null };
  });

  const onEnvelopeRef = useRef(onEnvelope);
  onEnvelopeRef.current = onEnvelope;

  useEffect(() => {
    if (!kind || unbound) return;
    const hit = cachedResponse<T>(cacheKey);
    if (hit) {
      setState({ key, envelope: hit.envelope, loading: false, error: null });
      onEnvelopeRef.current?.(widgetId, {
        eventLogId: hit.envelope.event_log_id,
        eventLogName: hit.envelope.event_log_name,
        totalCases: hit.envelope.total_cases,
        filteredCases: hit.envelope.filtered_cases,
        at: hit.at,
      });
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setState((s) => ({
      key,
      envelope: s.key === key ? s.envelope : null,
      loading: true,
      error: null,
    }));
    const request =
      mode === 'shared' && shareToken
        ? dashboardData.getSharedWidget<T>(shareToken, widgetId, controller.signal)
        : dashboardData.getWidget<T>(
            {
              event_log_id: eventLogId as string,
              kind,
              filters: filters ?? null,
              params,
            },
            controller.signal,
          );
    request
      .then((envelope) => {
        if (cancelled) return;
        responseCache.set(cacheKey, { envelope: envelope as WidgetDataEnvelope<unknown>, at: Date.now() });
        setState({ key, envelope, loading: false, error: null });
        onEnvelopeRef.current?.(widgetId, {
          eventLogId: envelope.event_log_id,
          eventLogName: envelope.event_log_name,
          totalCases: envelope.total_cases,
          filteredCases: envelope.filtered_cases,
          at: Date.now(),
        });
      })
      .catch((err) => {
        if (cancelled) return;
        setState((s) => ({ ...s, key, loading: false, error: errorMessage(err) }));
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
    // `key` covers kind, params, filters and the log id.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, refreshNonce, retryTick, unbound]);

  const sameRequest = state.key === key;
  return {
    envelope: sameRequest ? state.envelope : null,
    loading: !unbound && !!kind && (!sameRequest || (state.loading && !state.envelope)),
    refreshing: sameRequest && state.loading && !!state.envelope,
    error: sameRequest ? state.error : null,
    unbound,
    retry: () => setRetryTick((t) => t + 1),
  };
}
