/**
 * A clean BPMN-style drawing of an inductive-miner process tree.
 *
 * The raw BPMN graph pm4py exports is unreadable for real logs: every choice,
 * skip and loop becomes a pair of gateway diamonds. The tree has the same
 * meaning with far less noise, so the drawing is built from it:
 *
 *   sequence          left to right, with arrows
 *   parallel          a + split and join, branches stacked
 *   xor               an x split and join, branches stacked
 *   xor with a tau    the rest of the choice with a dashed bypass (optional)
 *   loop(body, tau)   one task: a repeat mark on the task;
 *                     a block: a back edge under it marked with the repeat sign
 *   loop(body, redo)  the redo part under the body, with the back edge
 *                     running through it
 *
 * Nesting that changes nothing (a sequence in a sequence, a one-branch
 * choice) is folded away first.
 */

import type { PTNode } from '@/api/mining';

export type { PTNode };

export type Model =
  | { k: 'task'; label: string; repeat: boolean }
  | { k: 'seq'; items: Model[] }
  | { k: 'xor' | 'and'; branches: Model[] }
  | { k: 'opt'; body: Model }
  | { k: 'loop'; body: Model; redo: Model | null }
  | { k: 'skip' };

const SKIP: Model = { k: 'skip' };

export function simplify(n: PTNode): Model {
  if (!n.operator) return n.label == null ? SKIP : { k: 'task', label: n.label, repeat: false };
  const kids = n.children.map(simplify);
  switch (n.operator) {
    case 'sequence': {
      const items = kids.flatMap((c) => (c.k === 'seq' ? c.items : c.k === 'skip' ? [] : [c]));
      return items.length === 0 ? SKIP : items.length === 1 ? items[0] : { k: 'seq', items };
    }
    case 'xor': {
      const hasSkip = kids.some((c) => c.k === 'skip');
      let others: Model[] = [];
      let nestedOpt = false;
      for (const c of kids) {
        if (c.k === 'skip') continue;
        if (c.k === 'opt') {
          nestedOpt = true;
          others.push(...(c.body.k === 'xor' ? c.body.branches : [c.body]));
        } else if (c.k === 'xor') others.push(...c.branches);
        else others.push(c);
      }
      others = others.filter(Boolean);
      if (others.length === 0) return SKIP;
      const inner: Model = others.length === 1 ? others[0] : { k: 'xor', branches: others };
      return hasSkip || nestedOpt ? optional(inner) : inner;
    }
    case 'loop': {
      const [body, ...redos] = kids;
      const realRedo = redos.filter((r) => r.k !== 'skip');
      if (body.k === 'skip') {
        // Do nothing, or the redo part one or more times.
        if (realRedo.length === 0) return SKIP;
        const r = realRedo.length === 1 ? realRedo[0] : ({ k: 'xor', branches: realRedo } as Model);
        return optional(repeat(r));
      }
      if (realRedo.length === 0) return repeat(body);
      return { k: 'loop', body, redo: realRedo.length === 1 ? realRedo[0] : { k: 'xor', branches: realRedo } };
    }
    default: {
      // parallel, and the rarer or / interleaving drawn the same way.
      const branches = kids.flatMap((c) => (c.k === 'and' ? c.branches : c.k === 'skip' ? [] : [c]));
      return branches.length === 0 ? SKIP : branches.length === 1 ? branches[0] : { k: 'and', branches };
    }
  }
}

function optional(m: Model): Model {
  if (m.k === 'skip' || m.k === 'opt') return m;
  return { k: 'opt', body: m };
}

function repeat(m: Model): Model {
  if (m.k === 'task') return { ...m, repeat: true };
  if (m.k === 'opt' && m.body.k === 'task') return { k: 'opt', body: { ...m.body, repeat: true } };
  if (m.k === 'loop' && !m.redo) return m;
  return { k: 'loop', body: m, redo: null };
}

/** Keep only the activities in `keep`; the rest become silent steps. */
export function projectTree(n: PTNode, keep: Set<string>): PTNode {
  if (!n.operator) return n.label != null && !keep.has(n.label) ? { operator: null, label: null, children: [] } : n;
  return { ...n, children: n.children.map((c) => projectTree(c, keep)) };
}

export function treeLabels(n: PTNode, out: string[] = []): string[] {
  if (!n.operator) {
    if (n.label != null) out.push(n.label);
  } else n.children.forEach((c) => treeLabels(c, out));
  return out;
}

