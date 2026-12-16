import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import cytoscape, { Core, EventObject } from 'cytoscape';
import dagre from 'cytoscape-dagre';
import { ArrowLeftRight, GitCompareArrows, Maximize2 } from 'lucide-react';
import clsx from 'clsx';
import PageHeader from '@/components/common/PageHeader';
import CyMinimap from '@/components/common/CyMinimap';
import EmptyState from '@/components/common/EmptyState';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { projects as projectsApi } from '@/api/projects';
import { eventLogs as eventLogsApi } from '@/api/eventLogs';
import { logComparison } from '@/api/logComparison';
import { useEventLogData } from '@/hooks/useProcessMining';
import { useUIStore } from '@/store';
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

const STATUS_COLOR: Record<ChangeStatus, string> = {
  added: '#10b981', // emerald
  removed: '#f43f5e', // rose
  increased: '#06b6d4', // cyan
  decreased: '#f59e0b', // amber
  unchanged: '#a1a1aa', // zinc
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
  slower: '#f43f5e',
  faster: '#10b981',
  same: '#a1a1aa',
  'one-log': '#a1a1aa',
};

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
            .forEach((l: EventLog) => out.push({ id: l.id, name: l.name, projectName: projects[i].name }));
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
    <select value={value} onChange={(e) => onChange(e.target.value)} className="input w-full text-[12px]">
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
    </select>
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
    <div className="overflow-auto rounded-lg border border-line">
      <table className="min-w-full text-[12px]">
        <thead>
          <tr className="border-b border-line bg-surface-1">
            <th className="px-3 py-2 text-left font-semibold text-fg-faint">Measure</th>
            <th className="px-3 py-2 text-right font-semibold text-fg-faint">Log A</th>
            <th className="px-3 py-2 text-right font-semibold text-fg-faint">Log B</th>
            <th className="px-3 py-2 text-right font-semibold text-fg-faint">B compared with A</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.label} className={i % 2 === 0 ? 'bg-surface-0' : 'bg-surface-1'}>
              <td className="px-3 py-1.5 text-fg">{r.label}</td>
              <td className="px-3 py-1.5 text-right tabular-nums text-fg-secondary">{r.a}</td>
              <td className="px-3 py-1.5 text-right tabular-nums text-fg-secondary">{r.b}</td>
              <td className="px-3 py-1.5 text-right tabular-nums text-fg">{r.change}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─── Diff map ────────────────────────────────────────────────────────────────

type Selection = { kind: 'edge'; edge: ComparedPath } | { kind: 'node'; node: ComparedActivity } | null;

