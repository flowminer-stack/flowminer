import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import clsx from 'clsx';
import { useParams } from 'react-router-dom';
import { Pause, Play } from 'lucide-react';
import { format } from 'date-fns';
import { useActiveProcessFilter, filterKey } from '@/store/filterStore';
import { mining as miningApi } from '@/api/client';
import type { DiscoveryResponse, TimelineResponse } from '@/types';
import { END_ID, START_ID, layoutFlow, lineWidth, pickFlow, type Point } from '@/components/ProcessMap/flowLayout';
import { useEventLogData } from '@/hooks/useProcessMining';
import { PageLoading, PageError } from '@/components/common/PageStates';
import { Button, Page, PageHeader, SegmentedControl } from '@/components/ui';
import { DOT_GRID_STYLE } from '@/components/MapViz/VizHeader';
import { formatNumber, plural, pluralWord } from '@/utils/format';

/* ── Replay ────────────────────────────────────────────────────────────────
 *
 * Cases move as dots along the process map's own lines, laid out left to
 * right. A dot waits under the step its case did last and follows the lines
 * to the next one. A step the map leaves out moves nothing: its cases wait at
 * the last step that is drawn.
 *
 * Smoothness: the clock lives in a ref and a requestAnimationFrame loop draws
 * the dots on a canvas. React re-renders only a few times a second, for the
 * date, the counts and the slider.
 */

const HOUR = 3_600_000;
const DAY = 24 * HOUR;
const SPEEDS = [
  { value: 'minute', label: '1 min/s', ms: 60_000 },
  { value: 'tenmin', label: '10 min/s', ms: 600_000 },
  { value: 'hour', label: '1 hour/s', ms: HOUR },
  { value: 'sixhours', label: '6 hours/s', ms: 6 * HOUR },
  { value: 'day', label: '1 day/s', ms: DAY },
  { value: 'week', label: '1 week/s', ms: 7 * DAY },
  { value: 'month', label: '1 month/s', ms: 30 * DAY },
  { value: 'quarter', label: '3 months/s', ms: 91 * DAY },
] as const;
type SpeedId = (typeof SPEEDS)[number]['value'];

/** The map's Medium level: the main steps and the lines between them. */
const DETAIL = 2;
const BOX_W = 122;
const BOX_H = 62;
const TERMINAL = 34;
/** Room under the lowest box for its waiting dots. */
const PAD = 26;
/** Below this scale the names are too small, so the map scrolls. */
const MIN_SCALE = 0.62;
const BINS = 120;
/** Draw at most this many dots; past it one dot stands for several cases. */
const MAX_DOTS = 400;
/** A dot takes at most this many seconds on screen from step to step. */
const TRAVEL_S = 0.9;

interface CaseTrack {
  times: number[];
  stops: number[]; // stop index per event on a drawn step
  first: number;
  last: number;
  jitter: number;
}

interface Stop extends Point {
  id: string;
  label: string;
  runs: number;
  w: number;
  h: number;
}

interface Route {
  points: Point[];
  /** Distance from the start of the route to each point. */
  at: number[];
}

function toRoute(points: Point[]): Route {
  const at = [0];
  for (let i = 1; i < points.length; i++) at.push(at[i - 1] + Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y));
  return { points, at };
}

function along({ points, at }: Route, f: number): Point {
  const d = at[at.length - 1] * f;
  let i = 1;
  while (i < at.length - 1 && at[i] < d) i++;
  const p = points[i - 1];
  const q = points[i];
  const t = Math.min(1, Math.max(0, (d - at[i - 1]) / Math.max(0.001, at[i] - at[i - 1])));
  return { x: p.x + (q.x - p.x) * t, y: p.y + (q.y - p.y) * t };
}

