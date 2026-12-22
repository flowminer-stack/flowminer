import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Navigate, useParams, useSearchParams, Link } from 'react-router-dom';
import cytoscape, { Core, EventObject } from 'cytoscape';
import dagre from 'cytoscape-dagre';
import { ArrowLeftRight, GitCompareArrows, Maximize2 } from 'lucide-react';
import clsx from 'clsx';
import CyMinimap from '@/components/common/CyMinimap';
import ErrorState from '@/components/common/ErrorState';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Button, Card, CardHeader, EmptyState, SegmentedControl, Select, Table, num } from '@/components/ui';
import { useResolvedColors } from '@/components/viz/echartsViz';
import { projects as projectsApi } from '@/api/projects';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import { logComparison } from '@/api/logComparison';
import { FLUID_CY_OPTS, MIN_ZOOMED_FONT_SIZE } from '@/utils/cyFluid';
import { formatDate, formatDuration, formatNumber } from '@/utils/format';
import type { EventLog } from '@/types';
import type {
  ChangeStatus,
  ComparedActivity,
  ComparedPath,
  LogComparisonResponse,
  LogKpis,
} from '@/types/logComparison';

try { cytoscape.use(dagre); } catch { /* already registered */ }

/* ── Compare two logs (U-015) ─────────────────────────────────────────────
 *
 * Two event logs side by side: their KPIs, their variants and one map with
 * every path of either log, coloured by how the share of cases taking it
 * changed from log A to log B. A second mode colours paths by the change in
 * the average time between the two steps. Shares, not counts, because two
 * logs rarely hold the same number of cases.
 */

// Theme tokens. The map canvas can't read CSS variables, so DiffMap
// resolves these through useResolvedColors.
const STATUS_COLOR: Record<ChangeStatus, string> = {
  added: 'rgb(var(--c-success))',
  removed: 'rgb(var(--c-accent))',
  increased: 'rgb(var(--c-info))',
  decreased: 'rgb(var(--c-warning))',
  unchanged: 'rgb(var(--c-fgf))',
};

const STATUS_LABEL: Record<ChangeStatus, string> = {
  added: 'Only in log B',
  removed: 'Only in log A',
  increased: 'More cases in B',
  decreased: 'Fewer cases in B',
  unchanged: 'About the same',
};

// Average time between two steps counts as changed when it moves by this
// share of log A's time.
const TIME_CHANGE = 0.1;

type ColourMode = 'share' | 'time';
type TimeClass = 'slower' | 'faster' | 'same' | 'one-log';

const TIME_COLOR: Record<TimeClass, string> = {
  slower: 'rgb(var(--c-accent))',
  faster: 'rgb(var(--c-success))',
  same: 'rgb(var(--c-fgf))',
  'one-log': 'rgb(var(--c-fgf))',
};

const STATUS_KEYS = Object.keys(STATUS_COLOR) as ChangeStatus[];
const TIME_KEYS = Object.keys(TIME_COLOR) as TimeClass[];

const TIME_LABEL: Record<TimeClass, string> = {
  slower: `Slower in B (${TIME_CHANGE * 100}% or more)`,
  faster: `Faster in B (${TIME_CHANGE * 100}% or more)`,
  same: 'About the same',
  'one-log': 'Only in one log',
};

function timeClass(e: ComparedPath): TimeClass {
  if (e.avg_seconds_a == null || e.avg_seconds_b == null) return 'one-log';
  const a = e.avg_seconds_a;
  const b = e.avg_seconds_b;
  if (a === 0) return b === 0 ? 'same' : 'slower';
  const change = (b - a) / a;
  if (change >= TIME_CHANGE) return 'slower';
  if (change <= -TIME_CHANGE) return 'faster';
  return 'same';
}

function pct(share: number): string {
  const v = share * 100;
  return `${Number.isInteger(Math.round(v * 10) / 10) ? Math.round(v) : v.toFixed(1)}%`;
}

function points(diff: number): string {
  const v = Math.round(diff * 1000) / 10;
  return `${v > 0 ? '+' : ''}${v} pts`;
}

function dur(seconds: number | null): string {
  return seconds == null ? 'none' : formatDuration(seconds);
}

