import { useEffect, useMemo, useRef, useState, useCallback } from 'react';
import { useParams } from 'react-router-dom';
import cytoscape, { Core } from 'cytoscape';
import dagre from 'cytoscape-dagre';
import { Radio, Play, Pause, ZoomIn, ZoomOut, Maximize2 } from 'lucide-react';
import { PageLoading, PageError } from '@/components/common/PageStates';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { Button, Card, EmptyState, Page, SegmentedControl } from '@/components/ui';
import { VizPageHeader } from '@/components/viz/vizKit';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { HowItWorks } from '@/components/Benchmark/HowItWorks';
import { useProcessMap } from '@/hooks/useProcessMining';
import { useUIStore } from '@/store';
import type { ProcessNode, ProcessEdge } from '@/types';

try { cytoscape.use(dagre); } catch { /* already registered */ }

/* Live process pulse.
 *
 * The directly-follows map with cases moving along it as dots. How many dots
 * a path carries tracks how busy it is, and each activity is coloured by how
 * slow it is next to the others, so the bottleneck clogs up and turns orange.
 *
 * A normal Cytoscape map with a transparent <canvas> over it. A
 * requestAnimationFrame loop spawns dots per edge (rate follows frequency) and
 * draws them between the source and target nodes' rendered positions, so they
 * follow pan and zoom. Colours are theme tokens, resolved for the canvas.
 */

type ColorBy = 'throughput' | 'duration' | 'health';

// Fast or healthy, middle, slow or at risk. Then the throughput dot and the
// neutral node border.
const TOKENS = [
  'rgb(var(--c-success))',
  'rgb(var(--c-warning))',
  'rgb(var(--c-accent))',
  'rgb(var(--c-info))',
  'rgb(var(--c-lines))',
  'rgb(var(--c-s2))',
  'rgb(var(--c-fg))',
  'rgb(var(--c-line))',
  'rgb(var(--c-fgf))',
];
const TIER_CSS = TOKENS.slice(0, 3);

interface EdgeMeta {
  source: string;
  target: string;
  freqNorm: number; // 0..1
  tier: number; // 0..2 by avg_duration
  spawnAccumulator: number;
}
interface Particle {
  edgeIdx: number;
  t: number; // 0..1 progress
  speed: number; // t per second
  color: string;
}

function tierOf(value: number | null, q1: number, q2: number): number {
  if (value == null) return 0;
  return value <= q1 ? 0 : value <= q2 ? 1 : 2;
}

interface Palette {
  nodeBg: string;
  nodeText: string;
  edge: string;
  arrow: string;
}

function mapStyles({ nodeBg, nodeText, edge, arrow }: Palette): any[] {
  return [
    {
      selector: 'node',
      style: {
        label: 'data(label)',
        'text-wrap': 'wrap',
        'text-max-width': '110px',
        'font-size': '12px',
        'font-family': 'Geist, system-ui, sans-serif',
        'font-weight': 500,
        color: nodeText,
        'background-color': nodeBg,
        'border-width': 2,
        'border-color': 'data(tierColor)',
        'border-opacity': 0.9,
        shape: 'roundrectangle',
        width: 'label',
        height: 'label',
        padding: '12px',
        'text-valign': 'center',
        'text-halign': 'center',
        'underlay-color': 'data(tierColor)',
        'underlay-opacity': 0.18,
        'underlay-padding': 8,
      },
    },
    {
      selector: 'edge',
      style: {
        'curve-style': 'bezier',
        width: 'data(width)',
        'line-color': edge,
        'target-arrow-color': arrow,
        'target-arrow-shape': 'triangle',
        'arrow-scale': 0.7,
        opacity: 0.55,
      },
    },
  ];
}

