import { useMemo } from 'react';
import { OTHER_COLOR, CATEGORY_COLORS, shortDuration } from './vizKit';
import { plural } from '@/utils/format';

// One row per case, one mark per event (Timelines.dc.html). Used by the case
// timelines page and by the Gantt on the performance tab.

export interface TimelineCase {
  id: string;
  /** Event times in ms since the epoch, in order. */
  events: { t: number; activity: string }[];
}

export type TimelineMode = 'relative' | 'calendar';

const MIN = 60;
const HOUR = 3600;
const DAY = 86400;

const REL_TICKS: [number, string][] = [
  [0, '0'],
  [HOUR, '1h'],
  [DAY, '1 day'],
  [7 * DAY, '1 week'],
  [30 * DAY, '1 month'],
  [182 * DAY, '6 months'],
  [365 * DAY, '1 year'],
  [3 * 365 * DAY, '3 years'],
];

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** Calendar ticks between two times, about six of them. */
export function calendarTicks(lo: number, hi: number): { t: number; label: string }[] {
  const span = hi - lo;
  if (span <= 0) return [];
  const dayMs = DAY * 1000;
  if (span < 75 * dayMs) {
    const step = [1, 2, 7, 14, 28].find((d) => span / (d * dayMs) <= 7) ?? 28;
    const first = new Date(lo);
    first.setUTCHours(0, 0, 0, 0);
    const out: { t: number; label: string }[] = [];
    for (let t = first.getTime() + dayMs; t <= hi; t += step * dayMs) {
      const d = new Date(t);
      out.push({ t, label: `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}` });
    }
    return out;
  }
  const months = span / (30.4 * dayMs);
  const step = [1, 2, 3, 6, 12, 24, 60, 120].find((m) => months / m <= 6.5) ?? 120;
  const start = new Date(lo);
  let y = start.getUTCFullYear();
  let m = start.getUTCMonth() + 1;
  if (m > 11) {
    m = 0;
    y += 1;
  }
  // Snap to a month that is a multiple of the step, so labels read Jan, Apr...
  while (m % Math.min(step, 12) !== 0) {
    m += 1;
    if (m > 11) {
      m = 0;
      y += 1;
    }
  }
  const out: { t: number; label: string }[] = [];
  let lastYear = -1;
  for (let i = 0; i < 40; i += 1) {
    const t = Date.UTC(y, m, 1);
    if (t > hi) break;
    out.push({ t, label: step >= 12 ? String(y) : y !== lastYear ? `${MONTHS[m]} ${y}` : MONTHS[m] });
    lastYear = y;
    m += step;
    while (m > 11) {
      m -= 12;
      y += 1;
    }
  }
  return out;
}

/**
 * Activity colours: the most frequent activities get a category colour, the
 * rest share the "other" grey.
 */
export function activityPalette(counts: Map<string, number>, slots = CATEGORY_COLORS.length) {
  const ranked = [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([a]) => a);
  const named = ranked.slice(0, slots);
  const map = new Map(named.map((a, i) => [a, CATEGORY_COLORS[i]]));
  return {
    colorFor: (a: string) => map.get(a) ?? OTHER_COLOR,
    legend: named.map((a) => ({ label: a, color: map.get(a)! })),
    others: Math.max(0, ranked.length - named.length),
  };
}

