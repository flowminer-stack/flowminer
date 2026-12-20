/**
 * What a chat tool shows under an Ask AI answer, shared by the floating
 * panel and the Analysis Hub's Ask tab.
 *
 * The backend sends a typed render spec (backend/app/services/ai/chat_render.py)
 * built from the numbers the tool computed: a bar or line chart, a small
 * table, KPI tiles, a case path, or filter chips. Charts use the shared
 * EChart wrapper and its theme colours, so they follow light and dark.
 * Links in a spec are app paths built on the server.
 */

import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowUpRight, Filter as FilterIcon, Loader2, AlertTriangle } from 'lucide-react';
import type { EChartsOption } from 'echarts';
import type {
  ChatRenderChart,
  ChatRenderKpis,
  ChatRenderPath,
  ChatRenderTable,
  ChatSource,
  ChatToolRenderFilterProposal,
  ChatToolResultEvent,
  ChatValueUnit,
} from '@/api/client';
import EChart, { safeHtml } from '@/components/common/EChart';
import { useChartTheme } from '@/components/viz/echartsViz';
import { useFilterStore } from '@/store/filterStore';
import { formatDuration, plural } from '@/utils/format';

export function formatValue(v: unknown, unit: ChatValueUnit | null | undefined): string {
  if (v === null || v === undefined || v === '') return 'n/a';
  if (typeof v !== 'number') return String(v);
  if (unit === 'seconds') return formatDuration(v);
  if (unit === 'percent') return `${Math.round(v * 10) / 10}%`;
  return v.toLocaleString();
}

/** Axis ticks: one unit, no spaces ("12d", "5h"), so they never collide. */
function axisValue(v: number, unit: ChatValueUnit): string {
  if (unit === 'percent') return `${Math.round(v)}%`;
  if (unit === 'seconds') {
    const a = Math.abs(v);
    if (a >= 86400) return `${Math.round(v / 86400)}d`;
    if (a >= 3600) return `${Math.round(v / 3600)}h`;
    if (a >= 60) return `${Math.round(v / 60)}m`;
    return `${Math.round(v)}s`;
  }
  return compactCount(v);
}

function compactCount(v: number): string {
  return Math.abs(v) >= 10000 ? `${Math.round(v / 1000)}k` : v.toLocaleString();
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <figure className="m-0 mt-2 rounded-[10px] border border-line bg-surface-1 px-3 py-2.5">
      <figcaption className="mb-1.5 text-[12px] font-medium text-fg-muted">{title}</figcaption>
      {children}
    </figure>
  );
}

const truncate = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

// Category labels such as 'Cut the wait between "Release E" and "Return ER"'
// are the point of the chart, so a horizontal bar chart wraps them onto up to
// three lines instead of cutting them to "Cut the wait between ...". The
// tooltip has the full text either way.
const WRAP_CHARS = 28;
const WRAP_LINES = 3;
function wrapLabel(text: string): string {
  const words = text.split(/\s+/);
  const lines: string[] = [];
  let line = '';
  for (const w of words) {
    if (line && (line + ' ' + w).length > WRAP_CHARS) {
      lines.push(line);
      line = w;
    } else {
      line = line ? `${line} ${w}` : w;
    }
  }
  if (line) lines.push(line);
  if (lines.length > WRAP_LINES) {
    const kept = lines.slice(0, WRAP_LINES);
    kept[WRAP_LINES - 1] = truncate(`${kept[WRAP_LINES - 1]} ${lines.slice(WRAP_LINES).join(' ')}`, WRAP_CHARS);
    return kept.map((l) => truncate(l, WRAP_CHARS + 6)).join('\n');
  }
  return lines.map((l) => truncate(l, WRAP_CHARS + 6)).join('\n');
}