function mapStyles(isDark: boolean): any[] {
  const nodeBg = isDark ? '#242428' : '#ffffff';
  const nodeBorder = isDark ? '#3a3a40' : '#d4d7dc';
  const nodeText = isDark ? '#e0e0e4' : '#1a1d24';
  const edgeText = isDark ? '#a1a1aa' : '#52525b';
  return [
    {
      selector: 'node',
      style: {
        label: 'data(label)',
        'text-wrap': 'wrap',
        'text-max-width': '130px',
        'font-size': '10px',
        'font-family': 'Manrope, system-ui, sans-serif',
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
    { selector: 'node:selected', style: { 'border-color': '#06b6d4', 'border-width': 2.5 } },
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
        'font-family': 'Manrope, system-ui, sans-serif',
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
  const theme = useUIStore((s) => s.theme);
  const isDark = theme === 'dark';
  const containerRef = useRef<HTMLDivElement>(null);
  const cyRef = useRef<Core | null>(null);
  const [cyEpoch, setCyEpoch] = useState(0);

  useEffect(() => {
    if (!containerRef.current) return;
    const nodeIds = new Map(result.nodes.map((n, i) => [n.label, `n${i}`]));
    const elements = [
      ...result.nodes.map((n, i) => {
        const changed = n.status === 'added' || n.status === 'removed';
        return {
          data: {
            id: `n${i}`,
            label: n.label,
            borderWidth: changed ? 2 : 1,
            borderColor: STATUS_COLOR[n.status],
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
          const color = mode === 'share' ? STATUS_COLOR[e.status] : TIME_COLOR[tc];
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
      style: mapStyles(isDark),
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
  }, [result, mode, isDark, onSelect]);

  const fit = useCallback(() => {
    const cy = cyRef.current;
    if (cy) cy.animate({ fit: { eles: cy.elements(), padding: 40 } } as any, { duration: 300 });
  }, []);

  return (
    <div className="relative h-[560px] w-full overflow-hidden rounded-lg border border-line bg-surface-2">
      <div ref={containerRef} className="h-full w-full" style={{ touchAction: 'none' }} />
      <CyMinimap cyRef={cyRef} cyEpoch={cyEpoch} corner="top-right" />
      <button
        onClick={fit}
        className="absolute bottom-3 right-3 z-10 rounded-md border border-line bg-surface-2/95 p-2 text-fg-muted backdrop-blur-md transition-colors hover:text-fg"
        title="Fit to screen"
      >
        <Maximize2 size={14} />
      </button>
    </div>
  );
}

function SelectionPanel({ selection }: { selection: Selection }) {
  if (!selection) {
    return (
      <p className="text-[12px] text-fg-muted">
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
      <p className="text-[12px] font-semibold text-fg">
        {selection.kind === 'edge' ? `${selection.edge.source} → ${selection.edge.target}` : selection.node.label}
      </p>
      <p className="mt-0.5 text-[11px]" style={{ color: STATUS_COLOR[status] }}>
        {STATUS_LABEL[status]}
        {selection.kind === 'edge' && selection.edge.status !== 'added' && selection.edge.status !== 'removed'
          ? ` (${points(selection.edge.share_diff)} of cases)`
          : ''}
      </p>
      <table className="mt-2 w-full text-[11px]">
        <thead>
          <tr className="text-fg-faint">
            <th className="py-1 text-left font-medium" />
            <th className="py-1 text-right font-medium">Log A</th>
            <th className="py-1 text-right font-medium">Log B</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, a, b]) => (
            <tr key={label} className="border-t border-line">
              <td className="py-1 text-fg-muted">{label}</td>
              <td className="py-1 text-right tabular-nums text-fg">{a}</td>
              <td className="py-1 text-right tabular-nums text-fg">{b}</td>
            </tr>
          ))}
        </tbody>
      </table>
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

export default function LogComparisonPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const { eventLog } = useEventLogData(eventLogId);
  const { options, loading: logsLoading, error: logsError } = useComparableLogs();

  const logB = searchParams.get('b') ?? '';
  const [result, setResult] = useState<LogComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<ColourMode>('share');
  const [selection, setSelection] = useState<Selection>(null);

  const setLogB = (id: string) => {
    const next = new URLSearchParams(searchParams);
    if (id) next.set('b', id);
    else next.delete('b');
    setSearchParams(next, { replace: true });
  };

  const setLogA = (id: string) => {
    if (!id) return;
    navigate(`/compare-logs/${id}${logB ? `?b=${logB}` : ''}`);
  };

  const swap = () => {
    if (!eventLogId || !logB) return;
    navigate(`/compare-logs/${logB}?b=${eventLogId}`);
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
    <div>
      <PageHeader
        title="Compare two logs"
        icon={GitCompareArrows}
        backTo={-1}
        filterScope="none"
        description="Put two event logs side by side: their numbers, their variants and one map with the paths of both. Paths are compared by the share of cases that take them, because two logs rarely hold the same number of cases."
        subtitle={eventLog?.name ?? 'Event log'}
      />

      {/* Pickers */}
      <div className="card mt-5 p-5">
        <div className="flex flex-wrap items-end gap-4">
          <div className="min-w-[220px] flex-1">
            <label className="mb-1.5 block text-[11px] font-medium text-fg-muted">Log A (baseline)</label>
            <LogSelect value={eventLogId ?? ''} onChange={setLogA} options={options} placeholder="Choose a log" />
          </div>
          <button
            type="button"
            onClick={swap}
            disabled={!logB}
            className="btn-secondary flex shrink-0 items-center gap-1.5 text-[12px] disabled:opacity-50"
            title="Swap log A and log B"
          >
            <ArrowLeftRight size={13} />
            Swap
          </button>
          <div className="min-w-[220px] flex-1">
            <label className="mb-1.5 block text-[11px] font-medium text-fg-muted">Log B (compared with A)</label>
            <LogSelect value={logB} onChange={setLogB} options={options} placeholder="Choose a log to compare" />
          </div>
        </div>
        <p className="mt-3 text-[11px] text-fg-faint">
          Any two logs you can open, in this project or another one. This view compares whole logs, so filter
          chips don&apos;t apply.
          {logsLoading ? ' Loading your logs…' : ''}
          {logsError ? ` ${logsError}` : ''}
        </p>
      </div>

      {loading && (
        <div className="mt-8">
          <LoadingSpinner size="md" text="Comparing the two logs…" />
        </div>
      )}

      {error && (
        <div className="mt-5 rounded-lg border border-danger/20 bg-danger/5 px-4 py-3 text-[12px] text-danger">{error}</div>
      )}

      {!logB && !loading && (
        <EmptyState
          className="mt-10"
          icon={GitCompareArrows}
          title="Choose a log to compare"
          description="Pick log B above. The map, numbers and variants of both logs appear here."
        />
      )}

      {result && !loading && (
        <>
          {/* KPIs */}
          <div className="mt-6">
            <h2 className="mb-1 text-[14px] font-semibold text-fg">Key numbers</h2>
            <p className="mb-3 text-[12px] text-fg-muted">
              Log A is{' '}
              <Link to={`/process/${result.log_a.id}`} className="text-accent hover:underline">
                {result.log_a.name}
              </Link>{' '}
              ({result.log_a.project_name}). Log B is{' '}
              <Link to={`/process/${result.log_b.id}`} className="text-accent hover:underline">
                {result.log_b.name}
              </Link>{' '}
              ({result.log_b.project_name}).
            </p>
            <KpiTable a={result.kpis_a} b={result.kpis_b} />
          </div>

          {/* Map */}
          <div className="mt-8">
            <div className="mb-3 flex flex-wrap items-center gap-3">
              <h2 className="text-[14px] font-semibold text-fg">Map of both logs</h2>
              <div className="ml-auto flex items-center gap-1 rounded-lg border border-line bg-surface-1 p-1">
                {(
                  [
                    ['share', 'Share of cases'],
                    ['time', 'Time between steps'],
                  ] as const
                ).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setMode(key)}
                    className={clsx(
                      'rounded-md px-3 py-1 text-[12px] font-medium transition-all',
                      mode === key ? 'bg-surface-2 text-fg shadow-xs' : 'text-fg-muted hover:text-fg',
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
            <div className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-[11px] text-fg-muted">
              {mode === 'share'
                ? (Object.keys(STATUS_LABEL) as ChangeStatus[]).map((s) => (
                    <span key={s} className="flex items-center gap-1.5">
                      <Swatch color={STATUS_COLOR[s]} dashed={s === 'removed'} />
                      {STATUS_LABEL[s]} ({counts[s]})
                    </span>
                  ))
                : (Object.keys(TIME_LABEL) as TimeClass[]).map((t) => (
                    <span key={t} className="flex items-center gap-1.5">
                      <Swatch color={TIME_COLOR[t]} dashed={t === 'one-log'} />
                      {TIME_LABEL[t]}
                    </span>
                  ))}
            </div>
            <p className="mb-3 text-[11px] text-fg-faint">
              {mode === 'share'
                ? `Each path shows the share of cases that take it in log A, then in log B. A path counts as more or fewer when that share moves by ${Math.round(
                    result.share_change_threshold * 100,
                  )} percentage points or more. Thicker paths carry more cases.`
                : 'Each path shows the average time between the two steps in log A, then in log B.'}
            </p>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_280px]">
              {result.edges.length > 0 ? (
                <DiffMap result={result} mode={mode} onSelect={onSelect} />
              ) : (
                <EmptyState
                  icon={GitCompareArrows}
                  title="No paths to draw"
                  description="Neither log has a case with two or more events."
                />
              )}
              <div className="card p-4">
                <SelectionPanel selection={selection} />
              </div>
            </div>
          </div>

          {/* Variants */}
          <div className="mt-8">
            <h2 className="mb-1 text-[14px] font-semibold text-fg">Variants</h2>
            <p className="mb-3 text-[12px] text-fg-muted">
              {pct(result.shared_variant_share_a)} of log A&apos;s cases follow a variant that also occurs in log B, and{' '}
              {pct(result.shared_variant_share_b)} of log B&apos;s cases follow one that occurs in log A.{' '}
              {formatNumber(result.variants_only_in_a)} variants occur only in log A and{' '}
              {formatNumber(result.variants_only_in_b)} only in log B.
              {result.variants_total > result.variants.length
                ? ` The table lists the ${result.variants.length} most common of ${formatNumber(result.variants_total)}.`
                : ''}
            </p>
            <div className="overflow-auto rounded-lg border border-line">
              <table className="min-w-full text-[12px]">
                <thead>
                  <tr className="border-b border-line bg-surface-1">
                    <th className="px-3 py-2 text-left font-semibold text-fg-faint">Variant</th>
                    <th className="px-3 py-2 text-right font-semibold text-fg-faint">Log A cases</th>
                    <th className="px-3 py-2 text-right font-semibold text-fg-faint">Log B cases</th>
                    <th className="px-3 py-2 text-right font-semibold text-fg-faint">Change in share</th>
                  </tr>
                </thead>
                <tbody>
                  {result.variants.map((v, i) => {
                    const diff = v.share_b - v.share_a;
                    return (
                      <tr key={v.activities.join('\u0000')} className={i % 2 === 0 ? 'bg-surface-0' : 'bg-surface-1'}>
                        <td className="max-w-[520px] px-3 py-1.5 text-fg" title={v.activities.join(' → ')}>
                          <span className="line-clamp-2">{v.activities.join(' → ')}</span>
                        </td>
                        <td className="px-3 py-1.5 text-right tabular-nums text-fg-secondary">
                          {formatNumber(v.cases_a)} ({pct(v.share_a)})
                        </td>
                        <td className="px-3 py-1.5 text-right tabular-nums text-fg-secondary">
                          {formatNumber(v.cases_b)} ({pct(v.share_b)})
                        </td>
                        <td
                          className={clsx(
                            'px-3 py-1.5 text-right tabular-nums',
                            v.cases_a === 0
                              ? 'text-success'
                              : v.cases_b === 0
                                ? 'text-danger'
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
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