export default function CaseTimelineRows({
  cases,
  mode,
  colorFor,
  minWidth = 880,
}: {
  cases: TimelineCase[];
  mode: TimelineMode;
  colorFor: (activity: string) => string;
  minWidth?: number;
}) {
  const layout = useMemo(() => {
    const starts = cases.map((c) => c.events[0]?.t ?? 0);
    const ends = cases.map((c) => c.events[c.events.length - 1]?.t ?? 0);
    if (mode === 'relative') {
      const maxSec = Math.max(HOUR, ...ends.map((e, i) => (e - starts[i]) / 1000));
      const denom = Math.log10(1 + maxSec / MIN);
      const x = (sec: number) => (Math.log10(1 + Math.max(0, sec) / MIN) / denom) * 100;
      const ticks = REL_TICKS.filter(([s]) => s <= maxSec * 1.05).map(([s, label]) => ({ x: x(s), label }));
      return {
        pos: (caseIdx: number, t: number) => x((t - starts[caseIdx]) / 1000),
        ticks,
      };
    }
    const lo = Math.min(...starts);
    const hi = Math.max(lo + 1, ...ends);
    const x = (t: number) => ((t - lo) / (hi - lo)) * 100;
    return {
      pos: (_: number, t: number) => x(t),
      ticks: calendarTicks(lo, hi).map((k) => ({ x: x(k.t), label: k.label })),
    };
  }, [cases, mode]);

  const idWidth = `${Math.min(22, Math.max(6, ...cases.map((c) => c.id.length))) + 1}ch`;
  const cols = `${idWidth} 1fr`;

  const grid = layout.ticks.map((k) => (
    <span key={k.label} aria-hidden className="absolute inset-y-0 w-px bg-tint" style={{ left: `${k.x}%` }} />
  ));

  return (
    <div style={{ minWidth }}>
      <div className="grid items-end gap-x-3" style={{ gridTemplateColumns: cols }}>
        <span className="text-[11px] text-fg-muted">Case</span>
        <div className="relative h-5" aria-hidden>
          {layout.ticks.map((k, i) => (
            <span
              key={k.label}
              className="absolute bottom-0.5 whitespace-nowrap text-[11px] text-fg-muted"
              style={{
                left: `${k.x}%`,
                transform: i === 0 && k.x < 2 ? 'none' : k.x > 97 ? 'translateX(-100%)' : 'translateX(-50%)',
              }}
            >
              {k.label}
            </span>
          ))}
        </div>
      </div>
      <ol className="m-0 list-none p-0">
        {cases.map((c, ci) => {
          const xs = c.events.map((e) => layout.pos(ci, e.t));
          const a = Math.min(...xs);
          const b = Math.max(...xs);
          const total = (c.events[c.events.length - 1]?.t ?? 0) - (c.events[0]?.t ?? 0);
          return (
            <li
              key={c.id}
              className="group grid h-[38px] items-center gap-x-3 border-t border-tint"
              style={{ gridTemplateColumns: cols }}
            >
              <span className="truncate font-mono text-[12.5px] font-medium text-fg group-hover:text-accent-strong" title={c.id}>
                {c.id}
              </span>
              <span className="sr-only">
                {plural(c.events.length, 'event')} over {shortDuration(total / 1000)}
              </span>
              <div className="relative h-[38px]">
                {grid}
                <span
                  aria-hidden
                  className="absolute top-[18px] h-0.5 bg-line group-hover:bg-accent"
                  style={{ left: `${a}%`, width: `${Math.max(0.3, b - a)}%` }}
                />
                {c.events.map((e, i) => (
                  <span
                    key={i}
                    title={
                      mode === 'relative'
                        ? `${e.activity} · +${shortDuration((e.t - c.events[0].t) / 1000)}`
                        : `${e.activity} · ${new Date(e.t).toLocaleString()}`
                    }
                    className="absolute top-[11px] -ml-[3px] h-4 w-1.5 rounded-sm opacity-90"
                    style={{ left: `${xs[i].toFixed(2)}%`, background: colorFor(e.activity) }}
                  />
                ))}
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** Legend row under a timeline: colour swatch and activity name. */
export function TimelineLegend({
  items,
  others,
  note,
}: {
  items: { label: string; color: string }[];
  others: number;
  note?: string;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line-divider px-5 py-2.5 text-[12px] text-fg-secondary">
      {items.map((it) => (
        <span key={it.label} className="flex min-w-0 items-center gap-1.5">
          <span aria-hidden className="h-3.5 w-2 shrink-0 rounded-sm" style={{ background: it.color }} />
          <span className="max-w-[220px] truncate" title={it.label}>
            {it.label}
          </span>
        </span>
      ))}
      {others > 0 && (
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="h-3.5 w-2 rounded-sm" style={{ background: OTHER_COLOR }} />
          {others} other {others === 1 ? 'activity' : 'activities'}
        </span>
      )}
      {note && <span className="ml-auto text-fg-muted">{note}</span>}
    </div>
  );
}
