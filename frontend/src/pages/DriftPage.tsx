import { useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import { ChevronDown, ChevronRight } from 'lucide-react';
import clsx from 'clsx';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import { RequestError, RequestProgress, useRequest } from '@/components/AnalysisHub/analysisKit';
import { Page, SegmentedControl } from '@/components/ui';
import { filterKey, useActiveProcessFilter } from '@/store/filterStore';
import { mining } from '@/api/client';
import type { DriftPoint, DriftResponse, DriftWindow } from '@/types';
import { VizCard, VizControl, VizNotice, VizPageHeader, fmtInt, vizColor } from '@/components/viz/vizKit';

// Concept drift (Drift.dc.html). Each point compares one window's paths with
// the window before (Jensen-Shannon divergence of the transition mix). The
// threshold is applied here, so moving it needs no new request.

type WindowSize = 'auto' | 'day' | 'week' | 'month' | 'quarter';

const UNIT: Record<string, [string, string]> = {
  day: ['day', 'days'],
  week: ['week', 'weeks'],
  month: ['month', 'months'],
  quarter: ['quarter', 'quarters'],
};

function unitOf(used: string | null | undefined): [string, string] {
  if (used && UNIT[used]) return UNIT[used];
  return ['window', 'windows'];
}

function label(w: DriftWindow | undefined, used: string | null | undefined): string {
  if (!w) return '';
  const d = new Date(w.start);
  if (used === 'month') return d.toLocaleDateString('en-GB', { month: 'short', year: 'numeric', timeZone: 'UTC' });
  if (used === 'quarter') return `Q${Math.floor(d.getUTCMonth() / 3) + 1} ${d.getUTCFullYear()}`;
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
}

const CHART_H = 200;

const cases = (n: number) => `${fmtInt(n)} ${n === 1 ? 'case' : 'cases'}`;

export default function DriftPage() {
  const { eventLogId = '' } = useParams<{ eventLogId: string }>();
  const filters = useActiveProcessFilter(eventLogId);
  const fKey = filterKey(filters);
  const [win, setWin] = useState<WindowSize>('auto');
  const [thr, setThr] = useState(0.15);
  const [selected, setSelected] = useState<number | null>(null);

  // Sensitivity 0 asks for the change detail of every comparison, so any
  // threshold can show it.
  const key = `drift_all::${win}::${fKey}`;
  const req = useRequest<DriftResponse>(eventLogId, key);
  const load = () =>
    req.run(() => mining.getDrift(eventLogId, { window: win, sensitivity: 0 }, filters), 'Could not compare the windows.');
  useEffect(() => {
    if (eventLogId && !req.data && !req.loading && !req.error) load();
    setSelected(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const data = req.data;
  const model = useMemo(() => {
    if (!data) return null;
    const windows = data.windows ?? [];
    const detail = new Map<number, DriftPoint>((data.drifts ?? []).map((d) => [d.window_index, d]));
    const series = windows.slice(1).flatMap((w, i) => {
      const jsd = data.jsd_series?.[i] ?? detail.get(i + 1)?.jsd;
      return jsd === undefined ? [] : [{ index: i + 1, jsd, window: w }];
    });
    const maxJsd = Math.max(0, ...series.map((s) => s.jsd));
    const yMax = Math.max(0.3, Math.ceil(maxJsd * 10) / 10);
    return { windows, detail, series, yMax };
  }, [data]);

  const [one, many] = unitOf(data?.window_used);

  const header = (
    <VizPageHeader
      eventLogId={eventLogId}
      title="Process changes over time"
      term="Concept drift"
      subtitle={`Did the process change over time? Each point compares one ${win === 'auto' ? 'window' : one}'s paths with the ${win === 'auto' ? 'window' : one} before.`}
      actions={
        <VizControl label="Window">
          <SegmentedControl
            label="Window"
            variant="muted"
            value={win}
            onChange={setWin}
            options={[
              { value: 'auto', label: 'Auto', title: 'Pick day, week, month or quarter so the log gives 8 to 30 windows' },
              { value: 'day', label: 'Day' },
              { value: 'week', label: 'Week' },
              { value: 'month', label: 'Month' },
              { value: 'quarter', label: 'Quarter' },
            ]}
          />
        </VizControl>
      }
    />
  );

  let body: React.ReactNode;
  if (req.loading || (!data && !req.error)) {
    body = (
      <VizCard>
        <RequestProgress
          label="Comparing each window with the one before"
          hint="Large logs take up to a minute. The result is kept, so the next visit is quick."
          elapsedSec={req.elapsedSec}
        />
      </VizCard>
    );
  } else if (req.error) {
    body = <RequestError message={req.error} onRetry={load} />;
  } else if (!model || model.series.length === 0) {
    body = (
      <VizNotice title="Nothing to compare">
        {data?.note ??
          (model?.windows.length === 0
            ? 'No windows could be built from this log.'
            : 'Only one window was built, so there is nothing to compare it with.')}
      </VizNotice>
    );
  } else {
    const { series, yMax, windows, detail } = model;
    const n = series.length;
    const flagged = series.filter((s) => s.jsd > thr);
    const x = (i: number) => (n === 1 ? 50 : 1.5 + (i / (n - 1)) * 97);
    const y = (v: number) => CHART_H - (v / yMax) * CHART_H;
    const maxCases = Math.max(1, ...series.map((s) => s.window.case_count));
    const labelIdx = n <= 6 ? series.map((_, i) => i) : [0, 1, 2, 3, 4, 5].map((k) => Math.round((k * (n - 1)) / 5));
    const yTicks = [0, yMax / 3, (2 * yMax) / 3, yMax];
    const barW = Math.min(34, Math.max(3, 700 / n));

    let tone: 'neutral' | 'warning' = 'neutral';
    let title: string;
    let text: string;
    if (flagged.length >= Math.max(2, n * 0.8)) {
      tone = 'warning';
      title = `${flagged.length} of ${n} ${many} flagged`;
      text = `At this threshold nearly every ${one} counts as a change, so nothing stands out. Raise it to find the ${many} that really differ.`;
    } else if (flagged.length === 0) {
      title = `No ${many} flagged`;
      text = `No ${one} differs from the one before by more than ${thr.toFixed(2)}.`;
    } else {
      const top = [...flagged]
        .sort((a, b) => b.jsd - a.jsd)
        .slice(0, 3)
        .map((s) => `${label(s.window, data?.window_used)} (${cases(s.window.case_count)})`);
      const small = flagged.every((s) => s.window.case_count < 50);
      const someSmall = flagged.filter((s) => s.window.case_count < 50).length;
      title = `${flagged.length} ${flagged.length === 1 ? `${one} stands out` : `${many} stand out`}`;
      text = `Biggest change: ${top.join(', ')}. ${
        small
          ? 'All of them hold fewer than 50 cases, so the shift may be noise from small samples.'
          : someSmall
            ? `${someSmall} of them hold fewer than 50 cases, where a few odd cases can move the score. Pick a point to see what changed.`
            : 'Pick a point to see what changed.'
      }`;
    }

    const sel = selected ?? null;
    const selPoint = sel != null ? series.find((s) => s.index === sel) : undefined;

    body = (
      <>
        <VizNotice tone={tone} title={title}>
          {text}
        </VizNotice>

        <VizCard labelledBy="drift-h" className="px-5 py-[18px]">
          <div className="mb-4 flex flex-wrap items-center gap-x-5 gap-y-3">
            <h2 id="drift-h" className="m-0 text-[15px] font-semibold text-fg">
              How much each {one} changed
            </h2>
            <label className="ml-auto flex items-center gap-2.5 text-[13px] text-fg-secondary">
              Flag changes above
              <input
                type="range"
                min={0.02}
                max={yMax}
                step={0.01}
                value={thr}
                onChange={(e) => setThr(Number(e.target.value))}
                className="w-40 accent-accent"
              />
              <span className="min-w-[34px] font-mono font-medium text-fg">{thr.toFixed(2)}</span>
            </label>
          </div>

          <div className="overflow-x-auto">
            {/* Top padding keeps the top tick label and the dots on it inside
                the scroller, which clips both ways. */}
            <div className="pr-4 pt-2" style={{ minWidth: Math.max(560, n * 12) }}>
              <div className="grid grid-cols-[36px_1fr] gap-2">
                <div className="relative font-mono text-[10.5px] text-fg-muted" style={{ height: CHART_H }} aria-hidden>
                  {yTicks.map((v) => (
                    <span key={v} className="absolute right-0" style={{ top: y(v) - 6 }}>
                      {v.toFixed(2)}
                    </span>
                  ))}
                </div>
                <div className="relative" style={{ height: CHART_H }}>
                  <svg
                    viewBox={`0 0 1000 ${CHART_H}`}
                    preserveAspectRatio="none"
                    aria-hidden
                    className="absolute inset-0 h-full w-full"
                  >
                    <path
                      d={yTicks.map((v) => `M0 ${Math.min(CHART_H - 0.5, y(v))}H1000`).join('')}
                      stroke={vizColor.divider}
                      strokeWidth={1}
                      vectorEffect="non-scaling-stroke"
                    />
                    <path
                      d={series.map((s, i) => `${i ? 'L' : 'M'}${x(i) * 10} ${y(s.jsd)}`).join(' ')}
                      fill="none"
                      stroke={vizColor.fgMuted}
                      strokeWidth={2}
                      vectorEffect="non-scaling-stroke"
                    />
                  </svg>
                  <span
                    aria-hidden
                    className="absolute inset-x-0 border-t-[1.5px] border-dashed border-accent"
                    style={{ top: y(Math.min(thr, yMax)) }}
                  />
                  {series.map((s, i) => {
                    const on = s.jsd > thr;
                    const picked = s.index === sel;
                    const size = on ? 12 : 9;
                    return (
                      <button
                        key={s.index}
                        type="button"
                        aria-pressed={picked}
                        title={`${label(s.window, data?.window_used)}: ${s.jsd.toFixed(3)} (${cases(s.window.case_count)})`}
                        aria-label={`${label(s.window, data?.window_used)}, change ${s.jsd.toFixed(3)}, ${cases(s.window.case_count)}${on ? ', flagged' : ''}`}
                        onClick={() => setSelected(picked ? null : s.index)}
                        className={clsx(
                          'absolute -translate-x-1/2 -translate-y-1/2 rounded-full border-2 p-0',
                          on ? 'border-surface-2 bg-accent' : 'border-fg-muted bg-surface-2',
                          picked && 'outline outline-2 outline-offset-2 outline-fg',
                        )}
                        style={{
                          left: `${x(i)}%`,
                          top: y(s.jsd),
                          width: size,
                          height: size,
                          boxShadow: on ? `0 0 0 1px ${vizColor.accent}` : undefined,
                        }}
                      />
                    );
                  })}
                </div>
              </div>
              <div className="mt-3.5 grid grid-cols-[36px_1fr] gap-2" aria-hidden>
                <span className="text-right text-[10.5px] text-fg-muted">Cases</span>
                <div className="relative h-[34px]">
                  {series.map((s, i) => (
                    <span
                      key={s.index}
                      className="absolute bottom-0 flex -translate-x-1/2 justify-center rounded-t-[3px] bg-surface-4"
                      style={{ left: `${x(i)}%`, width: barW, height: 8 + (s.window.case_count / maxCases) * 22 }}
                    >
                      {barW >= 24 && (
                        <span className="font-mono text-[10px] text-fg-secondary">{fmtInt(s.window.case_count)}</span>
                      )}
                    </span>
                  ))}
                </div>
              </div>
              <div className="mt-1 grid grid-cols-[36px_1fr] gap-2" aria-hidden>
                <span />
                <div className="relative h-4 text-[11px] text-fg-muted">
                  {labelIdx.map((i) => (
                    <span
                      key={i}
                      className="absolute whitespace-nowrap"
                      style={{
                        left: `${x(i)}%`,
                        transform: i === 0 ? 'none' : i === n - 1 ? 'translateX(-100%)' : 'translateX(-50%)',
                      }}
                    >
                      {label(series[i].window, data?.window_used)}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </VizCard>

        {selPoint && (
          <ChangeDetail
            title={`${label(windows[selPoint.index - 1], data?.window_used)} → ${label(selPoint.window, data?.window_used)}`}
            point={detail.get(selPoint.index)}
            jsd={selPoint.jsd}
            window={selPoint.window}
            open
          />
        )}

        {flagged.length > 0 && (
          <details className="group flex flex-col rounded-xl border border-line bg-surface-2">
            <summary className="flex cursor-pointer list-none items-center gap-2.5 rounded-xl px-5 py-3.5 hover:bg-surface-3 [&::-webkit-details-marker]:hidden">
              <ChevronRight size={15} aria-hidden className="shrink-0 text-fg-muted transition-transform group-open:rotate-90" />
              <span className="text-[14px] font-semibold text-fg">
                Flagged {many}, biggest change first
              </span>
              <span className="font-mono text-[12px] text-fg-muted">{fmtInt(flagged.length)}</span>
            </summary>
            <div className="flex flex-col gap-2.5 border-t border-line-divider p-3">
              {[...flagged]
                .sort((a, b) => b.jsd - a.jsd)
                .map((s) => (
                  <ChangeDetail
                    key={s.index}
                    title={label(s.window, data?.window_used)}
                    point={detail.get(s.index)}
                    jsd={s.jsd}
                    window={s.window}
                  />
                ))}
            </div>
          </details>
        )}
        <p className="m-0 text-[12px] text-fg-muted">
          {fmtInt(windows.length)} {many}
          {win === 'auto' && data?.window_used ? `, picked automatically` : ''}. The score is the Jensen-Shannon divergence
          of the step-to-step transitions, from 0 (same mix) to 1 (nothing in common).
        </p>
      </>
    );
  }

  return (
    <Page width="narrow" gap="md">
      {header}
      <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />
      {body}
    </Page>
  );
}

// ─── What changed between two windows ───────────────────────────────────────

function ChangeDetail({
  title,
  point,
  jsd,
  window,
  open = false,
}: {
  title: string;
  point: DriftPoint | undefined;
  jsd: number;
  window: DriftWindow;
  open?: boolean;
}) {
  const [expanded, setExpanded] = useState(open);
  const isOpen = open || expanded;
  const added = point?.added_edges ?? [];
  const removed = point?.removed_edges ?? [];
  const shifts = point?.magnitude_changes ?? [];
  return (
    <VizCard className="overflow-hidden">
      <button
        type="button"
        aria-expanded={isOpen}
        onClick={() => !open && setExpanded((v) => !v)}
        className={clsx('flex w-full items-center gap-3 px-4 py-3 text-left', !open && 'hover:bg-row-hover')}
      >
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[14px] font-medium text-fg">{title}</span>
          <span className="block text-[12px] text-fg-muted">
            <span className="font-mono">{fmtInt(window.case_count)}</span> {window.case_count === 1 ? 'case' : 'cases'} ·{' '}
            <span className="font-mono">{fmtInt(window.variant_count)}</span> {window.variant_count === 1 ? 'variant' : 'variants'}
          </span>
        </span>
        <span className="font-mono text-[13px] font-medium text-fg">{jsd.toFixed(3)}</span>
        {!open && (isOpen ? <ChevronDown size={14} className="text-fg-muted" /> : <ChevronRight size={14} className="text-fg-muted" />)}
      </button>
      {isOpen && (
        <div className="flex flex-col gap-3 border-t border-line-divider px-4 pb-4 pt-3">
          {added.length > 0 && <EdgeList title="New hand-offs" edges={added} />}
          {removed.length > 0 && <EdgeList title="Hand-offs that stopped" edges={removed} />}
          {shifts.length > 0 && (
            <div>
              <p className="mb-2 text-[12px] font-medium text-fg-secondary">Share of all hand-offs, before and after</p>
              <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
                {shifts.slice(0, 10).map((mc, i) => (
                  <li key={i} className="grid grid-cols-[minmax(0,1fr)_120px_64px] items-center gap-3 text-[12px]">
                    <span className="truncate text-fg-secondary" title={`${mc.edge[0]} → ${mc.edge[1]}`}>
                      {mc.edge[0]} → {mc.edge[1]}
                    </span>
                    <span className="font-mono text-fg-muted">
                      {(mc.before * 100).toFixed(1)}% → {(mc.after * 100).toFixed(1)}%
                    </span>
                    <span className={clsx('text-right font-mono font-medium', mc.delta > 0 ? 'text-accent-strong' : 'text-fg')}>
                      {mc.delta > 0 ? '+' : ''}
                      {(mc.delta * 100).toFixed(1)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {!point && <p className="m-0 text-[12px] text-fg-muted">No detail for this comparison.</p>}
          {point && added.length + removed.length + shifts.length === 0 && (
            <p className="m-0 text-[12px] text-fg-muted">The same hand-offs in about the same mix.</p>
          )}
        </div>
      )}
    </VizCard>
  );
}

function EdgeList({ title, edges }: { title: string; edges: [string, string][] }) {
  return (
    <div>
      <p className="mb-2 text-[12px] font-medium text-fg-secondary">{title}</p>
      <div className="flex flex-wrap gap-1.5">
        {edges.slice(0, 24).map((e, i) => (
          <span key={i} className="rounded-md bg-tint px-2 py-0.5 text-[12px] text-fg-secondary">
            {e[0]} → {e[1]}
          </span>
        ))}
        {edges.length > 24 && <span className="text-[12px] text-fg-muted">and {edges.length - 24} more</span>}
      </div>
    </div>
  );
}
