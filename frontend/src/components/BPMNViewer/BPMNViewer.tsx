import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ZoomIn, ZoomOut, Maximize2, Download, AlertCircle, ArrowRightLeft, Search } from 'lucide-react';
import clsx from 'clsx';
import { mining } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import { useProcessMap } from '@/hooks/useProcessMining';
import { describeApiError } from '@/utils/apiError';
import { Button, Pill } from '@/components/ui';
import { VizHeader, DOT_GRID_STYLE } from '@/components/MapViz/VizHeader';
import { TOKEN } from '@/components/MapViz/vizColor';
import { bpmnTaskNames, buildStages, type Stage } from './bpmnStages';

// bpmn-js required CSS
import 'bpmn-js/dist/assets/diagram-js.css';
import 'bpmn-js/dist/assets/bpmn-js.css';
import 'bpmn-js/dist/assets/bpmn-font/css/bpmn-embedded.css';
import type { ProcessFilter } from '@/types';

/**
 * Transform a BPMN XML layout from vertical (top-down) to horizontal (left-right)
 * by swapping x/y (and width/height for shape bounds) in BPMNDI coordinates.
 */
function toHorizontal(xml: string): string {
  // dc:Bounds — swap x/y and width/height
  let transformed = xml.replace(/<dc:Bounds\b[^/>]*\/?>/g, (match) => {
    const x = match.match(/x="([-\d.]+)"/)?.[1];
    const y = match.match(/y="([-\d.]+)"/)?.[1];
    const w = match.match(/width="([-\d.]+)"/)?.[1];
    const h = match.match(/height="([-\d.]+)"/)?.[1];
    if (x === undefined || y === undefined) return match;
    let result = match;
    result = result.replace(/x="([-\d.]+)"/, `x="__TMPX__"`).replace(/y="([-\d.]+)"/, `y="${x}"`);
    result = result.replace(`__TMPX__`, y);
    if (w !== undefined && h !== undefined) {
      result = result
        .replace(/width="([-\d.]+)"/, `width="__TMPW__"`)
        .replace(/height="([-\d.]+)"/, `height="${w}"`)
        .replace(`__TMPW__`, h);
    }
    return result;
  });

  // di:waypoint — swap x/y only
  transformed = transformed.replace(/<di:waypoint\b[^/>]*\/?>/g, (match) => {
    const x = match.match(/x="([-\d.]+)"/)?.[1];
    const y = match.match(/y="([-\d.]+)"/)?.[1];
    if (x === undefined || y === undefined) return match;
    return match
      .replace(/x="([-\d.]+)"/, `x="__TMPX__"`)
      .replace(/y="([-\d.]+)"/, `y="${x}"`)
      .replace(`__TMPX__`, y);
  });

  return transformed;
}

/** Models with more tasks than this open folded into stages. */
const STAGE_THRESHOLD = 20;

const STAGE_COLOURS = [
  'rgb(var(--c-fgm))',
  TOKEN.fg,
  TOKEN.info,
  TOKEN.warning,
  TOKEN.success,
  TOKEN.accentStrong,
];

interface BPMNViewerProps {
  eventLogId: string;
  /** The active chips: the model is mined from the matching cases. */
  filters?: ProcessFilter;
}

