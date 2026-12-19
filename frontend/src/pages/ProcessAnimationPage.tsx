import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import clsx from 'clsx';
import { useParams } from 'react-router-dom';
import { Pause, Play } from 'lucide-react';
import { format } from 'date-fns';
import { useActiveProcessFilter, filterKey } from '@/store/filterStore';
import { mining as miningApi } from '@/api/client';
import type { DiscoveryResponse, TimelineResponse } from '@/types';
import { useEventLogData } from '@/hooks/useProcessMining';
import { PageLoading, PageError } from '@/components/common/PageStates';
import { Button, Page, PageHeader, SegmentedControl } from '@/components/ui';
import { DOT_GRID_STYLE } from '@/components/MapViz/VizHeader';
import { typicalRanks } from '@/components/BPMNViewer/bpmnStages';
import { formatNumber, plural, pluralWord } from '@/utils/format';

/* ── Replay ────────────────────────────────────────────────────────────────
 *
 * Cases move as dots along the main activities, laid out left to right in
 * typical order. A dot sits on the activity a case last did and slides
 * towards the next one over the time between the two events.
 *
 * Smoothness: the clock lives in a ref and a requestAnimationFrame loop draws
 * the dots on a canvas. React re-renders only a few times a second, for the
 * date, the open-case count and the slider.
 */

const DAY = 86_400_000;
const SPEEDS = [
  { value: 'day', label: '1 day/s', ms: DAY },
  { value: 'week', label: '1 week/s', ms: 7 * DAY },
  { value: 'month', label: '1 month/s', ms: 30 * DAY },
] as const;
type SpeedId = (typeof SPEEDS)[number]['value'];

/** Stops on the main line, and branch stops under it. Other activities snap
 *  to the main stop nearest in typical position. */
const MAX_MAIN = 7;
const MAX_BRANCHES = 3;
const STOP_GAP = 140;
const BOX_W = 104;
const BOX_H = 58;
const STAGE_H = 320;
const LINE_Y = 118;
const BRANCH_Y = 236;
const BINS = 120;
/** Draw at most this many dots; past it one dot stands for several cases. */
const MAX_DOTS = 400;

interface CaseTrack {
  times: number[];
  stops: number[]; // stop index per event
  first: number;
  last: number;
  jitter: number;
}

interface Stop {
  label: string;
  runs: number;
  rank: number;
  x: number;
  y: number;
  branch: boolean;
  end?: boolean;
  /** For a branch: index of the main stop it hangs from. */
  anchor?: number;
}

/**
 * Lay the replay map out from the directly-follows graph: the main path
 * (from the busiest start, always taking the busiest next step) runs left to
 * right, and the busiest activities off that path hang below the main stop
 * they connect to most, like Return ER under Release in the design.
 */
function replayStops(d: DiscoveryResponse): Stop[] {
  const rank = typicalRanks(d.nodes, d.edges);
  const byId = new Map(d.nodes.map((n) => [n.id, n]));
  const out = new Map<string, typeof d.edges>();
  for (const e of d.edges) {
    if (e.source === e.target) continue;
    if (!out.has(e.source)) out.set(e.source, []);
    out.get(e.source)!.push(e);
  }
  out.forEach((l) => l.sort((a, b) => b.frequency - a.frequency));
  // Cases that start at an activity: its events that no edge leads into.
  const inFreq = new Map<string, number>();
  for (const e of d.edges) inFreq.set(e.target, (inFreq.get(e.target) ?? 0) + e.frequency);
  const starts = [...d.nodes].sort((a, b) => b.frequency - (inFreq.get(b.id) ?? 0) - (a.frequency - (inFreq.get(a.id) ?? 0)));
  let cur: (typeof d.nodes)[number] | undefined = starts[0];
  const path: typeof d.nodes = [];
  const seen = new Set<string>();
  while (cur && path.length < MAX_MAIN && !seen.has(cur.id)) {
    path.push(cur);
    seen.add(cur.id);
    const next: (typeof d.edges)[number] | undefined = (out.get(cur.id) ?? []).find((e) => !seen.has(e.target));
    cur = next ? byId.get(next.target) : undefined;
  }
  const stops: Stop[] = path.map((n, i) => ({
    label: n.label,
    runs: n.frequency,
    rank: rank.get(n.id) ?? rank.get(n.label) ?? i,
    x: 70 + i * STOP_GAP,
    y: LINE_Y,
    branch: false,
  }));
  const maxF = Math.max(1, ...d.nodes.map((n) => n.frequency));
  const link = (a: string, b: string) =>
    d.edges.filter((e) => (e.source === a && e.target === b) || (e.source === b && e.target === a)).reduce((s, e) => s + e.frequency, 0);
  const used = new Map<number, number>();
  const branches = d.nodes
    .filter((n) => !seen.has(n.id) && n.frequency >= maxF * 0.05)
    .sort((a, b) => b.frequency - a.frequency)
    .slice(0, MAX_BRANCHES);
  for (const n of branches) {
    let best = 0;
    let bestW = -1;
    path.forEach((p, i) => {
      const w = link(p.id, n.id);
      if (w > bestW) {
        bestW = w;
        best = i;
      }
    });
    // Spread branches that hang off the same stop, or off neighbours.
    let slot = best;
    for (let k = 1; used.has(slot) && k < path.length * 2; k++) {
      const c = best + (k % 2 ? (k + 1) / 2 : -k / 2);
      if (c >= 0 && c < path.length) slot = c;
    }
    used.set(slot, 1);
    stops.push({ label: n.label, runs: n.frequency, rank: rank.get(n.id) ?? rank.get(n.label) ?? 0, x: 70 + slot * STOP_GAP, y: BRANCH_Y, branch: true, anchor: best });
  }
  stops.push({ label: 'End', runs: 0, rank: Infinity, x: 70 + path.length * STOP_GAP, y: LINE_Y, branch: false, end: true });
  return stops;
}

