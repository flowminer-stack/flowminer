// Shared cross-view filter context.
//
// This is the backbone for a whole cluster of competitive features we
// ship in Wave 0 / 1:
//
//   - Click-to-filter (UiPath / Celonis / ARIS): clicking a node on any
//     visualisation adds a persistent chip here.
//   - Filter breadcrumb with per-chip undo (Apromore / Signavio): the
//     chips are rendered as a persistent pill bar above the main view.
//   - "Focus this variant" (Apromore / Disco): stashes the variant's
//     activity sequence as a scope filter that re-runs analyses.
//   - Saved views as URLs (UiPath): we serialise this state into the
//     URL query string so sharing a link reproduces the exact analysis.
//   - Filter export / import (Microsoft PAPM): JSON dump of the chips.
//   - Auto-inject current filter into AI chat (KYP.ai): chat endpoints
//     read from this store.
//   - Associative cross-filter (Mehrwerk mpmX): any widget that adds
//     a chip re-filters every other widget subscribing to the store.
//
// Keep this store tiny on purpose — heavy analysis state lives in
// useMiningStore; this is purely filter definitions.

import { useMemo } from 'react';
import { create } from 'zustand';
import type { ProcessFilter, TimeMode } from '@/types';
import { formatDuration, plural } from '@/utils/format';

export type FilterChipType =
  | 'activity'         // include only cases touching this activity
  | 'activity_exclude' // exclude cases touching this activity
  | 'start_activity'   // cases that start with this activity
  | 'end_activity'     // cases that end with this activity
  | 'edge'             // include cases traversing this DFG edge
  | 'edge_exclude'     // exclude cases traversing this DFG edge
  | 'variant'          // scope to one variant by activity sequence
  | 'case'             // filter expression, or an explicit case id subset
  | 'attribute_range'  // numeric attribute within [min, max]
  | 'attribute_value'  // categorical attribute equals value
  | 'duration_range'   // case duration within [min, max] seconds
  | 'time_range'       // time range; payload.mode says how it applies
  | 'resource';        // one or more resource names

export interface FilterChip {
  id: string; // uuid — used for dedup + per-chip remove
  type: FilterChipType;
  label: string; // human-readable, rendered on the chip
  // Free-form payload the backend readers know how to unpack. We keep
  // it typed as `unknown` here and push all validation to the caller.
  payload: Record<string, unknown>;
  // A chip that belongs to one log tab. "Show these cases" on the
  // bottlenecks page opens Cases with a chip scoped to it, and the chip
  // goes when you leave Cases, so it can't quietly change the numbers on
  // the page you came from (N10). Chips added in the scope bar have no
  // scope and apply everywhere.
  scope?: 'cases';
}

export interface FilterState {
  eventLogId: string | null;
  chips: FilterChip[];
  // Per-chip hidden state so users can toggle a chip "off" without
  // deleting it. Keyed by chip id.
  disabled: Record<string, boolean>;
}

interface FilterActions {
  setEventLog: (id: string | null) => void;
  addChip: (chip: Omit<FilterChip, 'id'>) => string;
  removeChip: (id: string) => void;
  toggleChip: (id: string) => void;
  clearChips: () => void;
  // Remove the chips scoped to a tab other than ``tab``.
  dropScopedChips: (tab: string) => void;
  // Serialise to JSON for export / URL / AI-context injection.
  serialise: () => string;
  // Replace the whole chip list from a serialised blob.
  deserialise: (json: string) => void;
  // Build the backend filter query params. Every analysis endpoint that
  // accepts filters reads from this helper so chip semantics stay
  // consistent across pages.
  toQuery: () => Record<string, string>;
  // Project the active chips into the ``ProcessFilter`` every filtered
  // endpoint takes (the map's POST body, the ``filters`` query parameter of
  // the analysis GETs, dashboard widgets). Every chip kind has a field, so
  // no chip is dropped (A-007).
  toProcessFilter: () => ProcessFilter;
  // Make the chips match a ProcessFilter for the facets the side panel
  // edits, keeping chips of other kinds (variant, case, resource, range).
  // The panel and dashboard drill-downs write through this, so the chip
  // bar is the one source of truth (U-017).
  applyPanelFilter: (filter: ProcessFilter) => void;
}