/* ── Layout ─────────────────────────────────────────────────────────────── */

export type Prim =
  | { t: 'task'; x: number; y: number; w: number; h: number; label: string; repeat: boolean }
  | { t: 'gw'; x: number; y: number; kind: 'and' | 'xor'; role: 'split' | 'join' }
  | { t: 'event'; x: number; y: number; end: boolean }
  | { t: 'path'; d: string; dashed?: boolean; arrow?: boolean }
  | { t: 'mark'; x: number; y: number; text: string };

interface Box {
  w: number;
  h: number;
  /** y of the main axis, where flows enter on the left and leave on the right. */
  cy: number;
  prims: Prim[];
}

export const TASK_W = 136;
const GW = 32;
const SEQ_GAP = 30;
const BRANCH_GAP = 16;
const GX = 22;
const PAD = 14;
const EVENT = 30;

/** Rough line count for a label at 13px in the task width. */
function taskHeight(label: string): number {
  const max = 15;
  let lines = 1;
  let len = 0;
  for (const word of label.split(/\s+/)) {
    const w = word.length;
    if (len === 0) len = w;
    else if (len + 1 + w <= max) len += 1 + w;
    else {
      lines++;
      len = w;
    }
    while (len > max) {
      lines++;
      len -= max;
    }
  }
  return Math.max(50, 16 + lines * 17);
}

function shift(prims: Prim[], dx: number, dy: number): Prim[] {
  return prims.map((p) => {
    if (p.t === 'path') return { ...p, d: p.d.replace(/(-?\d+(?:\.\d+)?) (-?\d+(?:\.\d+)?)/g, (_, a, b) => `${+a + dx} ${+b + dy}`).replace(/([HV]) (-?\d+(?:\.\d+)?)/g, (_, c, v) => `${c} ${+v + (c === 'H' ? dx : dy)}`) };
    return { ...p, x: p.x + dx, y: p.y + dy };
  });
}

function seqBox(boxes: Box[], gap = SEQ_GAP): Box {
  const cy = Math.max(...boxes.map((b) => b.cy));
  const below = Math.max(...boxes.map((b) => b.h - b.cy));
  const prims: Prim[] = [];
  let x = 0;
  boxes.forEach((b, i) => {
    if (i > 0) {
      prims.push({ t: 'path', d: `M ${x} ${cy} H ${x + gap}`, arrow: true });
      x += gap;
    }
    prims.push(...shift(b.prims, x, cy - b.cy));
    x += b.w;
  });
  return { w: x, h: cy + below, cy, prims };
}

function branchBox(kind: 'and' | 'xor', boxes: Box[]): Box {
  const maxW = Math.max(...boxes.map((b) => b.w));
  const ys: number[] = [];
  let y = 0;
  for (const b of boxes) {
    ys.push(y);
    y += b.h + BRANCH_GAP;
  }
  const h = y - BRANCH_GAP;
  const axes = boxes.map((b, i) => ys[i] + b.cy);
  const cy = Math.round((axes[0] + axes[axes.length - 1]) / 2);
  const bx = GW + GX;
  const joinX = bx + maxW + GX;
  const w = joinX + GW;
  const prims: Prim[] = [
    { t: 'gw', x: GW / 2, y: cy, kind, role: 'split' },
    { t: 'gw', x: joinX + GW / 2, y: cy, kind, role: 'join' },
  ];
  boxes.forEach((b, i) => {
    const ax = axes[i];
    prims.push(...shift(b.prims, bx, ys[i]));
    if (Math.abs(ax - cy) < 1) {
      prims.push({ t: 'path', d: `M ${GW} ${cy} H ${bx}`, arrow: true });
      prims.push({ t: 'path', d: `M ${bx + b.w} ${cy} H ${joinX}`, arrow: true });
    } else {
      const s = ax < cy ? -1 : 1;
      prims.push({ t: 'path', d: `M ${GW / 2} ${cy + (s * GW) / 2} V ${ax} H ${bx}`, arrow: true });
      prims.push({ t: 'path', d: `M ${bx + b.w} ${ax} H ${joinX + GW / 2} V ${cy + (s * GW) / 2}`, arrow: true });
    }
  });
  return { w, h, cy, prims };
}

