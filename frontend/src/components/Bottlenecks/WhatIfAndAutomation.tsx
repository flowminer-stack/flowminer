import { useEffect, useState, useRef } from 'react';
import { Gauge, ChevronDown } from 'lucide-react';
import { Card, CardHeader, Input, Table, num } from '@/components/ui';
import clsx from 'clsx';
import { competitive } from '@/api/client';
import type {
  AutomationCandidatesResponse,
  WhatIfBottleneckResponse,
} from '@/api/client';
import { plural } from '@/utils/format';

function fmtDur(s: number): string {
  if (!s && s !== 0) return '—';
  if (s < 60) return `${s.toFixed(0)}s`;
  if (s < 3600) return `${(s / 60).toFixed(1)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(1)}h`;
  return `${(s / 86400).toFixed(1)}d`;
}

/** More precise formatter — shows hours+minutes for sub-day values
 *  so small changes don't get rounded away to the same string. */
function fmtDurPrecise(s: number | null | undefined): string {
  if (s == null || isNaN(s)) return '—';
  if (s < 1) return '< 1s';
  if (s < 60) return `${s.toFixed(1)}s`;
  if (s < 3600) {
    const m = Math.floor(s / 60);
    const sec = Math.round(s % 60);
    return sec > 0 ? `${m}m ${sec}s` : `${m}m`;
  }
  if (s < 86400) {
    const h = Math.floor(s / 3600);
    const m = Math.round((s % 3600) / 60);
    return m > 0 ? `${h}h ${m}m` : `${h}h`;
  }
  const d = Math.floor(s / 86400);
  const h = Math.round((s % 86400) / 3600);
  return h > 0 ? `${d}d ${h}h` : `${d}d`;
}