export function ChartRender({ render }: { render: ChatRenderChart }) {
  const theme = useChartTheme();
  // Plain series use the info blue; the accent is kept for findings.
  const c = { ...theme, accent: theme.info };
  const navigate = useNavigate();
  const horizontal = render.kind === 'bar' && render.orientation === 'horizontal';
  const cats = render.data.map((r) => String(r[render.x_key] ?? ''));
  const values = render.data.map((r) => (typeof r[render.y_key] === 'number' ? (r[render.y_key] as number) : null));
  const fmt = (v: number) => formatValue(v, render.unit);
  const hasLinks = Object.keys(render.links ?? {}).length > 0;

  const option = useMemo<EChartsOption>(() => {
    const catAxis = {
      type: 'category' as const,
      data: cats,
      inverse: horizontal,
      axisLabel: {
        color: c.textMuted,
        fontSize: 10,
        lineHeight: 12,
        // Horizontal bars wrap; vertical ones have no room and are cut.
        width: horizontal ? undefined : 80,
        overflow: horizontal ? undefined : ('truncate' as const),
        interval: horizontal ? 0 : ('auto' as const),
        formatter: (v: string) => (horizontal ? wrapLabel(v) : v),
      },
      axisLine: { lineStyle: { color: c.axis } },
      axisTick: { show: false },
    };
    const valAxis = {
      type: 'value' as const,
      splitNumber: 3,
      axisLabel: { color: c.textMuted, fontSize: 10, hideOverlap: true, formatter: (v: number) => axisValue(v, render.unit) },
      splitLine: { lineStyle: { color: c.grid } },
    };
    return {
      animation: false,
      grid: { left: 8, right: 16, top: 8, bottom: 4, containLabel: true },
      tooltip: {
        trigger: 'axis',
        backgroundColor: c.tooltipBg,
        borderColor: c.tooltipBorder,
        textStyle: { color: c.text, fontSize: 11 },
        formatter: (params: unknown) => {
          const p = (Array.isArray(params) ? params[0] : params) as { name?: string; value?: number | null };
          return safeHtml`${p.name ?? ''}<br/><b>${p.value == null ? 'n/a' : fmt(p.value)}</b> ${render.y_label}`;
        },
      },
      xAxis: horizontal ? valAxis : catAxis,
      yAxis: horizontal ? catAxis : valAxis,
      series: [
        render.kind === 'line'
          ? {
              type: 'line',
              data: values,
              showSymbol: values.length <= 24,
              symbolSize: 4,
              lineStyle: { color: c.accent, width: 2 },
              itemStyle: { color: c.accent },
              areaStyle: { color: c.accent, opacity: 0.08 },
              connectNulls: false,
            }
          : {
              type: 'bar',
              data: values,
              barMaxWidth: 18,
              itemStyle: { color: c.accent, borderRadius: horizontal ? [0, 3, 3, 0] : [3, 3, 0, 0] },
              cursor: hasLinks ? 'pointer' : 'default',
            },
      ],
    } as EChartsOption;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [render, c.isDark]);

  const lineCount = horizontal ? cats.map((t) => wrapLabel(t).split('\n').length) : [];
  const height = horizontal ? Math.max(120, lineCount.reduce((sum, n) => sum + Math.max(28, n * 12 + 10), 0) + 24) : 180;
  return (
    <Card title={render.title}>
      <EChart
        option={option}
        height={height}
        onInit={(chart) => {
          chart.on('click', (p) => {
            const href = render.links?.[String((p as { name?: string }).name ?? '')];
            if (href) navigate(href);
          });
        }}
      />
      {hasLinks && <p className="m-0 mt-1 text-[11px] text-fg-faint">Click a bar to open it.</p>}
    </Card>
  );
}

export function TableRender({ render }: { render: ChatRenderTable }) {
  return (
    <Card title={render.title}>
      <div className="-mx-1 overflow-x-auto">
        <table className="w-full border-collapse text-[12px]">
          <thead>
            <tr>
              {render.columns.map((col) => (
                <th
                  key={col.key}
                  scope="col"
                  className={`px-1 pb-1 font-medium text-fg-muted ${col.unit ? 'text-right' : 'text-left'}`}
                >
                  {col.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {render.rows.map((row, i) => (
              <tr key={i} className="border-t border-line-divider">
                {render.columns.map((col) => {
                  const v = row[col.key];
                  const href = col.key === render.link_key ? render.links?.[String(v)] : undefined;
                  return (
                    <td
                      key={col.key}
                      className={`px-1 py-1 text-fg-secondary ${col.unit ? 'text-right tabular-nums' : ''}`}
                    >
                      {href ? (
                        <Link to={href} className="font-mono font-medium text-fg underline decoration-line-strong underline-offset-2 hover:decoration-fg">
                          {String(v)}
                        </Link>
                      ) : (
                        truncate(formatValue(v, col.unit), 40)
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export function KpisRender({ render }: { render: ChatRenderKpis }) {
  return (
    <Card title={render.title}>
      <dl className="m-0 grid grid-cols-2 gap-1.5">
        {render.items.map((m) => (
          <div key={m.label} className="rounded-md bg-surface-2 px-2 py-1.5">
            <dt className="text-[11px] text-fg-muted">{m.label}</dt>
            <dd className="m-0 text-[14px] font-semibold tabular-nums text-fg">{m.value}</dd>
            {m.hint && <dd className="m-0 text-[11px] text-fg-faint">{m.hint}</dd>}
          </div>
        ))}
      </dl>
    </Card>
  );
}

export function PathRender({ render }: { render: ChatRenderPath }) {
  return (
    <Card title={render.title}>
      <ol className="m-0 max-h-64 list-none overflow-y-auto p-0">
        {render.steps.map((s, i) => (
          <li key={i} className="relative flex gap-2 pb-1.5 pl-4 text-[12px] last:pb-0">
            <span aria-hidden className="absolute left-[3px] top-[6px] h-1.5 w-1.5 rounded-full bg-fg-muted" />
            {i < render.steps.length - 1 && (
              <span aria-hidden className="absolute bottom-0 left-[5px] top-[12px] w-px bg-line" />
            )}
            <span className="min-w-0 flex-1 truncate text-fg" title={s.activity}>
              {s.activity}
            </span>
            {s.wait && <span className="shrink-0 tabular-nums text-fg-muted">+{s.wait}</span>}
          </li>
        ))}
      </ol>
      {render.more > 0 && <p className="m-0 mt-1 text-[11px] text-fg-faint">{plural(render.more, 'more step')} not shown.</p>}
    </Card>
  );
}

export function FilterProposalRender({ render }: { render: ChatToolRenderFilterProposal }) {
  const addChip = useFilterStore((s) => s.addChip);
  const [applied, setApplied] = useState(false);
  const applyAll = () => {
    render.chips.forEach((chip) => {
      addChip({ type: chip.type as never, label: chip.label, payload: chip.payload });
    });
    setApplied(true);
  };
  return (
    <Card title={render.title}>
      <div className="flex flex-wrap items-center gap-1.5">
        {render.chips.map((chip, i) => (
          <span
            key={`${chip.label}-${i}`}
            className="rounded-full border border-line-strong bg-surface-2 px-2 py-0.5 text-[12px] text-fg-secondary"
          >
            {chip.label}
          </span>
        ))}
        <button
          type="button"
          onClick={applyAll}
          disabled={applied || render.chips.length === 0}
          className="ml-auto flex items-center gap-1 rounded-md bg-ink px-2 py-1 text-[12px] font-medium text-ink-fg transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          <FilterIcon size={11} aria-hidden />
          {applied ? 'Applied' : 'Apply to page'}
        </button>
      </div>
    </Card>
  );
}

// ── Tool calls ───────────────────────────────────────────────────────

export interface ToolCallState {
  id: string;
  name: string;
  label?: string;
  args: Record<string, unknown>;
  result: ChatToolResultEvent['result'] | null;
}

export function ToolResultRender({ tc }: { tc: ToolCallState; eventLogId?: string }) {
  if (tc.result === null) {
    return (
      <div className="mt-1 flex items-center gap-1.5 text-[12px] text-fg-muted" role="status">
        <Loader2 size={12} className="animate-spin" aria-hidden />
        {tc.label ?? 'Working'}…
      </div>
    );
  }
  if (tc.result.error) {
    return (
      <div className="mt-1 flex items-start gap-1.5 rounded-md border border-warning-line bg-warning-soft px-2 py-1 text-[12px] text-warning-strong">
        <AlertTriangle size={12} className="mt-0.5 shrink-0" aria-hidden />
        <span>{tc.result.error}</span>
      </div>
    );
  }
  const render = tc.result.render;
  if (!render) return null;
  switch (render.type) {
    case 'chart':
      return <ChartRender render={render} />;
    case 'table':
      return <TableRender render={render} />;
    case 'kpis':
      return <KpisRender render={render} />;
    case 'path':
      return <PathRender render={render} />;
    case 'filter_proposal':
      return <FilterProposalRender render={render} />;
    default:
      return null;
  }
}

// ── Under the answer: sources and follow-ups ─────────────────────────

export function AnswerSources({ sources }: { sources: ChatSource[] }) {
  if (!sources.length) return null;
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1.5" aria-label="Sources">
      <span className="text-[11px] font-medium text-fg-faint">Sources</span>
      {sources.map((s) => (
        <Link
          key={s.href}
          to={s.href}
          className="inline-flex max-w-full items-center gap-1 rounded-full border border-line bg-surface-1 px-2 py-0.5 text-[12px] text-fg-secondary transition-colors hover:border-line-strong hover:text-fg"
        >
          <span className="truncate">{s.label}</span>
          <ArrowUpRight size={11} className="shrink-0" aria-hidden />
        </Link>
      ))}
    </div>
  );
}

export function FollowUps({ questions, onAsk, disabled }: { questions: string[]; onAsk: (q: string) => void; disabled?: boolean }) {
  if (!questions.length) return null;
  return (
    <div className="mt-2 flex flex-col items-start gap-1" aria-label="Suggested follow-up questions">
      {questions.map((q) => (
        <button
          key={q}
          type="button"
          disabled={disabled}
          onClick={() => onAsk(q)}
          className="max-w-full rounded-lg border border-line-strong bg-surface-2 px-2.5 py-1 text-left text-[12px] text-fg-secondary transition-colors hover:bg-surface-3 hover:text-fg disabled:opacity-50"
        >
          {q}
        </button>
      ))}
    </div>
  );
}
