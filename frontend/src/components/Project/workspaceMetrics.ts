// Shared by the workspace pages (Overview, Projects, a project). They all show
// the same per-log health numbers, so they read one /overview/metrics answer
// and format it the same way.
import { useCallback, useEffect, useRef, useState } from 'react';
import { overviewMetrics } from '@/api/dashboardData';
import type { OverviewLogMetrics, OverviewMetricsResponse } from '@/types/dashboardData';
import type { DotTone, PillTone } from '@/components/ui';
import { formatDuration, formatPercentage } from '@/utils/format';

/* ── Formatting ─────────────────────────────────────────────────────────── */

/** "1 log", "3 logs". Pass the plural form for irregular nouns. */
export function plural(n: number, singular: string, pluralForm = `${singular}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? singular : pluralForm}`;
}

export function formatSeconds(s: number | null | undefined): string {
  return s === null || s === undefined || !Number.isFinite(s) ? '—' : formatDuration(s);
}

/** A 0 to 1 ratio as "42.4%". */
export function formatRate(r: number | null | undefined): string {
  return r === null || r === undefined || !Number.isFinite(r) ? '—' : formatPercentage(r, 1);
}

export function errorMessage(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (e instanceof Error && e.message) return e.message;
  return fallback;
}

/* ── Health bands ───────────────────────────────────────────────────────── */

export type HealthBand = { label: 'Good' | 'Fair' | 'Poor'; pill: PillTone; dot: DotTone; text: string };

export function healthBand(score: number): HealthBand {
  if (score >= 75) return { label: 'Good', pill: 'success', dot: 'success', text: 'text-success' };
  if (score >= 50) return { label: 'Fair', pill: 'warning', dot: 'warning', text: 'text-warning' };
  return { label: 'Poor', pill: 'accent', dot: 'accent', text: 'text-accent-strong' };
}

/** Case-weighted health of a group of logs (a project). Null when none is scored. */
export function weightedHealth(logs: OverviewLogMetrics[]): number | null {
  let sum = 0;
  let weight = 0;
  for (const l of logs) {
    if (l.health_score === null) continue;
    const w = Math.max(1, l.cases);
    sum += l.health_score * w;
    weight += w;
  }
  return weight > 0 ? sum / weight : null;
}

/* ── SLA preference ─────────────────────────────────────────────────────── */

export const SLA_OPTIONS = [7, 14, 30] as const;
const SLA_STORAGE_KEY = 'flowminer-overview-sla-days';

export function readSlaDays(): number {
  try {
    const stored = Number(localStorage.getItem(SLA_STORAGE_KEY));
    if ((SLA_OPTIONS as readonly number[]).includes(stored)) return stored;
  } catch {
    /* localStorage unavailable */
  }
  return 7;
}

export function writeSlaDays(days: number) {
  try {
    localStorage.setItem(SLA_STORAGE_KEY, String(days));
  } catch {
    /* ignore */
  }
}

/* ── Metrics hook ───────────────────────────────────────────────────────── */

// The metrics call loads every log's dataframe. Keep the last answer per SLA
// for a minute so going Overview → Projects → a project doesn't ask again.
const CACHE_MS = 60_000;
const cache = new Map<number, { at: number; data: OverviewMetricsResponse }>();

export interface WorkspaceMetrics {
  metrics: OverviewMetricsResponse | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

/**
 * Per-log health metrics for the given SLA. Pass `enabled = false` to hold
 * the request (for example until the page knows there are logs at all).
 */
export function useWorkspaceMetrics(slaDays: number, enabled = true): WorkspaceMetrics {
  const cached = cache.get(slaDays);
  const [metrics, setMetrics] = useState<OverviewMetricsResponse | null>(cached?.data ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Responses from older requests are dropped so a slow 7-day answer can't
  // overwrite a newer 30-day one.
  const request = useRef(0);

  const load = useCallback((days: number, force: boolean) => {
    const hit = cache.get(days);
    if (!force && hit && Date.now() - hit.at < CACHE_MS) {
      request.current++;
      setMetrics(hit.data);
      setError(null);
      setLoading(false);
      return;
    }
    const id = ++request.current;
    setLoading(true);
    setError(null);
    overviewMetrics
      .get(days)
      .then((res) => {
        cache.set(days, { at: Date.now(), data: res });
        if (id !== request.current) return;
        setMetrics(res);
        setLoading(false);
      })
      .catch((e) => {
        if (id !== request.current) return;
        setMetrics(null);
        setError(errorMessage(e, 'Could not load process metrics'));
        setLoading(false);
      });
  }, []);

  useEffect(() => {
    if (enabled) load(slaDays, false);
  }, [enabled, slaDays, load]);

  useEffect(
    () => () => {
      request.current++;
    },
    [],
  );

  const reload = useCallback(() => load(slaDays, true), [load, slaDays]);
  return { metrics, loading, error, reload };
}