function download(text: string, name: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

/**
 * The discovered process as a BPMN model. Small models draw as one diagram.
 * Large ones (BPIC 2019 has 42 tasks) open folded into stages, with an
 * outline and a search, and the full diagram one click away.
 */
const BPMNViewer: React.FC<BPMNViewerProps> = ({ eventLogId, filters }) => {
  const navigate = useNavigate();
  const fKey = filters ? JSON.stringify(filters) : '';
  const cacheKey = fKey ? `bpmn_export::${fKey}` : 'bpmn_export';
  const [xml, setXml] = useState<string | null>(null);
  const [algorithm, setAlgorithm] = useState<string>('inductive');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<'stages' | 'diagram' | null>(null);
  const [refState, setRefState] = useState<{ busy: boolean; error: string | null }>({ busy: false, error: null });

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    (async () => {
      try {
        let data = getCached<{ bpmn_xml: string; algorithm?: string }>(eventLogId, cacheKey);
        if (!data) {
          data = await mining.exportBpmn(eventLogId, filters);
          setCached(eventLogId, cacheKey, data);
        }
        if (cancelled) return;
        setXml(data.bpmn_xml);
        if (data.algorithm) setAlgorithm(data.algorithm);
      } catch (err) {
        if (!cancelled) setError(describeApiError(err, 'Failed to load the BPMN model').message);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
    // cacheKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, cacheKey]);

  const taskNames = useMemo(() => (xml ? bpmnTaskNames(xml) : []), [xml]);
  const large = taskNames.length > STAGE_THRESHOLD;
  const view = mode ?? (large ? 'stages' : 'diagram');

  const useAsReference = async () => {
    if (!xml) return;
    setRefState({ busy: true, error: null });
    try {
      await mining.uploadReferenceModel(eventLogId, new File([xml], 'discovered-model.bpmn', { type: 'application/xml' }));
      navigate(`/conformance/${eventLogId}`);
    } catch (err) {
      setRefState({ busy: false, error: describeApiError(err, "Couldn't store the model as the reference").message });
    }
  };

  const minerName = algorithm.charAt(0).toUpperCase() + algorithm.slice(1).replace(/_/g, ' ');

  return (
    // The process view mounts this in a fixed-height box, so it scrolls itself.
    <div className="flex h-full flex-col gap-3.5 overflow-y-auto p-4">
      <VizHeader
        title="BPMN model"
        description={
          large && view === 'stages'
            ? `${taskNames.length} activities, folded into stages. Open a stage to see its steps; the rest stay folded.`
            : 'The discovered process as a standard model you can export, edit and check cases against.'
        }
        actions={
          <>
            <Button disabled={!xml} onClick={() => xml && download(xml, 'process-model.bpmn', 'application/xml')}>
              Export BPMN
            </Button>
            <Button variant="primary" disabled={!xml || refState.busy} onClick={useAsReference}>
              {refState.busy ? 'Saving…' : 'Use as reference model'}
            </Button>
          </>
        }
      />
      {refState.error && (
        <p role="alert" className="flex items-center gap-2 text-[13px] text-danger">
          <AlertCircle size={14} aria-hidden />
          {refState.error}
        </p>
      )}

      {loading && (
        <div className="flex min-h-[420px] items-center justify-center rounded-xl border border-line bg-surface-2">
          <LoadingSpinner size="md" text="Generating the BPMN model…" />
        </div>
      )}
      {!loading && error && (
        <div className="flex min-h-[300px] items-center justify-center rounded-xl border border-line bg-surface-2">
          <span className="flex items-center gap-2 text-[13px] text-danger">
            <AlertCircle size={16} aria-hidden />
            {error}
          </span>
        </div>
      )}
      {!loading && !error && xml && view === 'stages' && (
        <StageView
          eventLogId={eventLogId}
          filters={filters}
          taskNames={taskNames}
          onShowDiagram={() => setMode('diagram')}
        />
      )}
      {!loading && !error && xml && view === 'diagram' && (
        <div className="flex flex-wrap items-stretch gap-3.5">
          <DiagramView xml={xml} minerName={minerName} onShowStages={large ? () => setMode('stages') : undefined} />
          <aside
            aria-label="How to read it"
            className="flex min-w-[240px] flex-[0_1_280px] flex-col gap-3 rounded-xl border border-line bg-surface-2 p-[18px]"
          >
            <h3 className="text-[15px] font-semibold text-fg">How to read it</h3>
            <div className="flex items-center gap-2.5 text-[13px] text-fg">
              <span aria-hidden className="h-[22px] w-[22px] rounded-full border-2 border-fg" />
              Start
              <span aria-hidden className="ml-2 h-4 w-4 rounded-full border-4 border-fg" />
              End
            </div>
            <div className="flex items-center gap-2.5 text-[13px] text-fg">
              <Diamond symbol="+" />
              All branches happen, in any order
            </div>
            <div className="flex items-center gap-2.5 text-[13px] text-fg">
              <Diamond symbol="×" muted />
              Exactly one branch happens
            </div>
            <div className="flex items-center gap-2.5 text-[13px] text-fg">
              <span aria-hidden className="h-[18px] w-[22px] rounded-[5px] border-[1.5px] border-fg-secondary" />
              A step in the process
            </div>
            <p className="mt-1.5 border-t border-line-divider pt-3 text-[13px] leading-normal text-fg-secondary">
              A loop back through a choice means the steps inside can repeat. Exported files open in any BPMN editor.
            </p>
          </aside>
        </div>
      )}
    </div>
  );
};

function Diamond({ symbol, muted = false }: { symbol: string; muted?: boolean }) {
  return (
    <span
      aria-hidden
      className={clsx(
        'flex h-[22px] w-[22px] shrink-0 items-center justify-center text-[12px] text-ink-fg',
        muted ? 'bg-fg-secondary' : 'bg-ink',
      )}
      style={{ clipPath: 'polygon(50% 0, 100% 50%, 50% 100%, 0 50%)' }}
    >
      {symbol}
    </span>
  );
}

/* ── Full diagram (bpmn-js) ─────────────────────────────────────────────── */

function DiagramView({ xml, minerName, onShowStages }: { xml: string; minerName: string; onShowStages?: () => void }) {
  const containerRef = useRef<HTMLDivElement>(null);
  // bpmn-js has no types in this project.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const viewerRef = useRef<any>(null);
  const [horizontal, setHorizontal] = useState(true);
  const [rendering, setRendering] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    let cancelled = false;
    setRendering(true);
    setError(null);
    (async () => {
      try {
        const BpmnJS = (await import('bpmn-js/lib/NavigatedViewer')).default;
        if (cancelled) return;
        viewerRef.current?.destroy();
        const viewer = new BpmnJS({ container: containerRef.current! });
        viewerRef.current = viewer;
        const result = await viewer.importXML(horizontal ? toHorizontal(xml) : xml);
        if (result.warnings?.length) console.warn('BPMN import warnings:', result.warnings);
        requestAnimationFrame(() => {
          if (cancelled || !viewerRef.current) return;
          try {
            viewerRef.current.get('canvas').zoom('fit-viewport', 'auto');
          } catch {
            // ignore zoom errors
          }
        });
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to draw the BPMN model');
      } finally {
        if (!cancelled) setRendering(false);
      }
    })();
    return () => {
      cancelled = true;
      viewerRef.current?.destroy();
      viewerRef.current = null;
    };
  }, [xml, horizontal]);

  const zoom = (f: number | 'fit') => {
    try {
      const canvas = viewerRef.current?.get('canvas');
      if (!canvas) return;
      if (f === 'fit') canvas.zoom('fit-viewport', 'auto');
      else canvas.zoom(canvas.zoom() * f);
    } catch (err) {
      console.warn('BPMNViewer zoom error:', err);
    }
  };

  const exportSvg = async () => {
    if (!viewerRef.current) return;
    try {
      const { svg } = await viewerRef.current.saveSVG();
      download(svg, 'process-model.bpmn.svg', 'image/svg+xml');
    } catch {
      /* ignore */
    }
  };

  const iconBtn = 'flex h-[30px] w-[30px] items-center justify-center rounded-[7px] text-fg-secondary transition-colors hover:bg-tint hover:text-fg';

  return (
    <section
      aria-label="Model"
      className="flex min-w-0 flex-[1_1_600px] flex-col overflow-hidden rounded-xl border border-line bg-surface-2"
    >
      <div className="flex flex-wrap items-center gap-2.5 border-b border-line-divider px-3.5 py-2.5 text-[13px]">
        <span className="text-fg-secondary">Mined with</span>
        <Pill>{minerName} miner</Pill>
        {onShowStages && (
          <Button size="sm" variant="ghost" onClick={onShowStages}>
            Back to stages
          </Button>
        )}
        <div className="ml-auto flex items-center gap-0.5">
          <button type="button" onClick={() => zoom(1.3)} className={iconBtn} aria-label="Zoom in" title="Zoom in">
            <ZoomIn size={15} aria-hidden />
          </button>
          <button type="button" onClick={() => zoom(1 / 1.3)} className={iconBtn} aria-label="Zoom out" title="Zoom out">
            <ZoomOut size={15} aria-hidden />
          </button>
          <button type="button" onClick={() => zoom('fit')} className={iconBtn} aria-label="Fit to screen" title="Fit to screen">
            <Maximize2 size={15} aria-hidden />
          </button>
          <button
            type="button"
            onClick={() => setHorizontal((h) => !h)}
            aria-pressed={horizontal}
            className={clsx(iconBtn, horizontal && 'bg-tint text-fg')}
            aria-label="Left to right layout"
            title={horizontal ? 'Switch to a top-down layout' : 'Switch to a left-to-right layout'}
          >
            <ArrowRightLeft size={15} aria-hidden />
          </button>
          <button type="button" onClick={exportSvg} className={iconBtn} aria-label="Export SVG" title="Export SVG">
            <Download size={15} aria-hidden />
          </button>
        </div>
      </div>
      {/* bpmn-js draws black strokes, so the stage stays a light sheet of
          paper in both themes. */}
      <div className="relative h-[460px] bg-white" style={DOT_GRID_STYLE}>
        <div ref={containerRef} className="bpmn-stage absolute inset-0" />
        {rendering && (
          <div className="absolute inset-0 flex items-center justify-center bg-surface-2/70">
            <LoadingSpinner size="md" text="Drawing the model…" />
          </div>
        )}
        {error && (
          <div className="absolute inset-0 flex items-center justify-center">
            <span className="flex items-center gap-2 text-[13px] text-danger">
              <AlertCircle size={16} aria-hidden />
              {error}
            </span>
          </div>
        )}
      </div>
      <style>{`
        .bpmn-stage .bjs-powered-by { display: none !important; }
        .bpmn-stage .bjs-container { background: transparent; }
      `}</style>
    </section>
  );
}

/* ── Stage view for large models ───────────────────────────────────────── */

function StageView({
  eventLogId,
  filters,
  taskNames,
  onShowDiagram,
}: {
  eventLogId: string;
  filters?: ProcessFilter;
  taskNames: string[];
  onShowDiagram: () => void;
}) {
  // The directly-follows graph gives the typical order of the steps. The
  // process view has usually fetched it already, so this is a cache hit.
  const { discovery, loading } = useProcessMap(eventLogId, 'dfg', filters);
  const stages = useMemo(
    () => (discovery ? buildStages(taskNames, discovery.nodes, discovery.edges) : []),
    [discovery, taskNames],
  );
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [q, setQ] = useState('');

  // Open the busiest-looking stage first, as the design does, once stages exist.
  useEffect(() => {
    if (stages.length && Object.keys(open).length === 0) setOpen({ [stages[Math.min(1, stages.length - 1)].id]: true });
    // Only on a new set of stages.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stages]);

  if (loading || !discovery) {
    return (
      <div className="flex min-h-[420px] items-center justify-center rounded-xl border border-line bg-surface-2">
        <LoadingSpinner size="md" text="Grouping steps into stages…" />
      </div>
    );
  }

  const query = q.trim().toLowerCase();
  const view = stages.map((s, i) => {
    const hits = query ? s.tasks.filter((t) => t.name.toLowerCase().includes(query)).length : 0;
    return { stage: s, colour: STAGE_COLOURS[i % STAGE_COLOURS.length], hits, isOpen: !!open[s.id] || hits > 0, dim: !!query && hits === 0 };
  });
  const matches = view.reduce((n, v) => n + v.hits, 0);
  const openCount = view.filter((v) => v.isOpen).length;
  const toggle = (id: string, isOpen: boolean) => setOpen((o) => ({ ...o, [id]: !isOpen }));
  const findNote = query
    ? matches
      ? `${matches} ${matches === 1 ? 'step' : 'steps'} found, their stages opened`
      : 'No step matches'
    : `${openCount} of ${stages.length} stages open`;

  const levelBtn = (on: boolean) =>
    clsx(
      'h-[30px] rounded-[7px] px-3 text-[13px]',
      on ? 'bg-surface-2 font-medium text-fg shadow-card' : 'text-fg-secondary hover:text-fg',
    );

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2.5 rounded-[10px] border border-line bg-surface-2 px-2.5 py-2">
        <label className="flex h-9 flex-[0_1_300px] items-center gap-2 rounded-lg border border-line-strong px-2.5 text-[13px] text-fg-muted focus-within:border-fg-secondary">
          <Search size={14} aria-hidden />
          <input
            type="text"
            aria-label="Find an activity"
            placeholder="Find an activity, e.g. invoice"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            className="min-w-0 flex-1 border-0 bg-transparent text-[13px] text-fg outline-none placeholder:text-fg-muted"
          />
        </label>
        <span className="text-[13px] text-fg-secondary" aria-live="polite">
          {findNote}
        </span>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Detail" className="inline-flex gap-0.5 rounded-[9px] bg-tint p-[3px]">
            <button
              type="button"
              aria-pressed={openCount === 0}
              onClick={() => {
                setOpen({});
                setQ('');
              }}
              className={levelBtn(openCount === 0)}
            >
              Stages only
            </button>
            <button
              type="button"
              aria-pressed={openCount === stages.length}
              onClick={() => setOpen(Object.fromEntries(stages.map((s) => [s.id, true])))}
              className={levelBtn(openCount === stages.length)}
            >
              All {taskNames.length} steps
            </button>
          </div>
          <Button size="sm" variant="ghost" onClick={onShowDiagram}>
            Full diagram
          </Button>
        </div>
      </div>

      <div className="flex flex-wrap items-stretch gap-3.5">
        <nav
          aria-label="Model outline"
          className="flex max-h-[720px] min-w-[220px] flex-[0_1_260px] flex-col gap-0.5 overflow-y-auto rounded-xl border border-line bg-surface-2 px-2 py-3"
        >
          <span className="px-2.5 pb-2 pt-0.5 text-[11px] font-medium uppercase tracking-[0.06em] text-fg-muted">Outline</span>
          {view.map(({ stage, colour, hits, isOpen }) => (
            <div key={stage.id} className="flex flex-col">
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => toggle(stage.id, isOpen)}
                className="flex min-h-[34px] items-center gap-2 rounded-[7px] px-2.5 text-left text-[13.5px] text-fg hover:bg-surface-3"
              >
                <span aria-hidden className="w-3 text-fg-muted">
                  {isOpen ? '▾' : '▸'}
                </span>
                <span aria-hidden className="h-2 w-2 shrink-0 rounded-sm" style={{ background: colour }} />
                <span className="flex-1 font-medium">{stage.name}</span>
                <span className={clsx('font-mono text-[11.5px]', hits ? 'font-medium text-accent-strong' : 'text-fg-muted')}>
                  {hits ? `${hits} found` : stage.tasks.length}
                </span>
              </button>
              {isOpen && (
                <div className="flex flex-col pb-1.5 pl-[38px]">
                  {stage.tasks.map((t) => {
                    const hit = !!query && t.name.toLowerCase().includes(query);
                    return (
                      <span
                        key={t.name}
                        className={clsx(
                          'rounded-[5px] px-1.5 py-1 text-[12.5px]',
                          hit ? 'bg-accent-soft font-medium text-accent-strong' : query ? 'text-fg-ghost' : 'text-fg-secondary',
                        )}
                      >
                        {t.name}
                      </span>
                    );
                  })}
                </div>
              )}
            </div>
          ))}
        </nav>

        <section
          aria-label="Diagram"
          className="flex min-w-0 flex-[1_1_640px] flex-col overflow-hidden rounded-xl border border-line bg-surface-2"
        >
          <div className="relative flex-1 overflow-auto bg-surface-1" style={DOT_GRID_STYLE}>
            <div className="flex min-h-[460px] w-max items-center px-7 py-10">
              <span aria-label="Start" role="img" className="h-[30px] w-[30px] shrink-0 rounded-full border-2 border-fg bg-surface-2" />
              {view.map((v) => (
                <React.Fragment key={v.stage.id}>
                  <span aria-hidden className="h-0.5 w-7 shrink-0 bg-fg-faint/70" />
                  <StageBox {...v} query={query} onToggle={() => toggle(v.stage.id, v.isOpen)} />
                </React.Fragment>
              ))}
              <span aria-hidden className="h-0.5 w-7 shrink-0 bg-fg-faint/70" />
              <span aria-label="End" role="img" className="h-[30px] w-[30px] shrink-0 rounded-full border-4 border-fg bg-surface-2" />
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-x-[18px] gap-y-2 border-t border-line-divider px-3.5 py-2.5 text-[12px] text-fg-secondary">
            <span className="flex items-center gap-1.5">
              <span aria-hidden className="flex h-4 w-4 items-center justify-center rounded-[3px] border-[1.5px] border-fg-secondary text-[11px] leading-none">
                +
              </span>
              Folded stage, click to open
            </span>
            <span className="flex items-center gap-1.5">
              <span aria-hidden className="h-3.5 w-3.5 rounded border-[1.5px] border-accent bg-accent-soft" />
              Matches your search
            </span>
            <div className="ml-auto flex items-center gap-2.5">
              <span className="text-fg-muted">Overview</span>
              <div aria-hidden className="flex items-center gap-[3px] rounded-md border border-line bg-surface-2 p-[5px]">
                {view.map((v) => (
                  <span
                    key={v.stage.id}
                    className="block rounded-sm"
                    style={{
                      width: v.isOpen ? 34 : 18,
                      height: 22,
                      background: v.hits ? TOKEN.accent : v.isOpen ? v.colour : TOKEN.lineStrong,
                    }}
                  />
                ))}
              </div>
            </div>
          </div>
        </section>
      </div>
      <p className="text-[12px] text-fg-muted">
        Steps that share a name (SRM, Change and so on) form a stage; the rest are grouped by when they typically happen.
        Stages are ordered by where their steps usually fall in a case. Use the full diagram for the model's exact
        branching.
      </p>
    </>
  );
}

function StageBox({
  stage,
  colour,
  hits,
  isOpen,
  dim,
  query,
  onToggle,
}: {
  stage: Stage;
  colour: string;
  hits: number;
  isOpen: boolean;
  dim: boolean;
  query: string;
  onToggle: () => void;
}) {
  const count = stage.tasks.length;
  const stepsLabel = hits ? `${hits} of ${count} match` : `${count} steps`;
  const dot = <span aria-hidden className="h-[9px] w-[9px] shrink-0 rounded-sm" style={{ background: colour }} />;

  if (!isOpen) {
    return (
      <button
        type="button"
        aria-expanded={false}
        aria-label={`Open stage ${stage.name}, ${count} steps`}
        onClick={onToggle}
        className={clsx(
          'relative flex h-24 w-[180px] shrink-0 flex-col justify-start gap-1.5 rounded-xl border-[1.5px] bg-surface-2 px-3.5 pb-6 pt-3 text-left transition-colors hover:border-fg',
          hits ? 'border-accent' : 'border-fg-secondary',
          dim && 'opacity-45',
        )}
      >
        <span className="flex items-center gap-1.5">
          {dot}
          <span className="text-[13.5px] font-semibold leading-tight text-fg">{stage.name}</span>
        </span>
        <span className="text-[12px] text-fg-secondary">{stepsLabel}</span>
        <span
          aria-hidden
          className="absolute bottom-1.5 left-1/2 flex h-3.5 w-3.5 -translate-x-1/2 items-center justify-center rounded-[3px] border-[1.5px] border-fg-secondary text-[11px] leading-none text-fg-secondary"
        >
          +
        </span>
      </button>
    );
  }

  const two = count > 6;
  return (
    <div
      className="flex shrink-0 flex-col gap-2.5 rounded-[14px] border-[1.5px] bg-surface-2 px-3.5 py-3 shadow-md"
      style={{ width: two ? 440 : 230, borderColor: colour }}
    >
      <div className="flex items-center gap-2">
        {dot}
        <span className="flex-1 text-[13.5px] font-semibold text-fg">{stage.name}</span>
        <span className="font-mono text-[11.5px] text-fg-muted">{stepsLabel}</span>
        <button
          type="button"
          aria-expanded
          aria-label={`Fold stage ${stage.name}`}
          onClick={onToggle}
          className="h-[26px] w-[26px] rounded-md border border-line-strong bg-surface-2 text-[14px] leading-none text-fg hover:bg-surface-3"
        >
          −
        </button>
      </div>
      <div className={clsx('grid gap-1.5', two ? 'grid-cols-2' : 'grid-cols-1')}>
        {stage.tasks.map((t) => {
          const hit = !!query && t.name.toLowerCase().includes(query);
          return (
            <span
              key={t.name}
              className={clsx(
                'flex min-h-[30px] items-center gap-1.5 rounded-lg px-2.5 py-1 text-[12px] leading-tight',
                hit
                  ? 'border-[1.5px] border-accent bg-accent-soft font-medium text-accent-strong'
                  : clsx('border border-line-strong bg-surface-2', hits ? 'text-fg-ghost' : 'text-fg'),
              )}
            >
              <span className="flex-1">{t.name}</span>
              {t.repeats && (
                <span title="Can repeat" aria-label="Can repeat" className="text-info">
                  ↻
                </span>
              )}
            </span>
          );
        })}
      </div>
      <span className="text-[11.5px] text-fg-muted">
        Listed in typical order.{stage.tasks.some((t) => t.repeats) && ' ↻ marks a step that can follow itself.'}
      </span>
    </div>
  );
}

export default BPMNViewer;
