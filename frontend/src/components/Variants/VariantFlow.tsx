import { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Card, CardBody, CardHeader } from '@/components/ui';
import { TOKEN, mix } from '@/components/MapViz/vizColor';
import { formatNumber, pluralWord } from '@/utils/format';

interface Variant {
  activities: string[];
  frequency: number;
}

interface Props {
  variants: Variant[];
  totalCases: number;
}

/* Cases step by step. Each column is a position in the case: first step,
   second step and so on. A band is as thick as the number of cases it carries,
   so loops and rework need no special handling and nothing is left out. */

const HEIGHT = 440;
const COL = 186;
const BAR = 9;
const GAP = 9;
const TOP = 34;
/** Steps thinner than this join "Other steps", so every name has room. */
const MIN_H = 17;
const STEP_COLUMNS = 8;
const OTHER = '\u0000other';

interface FlowNode {
  key: string;
  name: string;
  col: number;
  cases: number;
  /** Cases whose last step this is. */
  ended: number;
  /** Activities folded into "Other steps". */
  folded: { name: string; cases: number }[];
  y: number;
  h: number;
}

interface FlowBand {
  key: string;
  from: FlowNode;
  to: FlowNode;
  cases: number;
  y0: number;
  y1: number;
}

function buildFlow(variants: Variant[], columns: number) {
  const total = variants.reduce((s, v) => s + v.frequency, 0);
  const cols: Map<string, FlowNode>[] = [];
  const nameAt: Map<string, string>[] = [];
  // Room for the gaps between a full column of nodes.
  const usable = HEIGHT - 8 * GAP;
  const scale = usable / Math.max(1, total);
  for (let c = 0; c < columns; c++) {
    const count = new Map<string, number>();
    const ended = new Map<string, number>();
    for (const v of variants) {
      const a = v.activities[c];
      if (a === undefined) continue;
      count.set(a, (count.get(a) ?? 0) + v.frequency);
      if (v.activities.length === c + 1) ended.set(a, (ended.get(a) ?? 0) + v.frequency);
    }
    if (count.size === 0) break;
    const sorted = [...count.entries()].sort((a, b) => b[1] - a[1]);
    const thin = sorted.filter(([, n], i) => n * scale < MIN_H || i >= 8);
    const folded = new Set(thin.length > 1 ? thin.map(([a]) => a) : []);
    const nodes = new Map<string, FlowNode>();
    const names = new Map<string, string>();
    for (const [a, n] of sorted) {
      const name = folded.has(a) ? OTHER : a;
      names.set(a, name);
      const node = nodes.get(name) ?? { key: `${c}\u0000${name}`, name, col: c, cases: 0, ended: 0, folded: [], y: 0, h: 0 };
      node.cases += n;
      node.ended += ended.get(a) ?? 0;
      if (name === OTHER) node.folded.push({ name: a, cases: n });
      nodes.set(name, node);
    }
    cols.push(nodes);
    nameAt.push(names);
  }

  const bands = new Map<string, FlowBand>();
  /** The nodes each variant goes through. */
  const routes = variants.map((v) => {
    const route: FlowNode[] = [];
    for (let c = 0; c < Math.min(cols.length, v.activities.length); c++) route.push(cols[c].get(nameAt[c].get(v.activities[c])!)!);
    for (let c = 1; c < route.length; c++) {
      const key = `${route[c - 1].key}\u0001${route[c].key}`;
      const b = bands.get(key) ?? { key, from: route[c - 1], to: route[c], cases: 0, y0: 0, y1: 0 };
      b.cases += v.frequency;
      bands.set(key, b);
    }
    return route;
  });

  // Stack each column, ordered by where its cases come from.
  for (const nodes of cols) {
    const list = [...nodes.values()];
    const pull = new Map(
      list.map((n) => {
        let sum = 0;
        let w = 0;
        bands.forEach((b) => {
          if (b.to !== n) return;
          sum += (b.from.y + b.from.h / 2) * b.cases;
          w += b.cases;
        });
        return [n, w ? sum / w : -n.cases] as const;
      }),
    );
    list.sort((a, b) => Number(a.name === OTHER) - Number(b.name === OTHER) || pull.get(a)! - pull.get(b)!);
    let y = TOP;
    for (const n of list) {
      n.h = Math.max(2, n.cases * scale);
      n.y = y;
      y += Math.max(n.h, MIN_H) + GAP;
    }
  }
  const outAt = new Map<FlowNode, number>();
  const inAt = new Map<FlowNode, number>();
  const all = [...bands.values()];
  [...all].sort((a, b) => a.to.y - b.to.y).forEach((b) => {
    const at = outAt.get(b.from) ?? b.from.y;
    b.y0 = at;
    outAt.set(b.from, at + b.cases * scale);
  });
  [...all].sort((a, b) => a.from.y - b.from.y).forEach((b) => {
    const at = inAt.get(b.to) ?? b.to.y;
    b.y1 = at;
    inAt.set(b.to, at + b.cases * scale);
  });
  const nodes = cols.flatMap((c) => [...c.values()]);
  const bottom = nodes.reduce((m, n) => Math.max(m, n.y + Math.max(n.h, MIN_H)), TOP);
  return { nodes, bands: all, routes, scale, total, columns: cols.length, height: bottom + 8 };
}

