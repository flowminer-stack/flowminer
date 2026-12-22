import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ZoomIn, ZoomOut, Maximize2, AlertCircle, ArrowRightLeft, FileDown, Search } from 'lucide-react';
import clsx from 'clsx';
import { mining, type ProcessTreeResponse } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';
import { useProcessMap } from '@/hooks/useProcessMining';
import { describeApiError } from '@/utils/apiError';
import { Button, LockNote } from '@/components/ui';
import { DOT_GRID_STYLE } from '@/components/MapViz/VizHeader';
import { TOKEN } from '@/components/MapViz/vizColor';
import { InSlot, useViewHeader, type ViewSlots } from '@/components/MapViz/ViewSlots';
import ChipSelect from '@/components/MapViz/ChipSelect';
import { buildStages, type Stage } from './bpmnStages';
import { layoutDiagram, layoutFragment, projectTree, simplify, treeLabels, type PTNode } from './treeLayout';
import { TreeDiagram } from './TreeDiagram';

// bpmn-js required CSS
import 'bpmn-js/dist/assets/diagram-js.css';
import 'bpmn-js/dist/assets/bpmn-js.css';
import 'bpmn-js/dist/assets/bpmn-font/css/bpmn-embedded.css';
import type { ProcessFilter } from '@/types';
import { useWriteLock } from '@/store/authStore';
import { plural } from '@/utils/format';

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
  /** Toolbar and side column of the process page's view frame. */
  slots?: ViewSlots;
}

function download(text: string, name: string, type: string) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

type Drawing = 'clean' | 'standard';

/**
 * The discovered process as a BPMN model.
 *
 * "Clean" draws the inductive miner's process tree with its own layout (see
 * treeLayout.ts): readable boxes, + and x gateways only where a block splits,
 * a repeat mark instead of loop gateways and a dashed bypass for optional
 * steps. Models with more than 20 tasks open folded into stages, each drawn
 * the same way when opened. "Standard" is the strict BPMN drawing from
 * bpmn-js, for people who want every gateway.
 */