// Chip kinds the side panel (FilterPanel) edits. applyPanelFilter replaces
// exactly these and leaves the rest alone.
const PANEL_KINDS: ReadonlySet<FilterChipType> = new Set<FilterChipType>([
  'activity',
  'activity_exclude',
  'start_activity',
  'end_activity',
  'edge',
  'edge_exclude',
  'attribute_value',
  'duration_range',
  'time_range',
]);

export const TIME_MODE_LABELS: Record<TimeMode, string> = {
  intersecting: 'cases active',
  started: 'cases started',
  completed: 'cases ended',
  contained: 'cases within',
  trim: 'events between',
};

function shortTime(value: string | null | undefined): string {
  if (!value) return '…';
  // "2014-10-22T00:00:00.000Z" reads "2014-10-22". Keep the time of day
  // when it isn't midnight: "2014-10-22 13:30".
  const stamped = value.replace('T', ' ').slice(0, 16);
  return stamped.replace(/ 00:00$/, '');
}

export function timeChipLabel(start?: string | null, end?: string | null, mode?: TimeMode | null): string {
  return `${TIME_MODE_LABELS[mode ?? 'trim']}: ${shortTime(start)} – ${shortTime(end)}`;
}

function durationLabel(seconds: number | null | undefined): string {
  if (seconds == null) return '';
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${+(seconds / 3600).toFixed(1)}h`;
  return `${+(seconds / 86400).toFixed(1)}d`;
}

function quoteExpr(text: string): string {
  return `"${text.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;
}

/**
 * A chip for cases that waited longer than ``seconds`` before ``activity``
 * (the slow tail of a bottleneck). The backend reads the expression; the
 * label says it in words (P2-6).
 */
export function slowWaitChip(activity: string, seconds: number, note?: string): Omit<FilterChip, 'id'> {
  const limit = Math.max(0, Math.floor(seconds));
  return {
    type: 'case',
    label: `waited over ${formatDuration(limit)} before ${activity}${note ? ` (${note})` : ''}`,
    payload: { expression: `wait_before ${quoteExpr(activity)} > ${limit}` },
  };
}

const WAIT_EXPR = /^wait_before\s+"((?:[^"\\]|\\.)*)"\s*>\s*(\d+(?:\.\d+)?)$/;

function expressionLabel(expression: string): string {
  const m = WAIT_EXPR.exec(expression.trim());
  if (m) {
    const activity = m[1].replace(/\\(.)/g, '$1');
    return `waited over ${formatDuration(Number(m[2]))} before ${activity}`;
  }
  return `expr: ${expression.slice(0, 40)}`;
}

/** Chips (without ids) for a ProcessFilter: the inverse of toProcessFilter. */
export function chipsFromProcessFilter(f: ProcessFilter): Omit<FilterChip, 'id'>[] {
  const out: Omit<FilterChip, 'id'>[] = [];
  for (const act of f.activities_include ?? []) {
    out.push({ type: 'activity', label: `activity: ${act}`, payload: { activity: act } });
  }
  for (const act of f.activities_exclude ?? []) {
    out.push({ type: 'activity_exclude', label: `exclude: ${act}`, payload: { activity: act } });
  }
  for (const act of f.start_activities ?? []) {
    out.push({ type: 'start_activity', label: `starts with: ${act}`, payload: { activity: act } });
  }
  for (const act of f.end_activities ?? []) {
    out.push({ type: 'end_activity', label: `ends with: ${act}`, payload: { activity: act } });
  }
  for (const [s, t] of f.required_edges ?? []) {
    out.push({ type: 'edge', label: `edge: ${s} → ${t}`, payload: { source: s, target: t } });
  }
  for (const [s, t] of f.forbidden_edges ?? []) {
    out.push({ type: 'edge_exclude', label: `no edge: ${s} → ${t}`, payload: { source: s, target: t } });
  }
  if (f.duration_min != null || f.duration_max != null) {
    out.push({
      type: 'duration_range',
      label: `duration: ${durationLabel(f.duration_min) || '0'} – ${durationLabel(f.duration_max) || '∞'}`,
      payload: { min: f.duration_min ?? null, max: f.duration_max ?? null },
    });
  }
  if (f.time_start || f.time_end) {
    const mode = f.time_mode ?? 'trim';
    out.push({
      type: 'time_range',
      label: timeChipLabel(f.time_start, f.time_end, mode),
      payload: { start: f.time_start ?? null, end: f.time_end ?? null, mode },
    });
  }
  for (const attr of f.attributes ?? []) {
    for (const v of attr.values) {
      out.push({
        type: 'attribute_value',
        label: `${attr.exclude ? 'not ' : ''}${attr.column}: ${v}`,
        payload: { attribute: attr.column, value: v, exclude: attr.exclude ?? false },
      });
    }
  }
  for (const r of f.attribute_ranges ?? []) {
    out.push({
      type: 'attribute_range',
      label: `${r.column}: ${r.min ?? '…'}–${r.max ?? '…'}`,
      payload: { attribute: r.column, min: r.min ?? null, max: r.max ?? null },
    });
  }
  for (const path of f.variant_paths ?? []) {
    out.push({
      type: 'variant',
      label: `variant: ${path[0] ?? '?'} → … (${plural(path.length, 'step')})`,
      payload: { activities: path },
    });
  }
  for (const name of f.resources ?? []) {
    out.push({ type: 'resource', label: `resource: ${name}`, payload: { name } });
  }
  for (const expression of f.expressions ?? []) {
    out.push({ type: 'case', label: expressionLabel(expression), payload: { expression } });
  }
  if (f.case_ids?.length) {
    out.push({ type: 'case', label: `${plural(f.case_ids.length, 'case')}`, payload: { case_ids: f.case_ids } });
  }
  return out;
}