function signedDuration(seconds: number): string {
  if (seconds === 0) return '0s';
  return `${seconds > 0 ? '+' : '−'}${formatDuration(Math.abs(seconds))}`;
}

function relChange(a: number, b: number): string {
  if (a === 0) return b === 0 ? '0%' : 'new';
  const v = Math.round(((b - a) / a) * 1000) / 10;
  return `${v > 0 ? '+' : ''}${v}%`;
}

// ─── Log picker ──────────────────────────────────────────────────────────────

interface LogOption {
  id: string;
  name: string;
  projectId: string;
  projectName: string;
}

function useComparableLogs(): { options: LogOption[]; loading: boolean; error: string | null } {
  const [options, setOptions] = useState<LogOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const projects = await projectsApi.list();
        const lists = await Promise.allSettled(projects.map((p) => eventLogsApi.list(p.id)));
        const out: LogOption[] = [];
        lists.forEach((res, i) => {
          if (res.status !== 'fulfilled') return;
          res.value
            .filter((l: EventLog) => l.log_type !== 'ocel' && !!l.case_id_column && l.status === 'ready')
            .forEach((l: EventLog) => out.push({ id: l.id, name: l.name, projectId: projects[i].id, projectName: projects[i].name }));
        });
        if (!cancelled) setOptions(out);
      } catch {
        if (!cancelled) setError('Could not load your event logs.');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return { options, loading, error };
}

function LogSelect({
  value,
  onChange,
  options,
  placeholder,
}: {
  value: string;
  onChange: (id: string) => void;
  options: LogOption[];
  placeholder: string;
}) {
  const groups = useMemo(() => {
    const m = new Map<string, LogOption[]>();
    for (const o of options) m.set(o.projectName, [...(m.get(o.projectName) ?? []), o]);
    return [...m.entries()];
  }, [options]);
  return (
    <Select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      aria-label={placeholder}
      controlClassName="font-mono"
    >
      <option value="">{placeholder}</option>
      {groups.map(([project, logs]) => (
        <optgroup key={project} label={project}>
          {logs.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
            </option>
          ))}
        </optgroup>
      ))}
    </Select>
  );
}

// ─── KPI table ───────────────────────────────────────────────────────────────