const BPMNViewer: React.FC<BPMNViewerProps> = ({ eventLogId, filters, slots }) => {
  const navigate = useNavigate();
  const fKey = filters ? JSON.stringify(filters) : '';
  const [noise, setNoise] = useState(0.2);
  const [noiseQuery, setNoiseQuery] = useState(0.2);
  const [drawing, setDrawing] = useState<Drawing>('clean');
  const [tree, setTree] = useState<ProcessTreeResponse | null>(null);
  const [treeLoading, setTreeLoading] = useState(true);
  const [treeError, setTreeError] = useState<string | null>(null);
  const [xml, setXml] = useState<string | null>(null);
  const [xmlError, setXmlError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const writeLock = useWriteLock();
  const [actionError, setActionError] = useState<string | null>(null);

  // Wait for the slider to settle before mining again.
  useEffect(() => {
    const t = setTimeout(() => setNoiseQuery(noise), 350);
    return () => clearTimeout(t);
  }, [noise]);

  useEffect(() => {
    let cancelled = false;
    const key = `process_tree::${noiseQuery}${fKey ? `::${fKey}` : ''}`;
    const cached = getCached<ProcessTreeResponse>(eventLogId, key);
    if (cached) {
      setTree(cached);
      setTreeLoading(false);
      setTreeError(null);
      return;
    }
    setTreeLoading(true);
    setTreeError(null);
    mining
      .getProcessTree(eventLogId, noiseQuery, filters)
      .then((r) => {
        if (cancelled) return;
        setCached(eventLogId, key, r);
        setTree(r);
      })
      .catch((err) => {
        if (!cancelled) setTreeError(describeApiError(err, 'Failed to mine the process model').message);
      })
      .finally(() => {
        if (!cancelled) setTreeLoading(false);
      });
    return () => {
      cancelled = true;
    };
    // fKey stands in for filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId, noiseQuery, fKey]);

  // The BPMN file (for export and the standard drawing) comes from its own
  // endpoint, fetched once it is needed.
  const needXml = drawing === 'standard';
  const loadXml = async (): Promise<string | null> => {
    const key = fKey ? `bpmn_export::${fKey}` : 'bpmn_export';
    const cached = getCached<{ bpmn_xml: string }>(eventLogId, key);
    if (cached) return cached.bpmn_xml;
    const data = await mining.exportBpmn(eventLogId, filters);
    setCached(eventLogId, key, data);
    return data.bpmn_xml;
  };
  useEffect(() => {
    if (!needXml || xml) return;
    let cancelled = false;
    setXmlError(null);
    loadXml()
      .then((x) => !cancelled && setXml(x))
      .catch((err) => !cancelled && setXmlError(describeApiError(err, 'Failed to load the BPMN file').message));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [needXml, eventLogId, fKey]);
  useEffect(() => setXml(null), [eventLogId, fKey]);

  const model = useMemo(() => (tree ? simplify(tree.tree) : null), [tree]);
  const labels = useMemo(() => (tree ? [...new Set(treeLabels(tree.tree))] : []), [tree]);
  const large = labels.length > STAGE_THRESHOLD;

  const run = async (what: string, fn: () => Promise<void>) => {
    setBusy(what);
    setActionError(null);
    try {
      await fn();
    } catch (err) {
      setActionError(describeApiError(err, `Couldn't ${what}`).message);
    } finally {
      setBusy(null);
    }
  };
  const exportBpmn = () =>
    run('export the BPMN file', async () => {
      const x = xml ?? (await loadXml());
      if (x) download(x, 'process-model.bpmn', 'application/xml');
    });
  const exportPnml = () =>
    run('export the PNML file', async () => {
      const r = await mining.exportPnml(eventLogId, noiseQuery, filters);
      download(r.pnml, 'process-model.pnml', 'application/xml');
    });
  // The reference model is the one on screen: the PNML of the same tree, at
  // the same noise filter.
  const useAsReference = () =>
    run('store the model as the reference', async () => {
      const r = await mining.exportPnml(eventLogId, noiseQuery, filters);
      await mining.uploadReferenceModel(eventLogId, new File([r.pnml], 'discovered-model.pnml', { type: 'application/xml' }));
      navigate(`/conformance/${eventLogId}`);
    });

  // Downloads and "Use as reference model" sit in the log header, as in the
  // design, so the card toolbar keeps to one row.
  useViewHeader(
    slots,
    {
      exports: [
        {
          icon: FileDown,
          label: 'BPMN file',
          detail: 'Keeps all behaviour, no noise filter. Opens in any BPMN editor.',
          run: exportBpmn,
          disabled: !!busy,
        },
        { icon: FileDown, label: 'PNML file', detail: 'Petri net of the model on screen', run: exportPnml, disabled: !!busy },
      ],
      actions: (
        <Button
          onClick={useAsReference}
          lockReason={writeLock}
          disabled={!!busy}
          title="Check every case against the model on screen"
        >
          {busy === 'store the model as the reference' ? 'Saving…' : 'Use as reference model'}
        </Button>
      ),
    },
    [busy, xml, noiseQuery, fKey, eventLogId, writeLock],
  );

  const toolbar = (
    <InSlot slots={slots} name="toolbar">
      <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
        Mined with
        <ChipSelect
          label="Mining algorithm"
          value="inductive"
          onChange={() => undefined}
          options={[{ value: 'inductive', label: 'Inductive miner' }]}
        />
      </label>
      <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
        Noise filter
        <input
          type="range"
          min={0}
          max={50}
          step={5}
          value={Math.round(noise * 100)}
          onChange={(e) => setNoise(Number(e.target.value) / 100)}
          aria-label="Noise filter"
          aria-valuetext={`${Math.round(noise * 100)}%`}
          className="w-16 cursor-pointer"
          style={{ accentColor: 'rgb(var(--c-ink))' }}
        />
        <span className="w-8 font-mono text-[12px] text-fg-muted">{Math.round(noise * 100)}%</span>
      </label>
      {/* One toggle instead of a Clean/Standard pair keeps the toolbar to a
          single row. Off is the clean drawing from the process tree. */}
      <Button
        size="sm"
        aria-pressed={drawing === 'standard'}
        onClick={() => setDrawing(drawing === 'standard' ? 'clean' : 'standard')}
        title="Strict BPMN drawing with every gateway (bpmn-js). Turn off for the clean layout."
        aria-label="Strict BPMN drawing"
        className={clsx('px-2.5', drawing === 'standard' && 'bg-tint')}
      >
        Strict
      </Button>
      <LockNote reason={writeLock} />
    </InSlot>
  );

  const legend = (
    <InSlot slots={slots} name="aside">
      <aside aria-label="How to read it" className="flex flex-col gap-3 rounded-xl border border-line bg-surface-2 p-[18px]">
        <h3 className="text-[15px] font-semibold text-fg">How to read it</h3>
        <div className="flex items-center gap-2.5 text-[13px] text-fg">
          <span aria-hidden className="h-[22px] w-[22px] rounded-full border-2 border-fg" />
          Start
          <span aria-hidden className="ml-1 h-4 w-4 rounded-full border-4 border-fg" />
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
          <span aria-hidden className="w-[22px] text-center text-[15px] text-info">
            ↻
          </span>
          Step can repeat
        </div>
        <div className="flex items-center gap-2.5 text-[13px] text-fg">
          <span aria-hidden className="w-[22px] border-t-[1.6px] border-dashed border-fg-faint" />
          Optional path
        </div>
        <p className="mt-1.5 border-t border-line-divider pt-3 text-[13px] leading-normal text-fg-secondary">
          Raise the noise filter to drop rare behaviour and get a simpler model. Exported files open in any BPMN editor.
          {tree?.sampled_cases
            ? ` This log is large, so the model is mined from a random sample of ${tree.sampled_cases.toLocaleString()} of ${plural(tree.total_cases, 'case')}.`
            : ''}
        </p>
      </aside>
    </InSlot>
  );

  const errorBox = (msg: string, extra?: React.ReactNode) => (
    <div className="flex min-h-[320px] flex-col items-center justify-center gap-3 p-6 text-center">
      <span className="flex items-center gap-2 text-[13px] text-danger">
        <AlertCircle size={16} aria-hidden />
        {msg}
      </span>
      {extra}
    </div>
  );

  let body: React.ReactNode;
  if (drawing === 'standard') {
    body = xmlError ? errorBox(xmlError) : xml ? <StandardDrawing xml={xml} /> : <Centered text="Loading the BPMN file…" />;
  } else if (treeLoading && !tree) {
    body = <Centered text="Mining the process model…" />;
  } else if (treeError && !tree) {
    body = errorBox(
      treeError,
      <Button size="sm" onClick={() => setDrawing('standard')}>
        Show the standard drawing
      </Button>,
    );
  } else if (model && tree && large) {
    body = <StageView eventLogId={eventLogId} filters={filters} tree={tree.tree} labels={labels} slots={slots} />;
  } else if (model) {
    const diagram = layoutDiagram(model);
    body = (
      <>
        <div className="relative flex min-h-[380px] flex-1 flex-col bg-surface-1" style={DOT_GRID_STYLE}>
          <FitWidth width={diagram.w} height={diagram.h}>
            <TreeDiagram diagram={diagram} />
          </FitWidth>
          {treeLoading && <span className="absolute right-3 top-3 text-[12px] text-fg-muted">Updating…</span>}
        </div>
        <div className="flex flex-wrap items-center gap-x-[18px] gap-y-2 border-t border-line-divider px-3.5 py-2.5 text-[12px] text-fg-secondary">
          <span>
            {plural(labels.length, 'activity', 'activities')}
            {diagram.skippable ? '. Some cases do none of these steps.' : '.'}
          </span>
          <span className="ml-auto text-fg-muted">Scroll to see the whole model →</span>
        </div>
      </>
    );
  }

  return (
    <>
      {toolbar}
      {actionError && (
        <p role="alert" className="flex items-center gap-2 border-b border-line-divider px-3.5 py-2 text-[13px] text-danger">
          <AlertCircle size={14} aria-hidden />
          {actionError}
        </p>
      )}
      {body}
      {legend}
    </>
  );
};

function Centered({ text }: { text: string }) {
  return (
    <div className="flex min-h-[380px] flex-1 items-center justify-center">
      <LoadingSpinner size="md" text={text} />
    </div>
  );
}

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

/* ── Standard drawing (bpmn-js) ─────────────────────────────────────────── */

function StandardDrawing({ xml }: { xml: string }) {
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
        await viewer.importXML(horizontal ? toHorizontal(xml) : xml);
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
  const iconBtn = 'flex h-[30px] w-[30px] items-center justify-center rounded-[7px] text-fg-secondary transition-colors hover:bg-tint hover:text-fg';

  return (
    // bpmn-js draws black strokes, so the stage stays a light sheet of paper
    // in both themes.
    <div className="relative min-h-[240px] flex-1 bg-white" style={DOT_GRID_STYLE}>
      <div ref={containerRef} className="bpmn-stage absolute inset-0" />
      <div className="absolute bottom-3 right-3 z-10 flex items-center gap-0.5 rounded-lg border border-line bg-surface-2 p-0.5 shadow-sm">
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
      </div>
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
      <style>{`
        .bpmn-stage .bjs-powered-by { display: none !important; }
        .bpmn-stage .bjs-container { background: transparent; }
      `}</style>
    </div>
  );
}

/* ── Stage view for large models ───────────────────────────────────────── */

function StageView({
  eventLogId,
  filters,
  tree,
  labels,
  slots,
}: {
  eventLogId: string;
  filters?: ProcessFilter;
  tree: PTNode;
  labels: string[];
  slots?: ViewSlots;
}) {
  // The directly-follows graph gives the typical order of the steps. The
  // process view has usually fetched it already, so this is a cache hit.
  const { discovery, loading } = useProcessMap(eventLogId, 'dfg', filters);
  const stages = useMemo(
    () => (discovery ? buildStages(labels, discovery.nodes, discovery.edges) : []),
    [discovery, labels],
  );
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [q, setQ] = useState('');

  useEffect(() => {
    if (stages.length && Object.keys(open).length === 0) setOpen({ [stages[Math.min(1, stages.length - 1)].id]: true });
    // Only on a new set of stages.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stages]);

  if (loading || !discovery) return <Centered text="Grouping steps into stages…" />;

  const query = q.trim().toLowerCase();
  const isHit = (name: string) => !!query && name.toLowerCase().includes(query);
  const view = stages.map((s, i) => {
    const hits = query ? s.tasks.filter((t) => isHit(t.name)).length : 0;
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
    clsx('h-[30px] rounded-[7px] px-3 text-[13px]', on ? 'bg-surface-2 font-medium text-fg shadow-card' : 'text-fg-secondary hover:text-fg');

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2.5 border-b border-line-divider px-3 py-2">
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
        <div role="group" aria-label="Detail" className="ml-auto inline-flex gap-0.5 rounded-[9px] bg-tint p-[3px]">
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
            All {plural(labels.length, 'step')}
          </button>
        </div>
      </div>

      <div className="relative min-h-[460px] flex-1 overflow-x-auto overflow-y-hidden bg-surface-1" style={DOT_GRID_STYLE}>
        <div className="flex min-h-full w-max items-center px-7 py-10">
          <span aria-label="Start" role="img" className="h-[30px] w-[30px] shrink-0 rounded-full border-2 border-fg bg-surface-2" />
          {view.map((v) => (
            <React.Fragment key={v.stage.id}>
              <span aria-hidden className="h-0.5 w-7 shrink-0 bg-fg-faint/70" />
              <StageBox {...v} tree={tree} isHit={isHit} onToggle={() => toggle(v.stage.id, v.isOpen)} />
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

      <InSlot slots={slots} name="aside">
        <nav aria-label="Model outline" className="flex max-h-[520px] flex-col gap-0.5 overflow-y-auto rounded-xl border border-line bg-surface-2 px-2 py-3">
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
                  {stage.tasks.map((t) => (
                    <span
                      key={t.name}
                      className={clsx(
                        'rounded-[5px] px-1.5 py-1 text-[12.5px]',
                        isHit(t.name) ? 'bg-accent-soft font-medium text-accent-strong' : query ? 'text-fg-ghost' : 'text-fg-secondary',
                      )}
                    >
                      {t.name}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </nav>
      </InSlot>
    </>
  );
}

function StageBox({
  stage,
  colour,
  hits,
  isOpen,
  dim,
  tree,
  isHit,
  onToggle,
}: {
  stage: Stage;
  colour: string;
  hits: number;
  isOpen: boolean;
  dim: boolean;
  tree: PTNode;
  isHit: (name: string) => boolean;
  onToggle: () => void;
}) {
  const count = stage.tasks.length;
  const stepsLabel = hits ? `${hits} of ${count} match` : `${plural(count, 'step')}`;
  const dot = <span aria-hidden className="h-[9px] w-[9px] shrink-0 rounded-sm" style={{ background: colour }} />;
  // The stage's own flow: the model with every other activity made silent.
  const diagram = useMemo(
    () => (isOpen ? layoutFragment(simplify(projectTree(tree, new Set(stage.tasks.map((t) => t.name))))) : null),
    [isOpen, tree, stage],
  );

  if (!isOpen || !diagram) {
    return (
      <button
        type="button"
        aria-expanded={false}
        aria-label={`Open stage ${stage.name}, ${plural(count, 'step')}`}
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

  return (
    <div className="flex shrink-0 flex-col gap-2.5 rounded-[14px] border-[1.5px] bg-surface-2 px-3.5 py-3 shadow-md" style={{ borderColor: colour }}>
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
      <TreeDiagram diagram={diagram} hit={isHit} dimOthers={hits > 0} />
      <span className="text-[11.5px] text-fg-muted">The stage's own flow, with the other stages' steps left out.</span>
    </div>
  );
}

export default BPMNViewer;

/** Below this the task names get too small to read. */
const READABLE = 0.7;

/**
 * A fixed-size drawing, scaled down to the width it has when the text stays
 * readable. A wider one scrolls, with a button to see it whole.
 */
function FitWidth({ width, height, children }: { width: number; height: number; children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  const [whole, setWhole] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver((entries) => setRoom(entries[0]?.contentRect.width ?? 0));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const fit = room > 0 ? Math.min(1, room / width) : 1;
  const wide = fit < READABLE;
  const scale = wide && !whole ? 0.9 : fit;
  return (
    <div ref={ref} className="flex min-h-0 flex-1 flex-col">
      {wide && (
        <div className="absolute left-3 top-3 z-10">
          <Button size="sm" onClick={() => setWhole((w) => !w)}>
            {whole ? 'Readable size' : 'Fit to width'}
          </Button>
        </div>
      )}
      <div className="flex min-h-0 flex-1 overflow-auto">
        <div className="m-auto shrink-0 overflow-hidden" style={{ width: width * scale, height: height * scale }}>
          <div style={{ width, height, transform: `scale(${scale})`, transformOrigin: '0 0' }}>{children}</div>
        </div>
      </div>
    </div>
  );
}