/** ProcessFilter for a set of chips. Empty fields are left out. */
export function chipsToProcessFilter(chips: FilterChip[], disabled: Record<string, boolean> = {}): ProcessFilter {
  const active = chips.filter((c) => !disabled[c.id]);
  const out: ProcessFilter = {};
  const pushUnique = (
    key: 'activities_include' | 'activities_exclude' | 'start_activities' | 'end_activities' | 'resources' | 'expressions',
    value: string,
  ) => {
    if (!value) return;
    const list = out[key] ?? [];
    if (!list.includes(value)) list.push(value);
    out[key] = list;
  };
  const tighter = (a: number | undefined, b: unknown, pick: (x: number, y: number) => number) => {
    if (b == null || b === '') return a;
    const n = Number(b);
    if (!Number.isFinite(n)) return a;
    return a == null ? n : pick(a, n);
  };
  for (const c of active) {
    const p = c.payload;
    switch (c.type) {
      case 'activity':
        pushUnique('activities_include', String(p.activity ?? ''));
        break;
      case 'activity_exclude':
        pushUnique('activities_exclude', String(p.activity ?? ''));
        break;
      case 'start_activity':
        pushUnique('start_activities', String(p.activity ?? ''));
        break;
      case 'end_activity':
        pushUnique('end_activities', String(p.activity ?? ''));
        break;
      case 'edge':
      case 'edge_exclude': {
        const source = String(p.source ?? '');
        const target = String(p.target ?? '');
        if (source && target) {
          const key = c.type === 'edge' ? 'required_edges' : 'forbidden_edges';
          out[key] = [...(out[key] ?? []), [source, target]];
        }
        break;
      }
      case 'variant':
        if (Array.isArray(p.activities) && p.activities.length) {
          out.variant_paths = [...(out.variant_paths ?? []), (p.activities as unknown[]).map(String)];
        }
        break;
      case 'case':
        // Expression chips send the expression, so the URL stays short and
        // the backend re-evaluates it. Older chips only carry the ids.
        if (typeof p.expression === 'string' && p.expression.trim()) {
          pushUnique('expressions', p.expression.trim());
        } else if (Array.isArray(p.case_ids)) {
          const ids = (p.case_ids as unknown[]).map(String);
          // Two id chips must both match: intersect.
          out.case_ids = out.case_ids ? out.case_ids.filter((id) => ids.includes(id)) : ids;
        }
        break;
      case 'resource':
        pushUnique('resources', String(p.name ?? ''));
        break;
      case 'duration_range':
        out.duration_min = tighter(out.duration_min, p.min, Math.max);
        out.duration_max = tighter(out.duration_max, p.max, Math.min);
        break;
      case 'time_range':
        if (p.start) out.time_start = String(p.start);
        if (p.end) out.time_end = String(p.end);
        if (p.start || p.end) out.time_mode = ((p.mode as TimeMode | undefined) ?? 'trim');
        break;
      case 'attribute_range': {
        const column = p.attribute ? String(p.attribute) : '';
        if (column) {
          out.attribute_ranges = [
            ...(out.attribute_ranges ?? []),
            {
              column,
              min: p.min != null ? Number(p.min) : null,
              max: p.max != null ? Number(p.max) : null,
            },
          ];
        }
        break;
      }
      case 'attribute_value': {
        const column = p.attribute ? String(p.attribute) : '';
        const value = p.value != null ? String(p.value) : '';
        const exclude = p.exclude === true;
        if (column && value) {
          const attrs = out.attributes ?? [];
          const existing = attrs.find((a) => a.column === column && (a.exclude ?? false) === exclude);
          if (existing) {
            if (!existing.values.includes(value)) existing.values.push(value);
          } else {
            attrs.push(exclude ? { column, values: [value], exclude } : { column, values: [value] });
          }
          out.attributes = attrs;
        }
        break;
      }
    }
  }
  (Object.keys(out) as Array<keyof ProcessFilter>).forEach((k) => {
    if (out[k] === undefined) delete out[k];
  });
  return out;
}