function fmtMoney(v: number): string {
  if (v >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
  if (v >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
  return v.toFixed(0);
}

// ─── What-if bottleneck slider ───────────────────────────────────────

export function WhatIfSlider({
  eventLogId,
  activity: initialActivity,
  activities = [],
}: {
  eventLogId: string;
  activity: string;
  activities?: string[];
}) {
  const [selected, setSelected] = useState(initialActivity);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [speedup, setSpeedup] = useState(20);
  const [data, setData] = useState<WhatIfBottleneckResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const dropRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setSelected(initialActivity);
  }, [initialActivity]);

  useEffect(() => {
    if (!selected) return;
    setLoading(true);
    competitive
      .whatIfBottleneck(eventLogId, selected, speedup)
      .then(setData)
      .catch(() => setData(null))
      .finally(() => setLoading(false));
  }, [eventLogId, selected, speedup]);

  useEffect(() => {
    function handleClick(e: MouseEvent) {
      if (dropRef.current && !dropRef.current.contains(e.target as Node))
        setDropdownOpen(false);
    }
    function handleKey(e: KeyboardEvent) {
      if (e.key === 'Escape') setDropdownOpen(false);
    }
    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleClick);
      document.removeEventListener('keydown', handleKey);
    };
  }, []);

  if (!selected) return null;

  return (
    <Card padding="md" className="mt-8">
      <div className="mb-2 flex items-center gap-2">
        <Gauge size={14} className="text-fg-muted" aria-hidden />
        <h3 className="m-0 text-[14px] font-semibold text-fg">
          What-if: speed up activity
        </h3>
      </div>
      <p className="m-0 text-[12px] text-fg-muted">
        Pick an activity and drag the slider to estimate cycle-time savings
        if it ran faster by the given percentage.
      </p>

      {/* Activity selector */}
      <div className="relative mt-3" ref={dropRef}>
        <button
          type="button"
          onClick={() => setDropdownOpen((o) => !o)}
          aria-haspopup="listbox"
          aria-expanded={dropdownOpen}
          aria-label="Activity"
          className="flex h-9 w-full items-center justify-between rounded-lg border border-line-strong bg-surface-2 px-3 text-left text-[13px] text-fg transition-colors hover:border-fg-faint"
        >
          <span className="truncate font-medium">{selected}</span>
          <ChevronDown
            size={13}
            className={clsx('shrink-0 text-fg-faint transition-transform', dropdownOpen && 'rotate-180')}
          />
        </button>
        {dropdownOpen && activities.length > 0 && (
          <div role="listbox"
            aria-label="Activities"
            className="absolute left-0 top-full z-50 mt-1 max-h-52 w-full animate-fade-in overflow-y-auto rounded-xl border border-line bg-surface-2 py-1 shadow-lg">
            {activities.map((act) => (
              <button
                key={act}
                type="button"
                role="option"
                aria-selected={act === selected}
                onClick={() => { setSelected(act); setDropdownOpen(false); }}
                className={clsx(
                  'flex w-full items-center px-3 py-1.5 text-[13px] transition-colors hover:bg-tint',
                  act === selected ? 'font-medium text-fg' : 'text-fg-secondary',
                )}
              >
                <span className="truncate">{act}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="mt-3 flex items-center gap-3">
        <span className="w-6 shrink-0 text-[11px] text-fg-muted">0%</span>
        <input
          type="range"
          aria-label="Speed-up percentage"
          min={0}
          max={100}
          step={5}
          value={speedup}
          onChange={(e) => setSpeedup(Number(e.target.value))}
          className="flex-1 accent-[rgb(var(--c-fg))]"
        />
        <span className="w-14 shrink-0 text-right font-mono text-[13px] font-medium text-fg">
          {speedup}%
        </span>
        {loading && (
          <div className="h-3 w-3 shrink-0 animate-spin rounded-full border-2 border-line border-t-fg-muted" />
        )}
      </div>

      {/* Results — always rendered once data exists, dimmed while loading */}
      {data && (() => {
        const hasDwell = typeof data.activity_avg_dwell_seconds === 'number' && data.activity_avg_dwell_seconds > 0;
        const saving = data.saving_per_case_seconds ?? 0;
        const totalSaving = data.total_saving_seconds ?? 0;
        const pct = data.pct_improvement ?? 0;
        const casesAffected = data.cases_affected ?? 0;
        const casesTotal = data.cases_total ?? 0;
        const occurrences = data.activity_occurrences ?? 0;
        const dwellCurrent = data.activity_avg_dwell_seconds ?? 0;
        const dwellAfter = data.activity_new_dwell_seconds ?? 0;

        return (
          <div className={clsx('mt-4 space-y-3 transition-opacity', loading && 'opacity-40')}>
            {/* Activity dwell — the part that visibly changes */}
            {hasDwell && (
              <div className="rounded-xl border border-line bg-surface-1 p-4">
                <p
                  className="m-0 mb-3 text-[12px] font-medium text-fg-secondary"
                  title="Average time from the previous event in the case to this activity, as on the Bottlenecks list"
                >
                  Time from the previous step (wait plus work)
                </p>
                <div className="space-y-2">
                  <DurationBar label="Current" seconds={dwellCurrent} max={dwellCurrent} color="bg-fg-faint/30" />
                  <DurationBar label={`After −${speedup}%`} seconds={dwellAfter} max={dwellCurrent} color="bg-success/50" />
                </div>
                {occurrences > 0 && (
                  <p className="m-0 mt-2.5 text-[12px] text-fg-muted">
                    {plural(occurrences, 'occurrence')} · {casesAffected.toLocaleString()} of {plural(casesTotal, 'case')}
                  </p>
                )}
              </div>
            )}

            {/* Process impact — always shown */}
            <div className="rounded-xl border border-line bg-surface-1 p-4">
              <div className="flex items-baseline gap-3 mb-3">
                <span className={clsx(
                  'text-[28px] font-semibold tabular-nums leading-none',
                  pct >= 0.05 ? 'text-success' : 'text-fg-faint',
                )}>
                  {pct >= 0.1 ? `−${pct.toFixed(1)}%` : pct >= 0.001 ? `−${pct.toFixed(2)}%` : '~0%'}
                </span>
                <span className="text-[12px] text-fg-muted">avg case duration</span>
              </div>
              <div className="grid grid-cols-3 gap-2">
                <Stat label="Saved / case" value={fmtDurPrecise(saving)} tone={saving > 0 ? 'accent' : 'neutral'} />
                <Stat label="Total saved" value={fmtDurPrecise(totalSaving)} tone={totalSaving > 0 ? 'accent' : 'neutral'} />
                <Stat label="New avg case" value={fmtDur(data.new_case_avg_seconds)} tone={pct >= 0.05 ? 'success' : 'neutral'} />
              </div>
            </div>
          </div>
        );
      })()}
    </Card>
  );
}

function Stat({
  label,
  value,
  tone = 'neutral',
}: {
  label: string;
  value: string;
  tone?: 'neutral' | 'accent' | 'success';
}) {
  const cls =
    tone === 'success'
      ? 'text-success'
      : tone === 'accent'
        ? 'text-accent-strong'
        : 'text-fg';
  return (
    <div className="rounded-md border border-line bg-surface-1 px-3 py-2">
      <div className="text-[12px] text-fg-muted">{label}</div>
      <div className={`font-mono text-[14px] font-medium ${cls}`}>{value}</div>
    </div>
  );
}

function DurationBar({
  label,
  seconds,
  max,
  color,
}: {
  label: string;
  seconds: number;
  max: number;
  color: string;
}) {
  const s = seconds || 0;
  const m = max || 1;
  const pct = m > 0 ? Math.max(1, (s / m) * 100) : 0;
  return (
    <div className="flex items-center gap-3">
      <span className="w-24 shrink-0 text-right text-[12px] text-fg-muted">{label}</span>
      <div className="flex-1 h-5 rounded bg-surface-2 overflow-hidden">
        <div
          className={clsx('h-full rounded transition-all duration-300', color)}
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="w-14 shrink-0 font-mono text-[12px] text-fg-secondary">
        {fmtDur(seconds)}
      </span>
    </div>
  );
}

// ─── Automation candidates panel ─────────────────────────────────────

export function AutomationCandidates({ eventLogId }: { eventLogId: string }) {
  const [hourlyCost, setHourlyCost] = useState(50);
  const [automationRate, setAutomationRate] = useState(0.7);
  const [minutesInput, setMinutesInput] = useState('');
  const [data, setData] = useState<AutomationCandidatesResponse | null>(null);
  const [loading, setLoading] = useState(true);

  const minutesNum = Number(minutesInput);
  const minutesPerRun =
    minutesInput.trim() !== '' && Number.isFinite(minutesNum) && minutesNum > 0 ? minutesNum : null;

  useEffect(() => {
    setLoading(true);
    competitive
      .automationCandidates(eventLogId, hourlyCost, automationRate, minutesPerRun)
      .then(setData)
      .catch(() => setData(null))
      .finally(() => setLoading(false));
  }, [eventLogId, hourlyCost, automationRate, minutesPerRun]);

  const needsMinutes = !!data && data.candidates.some((c) => c.work_time_basis !== 'measured');

  return (
    <Card aria-labelledby="auto-h">
      <CardHeader
        id="auto-h"
        title="Automation candidates"
        subtitle="Ranked by the hands-on work automation could take over: runs × work per run × automation rate × hourly cost. Waits between steps are not counted as work."
      />
      <div className="flex flex-col gap-3 px-5 py-4">
      {data && data.work_time_source === 'none' && (
        <p className="text-[13px] text-warning">
          This log records one timestamp per event, so it has no work time.
          Enter the hands-on minutes one run takes to price the candidates.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <Input
          label="Hourly cost"
          size="sm"
          type="number"
          min={0}
          step={5}
          value={hourlyCost}
          onChange={(e) => setHourlyCost(Number(e.target.value))}
          className="!flex-row items-center gap-2"
          controlClassName="w-20 font-mono"
        />
        <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
          Automation rate
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={automationRate}
            onChange={(e) => setAutomationRate(Number(e.target.value))}
            className="w-24 cursor-pointer"
            style={{ accentColor: 'rgb(var(--c-ink))' }}
          />
          <span className="w-10 text-right font-mono">{(automationRate * 100).toFixed(0)}%</span>
        </label>
        {needsMinutes && (
          <Input
            label="Minutes per run"
            size="sm"
            type="number"
            min={0}
            step={1}
            placeholder="e.g. 5"
            value={minutesInput}
            onChange={(e) => setMinutesInput(e.target.value)}
            className="!flex-row items-center gap-2"
            controlClassName="w-20 font-mono"
          />
        )}
        {loading && <span className="text-[12px] text-fg-muted">Updating…</span>}
      </div>
      </div>
      {data && data.candidates.length > 0 ? (
        <div className={clsx('transition-opacity', loading && 'opacity-50')}>
          <Table minWidth={560}>
            <thead>
              <tr>
                <th scope="col">Activity</th>
                <th scope="col" className="!text-right">Runs</th>
                <th scope="col" className="!text-right">Work per run</th>
                <th scope="col" className="!text-right">Hours saved</th>
                <th scope="col" className="!text-right">Cost saved</th>
              </tr>
            </thead>
            <tbody>
              {data.candidates.map((c) => (
                <tr key={c.activity}>
                  <th scope="row">{c.activity}</th>
                  <td className={num}>{c.frequency.toLocaleString()}</td>
                  <td
                    className={num}
                    title={c.work_time_basis === 'assumed' ? 'Your minutes per run' : c.work_time_basis === 'measured' ? 'Measured in the log' : 'Not recorded in the log'}
                  >
                    {c.work_seconds_per_run != null ? fmtDur(c.work_seconds_per_run) : '–'}
                  </td>
                  <td className={num}>{c.estimated_hours_saved != null ? c.estimated_hours_saved.toFixed(1) : '–'}</td>
                  <td className={clsx(num, c.estimated_cost_saved != null && 'text-accent-strong')}>
                    {c.estimated_cost_saved != null ? fmtMoney(c.estimated_cost_saved) : '–'}
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
      ) : !loading ? (
        <p className="px-5 pb-4 text-[13px] text-fg-muted">No candidates found.</p>
      ) : (
        <div className="flex flex-col gap-2 px-5 pb-4" aria-label="Loading candidates">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="skeleton h-8" />
          ))}
        </div>
      )}
    </Card>
  );
}