/** A band between two columns, `h` thick. */
function bandPath(x0: number, y0: number, x1: number, y1: number, h: number): string {
  const m = (x0 + x1) / 2;
  return `M${x0},${y0}C${m},${y0} ${m},${y1} ${x1},${y1}V${y1 + h}C${m},${y1 + h} ${m},${y0 + h} ${x0},${y0 + h}Z`;
}

export default function VariantFlow({ variants, totalCases }: Props) {
  const longest = useMemo(() => variants.reduce((m, v) => Math.max(m, v.activities.length), 0), [variants]);
  const [columns, setColumns] = useState(STEP_COLUMNS);
  const [picked, setPicked] = useState<string | null>(null);
  const flow = useMemo(() => buildFlow(variants, Math.min(columns, longest)), [variants, columns, longest]);
  useEffect(() => setPicked(null), [variants]);
  const scroller = useRef<HTMLDivElement>(null);

  const chosen = flow.nodes.find((n) => n.key === picked) ?? null;
  // The share of every band and step that the picked step's cases make up.
  const through = useMemo(() => {
    if (!chosen) return null;
    const bands = new Map<string, number>();
    const nodes = new Map<string, number>();
    flow.routes.forEach((route, i) => {
      if (!route.includes(chosen)) return;
      const n = variants[i].frequency;
      route.forEach((node, c) => {
        nodes.set(node.key, (nodes.get(node.key) ?? 0) + n);
        if (c > 0) {
          const key = `${route[c - 1].key}\u0001${node.key}`;
          bands.set(key, (bands.get(key) ?? 0) + n);
        }
      });
    });
    return { bands, nodes };
  }, [chosen, flow, variants]);

  if (flow.nodes.length === 0) {
    return (
      <div className="flex h-48 items-center justify-center rounded-lg border border-line bg-surface-1">
        <p className="text-[13px] text-fg-muted">No variants to draw.</p>
      </div>
    );
  }

  const x = (c: number) => 4 + c * COL;
  const width = x(flow.columns - 1) + COL;
  const label = (n: FlowNode) => (n.name === OTHER ? `${n.folded.length} other steps` : n.name);
  const cases = (n: number) => `${formatNumber(n)} ${pluralWord(n, 'case')}`;
  const pct = (n: number) => {
    const p = (n / Math.max(1, flow.total)) * 100;
    return p > 0 && p < 0.1 ? 'under 0.1%' : `${p.toFixed(p < 10 ? 1 : 0)}%`;
  };
  const covered = totalCases > 0 ? flow.total / totalCases : 1;
  const beyond = variants.reduce((s, v) => s + (v.activities.length > flow.columns ? v.frequency : 0), 0);

  return (
    <Card>
      <CardHeader
        title="Cases step by step"
        subtitle={`Each column is one step further into the case, and a band is as thick as the cases in it. ${
          covered < 0.999
            ? `Covers the ${formatNumber(variants.length)} most common variants, ${(covered * 100).toFixed(0)}% of cases.`
            : `Covers all ${cases(flow.total)}.`
        }`}
      />
      <CardBody>
        <p className="mb-2 min-h-[20px] text-[13px] text-fg-secondary" aria-live="polite">
          {chosen ? (
            <>
              <span className="font-medium text-fg">{label(chosen)}</span> as step {chosen.col + 1}: {cases(chosen.cases)} ({pct(chosen.cases)}
              ){chosen.ended > 0 ? `, ${formatNumber(chosen.ended)} of them end there` : ''}. Orange shows where they come from and go.
              {chosen.name === OTHER && ` It holds ${chosen.folded.slice(0, 4).map((f) => f.name).join(', ')}${chosen.folded.length > 4 ? ' and more' : ''}.`}
            </>
          ) : (
            'Click a step to follow its cases.'
          )}
        </p>
        <div ref={scroller} className="overflow-x-auto" onClick={() => setPicked(null)}>
          <svg width={width} height={flow.height} role="group" aria-label="Cases step by step" className="block">
            {Array.from({ length: flow.columns }, (_, c) => (
              <text key={c} x={x(c)} y={14} className="text-[11.5px]" style={{ fill: 'rgb(var(--c-fgm))' }}>
                Step {c + 1}
              </text>
            ))}
            {flow.bands.map((b) => {
              const h = Math.max(0.6, b.cases * flow.scale);
              const part = through?.bands.get(b.key) ?? 0;
              return (
                <g key={b.key}>
                  <path
                    d={bandPath(x(b.from.col) + BAR, b.y0, x(b.to.col), b.y1, h)}
                    style={{ fill: mix(TOKEN.fg, through ? 6 : 12, 'transparent') }}
                  >
                    <title>{`${label(b.from)} → ${label(b.to)}: ${cases(b.cases)}`}</title>
                  </path>
                  {part > 0 && (
                    <path
                      d={bandPath(x(b.from.col) + BAR, b.y0, x(b.to.col), b.y1, Math.max(0.6, part * flow.scale))}
                      pointerEvents="none"
                      style={{ fill: mix(TOKEN.accent, 45, 'transparent') }}
                    />
                  )}
                </g>
              );
            })}
            {flow.nodes.map((n) => {
              const part = through?.nodes.get(n.key) ?? 0;
              const on = n.key === picked;
              const quiet = through && part === 0;
              const endH = n.ended * flow.scale;
              return (
                <g
                  key={n.key}
                  role="button"
                  tabIndex={0}
                  aria-pressed={on}
                  aria-label={`Step ${n.col + 1}, ${label(n)}, ${cases(n.cases)}${n.ended ? `, ${formatNumber(n.ended)} end here` : ''}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    setPicked(on ? null : n.key);
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      setPicked(on ? null : n.key);
                    } else if (e.key === 'Escape') setPicked(null);
                  }}
                  className="cursor-pointer outline-none [&:focus-visible>rect:first-of-type]:stroke-accent"
                >
                  <title>{`${label(n)}: ${cases(n.cases)}${n.ended ? `, ${formatNumber(n.ended)} end here` : ''}`}</title>
                  {/* The whole row is a target, not only the thin bar. */}
                  <rect x={x(n.col) - 2} y={n.y - 2} width={COL - 26} height={Math.max(n.h, MIN_H) + 4} rx={4} style={{ fill: 'transparent' }} strokeWidth={2} />
                  <rect x={x(n.col)} y={n.y} width={BAR} height={n.h} rx={2} style={{ fill: quiet ? TOKEN.lineStrong : TOKEN.fgSecondary }} />
                  {part > 0 && <rect x={x(n.col)} y={n.y} width={BAR} height={Math.max(1, part * flow.scale)} rx={2} style={{ fill: TOKEN.accent }} />}
                  {endH > 0.8 && (
                    // Cases that end here leave no band, so mark them.
                    <rect x={x(n.col) + BAR + 1} y={n.y + n.h - endH} width={3} height={endH} style={{ fill: TOKEN.success }} />
                  )}
                  <text
                    x={x(n.col) + BAR + 8}
                    y={n.y + Math.min(Math.max(n.h, MIN_H) / 2, 60) + (n.h > 34 ? -2 : 4)}
                    className="text-[12px] font-medium"
                    opacity={quiet ? 0.45 : 1}
                    style={{ fill: TOKEN.fg, paintOrder: 'stroke', stroke: TOKEN.surface2, strokeWidth: 3, strokeLinejoin: 'round' }}
                  >
                    {label(n).length > 23 ? `${label(n).slice(0, 22)}…` : label(n)}
                    {n.h > 34 ? (
                      <tspan x={x(n.col) + BAR + 8} dy={15} className="font-mono text-[11px] font-normal" style={{ fill: TOKEN.fgSecondary }}>
                        {formatNumber(n.cases)}
                      </tspan>
                    ) : null}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line-divider pt-3 text-[12px] text-fg-muted">
          <span className="flex items-center gap-1.5">
            <span aria-hidden className="h-3 w-[3px]" style={{ background: TOKEN.success }} />
            Cases that end at this step
          </span>
          {beyond > 0 && (
            <>
              <span>
                {cases(beyond)} {beyond === 1 ? 'goes' : 'go'} on past step {flow.columns}.
              </span>
              <Button size="sm" onClick={() => setColumns((c) => c + 6)} className="ml-auto">
                Show {Math.min(6, longest - flow.columns)} more steps
              </Button>
            </>
          )}
        </div>
      </CardBody>
    </Card>
  );
}