/** Whether a ProcessFilter has any condition. */
export function hasProcessFilter(f: ProcessFilter | null | undefined): f is ProcessFilter {
  return !!f && Object.keys(f).length > 0;
}

function newId() {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID();
  }
  return Math.random().toString(36).slice(2, 12);
}

export const useFilterStore = create<FilterState & FilterActions>((set, get) => ({
  eventLogId: null,
  chips: [],
  disabled: {},

  setEventLog: (id) => {
    const current = get().eventLogId;
    if (current === id) return;
    // Changing logs wipes any chips keyed to the old log. Otherwise a
    // chip pointing at "Review Request" in one log would bleed into a
    // completely unrelated log and look mysterious.
    set({ eventLogId: id, chips: [], disabled: {} });
  },

  addChip: (chip) => {
    const id = newId();
    set((state) => ({ chips: [...state.chips, { id, ...chip }] }));
    return id;
  },

  removeChip: (id) => {
    set((state) => {
      const { [id]: _dropped, ...rest } = state.disabled;
      return {
        chips: state.chips.filter((c) => c.id !== id),
        disabled: rest,
      };
    });
  },

  toggleChip: (id) => {
    set((state) => ({
      disabled: { ...state.disabled, [id]: !state.disabled[id] },
    }));
  },

  clearChips: () => set({ chips: [], disabled: {} }),

  dropScopedChips: (tab) => {
    const { chips } = get();
    if (!chips.some((c) => c.scope && c.scope !== tab)) return;
    set((state) => {
      const kept = state.chips.filter((c) => !c.scope || c.scope === tab);
      const disabled = Object.fromEntries(
        Object.entries(state.disabled).filter(([id]) => kept.some((c) => c.id === id)),
      );
      return { chips: kept, disabled };
    });
  },

  serialise: () => {
    const { chips, disabled, eventLogId } = get();
    return JSON.stringify({ eventLogId, chips, disabled });
  },

  deserialise: (json) => {
    try {
      const parsed = JSON.parse(json);
      // Only a chip blob ({eventLogId, chips, disabled}) replaces the chips.
      // A dashboard drill-down puts a plain ProcessFilter in the same URL
      // parameter; reading that as a blob used to wipe every chip (U-017).
      if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.chips)) return;
      const current = get().eventLogId;
      // A blob saved for another log must not scope this one.
      if (parsed.eventLogId && current && parsed.eventLogId !== current) return;
      set({
        eventLogId: parsed.eventLogId ?? current ?? null,
        chips: parsed.chips,
        disabled: parsed.disabled ?? {},
      });
    } catch {
      // Bad blob — silently ignore. The user sees no change.
    }
  },

  toQuery: () => {
    const { chips, disabled } = get();
    const active = chips.filter((c) => !disabled[c.id]);
    const out: Record<string, string> = {};
    // Collect per-type lists so the backend sees one key per category.
    const bucket = (key: string, value: string) => {
      out[key] = out[key] ? `${out[key]},${value}` : value;
    };
    for (const c of active) {
      switch (c.type) {
        case 'activity':
          bucket('include_activity', String(c.payload.activity ?? ''));
          break;
        case 'activity_exclude':
          bucket('exclude_activity', String(c.payload.activity ?? ''));
          break;
        case 'edge':
          bucket(
            'include_edge',
            `${c.payload.source ?? ''}->${c.payload.target ?? ''}`,
          );
          break;
        case 'variant':
          if (Array.isArray(c.payload.activities)) {
            out['variant_activities'] = (c.payload.activities as string[]).join('|');
          }
          break;
        case 'case':
          if (Array.isArray(c.payload.case_ids)) {
            out['case_ids'] = (c.payload.case_ids as string[]).join(',');
          }
          break;
        case 'resource':
          bucket('resource', String(c.payload.name ?? ''));
          break;
        case 'duration_range':
          if (c.payload.min != null) out['duration_min'] = String(c.payload.min);
          if (c.payload.max != null) out['duration_max'] = String(c.payload.max);
          break;
        case 'time_range':
          if (c.payload.start) out['time_start'] = String(c.payload.start);
          if (c.payload.end) out['time_end'] = String(c.payload.end);
          break;
        case 'attribute_range':
          if (c.payload.attribute && c.payload.min != null)
            out[`attr_${c.payload.attribute}_min`] = String(c.payload.min);
          if (c.payload.attribute && c.payload.max != null)
            out[`attr_${c.payload.attribute}_max`] = String(c.payload.max);
          break;
        case 'attribute_value':
          if (c.payload.attribute && c.payload.value != null)
            bucket(`attr_${c.payload.attribute}`, String(c.payload.value));
          break;
      }
    }
    return out;
  },

  toProcessFilter: () => {
    const { chips, disabled } = get();
    return chipsToProcessFilter(chips, disabled);
  },

  applyPanelFilter: (filter) => {
    set((state) => {
      const kept = state.chips.filter((c) => !PANEL_KINDS.has(c.type));
      const keptIds = new Set(kept.map((c) => c.id));
      // Keep a panel chip (and its on/off state) when the filter still has it.
      const previous = new Map(
        state.chips
          .filter((c) => PANEL_KINDS.has(c.type))
          .map((c) => [`${c.type}|${JSON.stringify(c.payload)}`, c] as const),
      );
      const next = chipsFromProcessFilter(filter)
        .filter((c) => PANEL_KINDS.has(c.type))
        .map((c) => previous.get(`${c.type}|${JSON.stringify(c.payload)}`) ?? { id: newId(), ...c });
      const ids = new Set([...keptIds, ...next.map((c) => c.id)]);
      const disabledNext: Record<string, boolean> = {};
      for (const [id, off] of Object.entries(state.disabled)) if (ids.has(id) && off) disabledNext[id] = true;
      return { chips: [...kept, ...next], disabled: disabledNext };
    });
  },
}));

// Convenience summary for rendering the chip count in headers without
// subscribing to the whole chip array.
export const useActiveFilterCount = () =>
  useFilterStore((s) => s.chips.filter((c) => !s.disabled[c.id]).length);

/**
 * The active chips as a ProcessFilter for ``eventLogId``, or undefined when
 * no chip is active or the chips belong to another log. Memoised on the
 * chip state, so it is safe in effect dependencies.
 */
export function useActiveProcessFilter(eventLogId?: string | null): ProcessFilter | undefined {
  const chips = useFilterStore((s) => s.chips);
  const disabled = useFilterStore((s) => s.disabled);
  const filterLogId = useFilterStore((s) => s.eventLogId);
  return useMemo(() => {
    if (eventLogId && filterLogId && filterLogId !== eventLogId) return undefined;
    const f = chipsToProcessFilter(chips, disabled);
    return hasProcessFilter(f) ? f : undefined;
  }, [chips, disabled, filterLogId, eventLogId]);
}

/** Stable string for a filter, for cache keys and effect dependencies. */
export function filterKey(f: ProcessFilter | null | undefined): string {
  return hasProcessFilter(f) ? JSON.stringify(f) : '';
}