function layoutModel(m: Model): Box {
  switch (m.k) {
    case 'skip':
      return { w: 24, h: 2, cy: 1, prims: [{ t: 'path', d: `M 0 1 H 24`, dashed: true }] };
    case 'task': {
      const h = taskHeight(m.label);
      return { w: TASK_W, h, cy: h / 2, prims: [{ t: 'task', x: 0, y: 0, w: TASK_W, h, label: m.label, repeat: m.repeat }] };
    }
    case 'seq':
      return seqBox(m.items.map(layoutModel));
    case 'xor':
    case 'and':
      return branchBox(m.k, m.branches.map(layoutModel));
    case 'opt': {
      const b = layoutModel(m.body);
      const top = 22;
      const w = b.w + 2 * PAD;
      const cy = b.cy + top;
      return {
        w,
        h: b.h + top,
        cy,
        prims: [
          { t: 'path', d: `M 0 ${cy} H ${PAD}` },
          ...shift(b.prims, PAD, top),
          { t: 'path', d: `M ${PAD + b.w} ${cy} H ${w}` },
          { t: 'path', d: `M 5 ${cy} V 6 H ${w - 5} V ${cy - 2}`, dashed: true, arrow: true },
        ],
      };
    }
    case 'loop': {
      const b = layoutModel(m.body);
      if (!m.redo) {
        const w = b.w + 2 * PAD;
        const low = b.h + 16;
        return {
          w,
          h: low + 8,
          cy: b.cy,
          prims: [
            { t: 'path', d: `M 0 ${b.cy} H ${PAD}` },
            ...shift(b.prims, PAD, 0),
            { t: 'path', d: `M ${PAD + b.w} ${b.cy} H ${w}` },
            { t: 'path', d: `M ${w - 5} ${b.cy} V ${low} H 5 V ${b.cy + 2}`, arrow: true },
            { t: 'mark', x: w / 2, y: low, text: '↻' },
          ],
        };
      }
      const r = layoutModel(m.redo);
      const inner = Math.max(b.w, r.w + 48);
      const w = inner + 2 * PAD;
      const bx = PAD + (inner - b.w) / 2;
      const rx = PAD + (inner - r.w) / 2;
      const ry = b.h + 22;
      const rAxis = ry + r.cy;
      return {
        w,
        h: ry + r.h + 4,
        cy: b.cy,
        prims: [
          { t: 'path', d: `M 0 ${b.cy} H ${bx}` },
          ...shift(b.prims, bx, 0),
          { t: 'path', d: `M ${bx + b.w} ${b.cy} H ${w}` },
          { t: 'path', d: `M ${w - 5} ${b.cy} V ${rAxis} H ${rx + r.w}`, arrow: true },
          ...shift(r.prims, rx, ry),
          { t: 'path', d: `M ${rx} ${rAxis} H 5 V ${b.cy + 2}`, arrow: true },
          { t: 'mark', x: rx - 14, y: rAxis, text: '↻' },
        ],
      };
    }
  }
}

export interface Diagram {
  w: number;
  h: number;
  prims: Prim[];
  /** The whole model is optional: some cases do none of it. Said in text, not drawn. */
  skippable?: boolean;
}

/** Lay out a model between a start and an end event, with a margin. */
export function layoutDiagram(model: Model, margin = 24): Diagram {
  const skippable = model.k === 'opt';
  const m = model.k === 'opt' ? model.body : model;
  const event = (end: boolean): Box => ({ w: EVENT, h: EVENT, cy: EVENT / 2, prims: [{ t: 'event', x: EVENT / 2, y: EVENT / 2, end }] });
  const parts = m.k === 'skip' ? [event(false), event(true)] : [event(false), layoutModel(m), event(true)];
  const b = seqBox(parts);
  return { w: b.w + 2 * margin, h: b.h + 2 * margin, prims: shift(b.prims, margin, margin), skippable };
}

/** Count of the tasks in a model, for sizing decisions. */
export function countTasks(m: Model): number {
  switch (m.k) {
    case 'task':
      return 1;
    case 'seq':
      return m.items.reduce((n, c) => n + countTasks(c), 0);
    case 'xor':
    case 'and':
      return m.branches.reduce((n, c) => n + countTasks(c), 0);
    case 'opt':
      return countTasks(m.body);
    case 'loop':
      return countTasks(m.body) + (m.redo ? countTasks(m.redo) : 0);
    default:
      return 0;
  }
}

/** Lay out a model on its own, without start and end events (stage contents). */
export function layoutFragment(m: Model, margin = 8): Diagram {
  const b = layoutModel(m);
  return { w: b.w + 2 * margin, h: b.h + 2 * margin, prims: shift(b.prims, margin, margin) };
}
