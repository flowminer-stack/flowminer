// Grid geometry: 12 columns, 80px rows. Positions are stored on each widget
// as `position: {x, y, w, h}` in grid units.

import { verticalCompactor } from 'react-grid-layout';
import type { Layout, LayoutItem } from 'react-grid-layout';
import type { WidgetConfig } from '@/types';
import { getWidgetDef } from './registry';

export const GRID_COLS = 12;
export const ROW_HEIGHT = 80;
export const GRID_MARGIN: [number, number] = [16, 16];

type Pos = WidgetConfig['position'];

function clampPos(p: Pos | undefined, fallbackW: number, fallbackH: number): Pos {
  const w = Math.min(GRID_COLS, Math.max(1, Math.round(p?.w ?? fallbackW)));
  const h = Math.max(1, Math.round(p?.h ?? fallbackH));
  const x = Math.min(GRID_COLS - w, Math.max(0, Math.round(p?.x ?? 0)));
  const y = Math.max(0, Math.round(p?.y ?? 0));
  return { x, y, w, h };
}

export function toLayout(widgets: WidgetConfig[]): Layout {
  return widgets.map((wd): LayoutItem => {
    const def = getWidgetDef(wd.type);
    const p = clampPos(wd.position, def.defaultSize.w, def.defaultSize.h);
    return {
      i: wd.id,
      ...p,
      minW: Math.min(def.minSize.w, p.w),
      minH: Math.min(def.minSize.h, p.h),
    };
  });
}

/** Copy grid positions back onto the widgets. Returns null when nothing moved. */
export function applyLayout(widgets: WidgetConfig[], layout: Layout): WidgetConfig[] | null {
  const byId = new Map(layout.map((l) => [l.i, l]));
  let changed = false;
  const next = widgets.map((wd) => {
    const l = byId.get(wd.id);
    if (!l) return wd;
    const p = wd.position ?? { x: 0, y: 0, w: 0, h: 0 };
    if (p.x === l.x && p.y === l.y && p.w === l.w && p.h === l.h) return wd;
    changed = true;
    return { ...wd, position: { x: l.x, y: l.y, w: l.w, h: l.h } };
  });
  return changed ? next : null;
}

/** First free spot, scanning rows top to bottom and columns left to right. */
export function findSlot(existing: Pos[], w: number, h: number): { x: number; y: number } {
  const overlaps = (x: number, y: number) =>
    existing.some((e) => x < e.x + e.w && x + w > e.x && y < e.y + e.h && y + h > e.y);
  const maxY = existing.reduce((m, e) => Math.max(m, e.y + e.h), 0);
  for (let y = 0; y <= maxY; y++) {
    for (let x = 0; x + w <= GRID_COLS; x++) {
      if (!overlaps(x, y)) return { x, y };
    }
  }
  return { x: 0, y: maxY };
}

/** Pull every widget up as far as it goes, keeping columns. */
export function compact(widgets: WidgetConfig[]): WidgetConfig[] {
  const compacted = verticalCompactor.compact(toLayout(widgets), GRID_COLS);
  return applyLayout(widgets, compacted) ?? widgets;
}

/**
 * Widen widgets into slivers of at most `maxGap` empty columns on their
 * right, which no widget could use anyway.
 */
function fillSlivers(positions: Map<string, Pos>, maxGap = 2) {
  const all = Array.from(positions.entries());
  const occupied = (x: number, y: number, self: string) =>
    all.some(([id, p]) => id !== self && x >= p.x && x < p.x + p.w && y >= p.y && y < p.y + p.h);
  for (const [id, p] of [...all].sort((a, b) => b[1].x - a[1].x)) {
    let free = 0;
    while (p.x + p.w + free < GRID_COLS) {
      const col = p.x + p.w + free;
      let clear = true;
      for (let y = p.y; y < p.y + p.h; y++) {
        if (occupied(col, y, id)) {
          clear = false;
          break;
        }
      }
      if (!clear) break;
      free++;
    }
    if (free > 0 && free <= maxGap) p.w += free;
  }
}

/**
 * Re-pack widgets in reading order (top to bottom, left to right), each into
 * the first spot it fits, then widen widgets into column slivers too narrow
 * for anything else. Closes the gaps a plain vertical compaction leaves
 * beside narrow widgets.
 */
export function autoArrange(widgets: WidgetConfig[]): WidgetConfig[] {
  const ordered = [...widgets].sort(
    (a, b) => (a.position?.y ?? 0) - (b.position?.y ?? 0) || (a.position?.x ?? 0) - (b.position?.x ?? 0),
  );
  const placed: Pos[] = [];
  const positions = new Map<string, Pos>();
  for (const wd of ordered) {
    const def = getWidgetDef(wd.type);
    const p = clampPos(wd.position, def.defaultSize.w, def.defaultSize.h);
    const slot = findSlot(placed, p.w, p.h);
    const pos = { x: slot.x, y: slot.y, w: p.w, h: p.h };
    placed.push(pos);
    positions.set(wd.id, pos);
  }
  fillSlivers(positions);
  return compact(widgets.map((wd) => ({ ...wd, position: positions.get(wd.id) ?? wd.position })));
}

/** Widgets in reading order, for the one-column layout on narrow screens. */
export function readingOrder(widgets: WidgetConfig[]): WidgetConfig[] {
  return [...widgets].sort(
    (a, b) => (a.position?.y ?? 0) - (b.position?.y ?? 0) || (a.position?.x ?? 0) - (b.position?.x ?? 0),
  );
}

export function newWidgetId(): string {
  const rand =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID().slice(0, 8)
      : Math.random().toString(36).slice(2, 10);
  return `widget-${Date.now().toString(36)}-${rand}`;
}