function KpiTable({ a, b }: { a: LogKpis; b: LogKpis }) {
  const rows: { label: string; a: string; b: string; change: string }[] = [
    { label: 'Cases', a: formatNumber(a.cases), b: formatNumber(b.cases), change: relChange(a.cases, b.cases) },
    { label: 'Events', a: formatNumber(a.events), b: formatNumber(b.events), change: relChange(a.events, b.events) },
    {
      label: 'Activities',
      a: formatNumber(a.activities),
      b: formatNumber(b.activities),
      change: `${b.activities - a.activities >= 0 ? '+' : ''}${b.activities - a.activities}`,
    },
    {
      label: 'Variants',
      a: formatNumber(a.variants),
      b: formatNumber(b.variants),
      change: relChange(a.variants, b.variants),
    },
    {
      label: 'Average case duration',
      a: formatDuration(a.avg_case_duration_seconds),
      b: formatDuration(b.avg_case_duration_seconds),
      change: `${signedDuration(b.avg_case_duration_seconds - a.avg_case_duration_seconds)} (${relChange(
        a.avg_case_duration_seconds,
        b.avg_case_duration_seconds,
      )})`,
    },
    {
      label: 'Median case duration',
      a: formatDuration(a.median_case_duration_seconds),
      b: formatDuration(b.median_case_duration_seconds),
      change: `${signedDuration(b.median_case_duration_seconds - a.median_case_duration_seconds)} (${relChange(
        a.median_case_duration_seconds,
        b.median_case_duration_seconds,
      )})`,
    },
    {
      label: 'Events per case',
      a: a.avg_events_per_case.toFixed(2),
      b: b.avg_events_per_case.toFixed(2),
      change: relChange(a.avg_events_per_case, b.avg_events_per_case),
    },
    {
      label: 'Time span',
      a: a.start && a.end ? `${formatDate(a.start)} to ${formatDate(a.end)}` : 'none',
      b: b.start && b.end ? `${formatDate(b.start)} to ${formatDate(b.end)}` : 'none',
      change: '',
    },
  ];
  return (
    <Table minWidth={600}>
      <thead>
        <tr>
          <th scope="col">Measure</th>
          <th scope="col" className="!text-right">
            Log A
          </th>
          <th scope="col" className="!text-right">
            Log B
          </th>
          <th scope="col" className="!text-right">
            B against A
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.label}>
            <th scope="row">{r.label}</th>
            <td className={clsx(num, 'text-fg-secondary')}>{r.a}</td>
            <td className={clsx(num, 'text-fg-secondary')}>{r.b}</td>
            <td className={num}>{r.change}</td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

// ─── Diff map ────────────────────────────────────────────────────────────────

type Selection = { kind: 'edge'; edge: ComparedPath } | { kind: 'node'; node: ComparedActivity } | null;

interface MapPalette {
  nodeBg: string;
  nodeBorder: string;
  nodeText: string;
  edgeText: string;
  selected: string;
}

function mapStyles({ nodeBg, nodeBorder, nodeText, edgeText, selected }: MapPalette): any[] {
  return [
    {
      selector: 'node',
      style: {
        label: 'data(label)',
        'text-wrap': 'wrap',
        'text-max-width': '130px',
        'font-size': '10px',
        'font-family': 'Geist, system-ui, sans-serif',
        'font-weight': 500,
        'background-color': nodeBg,
        'border-width': 'data(borderWidth)',
        'border-color': 'data(borderColor)',
        'border-style': 'data(borderStyle)',
        shape: 'roundrectangle',
        width: 'label',
        height: 'label',
        padding: '10px',
        'text-valign': 'center',
        'text-halign': 'center',
        color: nodeText,
        'min-zoomed-font-size': MIN_ZOOMED_FONT_SIZE,
      },
    },
    { selector: 'node.plain', style: { 'border-color': nodeBorder } },
    { selector: 'node:selected', style: { 'border-color': selected, 'border-width': 2.5 } },
    {
      selector: 'edge',
      style: {
        'curve-style': 'bezier',
        width: 'data(width)',
        'line-color': 'data(color)',
        'target-arrow-color': 'data(color)',
        'target-arrow-shape': 'triangle',
        'arrow-scale': 0.9,
        'line-style': 'data(lineStyle)',
        label: 'data(label)',
        'font-size': '9px',
        'font-family': 'Geist Mono, ui-monospace, monospace',
        color: edgeText,
        'text-background-color': nodeBg,
        'text-background-opacity': 0.85,
        'text-background-padding': '2px',
        'text-rotation': 'autorotate',
        'min-zoomed-font-size': MIN_ZOOMED_FONT_SIZE,
        opacity: 0.9,
      },
    },
    { selector: 'edge:selected', style: { width: 'data(hwidth)', opacity: 1 } },
    { selector: '.dimmed', style: { opacity: 0.12 } },
  ];
}

function DiffMap({
  result,
  mode,
  onSelect,
}: {
  result: LogComparisonResponse;
  mode: ColourMode;
  onSelect: (s: Selection) => void;
}) {
  const resolved = useResolvedColors([
    'rgb(var(--c-s2))',
    'rgb(var(--c-lines))',
    'rgb(var(--c-fg))',
    'rgb(var(--c-fgm))',
    'rgb(var(--c-info))',
    ...STATUS_KEYS.map((k) => STATUS_COLOR[k]),
    ...TIME_KEYS.map((k) => TIME_COLOR[k]),
  ]);
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const [cyEpoch, setCyEpoch] = useState(0);

  useEffect(() => {
    if (!containerRef.current) return;
    const [nodeBg, nodeBorder, nodeText, edgeText, selected, ...rest] = resolved;
    const statusColor = Object.fromEntries(STATUS_KEYS.map((k, i) => [k, rest[i]])) as Record<ChangeStatus, string>;
    const timeColor = Object.fromEntries(TIME_KEYS.map((k, i) => [k, rest[STATUS_KEYS.length + i]])) as Record<
      TimeClass,
      string
    >;
    const nodeIds = new Map(result.nodes.map((n, i) => [n.label, `n${i}`]));
    const elements = [
      ...result.nodes.map((n, i) => {
        const changed = n.status === 'added' || n.status === 'removed';
        return {
          data: {
            id: `n${i}`,
            label: n.label,
            borderWidth: changed ? 2 : 1,
            borderColor: statusColor[n.status],
            borderStyle: n.status === 'removed' ? 'dashed' : 'solid',
            index: i,
          },
          classes: changed ? '' : 'plain',
        };
      }),
      ...result.edges
        .map((e, index) => ({ e, index }))
        .filter(({ e }) => nodeIds.has(e.source) && nodeIds.has(e.target))
        .map(({ e, index }) => {
          const share = Math.max(e.case_share_a, e.case_share_b);
          const width = 1 + share * 6;
          const tc = timeClass(e);
          const color = mode === 'share' ? statusColor[e.status] : timeColor[tc];
          const dashed = mode === 'share' ? e.status === 'removed' : tc === 'one-log';
          const label =
            mode === 'share'
              ? `${pct(e.case_share_a)} → ${pct(e.case_share_b)}`
              : `${dur(e.avg_seconds_a)} → ${dur(e.avg_seconds_b)}`;
          return {
            data: {
              id: `e${index}`,
              source: nodeIds.get(e.source),
              target: nodeIds.get(e.target),
              width,
              hwidth: width + 2,
              color,
              lineStyle: dashed ? 'dashed' : 'solid',
              label,
              index,
            },
          };
        }),
    ];

    const prevView = cyRef.current ? { zoom: cyRef.current.zoom(), pan: { ...cyRef.current.pan() } } : null;
    if (cyRef.current) {
      cyRef.current.destroy();
      cyRef.current = null;
    }
    const cy = cytoscape({
      container: containerRef.current,
      elements: elements as any,
      style: mapStyles({ nodeBg, nodeBorder, nodeText, edgeText, selected }),
      layout: {
        name: 'dagre',
        rankDir: 'LR',
        nodeSep: 40,
        rankSep: 110,
        edgeSep: 20,
        fit: !prevView,
        padding: 40,
        animate: false,
      } as any,
      ...FLUID_CY_OPTS,
      boxSelectionEnabled: false,
    });
    if (prevView) cy.viewport({ zoom: prevView.zoom, pan: prevView.pan });
    else if (cy.zoom() < 0.5) {
      cy.zoom(0.5);
      cy.center();
    }
    cyRef.current = cy;
    setCyEpoch((x) => x + 1);

    cy.on('tap', 'edge', (evt: EventObject) => {
      const edge = result.edges[evt.target.data('index') as number];
      cy.batch(() => {
        cy.elements().addClass('dimmed');
        evt.target.removeClass('dimmed');
        evt.target.connectedNodes().removeClass('dimmed');
      });
      onSelect({ kind: 'edge', edge });
    });
    cy.on('tap', 'node', (evt: EventObject) => {
      const node = result.nodes[evt.target.data('index') as number];
      const edges = evt.target.connectedEdges();
      cy.batch(() => {
        cy.elements().addClass('dimmed');
        edges.add(evt.target).add(edges.connectedNodes()).removeClass('dimmed');
      });
      onSelect({ kind: 'node', node });
    });
    cy.on('tap', (evt: EventObject) => {
      if (evt.target === cy) {
        cy.elements().removeClass('dimmed');
        onSelect(null);
      }
    });

    return () => {
      cy.destroy();
      cyRef.current = null;
    };
  }, [result, mode, resolved, onSelect]);

  const fit = useCallback(() => {
    const cy = cyRef.current;
    if (cy) cy.animate({ fit: { eles: cy.elements(), padding: 40 } } as any, { duration: 300 });
  }, []);

  return (
    <div className="relative h-[460px] w-full overflow-hidden rounded-xl border border-line bg-surface-1 sm:h-[560px]">
      <div ref={containerRef} className="h-full w-full" style={{ touchAction: 'none' }} />
      <CyMinimap cyRef={cyRef} cyEpoch={cyEpoch} corner="top-right" />
      <Button
        iconOnly
        size="sm"
        aria-label="Fit to screen"
        title="Fit to screen"
        onClick={fit}
        icon={<Maximize2 size={14} />}
        className="absolute bottom-3 right-3 z-10"
      />
    </div>
  );
}

function SelectionPanel({ selection }: { selection: Selection }) {
  if (!selection) {
    return (
      <p className="m-0 text-[13px] text-fg-muted">
        Click a path or an activity on the map to see its numbers in both logs.
      </p>
    );
  }
  const rows: [string, string, string][] =
    selection.kind === 'edge'
      ? [
          [
            'Cases taking it',
            `${formatNumber(selection.edge.cases_a)} (${pct(selection.edge.case_share_a)})`,
            `${formatNumber(selection.edge.cases_b)} (${pct(selection.edge.case_share_b)})`,
          ],
          ['Times taken', formatNumber(selection.edge.frequency_a), formatNumber(selection.edge.frequency_b)],
          ['Average time between steps', dur(selection.edge.avg_seconds_a), dur(selection.edge.avg_seconds_b)],
        ]
      : [
          [
            'Cases with it',
            `${formatNumber(selection.node.cases_a)} (${pct(selection.node.case_share_a)})`,
            `${formatNumber(selection.node.cases_b)} (${pct(selection.node.case_share_b)})`,
          ],
          ['Events', formatNumber(selection.node.frequency_a), formatNumber(selection.node.frequency_b)],
        ];
  const status = selection.kind === 'edge' ? selection.edge.status : selection.node.status;
  return (
    <div>
      <p className="m-0 text-[14px] font-semibold text-fg">
        {selection.kind === 'edge' ? `${selection.edge.source} → ${selection.edge.target}` : selection.node.label}
      </p>
      <p className="m-0 mt-0.5 text-[12px] font-medium" style={{ color: STATUS_COLOR[status] }}>
        {STATUS_LABEL[status]}
        {selection.kind === 'edge' && selection.edge.status !== 'added' && selection.edge.status !== 'removed'
          ? ` (${points(selection.edge.share_diff)} of cases)`
          : ''}
      </p>
      <Table className="mt-3" pinFirst={false}>
        <thead>
          <tr>
            <th scope="col">Measure</th>
            <th scope="col" className="!text-right">Log A</th>
            <th scope="col" className="!text-right">Log B</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, a, b]) => (
            <tr key={label}>
              <th scope="row" className="text-fg-muted">{label}</th>
              <td className={num}>{a}</td>
              <td className={num}>{b}</td>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function Swatch({ color, dashed }: { color: string; dashed?: boolean }) {
  return (
    <span
      className="inline-block h-0 w-5"
      style={{ borderTop: `2px ${dashed ? 'dashed' : 'solid'} ${color}` }}
    />
  );
}

// ─── Page ────────────────────────────────────────────────────────────────────

/** Where the two logs are compared. The project is kept in the path when it is known. */
export function compareLogsUrl(projectId: string | undefined, a?: string, b?: string): string {
  const q = new URLSearchParams({ mode: 'logs' });
  if (a) q.set('a', a);
  if (b) q.set('b', b);
  return `${projectId ? `/compare/${projectId}` : '/compare'}?${q.toString()}`;
}

/** Old /compare-logs URLs land on the merged page. */
export default function LogComparisonPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const [searchParams] = useSearchParams();
  return <Navigate to={compareLogsUrl(undefined, eventLogId, searchParams.get('b') ?? undefined)} replace />;
}

interface LogComparisonViewProps {
  /** Log A, the baseline. Empty until one is picked. */
  logA: string;
  /** Log B, compared with A. Empty until one is picked. */
  logB: string;
  /** The project the page sits in, if any. It leads the pickers. */
  projectId?: string;
  /** Called with the new pair whenever a picker or the swap button changes it. */
  onChange: (a: string, b: string) => void;
}

/**
 * Two logs in detail, without a page frame. ComparePage supplies the header,
 * the project tabs and the mode switch around it.
 */
export function LogComparisonView({ logA: eventLogId, logB, projectId, onChange }: LogComparisonViewProps) {
  const { options: allOptions, loading: logsLoading, error: logsError } = useComparableLogs();
  // With a project and no log chosen yet, offer that project's logs. Once A is
  // set, any log can be B, in this project or another.
  const scoped = !!projectId && !eventLogId;
  const options = useMemo(() => {
    const own = allOptions.filter((o) => o.projectId === projectId);
    const rest = allOptions.filter((o) => o.projectId !== projectId);
    return scoped ? own : [...own, ...rest];
  }, [allOptions, projectId, scoped]);

  const [result, setResult] = useState<LogComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<ColourMode>('share');
  const [selection, setSelection] = useState<Selection>(null);

  const setLogB = (id: string) => onChange(eventLogId, id);
  const setLogA = (id: string) => {
    if (id) onChange(id, logB);
  };
  const swap = () => {
    if (!eventLogId || !logB) return;
    onChange(logB, eventLogId);
  };

  useEffect(() => {
    setResult(null);
    setSelection(null);
    if (!eventLogId || !logB) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    logComparison
      .compare(eventLogId, logB)
      .then((r) => {
        if (!cancelled) setResult(r);
      })
      .catch((e) => {
        const detail = e?.response?.data?.detail;
        if (!cancelled) setError(typeof detail === 'string' ? detail : 'The comparison could not be run.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, logB]);

  const counts = useMemo(() => {
    const c: Record<ChangeStatus, number> = { added: 0, removed: 0, increased: 0, decreased: 0, unchanged: 0 };
    for (const e of result?.edges ?? []) c[e.status] += 1;
    return c;
  }, [result]);

  const onSelect = useCallback((s: Selection) => setSelection(s), []);

  return (
    <>
      <Card aria-labelledby="lc-pick-h">
        <CardHeader
          id="lc-pick-h"
          title="Logs"
          subtitle={
            scoped
              ? "This project's logs. Once log A is set, log B can come from any project. Whole logs are compared, so filter chips don't apply."
              : "Any two logs you can open, in this project or another. Whole logs are compared, so filter chips don't apply."
          }
        />
        <div className="flex flex-wrap items-end gap-3 px-5 py-4">
          <label className="flex min-w-[220px] flex-1 flex-col gap-1.5">
            <span className="text-[12px] text-fg-muted">Log A, the baseline</span>
            <LogSelect value={eventLogId ?? ''} onChange={setLogA} options={options} placeholder="Choose a log" />
          </label>
          <Button onClick={swap} disabled={!logB} icon={<ArrowLeftRight size={14} />} title="Swap log A and log B">
            Swap
          </Button>
          <label className="flex min-w-[220px] flex-1 flex-col gap-1.5">
            <span className="text-[12px] text-fg-muted">Log B, compared with A</span>
            <LogSelect value={logB} onChange={setLogB} options={options} placeholder="Choose a log to compare" />
          </label>
        </div>
        {(logsLoading || logsError) && (
          <p className="m-0 border-t border-line-divider px-5 py-2.5 text-[12px] text-fg-muted">
            {logsLoading ? 'Loading your logs…' : logsError}
          </p>
        )}
      </Card>

      {loading && <LoadingSpinner size="md" text="Comparing the two logs…" />}

      {error && <ErrorState message={error} compact />}

      {!logB && !loading && (
        <EmptyState
          icon={GitCompareArrows}
          title="Choose a log to compare"
          description="Pick log B above. The numbers, map and variants of both logs show up here."
        />
      )}

      {result && !loading && (
        <>
          <Card aria-labelledby="lc-kpi-h">
            <CardHeader
              id="lc-kpi-h"
              title="Key numbers"
              subtitle={
                <>
                  A is{' '}
                  <Link to={`/process/${result.log_a.id}`} className="font-mono text-fg hover:underline">
                    {result.log_a.name}
                  </Link>{' '}
                  in {result.log_a.project_name}. B is{' '}
                  <Link to={`/process/${result.log_b.id}`} className="font-mono text-fg hover:underline">
                    {result.log_b.name}
                  </Link>{' '}
                  in {result.log_b.project_name}.
                </>
              }
            />
            <KpiTable a={result.kpis_a} b={result.kpis_b} />
          </Card>

          <Card aria-labelledby="lc-map-h">
            <CardHeader
              id="lc-map-h"
              title="Map of both logs"
              subtitle={
                mode === 'share'
                  ? `Each path shows the share of cases taking it in A, then in B. It counts as more or fewer when that share moves by ${Math.round(
                      result.share_change_threshold * 100,
                    )} points or more. Thicker paths carry more cases.`
                  : 'Each path shows the average time between the two steps in A, then in B.'
              }
              action={
                <SegmentedControl
                  label="Colour paths by"
                  variant="muted"
                  size="sm"
                  value={mode}
                  onChange={setMode}
                  options={[
                    { value: 'share', label: 'Share of cases' },
                    { value: 'time', label: 'Time between steps' },
                  ]}
                />
              }
            />
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 px-5 pt-3 text-[12px] text-fg-secondary">
              {mode === 'share'
                ? STATUS_KEYS.map((st) => (
                    <span key={st} className="flex items-center gap-1.5">
                      <Swatch color={STATUS_COLOR[st]} dashed={st === 'removed'} />
                      {STATUS_LABEL[st]} <span className="font-mono text-fg-muted">{counts[st]}</span>
                    </span>
                  ))
                : TIME_KEYS.map((t) => (
                    <span key={t} className="flex items-center gap-1.5">
                      <Swatch color={TIME_COLOR[t]} dashed={t === 'one-log'} />
                      {TIME_LABEL[t]}
                    </span>
                  ))}
            </div>
            <div className="flex flex-wrap gap-3.5 p-4">
              <div className="min-w-0 flex-[2_1_560px]">
                {result.edges.length > 0 ? (
                  <DiffMap result={result} mode={mode} onSelect={onSelect} />
                ) : (
                  <EmptyState
                    icon={GitCompareArrows}
                    title="No paths to draw"
                    description="Neither log has a case with two or more events."
                  />
                )}
              </div>
              <div className="min-w-[260px] flex-[1_1_260px] rounded-xl border border-line bg-surface-1 p-4">
                <SelectionPanel selection={selection} />
              </div>
            </div>
          </Card>

          <Card aria-labelledby="lc-var-h">
            <CardHeader
              id="lc-var-h"
              title="Variants"
              subtitle={
                <>
                  <span className="font-mono">{pct(result.shared_variant_share_a)}</span> of A&apos;s cases follow a
                  variant B also has, and <span className="font-mono">{pct(result.shared_variant_share_b)}</span> of
                  B&apos;s follow one A has. <span className="font-mono">{formatNumber(result.variants_only_in_a)}</span>{' '}
                  variants are only in A, <span className="font-mono">{formatNumber(result.variants_only_in_b)}</span>{' '}
                  only in B.
                  {result.variants_total > result.variants.length
                    ? ` The ${result.variants.length} most common of ${formatNumber(result.variants_total)} are listed.`
                    : ''}
                </>
              }
            />
            <Table minWidth={680}>
              <thead>
                <tr>
                  <th scope="col">Variant</th>
                  <th scope="col" className="!text-right">
                    Cases in A
                  </th>
                  <th scope="col" className="!text-right">
                    Cases in B
                  </th>
                  <th scope="col" className="!text-right">
                    Change in share
                  </th>
                </tr>
              </thead>
              <tbody>
                {result.variants.map((v) => {
                  const diff = v.share_b - v.share_a;
                  return (
                    <tr key={v.activities.join('\u0000')}>
                      <th scope="row" className="max-w-[460px]" title={v.activities.join(' → ')}>
                        <span className="line-clamp-2 text-[13px]">{v.activities.join(' → ')}</span>
                      </th>
                      <td className={clsx(num, 'text-fg-secondary')}>
                        {formatNumber(v.cases_a)} <span className="text-fg-muted">({pct(v.share_a)})</span>
                      </td>
                      <td className={clsx(num, 'text-fg-secondary')}>
                        {formatNumber(v.cases_b)} <span className="text-fg-muted">({pct(v.share_b)})</span>
                      </td>
                      <td
                        className={clsx(
                          num,
                          v.cases_a === 0
                            ? 'text-success'
                            : v.cases_b === 0
                              ? 'text-accent-strong'
                              : Math.abs(diff) < result.share_change_threshold
                                ? 'text-fg-muted'
                                : 'text-fg',
                        )}
                      >
                        {v.cases_a === 0 ? 'only in B' : v.cases_b === 0 ? 'only in A' : points(diff)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </Card>
        </>
      )}
    </>
  );
}