export default function ProcessPulsePage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const isDark = useUIStore((s) => s.theme === 'dark');
  const [good, mid, bad, flow, neutral, nodeBg, nodeText, edgeLine, arrow] = useResolvedColors(TOKENS);
  const tierColor = useMemo(() => [good, mid, bad], [good, mid, bad]);
  // The rAF loop reads colours through refs so a theme flip never restarts it.
  const tierRef = useRef(tierColor);
  const flowRef = useRef(flow);
  const darkRef = useRef(isDark);
  tierRef.current = tierColor;
  flowRef.current = flow;
  darkRef.current = isDark;
  const { discovery, loading, error, refetch } = useProcessMap(eventLogId, 'dfg');

  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const cyRef = useRef<Core | null>(null);
  const rafRef = useRef<number>(0);
  const particlesRef = useRef<Particle[]>([]);
  const edgeMetaRef = useRef<EdgeMeta[]>([]);
  const lastTsRef = useRef<number>(0);

  const [colorBy, setColorBy] = useState<ColorBy>('throughput');
  const [playing, setPlaying] = useState(true);
  const [speed, setSpeed] = useState(1);

  // Keep latest control values readable from the rAF loop without
  // restarting it.
  const playingRef = useRef(playing);
  const speedRef = useRef(speed);
  const colorByRef = useRef(colorBy);
  playingRef.current = playing;
  speedRef.current = speed;
  colorByRef.current = colorBy;

  // Precompute node/edge duration terciles for health colouring.
  const { nodeTier, edgeStats } = useMemo(() => {
    const nodes: ProcessNode[] = discovery?.nodes ?? [];
    const edges: ProcessEdge[] = discovery?.edges ?? [];
    const nd = nodes.map((n) => n.avg_duration ?? 0).filter((d) => d > 0).sort((a, b) => a - b);
    const nq1 = nd[Math.floor(nd.length / 3)] ?? 0;
    const nq2 = nd[Math.floor((2 * nd.length) / 3)] ?? 0;
    const nodeTier = new Map<string, number>();
    nodes.forEach((n) => nodeTier.set(n.id, tierOf(n.avg_duration, nq1, nq2)));

    const ed = edges.map((e) => e.avg_duration ?? 0).filter((d) => d > 0).sort((a, b) => a - b);
    const eq1 = ed[Math.floor(ed.length / 3)] ?? 0;
    const eq2 = ed[Math.floor((2 * ed.length) / 3)] ?? 0;
    const maxFreq = Math.max(...edges.map((e) => e.frequency), 1);
    return { nodeTier, edgeStats: { eq1, eq2, maxFreq } };
  }, [discovery]);

  // Build the dark Cytoscape graph.
  useEffect(() => {
    if (!containerRef.current || !discovery || discovery.nodes.length === 0) return;
    const nodes = discovery.nodes;
    const edges = discovery.edges;

    const elements = [
      ...nodes.map((n) => ({
        data: {
          id: n.id,
          label: `${n.label}`,
          tierColor: colorByRef.current === 'throughput' ? neutral : tierColor[nodeTier.get(n.id) ?? 0],
        },
      })),
      ...edges.map((e, i) => ({
        data: {
          id: `e${i}`,
          source: e.source,
          target: e.target,
          width: 1 + (e.frequency / edgeStats.maxFreq) * 4,
        },
      })),
    ];

    cyRef.current?.destroy();
    const cy = cytoscape({
      container: containerRef.current,
      elements: elements as any,
      style: mapStyles({ nodeBg, nodeText, edge: edgeLine, arrow }),
      layout: { name: 'dagre', rankDir: 'TB', nodeSep: 55, rankSep: 75, edgeSep: 20, fit: true, padding: 50, animate: false } as any,
      minZoom: 0.15,
      maxZoom: 5,
      wheelSensitivity: 1.0,
      pixelRatio: 'auto',
      // Hide edges (not the whole canvas) during a gesture so panning never
      // blanks the area you move into. See ProcessMap for the full rationale.
      textureOnViewport: false,
      hideEdgesOnViewport: false,
      boxSelectionEnabled: false,
    });
    cyRef.current = cy;

    // Don't leave the graph at an unreadable zoom after the fit. Raise it to
    // a floor so activity labels are legible without zooming in.
    if (cy.zoom() < 0.6) {
      cy.zoom(0.6);
      cy.center();
    }

    // Edge metadata for the particle system.
    edgeMetaRef.current = edges.map((e) => ({
      source: e.source,
      target: e.target,
      freqNorm: e.frequency / edgeStats.maxFreq,
      tier: tierOf(e.avg_duration, edgeStats.eq1, edgeStats.eq2),
      spawnAccumulator: 0,
    }));
    particlesRef.current = [];

    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [discovery, nodeTier, edgeStats, tierColor, neutral, nodeBg, nodeText, edgeLine, arrow]);

  // Particle animation loop. It runs for the life of the page and reads the
  // control refs, so toggling play, colour or speed never restarts it.
  useEffect(() => {
    const step = (ts: number) => {
      rafRef.current = requestAnimationFrame(step);
      const cy = cyRef.current;
      const canvas = canvasRef.current;
      const container = containerRef.current;
      if (!cy || !canvas || !container) return;

      const dt = lastTsRef.current ? Math.min((ts - lastTsRef.current) / 1000, 0.05) : 0;
      lastTsRef.current = ts;

      // Size canvas to the container (DPR-aware).
      const w = container.clientWidth;
      const h = container.clientHeight;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
        canvas.style.width = `${w}px`;
        canvas.style.height = `${h}px`;
      }
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const metas = edgeMetaRef.current;
      const particles = particlesRef.current;
      const playing = playingRef.current;
      const spd = speedRef.current;
      const cby = colorByRef.current;

      // Cache rendered node positions this frame.
      const pos = new Map<string, { x: number; y: number }>();
      const renderedPos = (id: string) => {
        let p = pos.get(id);
        if (!p) {
          const el = cy.getElementById(id);
          if (el.empty()) return null;
          const rp = el.renderedPosition();
          p = { x: rp.x, y: rp.y };
          pos.set(id, p);
        }
        return p;
      };

      // Spawn. The rate follows frequency, with a global cap.
      if (playing && particles.length < 700) {
        for (let i = 0; i < metas.length; i++) {
          const m = metas[i];
          m.spawnAccumulator += dt * spd * (0.4 + m.freqNorm * 3.2);
          while (m.spawnAccumulator >= 1 && particles.length < 700) {
            m.spawnAccumulator -= 1;
            particles.push({
              edgeIdx: i,
              t: 0,
              speed: 0.35 + Math.random() * 0.15,
              color: cby === 'throughput' ? flowRef.current : tierRef.current[m.tier],
            });
          }
        }
      }

      // Advance + draw.
      // Additive glow reads well on the dark ground only.
      ctx.globalCompositeOperation = darkRef.current ? 'lighter' : 'source-over';
      for (let i = particles.length - 1; i >= 0; i--) {
        const part = particles[i];
        if (playing) part.t += part.speed * spd * dt;
        if (part.t >= 1) {
          particles.splice(i, 1);
          continue;
        }
        const m = metas[part.edgeIdx];
        if (!m) {
          particles.splice(i, 1);
          continue;
        }
        const a = renderedPos(m.source);
        const b = renderedPos(m.target);
        if (!a || !b) continue;
        const x = a.x + (b.x - a.x) * part.t;
        const y = a.y + (b.y - a.y) * part.t;
        const r = 2.6;
        if (darkRef.current) {
          // A soft glow on the dark ground. On a light ground it reads as smudge.
          const grad = ctx.createRadialGradient(x, y, 0, x, y, r * 3);
          grad.addColorStop(0, part.color);
          grad.addColorStop(1, 'rgba(0,0,0,0)');
          ctx.fillStyle = grad;
          ctx.beginPath();
          ctx.arc(x, y, r * 3, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.fillStyle = part.color;
        ctx.globalAlpha = darkRef.current ? 1 : 0.75;
        ctx.beginPath();
        ctx.arc(x, y, darkRef.current ? r * 0.7 : r, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      ctx.globalCompositeOperation = 'source-over';
    };
    rafRef.current = requestAnimationFrame(step);
    return () => {
      cancelAnimationFrame(rafRef.current);
      lastTsRef.current = 0;
    };
  }, []);

  // Recolour nodes when the colorBy lens changes (particles recolour on
  // spawn; nodes recolour live here).
  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.batch(() => {
      cy.nodes().forEach((n) => {
        const tier = nodeTier.get(n.id()) ?? 0;
        const col = colorBy === 'throughput' ? neutral : tierColor[tier];
        n.data('tierColor', col);
      });
    });
  }, [colorBy, nodeTier, discovery, neutral, tierColor]);

  const zoomBy = useCallback((factor: number) => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.animate({ zoom: { level: Math.max(cy.minZoom(), Math.min(cy.zoom() * factor, cy.maxZoom())), renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } } } as any, { duration: 120 });
  }, []);
  const handleFit = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    cy.animate({ fit: { eles: cy.elements(), padding: 50 } } as any, { duration: 300 });
  }, []);

  const backTo = eventLogId ? `/process/${eventLogId}` : -1;
  if (loading) return <PageLoading title="Live process pulse" icon={Radio} backTo={backTo} what="the process map" />;
  if (error) {
    return <PageError title="Live process pulse" icon={Radio} backTo={backTo} message={error} onRetry={() => void refetch()} />;
  }

  const empty = !discovery || discovery.nodes.length === 0;

  return (
    <Page width="wide" gap="md">
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Live process pulse"
        subtitle="Cases move along the map as dots, more on the busier paths. Each activity is coloured by how slow it is next to the others."
      />
      <FilterScopeNotice eventLogId={eventLogId} className="mt-0" />

      <div className="flex flex-wrap items-center gap-2.5">
        <SegmentedControl
          label="Colour by"
          showLabel
          variant="muted"
          value={colorBy}
          onChange={setColorBy}
          options={[
            { value: 'throughput', label: 'Throughput' },
            { value: 'duration', label: 'Duration' },
            { value: 'health', label: 'Health' },
          ]}
        />
        <Button
          size="sm"
          onClick={() => setPlaying((p) => !p)}
          icon={playing ? <Pause size={13} /> : <Play size={13} />}
        >
          {playing ? 'Pause' : 'Play'}
        </Button>
        <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
          Speed
          <input
            type="range"
            min={25}
            max={300}
            step={5}
            value={Math.round(speed * 100)}
            onChange={(e) => setSpeed(Number(e.target.value) / 100)}
            className="w-28 accent-ink"
            aria-label="Speed"
          />
          <span className="w-9 font-mono tabular-nums text-fg">{speed.toFixed(1)}×</span>
        </label>
        <div className="flex items-center gap-3 text-[12px] text-fg-secondary sm:ml-auto">
          {['Fast', 'Middle', 'Slow'].map((label, i) => (
            <span key={label} className="flex items-center gap-1.5">
              <span aria-hidden className="h-2 w-2 rounded-full" style={{ backgroundColor: TIER_CSS[i] }} />
              {label}
            </span>
          ))}
        </div>
      </div>

      <Card className="relative h-[480px] bg-surface-1 sm:h-[620px]">
        {empty ? (
          <EmptyState
            variant="inline"
            icon={Radio}
            title="No process to animate"
            description="This log has no paths to draw. Open the process map to check the log."
            className="h-full justify-center"
          />
        ) : (
          <>
            <div
              aria-hidden
              className="absolute inset-0 opacity-60"
              style={{
                backgroundImage: 'radial-gradient(rgb(var(--c-line)) 1px, transparent 1px)',
                backgroundSize: '20px 20px',
              }}
            />
            <div ref={containerRef} className="absolute inset-0" style={{ touchAction: 'none' }} />
            <canvas ref={canvasRef} className="pointer-events-none absolute inset-0" />
            <div className="absolute bottom-3 right-3 z-10 flex items-center gap-1">
              <Button size="sm" iconOnly aria-label="Zoom in" title="Zoom in" onClick={() => zoomBy(1.3)} icon={<ZoomIn size={14} />} />
              <Button size="sm" iconOnly aria-label="Zoom out" title="Zoom out" onClick={() => zoomBy(1 / 1.3)} icon={<ZoomOut size={14} />} />
              <Button size="sm" iconOnly aria-label="Fit to screen" title="Fit to screen" onClick={handleFit} icon={<Maximize2 size={14} />} />
            </div>
          </>
        )}
      </Card>

      <HowItWorks
        steps={[
          'Each dot is a case moving from one step to the next. Busy paths carry more dots.',
          'Throughput colours every dot the same, so you see volume. Duration and Health colour steps and dots by how slow they are, split into thirds.',
          'Pause, change the speed, or drag and zoom the map. The dots follow.',
        ]}
      />
    </Page>
  );
}