/** The map: steps, lines, and the way from any step to any other. */
function replayMap(d: DiscoveryResponse) {
  const sel = pickFlow(d.nodes, d.edges, DETAIL, { complete: true });
  const links = [...sel.links, ...sel.terminals];
  const ends = [START_ID, END_ID].filter((id) => sel.terminals.some((t) => t.a === id || t.b === id));
  const place = layoutFlow(
    [
      ...sel.nodes.map((n) => ({ id: n.id, width: BOX_W, height: BOX_H })),
      ...ends.map((id) => ({ id, width: TERMINAL, height: TERMINAL })),
    ],
    links.map((l) => ({ a: l.a, b: l.b, n: l.n ?? 1, label: { width: 8, height: 8 } })),
    true,
  );
  const byId = new Map(sel.nodes.map((n) => [n.id, n]));
  const stops: Stop[] = [...place.nodes.values()].map((p) => ({
    id: p.id,
    label: byId.get(p.id)?.label ?? (p.id === START_ID ? 'Start' : 'End'),
    runs: byId.get(p.id)?.frequency ?? 0,
    x: p.x,
    y: p.y,
    w: p.width,
    h: p.height,
  }));
  const index = new Map(stops.map((s, i) => [s.id, i]));
  const top = Math.max(1, ...links.map((l) => l.n ?? 0));
  const lines = place.routes.map((q) => ({ d: routePathOf(q.points), width: lineWidth(links[q.i].n ?? 0, top) }));

  // Neighbours along the drawn lines, both ways: rework travels back on the
  // same line it came by.
  const near = stops.map(() => [] as { to: number; points: Point[] }[]);
  for (const q of place.routes) {
    const a = index.get(q.a)!;
    const b = index.get(q.b)!;
    near[a].push({ to: b, points: q.points });
    near[b].push({ to: a, points: [...q.points].reverse() });
  }
  const known = new Map<number, Route | null>();
  /** The route over the fewest lines, or null when nothing joins the two. */
  const way = (from: number, to: number): Route | null => {
    const key = from * stops.length + to;
    const hit = known.get(key);
    if (hit !== undefined) return hit;
    const via = new Map<number, { prev: number; points: Point[] }>([[from, { prev: -1, points: [] }]]);
    const queue = [from];
    while (queue.length && !via.has(to)) {
      const cur = queue.shift()!;
      for (const n of near[cur]) {
        // Never through Start or End.
        if (via.has(n.to) || (n.to !== to && (stops[n.to].id === START_ID || stops[n.to].id === END_ID))) continue;
        via.set(n.to, { prev: cur, points: n.points });
        queue.push(n.to);
      }
    }
    let route: Route | null = null;
    if (via.has(to)) {
      const parts: Point[][] = [];
      for (let c = to; c !== from; c = via.get(c)!.prev) parts.unshift(via.get(c)!.points);
      route = toRoute(parts.flat());
    }
    known.set(key, route);
    return route;
  };
  return { stops, lines, way, width: place.width, height: place.height + PAD, left: d.nodes.length - sel.nodes.length };
}

const routePathOf = (points: Point[]) => points.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join('');

function hash(s: string): number {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return (h >>> 0) / 4294967295;
}

function cssColour(name: string): string {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v ? `rgb(${v.split(/\s+/).join(',')})` : 'gray';
}

