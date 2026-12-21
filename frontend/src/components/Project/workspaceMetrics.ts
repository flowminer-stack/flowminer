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

/** The parts of a log's health score in one line, the same wording on every
 * page: "On time 82%, Rework-free 70%, Throughput trend not scored". */
export function healthPartsText(log: Pick<OverviewLogMetrics, 'health_parts'> | null | undefined): string | null {
  const parts = log?.health_parts ?? [];
  if (parts.length === 0) return null;
  return parts
    .map((p) => `${p.label} ${p.scored ? `${Math.round(p.value * 100)}%` : 'not scored'} (weight ${Math.round(p.weight * 100)}%)`)
    .join(', ');
}

/* ── Health bands ───────────────────────────────────────────────────────── */

export type HealthBand = { label: 'Good' | 'Fair' | 'Poor'; pill: PillTone; dot: DotTone; text: string };

const BANDS: Record<HealthBand['label'], HealthBand> = {
  Good: { label: 'Good', pill: 'success', dot: 'success', text: 'text-success' },
  Fair: { label: 'Fair', pill: 'warning', dot: 'warning', text: 'text-warning' },
  Poor: { label: 'Poor', pill: 'accent', dot: 'accent', text: 'text-accent-strong' },
};

/** The band for a bare score. Prefer `logBand` for a log: the server only
 * calls a log Poor with enough cases and a clear miss. */
export function healthBand(score: number): HealthBand {
  if (score >= 75) return BANDS.Good;
  if (score >= 50) return BANDS.Fair;
  return BANDS.Poor;
}

/** The band the server gave this log, or one from its score for older answers. */
export function logBand(log: OverviewLogMetrics): HealthBand | null {
  if (log.health_band) return BANDS[log.health_band];
  return log.health_score !== null ? healthBand(log.health_score) : null;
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

/** The band for a group of logs: from the weighted score, but Poor only
 * when one of the logs is Poor by the server's rule. */
export function groupBand(logs: OverviewLogMetrics[], score: number | null): HealthBand | null {
  if (score === null) return null;
  const band = healthBand(score);
  if (band.label === 'Poor' && !logs.some((l) => logBand(l)?.label === 'Poor')) return BANDS.Fair;
  return band;
}

/** Where the SLA target behind a health score comes from, in one line. */
export function slaSourceText(metrics: OverviewMetricsResponse | null): string {
  if (metrics?.sla_days != null)
    return `On this page every log is measured against ${plural(metrics.sla_days, 'day')} (the Overview setting). Project pages and Process health keep each log's own target.`;
  return "Each log is measured against its own target: the one you set, or else its typical duration (80% of its cases finish within it).";
}

/* ── SLA preference ─────────────────────────────────────────────────────── */

// The Overview switch: null means each log uses its own target (the
// default), a number overrides every log.
export const SLA_OPTIONS = [7, 14, 30] as const;
const SLA_STORAGE_KEY = 'flowminer-overview-sla-days';

export function readSlaDays(): number | null {
  try {
    const stored = Number(localStorage.getItem(SLA_STORAGE_KEY));
    if ((SLA_OPTIONS as readonly number[]).includes(stored)) return stored;
  } catch {
    /* localStorage unavailable */
  }
  return null;
}

export function writeSlaDays(days: number | null) {
  try {
    if (days === null) localStorage.removeItem(SLA_STORAGE_KEY);
    else localStorage.setItem(SLA_STORAGE_KEY, String(days));
  } catch {
    /* ignore */
  }
}

// Per-log targets used to live in this browser, keyed by log id. They are
// saved on the server now (the log's settings); these helpers only read the
// old ones so the project page can offer to save them for everyone once.
const LOG_TARGETS_KEY = 'flowminer-log-sla-targets';
const LOG_TARGETS_EVENT = 'flowminer-log-sla-targets';

export function readLogTargets(): Record<string, number> {
  try {
    const raw = JSON.parse(localStorage.getItem(LOG_TARGETS_KEY) ?? '{}') as Record<string, unknown>;
    const out: Record<string, number> = {};
    for (const [id, v] of Object.entries(raw)) {
      const n = Number(v);
      if (Number.isFinite(n) && n > 0 && n <= 3650) out[id] = n;
    }
    return out;
  } catch {
    return {};
  }
}

/** Ask every metrics hook to load again, for example after a target changed. */
export function refreshWorkspaceMetrics() {
  cache.clear();
  window.dispatchEvent(new Event(LOG_TARGETS_EVENT));
}

/** Set (days) or clear (null) the old browser-only target for one log. */
export function writeLogTarget(logId: string, days: number | null) {
  const next = readLogTargets();
  if (days === null) delete next[logId];
  else next[logId] = days;
  try {
    localStorage.setItem(LOG_TARGETS_KEY, JSON.stringify(next));
  } catch {
    /* ignore */
  }
  window.dispatchEvent(new Event(LOG_TARGETS_EVENT));
}

/* ── Metrics hook ───────────────────────────────────────────────────────── */

// The metrics call loads every log's dataframe. Keep the last answer per SLA
// setting for a minute so going Overview → Projects → a project doesn't ask again.
const CACHE_MS = 60_000;
const cache = new Map<string, { at: number; data: OverviewMetricsResponse }>();

export interface WorkspaceMetrics {
  metrics: OverviewMetricsResponse | null;
  loading: boolean;
  error: string | null;
  reload: () => void;
}

function requestKey(slaDays: number | null): string {
  return slaDays !== null ? `all:${slaDays}` : 'log';
}

/**
 * Per-log health metrics. `slaDays` null measures each log against its own
 * target (saved in the log's settings, else derived from the log). Pass
 * `enabled = false` to hold the request (for example until the page knows
 * there are logs at all).
 */
export function useWorkspaceMetrics(slaDays: number | null, enabled = true): WorkspaceMetrics {
  const key = requestKey(slaDays);
  const cached = cache.get(key);
  const [metrics, setMetrics] = useState<OverviewMetricsResponse | null>(cached?.data ?? null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Responses from older requests are dropped so a slow 7-day answer can't
  // overwrite a newer 30-day one.
  const request = useRef(0);

  const load = useCallback((days: number | null, force: boolean) => {
    const k = requestKey(days);
    const hit = cache.get(k);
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
        cache.set(k, { at: Date.now(), data: res });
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

  useEffect(() => {
    const onChange = () => {
      if (enabled) load(slaDays, true);
    };
    window.addEventListener(LOG_TARGETS_EVENT, onChange);
    return () => window.removeEventListener(LOG_TARGETS_EVENT, onChange);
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