function stopLinks(stops: Stop[]): string[] {
  const main = stops.filter((s) => !s.branch);
  const links: string[] = [];
  if (main.length > 1) links.push(`M ${main[0].x} ${LINE_Y} H ${main[main.length - 1].x}`);
  for (const s of stops) {
    if (!s.branch) continue;
    const anchor = main[s.anchor ?? 0];
    links.push(`M ${anchor.x} ${LINE_Y + BOX_H / 2} V ${s.y - BOX_H / 2 - 12} H ${s.x} V ${s.y - BOX_H / 2}`);
  }
  return links;
}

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
      miningApi.getTimeline(eventLogId, filters),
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
    const stops = replayStops(discovery);
    const rank = typicalRanks(discovery.nodes, discovery.edges);
    // Every activity maps to its own stop, or else to the main stop nearest
    // in typical position.
    const main = stops.filter((s) => !s.branch);
    const stopOf = new Map<string, number>();
    for (const n of discovery.nodes) {
      const own = stops.findIndex((s) => s.label === n.label);
      if (own >= 0) {
        stopOf.set(n.label, own);
        continue;
      }
      const r = rank.get(n.id) ?? rank.get(n.label) ?? 0;
      let best = main[0];
      for (const m of main) if (Math.abs(m.rank - r) < Math.abs(best.rank - r)) best = m;
      stopOf.set(n.label, stops.indexOf(best));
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
      tr.times.push(t);
      tr.stops.push(stopOf.get(ev.activity) ?? 0);
      tr.last = t;
    }
    const list = [...tracks.values()];
    // Real logs carry a few events with impossible dates (BPIC 2019 has some
    // in 1948). When the earliest 1% sit far before the rest, start the clock
    // at the 1st percentile so a few outliers don't stretch the replay.
    const times = timeline.events.map((e) => Date.parse(e.timestamp)).filter(Number.isFinite).sort((a, b) => a - b);
    const end = Math.max(...list.map((c) => c.last));
    const p1 = times[Math.floor(times.length * 0.01)] ?? times[0];
    const start = p1 - times[0] > (end - p1) * 0.5 ? p1 : times[0];
    const span = Math.max(1, end - start);
    const early = times.filter((t) => t < start).length;

    // Open cases per bin, for the sparkline.
    const series = new Array(BINS).fill(0);
    for (const c of list) {
      const a = Math.max(0, Math.floor(((c.first - start) / span) * (BINS - 1)));
      const b = Math.floor(((c.last - start) / span) * (BINS - 1));
      for (let i = a; i <= b; i++) series[i]++;
    }
    const peak = Math.max(1, ...series);
    const perDot = Math.max(1, Math.ceil(peak / MAX_DOTS));
    return { stops, links: stopLinks(stops), tracks: list, start, end, span, series, peak, perDot, early };
  }, [discovery, timeline]);

  // ── Playback state ───────────────────────────────────────────────────────
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const clockRef = useRef(0);
  const [clock, setClock] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<SpeedId>('day');

  // Speeds that make the replay last at least five seconds.
  const speedOptions = useMemo(() => {
    if (!model) return [...SPEEDS];
    const ok = SPEEDS.filter((s) => model.span / s.ms >= 5);
    return ok.length ? ok : [SPEEDS[0]];
  }, [model]);
  useEffect(() => {
    if (!speedOptions.some((s) => s.value === speed)) setSpeed(speedOptions[speedOptions.length > 1 ? 1 : 0].value);
  }, [speedOptions, speed]);

  useEffect(() => {
    if (!model) return;
    clockRef.current = model.start;
    setClock(model.start);
    setPlaying(false);
  }, [model]);

  const width = model ? Math.max(1060, Math.max(...model.stops.map((s) => s.x)) + STOP_GAP + 70) : 1060;

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas || !model) return 0;
    const dpr = window.devicePixelRatio || 1;
    if (canvas.width !== width * dpr) {
      canvas.width = width * dpr;
      canvas.height = STAGE_H * dpr;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) return 0;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, STAGE_H);
    const now = clockRef.current;
    const info = cssColour('--c-info');
    let open = 0;
    let k = 0;
    ctx.globalAlpha = 0.85;
    ctx.fillStyle = info;
    for (const c of model.tracks) {
      if (now < c.first || now > c.last) continue;
      open++;
      if (k++ % model.perDot !== 0) continue;
      // Last event at or before now.
      let i = c.times.length - 1;
      while (i > 0 && c.times[i] > now) i--;
      // A waiting case queues just right of its stop; a moving one travels
      // from that queue to the next stop's left edge.
      const from = model.stops[c.stops[i]];
      const qx = from.x + BOX_W / 2 + 8 + c.jitter * 18;
      const qy = from.y + (((c.jitter * 7.13) % 1) - 0.5) * 22;
      let x = qx;
      let y = qy;
      if (i < c.times.length - 1 && c.stops[i + 1] !== c.stops[i]) {
        const to = model.stops[c.stops[i + 1]];
        const f = Math.min(1, (now - c.times[i]) / Math.max(1, c.times[i + 1] - c.times[i]));
        // Travel only in the last part of the gap; before that the case waits.
        const g = Math.max(0, (f - 0.6) / 0.4);
        x = qx + (to.x - BOX_W / 2 - 6 - qx) * g;
        y = qy + (to.y - qy) * g;
      }
      ctx.beginPath();
      ctx.arc(x, y, 4.5, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    return open;
  }, [model, width]);

  const [openCases, setOpenCases] = useState(0);

  // Redraw on a seek or a theme change while paused.
  useEffect(() => {
    clockRef.current = clock;
    if (!playing) setOpenCases(draw());
  }, [clock, playing, draw]);

  useEffect(() => {
    if (!playing || !model) return;
    const rate = SPEEDS.find((s) => s.value === speed)!.ms;
    let raf = 0;
    let last = performance.now();
    let lastUi = 0;
    const tick = (t: number) => {
      const dt = Math.min(0.1, (t - last) / 1000);
      last = t;
      clockRef.current = Math.min(model.end, clockRef.current + dt * rate);
      const open = draw();
      if (t - lastUi > 200) {
        lastUi = t;
        setOpenCases(open);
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
  }, [playing, speed, model, draw]);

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
              <span className="font-mono text-[18px] font-medium text-fg">{formatNumber(openCases)}</span>
            </div>
          </div>
        }
      />

      <div ref={stageRef} className="flex flex-col gap-4 bg-surface-0">
        <section aria-label="Animated map" className="overflow-x-auto rounded-xl border border-line bg-surface-2">
          <div className="relative mx-auto" style={{ width, height: STAGE_H, ...DOT_GRID_STYLE }}>
            <svg aria-hidden className="absolute inset-0" width={width} height={STAGE_H}>
              {model.links.map((l, i) => (
                <path key={i} d={l} fill="none" strokeWidth={2} style={{ stroke: 'rgb(var(--c-lines))' }} />
              ))}
            </svg>
            <canvas ref={canvasRef} aria-hidden className="pointer-events-none absolute inset-0 z-[2]" style={{ width, height: STAGE_H }} />
            <ol aria-label="Main activities, in typical order">
              {model.stops.map((s) => (
                <li
                  key={s.label}
                  title={s.label}
                  className={clsx(
                    'absolute z-[1] flex flex-col items-center justify-center gap-0.5 rounded-[10px] border-[1.5px] px-1.5 text-center',
                    s.end
                      ? 'rounded-full border-fg bg-surface-2'
                      : s.branch
                        ? 'border-dashed border-fg-faint bg-surface-2'
                        : 'border-line-strong bg-surface-2',
                  )}
                  style={{ left: s.x - BOX_W / 2, top: s.y - BOX_H / 2, width: BOX_W, height: BOX_H }}
                >
                  <span className="line-clamp-2 text-[12px] font-semibold leading-[1.2] text-fg">
                    {s.label}
                  </span>
                  {!s.end && (
                    <span className="font-mono text-[11px] text-fg-secondary">
                      {formatNumber(s.runs)} {pluralWord(s.runs, 'run')}
                    </span>
                  )}
                </li>
              ))}
            </ol>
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
              {model.perDot === 1 ? 'One dot is one open case.' : `One dot is about ${model.perDot} open cases.`}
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
          {model.early > 0 && (
            <p className="text-[12px] text-fg-muted">
              {formatNumber(model.early)} {model.early === 1 ? 'event is' : 'events are'} dated before{' '}
              {format(new Date(model.start), 'd MMM yyyy')}, far from the rest, so the timeline starts there.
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