export default function ProcessAnimationPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const { eventLog } = useEventLogData(eventLogId);

  const [discovery, setDiscovery] = useState<DiscoveryResponse | null>(null);
  const [timeline, setTimeline] = useState<TimelineResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // The filter chips scope the replay (A-007).
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);

  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    Promise.all([
      miningApi.discover({ event_log_id: eventLogId, algorithm: 'dfg', parameters: {}, ...(filters ? { filters } : {}) }),
      miningApi.getTimeline(eventLogId, filters, true),
    ])
      .then(([d, t]) => {
        if (cancelled) return;
        setDiscovery(d);
        setTimeline(t);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Failed to load the replay');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, fKey]);

  // ── Static model: stops, case tracks, open-case series ──────────────────
  const model = useMemo(() => {
    if (!discovery || !timeline || timeline.events.length === 0) return null;
    const map = replayMap(discovery);
    const at = new Map(map.stops.map((s, i) => [s.id, i]));
    const stopOf = new Map<string, number>();
    for (const n of discovery.nodes) {
      const i = at.get(n.id);
      if (i !== undefined) stopOf.set(n.label, i);
    }

    const tracks = new Map<string, CaseTrack>();
    for (const ev of timeline.events) {
      const t = Date.parse(ev.timestamp);
      if (!Number.isFinite(t)) continue;
      let tr = tracks.get(ev.case_id);
      if (!tr) {
        tr = { times: [], stops: [], first: t, last: t, jitter: hash(ev.case_id) };
        tracks.set(ev.case_id, tr);
      }
      tr.last = t;
      const stop = stopOf.get(ev.activity);
      if (stop === undefined) continue;
      tr.times.push(t);
      tr.stops.push(stop);
    }
    const list = [...tracks.values()];
    if (list.length === 0) return null;
    // Real logs carry a few events with impossible dates (BPIC 2019 has some
    // in 1948). When the outer 1% on either side sits far from the rest, the
    // clock leaves it out, so a few outliers don't stretch the replay.
    const times = timeline.events.map((e) => Date.parse(e.timestamp)).filter(Number.isFinite).sort((a, b) => a - b);
    const p1 = times[Math.floor(times.length * 0.01)];
    const p99 = times[Math.min(times.length - 1, Math.ceil(times.length * 0.99))];
    const core = p99 - p1;
    const start = p1 - times[0] > core * 0.5 ? p1 : times[0];
    const end = times[times.length - 1] - p99 > core * 0.5 ? p99 : times[times.length - 1];
    const span = Math.max(1, end - start);
    const outside = times.filter((t) => t < start || t > end).length;

    // Open cases per bin, for the sparkline.
    const series = new Array(BINS).fill(0);
    for (const c of list) {
      const a = Math.max(0, Math.floor(((c.first - start) / span) * (BINS - 1)));
      const b = Math.min(BINS - 1, Math.floor(((c.last - start) / span) * (BINS - 1)));
      for (let i = a; i <= b; i++) series[i]++;
    }
    const peak = Math.max(1, ...series);
    const perDot = Math.max(1, Math.ceil(peak / MAX_DOTS));
    // Cases in the log per case replayed. A huge log is thinned evenly.
    const each = !timeline.truncated && timeline.sampled_cases ? (timeline.total_cases ?? 0) / timeline.sampled_cases || 1 : 1;
    return { map, startStop: at.get(START_ID), each, tracks: list, start, end, span, series, peak, perDot, outside };
  }, [discovery, timeline]);

  // ── Playback state ───────────────────────────────────────────────────────
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const clockRef = useRef(0);
  const [clock, setClock] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<SpeedId>('day');

  // Speeds that play the whole log in 5 seconds to 6 minutes, at most four.
  const speedOptions = useMemo(() => {
    if (!model) return [...SPEEDS];
    const ok = SPEEDS.filter((s) => model.span / s.ms >= 5 && model.span / s.ms <= 360);
    if (ok.length) return ok.slice(-4);
    return [model.span / SPEEDS[0].ms < 5 ? SPEEDS[0] : SPEEDS[SPEEDS.length - 1]];
  }, [model]);
  useEffect(() => {
    // Start with the one that comes closest to 40 seconds.
    if (!model) return;
    const off = (ms: number) => Math.abs(Math.log(model.span / ms / 40));
    setSpeed([...speedOptions].sort((a, b) => off(a.ms) - off(b.ms))[0].value);
  }, [speedOptions, model]);

  useEffect(() => {
    if (!model) return;
    clockRef.current = model.start;
    setClock(model.start);
    setPlaying(false);
  }, [model]);

  // The map scales to the card's width.
  const boxRef = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const el = boxRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((e) => setRoom(e[0]?.contentRect.width ?? 0));
    ro.observe(el);
    return () => ro.disconnect();
  }, [model]);
  const width = model?.map.width ?? 1;
  const height = model?.map.height ?? 1;
  const scale = room > 0 ? Math.max(MIN_SCALE, Math.min(1.15, room / width)) : 1;
  const rate = SPEEDS.find((s) => s.value === speed)!.ms;

  /** Draw the dots. Returns the open cases, in total and per step. */
  const draw = useCallback(() => {
    const none = { open: 0, here: [] as number[] };
    const canvas = canvasRef.current;
    if (!canvas || !model) return none;
    const ratio = (window.devicePixelRatio || 1) * scale;
    const cw = Math.round(width * ratio);
    const ch = Math.round(height * ratio);
    if (canvas.width !== cw || canvas.height !== ch) {
      canvas.width = cw;
      canvas.height = ch;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) return none;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    const now = clockRef.current;
    const { stops, way } = model.map;
    const here = new Array<number>(stops.length).fill(0);
    let open = 0;
    ctx.globalAlpha = 0.85;
    ctx.fillStyle = cssColour('--c-info');
    const spot = (i: number, j: number): Point => {
      const s = stops[i];
      return { x: s.x + (j - 0.5) * (s.w - 10), y: s.y + s.h / 2 + 6 + ((j * 7.13) % 1) * 13 };
    };
    model.tracks.forEach((c, n) => {
      if (now < c.first || now > c.last) return;
      open++;
      // Last event at or before now.
      let lo = 0;
      let hi = c.times.length;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (c.times[mid] <= now) lo = mid + 1;
        else hi = mid;
      }
      const from = lo > 0 ? c.stops[lo - 1] : model.startStop;
      if (from === undefined) return;
      here[from]++;
      if (n % model.perDot !== 0) return;
      let p = spot(from, c.jitter);
      const to = c.stops[lo];
      if (to !== undefined && to !== from) {
        // The case waits, then travels just before its next step.
        const gap = c.times[lo] - (lo > 0 ? c.times[lo - 1] : c.first);
        const trip = Math.max(1, Math.min(gap, TRAVEL_S * rate));
        const g = 1 - (c.times[lo] - now) / trip;
        const route = g > 0 ? way(from, to) : null;
        if (route) {
          // Ease from the waiting spot onto the line, and off it at the end.
          const q = along(route, g);
          const a = along(route, 0);
          const b = along(route, 1);
          const arrive = spot(to, c.jitter);
          const out = Math.max(0, 1 - g * 6);
          const inn = Math.max(0, (g - 0.85) / 0.15);
          p = { x: q.x + (p.x - a.x) * out + (arrive.x - b.x) * inn, y: q.y + (p.y - a.y) * out + (arrive.y - b.y) * inn };
        }
      }
      ctx.beginPath();
      ctx.arc(p.x, p.y, 4, 0, Math.PI * 2);
      ctx.fill();
    });
    ctx.globalAlpha = 1;
    return { open, here };
  }, [model, width, height, scale, rate]);

  const [cases, setCases] = useState<{ open: number; here: number[] }>({ open: 0, here: [] });

  // Redraw on a seek or a theme change while paused.
  useEffect(() => {
    clockRef.current = clock;
    if (!playing) setCases(draw());
  }, [clock, playing, draw]);

  useEffect(() => {
    if (!playing || !model) return;
    let raf = 0;
    let last = performance.now();
    let lastUi = 0;
    const tick = (t: number) => {
      const dt = Math.min(0.1, (t - last) / 1000);
      last = t;
      clockRef.current = Math.min(model.end, clockRef.current + dt * rate);
      const seen = draw();
      if (t - lastUi > 200) {
        lastUi = t;
        setCases(seen);
        setClock(clockRef.current);
      }
      if (clockRef.current >= model.end) {
        setClock(model.end);
        setPlaying(false);
        return;
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, rate, model, draw]);

  const reducedMotion = useMemo(() => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false, []);

  if (loading) return <PageLoading title="Replay" icon={Play} backTo={eventLogId ? `/process/${eventLogId}` : -1} what="the replay" />;
  if (error) return <PageError title="Replay" icon={Play} backTo={eventLogId ? `/process/${eventLogId}` : -1} message={error} />;

  const logName = eventLog?.name ?? 'Event log';
  const breadcrumb = [
    { label: logName, to: `/process/${eventLogId}`, mono: true },
    { label: 'All analyses', to: `/process/${eventLogId}?tab=analysis` },
  ];

  if (!model) {
    return (
      <Page width="narrow" gap="md">
        <PageHeader level="sub" breadcrumb={breadcrumb} title="Replay" subtitle="This log has no timed events to replay." />
      </Page>
    );
  }

  // A thinned log gives an estimate, rounded so it doesn't look exact.
  const about = (n: number) => {
    if (model.each <= 1 || n === 0) return formatNumber(n);
    const v = n * model.each;
    const unit = 10 ** Math.max(0, Math.floor(Math.log10(Math.max(1, v))) - 1);
    return `~${formatNumber(Math.round(v / unit) * unit)}`;
  };
  const busiest = Math.max(1, ...cases.here);
  const months = Math.max(1, Math.round(model.span / (30 * DAY)));
  const spanText = model.span >= 60 * DAY ? `${months} months` : model.span >= 2 * DAY ? `${plural(Math.round(model.span / DAY), 'day')}` : `${Math.max(1, Math.round(model.span / 3_600_000))} hours`;
  const pos = Math.round(((clock - model.start) / model.span) * 1000);
  const atEnd = clock >= model.end;
  const togglePlay = () => {
    if (atEnd) {
      clockRef.current = model.start;
      setClock(model.start);
    }
    setPlaying((p) => !p);
  };
  const spark = model.series
    .map((v, i) => `${i === 0 ? 'M' : 'L'}${((i / (BINS - 1)) * 1000).toFixed(1)} ${(60 - (v / model.peak) * 56).toFixed(1)}`)
    .join(' ');
  const ticks = [0, 1 / 3, 2 / 3, 1].map((f) => format(new Date(model.start + f * model.span), model.span > 60 * DAY ? 'MMM yyyy' : 'd MMM'));

  return (
    <Page width="narrow" gap="md">
      <PageHeader
        level="sub"
        breadcrumb={breadcrumb}
        title="Replay"
        subtitle={`Watch cases move through the process over the ${spanText} of the ${timeline?.truncated ? 'replayed events' : 'log'}.`}
        actions={
          <div className="flex gap-5">
            <div className="flex flex-col gap-0.5 text-right">
              <span className="text-[12px] text-fg-muted">Date</span>
              <span className="font-mono text-[18px] font-medium text-fg">{format(new Date(clock), 'd MMM yyyy')}</span>
            </div>
            <div className="flex flex-col gap-0.5 text-right">
              <span className="text-[12px] text-fg-muted">Open cases</span>
              <span className="font-mono text-[18px] font-medium text-fg">{about(cases.open)}</span>
            </div>
          </div>
        }
      />

      <div ref={stageRef} className="flex flex-col gap-4 bg-surface-0">
        <section aria-label="Animated map" className="overflow-x-auto rounded-xl border border-line bg-surface-2">
          <div ref={boxRef} className="min-w-0 p-3" style={DOT_GRID_STYLE}>
            <div className="mx-auto" style={{ width: width * scale, height: height * scale }}>
              <div className="relative" style={{ width, height, transform: `scale(${scale})`, transformOrigin: '0 0' }}>
                <svg aria-hidden className="absolute inset-0" width={width} height={height}>
                  {model.map.lines.map((l, i) => (
                    <path key={i} d={l.d} fill="none" strokeWidth={l.width} strokeLinejoin="round" style={{ stroke: 'rgb(var(--c-lines))' }} />
                  ))}
                </svg>
                <canvas ref={canvasRef} aria-hidden className="pointer-events-none absolute inset-0" style={{ width, height }} />
                <ol aria-label="Main steps, in typical order">
                  {model.map.stops.map((s, i) => {
                    const box = { left: s.x - s.w / 2, top: s.y - s.h / 2, width: s.w, height: s.h };
                    if (s.id === START_ID || s.id === END_ID) {
                      return (
                        <li
                          key={s.id}
                          className="absolute flex items-center justify-center rounded-full border-[1.5px] border-fg bg-surface-2 text-[10.5px] font-medium text-fg"
                          style={box}
                        >
                          {s.label}
                        </li>
                      );
                    }
                    const n = cases.here[i] ?? 0;
                    return (
                      <li
                        key={s.id}
                        title={`${s.label}, ${formatNumber(s.runs)} ${pluralWord(s.runs, 'run')} in the whole log`}
                        className="absolute flex flex-col items-center justify-center gap-0.5 overflow-hidden rounded-[10px] border-[1.5px] border-line-strong bg-surface-2 px-1.5 text-center"
                        style={box}
                      >
                        <span className="line-clamp-2 text-[12px] font-semibold leading-[1.2] text-fg">{s.label}</span>
                        <span className={clsx('font-mono text-[11px]', n ? 'text-fg-secondary' : 'text-fg-muted')}>{about(n)} here</span>
                        {/* How many of the open cases wait here, next to the busiest step. */}
                        <span aria-hidden className="absolute bottom-0 left-0 h-[3px] bg-info" style={{ width: `${(n / busiest) * 100}%` }} />
                      </li>
                    );
                  })}
                </ol>
              </div>
            </div>
          </div>
        </section>

        <section aria-label="Playback" className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 px-[18px] py-4">
          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={togglePlay}
              aria-label={playing ? 'Pause' : 'Play'}
              className="flex h-11 w-11 items-center justify-center rounded-full bg-ink text-ink-fg hover:bg-ink/85"
            >
              {playing ? <Pause size={16} aria-hidden /> : <Play size={16} aria-hidden />}
            </button>
            <SegmentedControl
              label="Speed"
              variant="muted"
              value={speed}
              onChange={setSpeed}
              options={speedOptions.map((s) => ({ value: s.value, label: s.label }))}
            />
            <span className="text-[13px] text-fg-secondary">
              {Math.round(model.perDot * model.each) <= 1
                ? 'One dot is one open case.'
                : `One dot is about ${formatNumber(Math.round(model.perDot * model.each))} open cases.`}
              {reducedMotion && ' Your system asks for reduced motion, so press play when you are ready.'}
            </span>
            <Button
              className="ml-auto"
              onClick={() => {
                const el = stageRef.current;
                if (!el) return;
                if (document.fullscreenElement) void document.exitFullscreen();
                else void el.requestFullscreen?.();
              }}
            >
              Full screen
            </Button>
          </div>
          <div className="relative">
            <svg viewBox="0 0 1000 60" preserveAspectRatio="none" aria-hidden className="block h-[60px] w-full">
              <path d={`${spark} L1000 60 L0 60 Z`} className="fill-surface-4" />
            </svg>
            <input
              type="range"
              min={0}
              max={1000}
              value={Math.max(0, Math.min(1000, pos))}
              onChange={(e) => {
                const v = model.start + (Number(e.target.value) / 1000) * model.span;
                clockRef.current = v;
                setClock(v);
              }}
              aria-label="Position in time"
              aria-valuetext={format(new Date(clock), 'd MMM yyyy HH:mm')}
              className="absolute inset-x-0 -bottom-1.5 w-full accent-fg"
            />
          </div>
          <div className="flex justify-between pt-1 text-[11px] text-fg-muted">
            {ticks.map((t, i) => (
              <span key={i}>{t}</span>
            ))}
          </div>
          {model.outside > 0 && (
            <p className="text-[12px] text-fg-muted">
              {formatNumber(model.outside)} {model.outside === 1 ? 'event is' : 'events are'} dated far from the rest, so the timeline runs from{' '}
              {format(new Date(model.start), 'd MMM yyyy')} to {format(new Date(model.end), 'd MMM yyyy')}.
            </p>
          )}
          {model.map.left > 0 && (
            <p className="text-[12px] text-fg-muted">
              The map shows the main steps. While a case does one of the {plural(model.map.left, 'other step')}, it stays at the last main step it did.
            </p>
          )}
          {model.each > 1 && (
            <p className="text-[12px] text-fg-muted">
              This log is large, so the replay follows {formatNumber(timeline?.sampled_cases ?? 0)} of its{' '}
              {formatNumber(timeline?.total_cases ?? 0)} cases, picked evenly over the whole period. The counts are estimates from them.
            </p>
          )}
          {timeline?.truncated && (
            <p className="text-[12px] text-fg-muted">
              The replay covers the first {formatNumber(timeline.events.length)} of {formatNumber(timeline.total_events)} {pluralWord(timeline.total_events, 'event')}, up
              to {format(new Date(model.end), 'd MMM yyyy')}. Open cases count only the cases seen in that window.
            </p>
          )}
        </section>
      </div>
    </Page>
  );
}
