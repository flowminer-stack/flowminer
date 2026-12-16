import { useEffect, useMemo, useState } from 'react';
import { DollarSign, Clock, TrendingDown, Save } from 'lucide-react';
import { competitive } from '@/api/client';
import type { AutomationCandidatesResponse } from '@/types';

// IBM Process Mining-style editable cost table. Each row is an activity
// with user-editable hourly-cost and automation-% fields. Computing the
// column totals on the fly gives an as-is vs to-be comparison without a
// full what-if simulation run.
//
// Only work time is priced (U-023, as Automation ROI does since 2B-7). The
// time between one event and the next is mostly waiting (a queue, an
// inbox), and pricing it as labour made a 5-day wait look like 120 hours of
// work. Work time comes from GET /competitive/automation-candidates: it is
// measured when the log has start timestamps or start/complete events.
// Otherwise the user enters the hands-on minutes per run for each row, and
// a row without them is not priced.

interface Row {
  activity: string;
  frequency: number;
  /** Measured hands-on seconds per run, or null when the log has none. */
  measuredSec: number | null;
  /** Minutes per run the user entered, for rows without a measured time. */
  minutesPerRun: number | null;
  /** Mean time to the next event: waiting, shown but never priced. */
  waitSec: number | null;
  hourlyCost: number;
  automationPct: number;
}

function workSec(r: Row): number | null {
  if (r.measuredSec != null) return r.measuredSec;
  return r.minutesPerRun != null && r.minutesPerRun > 0 ? r.minutesPerRun * 60 : null;
}

function fmtDur(s: number): string {
  if (s < 60) return `${s.toFixed(0)}s`;
  if (s < 3600) return `${(s / 60).toFixed(0)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(1)}h`;
  return `${(s / 86400).toFixed(1)}d`;
}

function fmtMoney(v: number): string {
  if (v >= 1e6) return `$${(v / 1e6).toFixed(2)}M`;
  if (v >= 1e3) return `$${(v / 1e3).toFixed(1)}K`;
  return `$${v.toFixed(0)}`;
}

export default function ActivityCostTable({ eventLogId }: { eventLogId: string }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [source, setSource] = useState<AutomationCandidatesResponse['work_time_source']>('none');
  const [defaultHourly, setDefaultHourly] = useState(50);

  useEffect(() => {
    setLoading(true);
    setFailed(false);
    competitive
      .automationCandidates(eventLogId)
      .then((r) => {
        setSource(r.work_time_source);
        const initial: Row[] = r.candidates.slice(0, 15).map((c) => ({
          activity: c.activity,
          frequency: c.frequency,
          measuredSec: c.work_time_basis === 'measured' ? c.work_seconds_per_run : null,
          minutesPerRun: null,
          waitSec: c.avg_gap_to_next_seconds,
          hourlyCost: 50,
          automationPct: 0,
        }));
        setRows(initial);
      })
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [eventLogId]);

  const totals = useMemo(() => {
    let asIsCost = 0;
    let toBeCost = 0;
    let savedSec = 0;
    for (const r of rows) {
      const perRun = workSec(r);
      if (perRun == null) continue;
      const totalSec = r.frequency * perRun;
      const asIs = (totalSec / 3600) * r.hourlyCost;
      const savedFrac = r.automationPct / 100;
      const toBe = asIs * (1 - savedFrac);
      asIsCost += asIs;
      toBeCost += toBe;
      savedSec += totalSec * savedFrac;
    }
    return { asIsCost, toBeCost, savedSec, savings: asIsCost - toBeCost };
  }, [rows]);

  const updateRow = (i: number, patch: Partial<Row>) =>
    setRows((rs) => rs.map((r, idx) => (idx === i ? { ...r, ...patch } : r)));

  const applyDefault = () => setRows((rs) => rs.map((r) => ({ ...r, hourlyCost: defaultHourly })));

  return (
    <div className="card mt-6 p-5">
      <div className="mb-2 flex items-center gap-2">
        <DollarSign size={14} className="text-accent" />
        <h3 className="text-[13px] font-semibold text-fg">
          Activity cost calculator
        </h3>
      </div>
      <p className="text-[11px] text-fg-muted">
        Prices hands-on work only: runs × work per run × hourly rate. Waiting between steps is shown
        but not priced.{' '}
        {source === 'none'
          ? 'This log records one timestamp per event, so it has no work time. Enter the minutes one run takes to price a row.'
          : `Work per run is measured from the log's ${source === 'lifecycle' ? 'start and complete events' : 'start timestamps'}.`}
      </p>
      <div className="mt-3 flex items-center gap-3">
        <label className="flex items-center gap-2 text-[11px] text-fg-muted">
          Default hourly rate
          <input
            type="number"
            value={defaultHourly}
            onChange={(e) => setDefaultHourly(Number(e.target.value))}
            className="input w-20 py-1 text-[11px]"
          />
        </label>
        <button type="button" onClick={applyDefault} className="btn-secondary text-[10px]">
          <Save size={10} />
          Apply to all
        </button>
      </div>
      {loading ? (
        <p className="mt-4 text-[11px] text-fg-muted">Loading activity list…</p>
      ) : failed ? (
        <p className="mt-4 text-[11px] text-danger">The activity list could not be loaded.</p>
      ) : (
        <>
          <div className="mt-4 overflow-auto rounded-lg border border-line">
            <table className="min-w-full text-[11px]">
              <thead>
                <tr className="border-b border-line bg-surface-1">
                  <th className="px-3 py-2 text-left font-semibold text-fg-faint">Activity</th>
                  <th className="px-3 py-2 text-right font-semibold text-fg-faint">Frequency</th>
                  <th className="px-3 py-2 text-right font-semibold text-fg-faint">Work per run</th>
                  <th className="px-3 py-2 text-right font-semibold text-fg-faint" title="Mean time to the next event. Mostly waiting, so it is not priced.">
                    Wait after (not priced)
                  </th>
                  <th className="px-3 py-2 text-right font-semibold text-fg-faint">$/hr</th>
                  <th className="px-3 py-2 text-right font-semibold text-fg-faint">Automation %</th>
                  <th className="px-3 py-2 text-right font-semibold text-fg-faint">As-is cost</th>
                  <th className="px-3 py-2 text-right font-semibold text-fg-faint">Saved</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => {
                  const perRun = workSec(r);
                  const asIs = perRun == null ? null : ((r.frequency * perRun) / 3600) * r.hourlyCost;
                  const saved = asIs == null ? 0 : asIs * (r.automationPct / 100);
                  return (
                    <tr key={r.activity} className={i % 2 === 0 ? 'bg-surface-0' : 'bg-surface-1'}>
                      <td className="px-3 py-1.5 text-fg">{r.activity}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums text-fg-secondary">
                        {r.frequency.toLocaleString()}
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums text-fg-secondary">
                        {r.measuredSec != null ? (
                          <>
                            <Clock size={9} className="mr-1 inline" />
                            {fmtDur(r.measuredSec)}
                          </>
                        ) : (
                          <label className="inline-flex items-center gap-1">
                            <input
                              type="number"
                              min={0}
                              placeholder="min"
                              value={r.minutesPerRun ?? ''}
                              onChange={(e) =>
                                updateRow(i, {
                                  minutesPerRun: e.target.value === '' ? null : Number(e.target.value),
                                })
                              }
                              aria-label={`Minutes of work per run of ${r.activity}`}
                              className="w-14 rounded border border-line bg-surface-0 px-1 py-0.5 text-right tabular-nums"
                            />
                            <span className="text-fg-faint">min</span>
                          </label>
                        )}
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums text-fg-faint">
                        {r.waitSec != null ? fmtDur(r.waitSec) : '—'}
                      </td>
                      <td className="px-3 py-1.5 text-right">
                        <input
                          type="number"
                          value={r.hourlyCost}
                          onChange={(e) => updateRow(i, { hourlyCost: Number(e.target.value) })}
                          className="w-16 rounded border border-line bg-surface-0 px-1 py-0.5 text-right tabular-nums"
                        />
                      </td>
                      <td className="px-3 py-1.5 text-right">
                        <input
                          type="number"
                          min={0}
                          max={100}
                          value={r.automationPct}
                          onChange={(e) => updateRow(i, { automationPct: Number(e.target.value) })}
                          className="w-14 rounded border border-line bg-surface-0 px-1 py-0.5 text-right tabular-nums"
                        />
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums text-fg">
                        {asIs == null ? <span className="text-fg-faint">not priced</span> : fmtMoney(asIs)}
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums text-success">
                        {saved > 0 ? `-${fmtMoney(saved)}` : '—'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr className="border-t border-line bg-surface-1 font-semibold">
                  <td colSpan={6} className="px-3 py-2 text-right text-fg-faint">
                    Total
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-fg">
                    {fmtMoney(totals.asIsCost)}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums text-success">
                    <TrendingDown size={10} className="mr-1 inline" />
                    {fmtMoney(totals.savings)}
                  </td>
                </tr>
              </tfoot>
            </table>
          </div>
          <p className="mt-3 text-[11px] text-fg-muted">
            Projected savings: <span className="font-semibold text-success">{fmtMoney(totals.savings)}</span>{' '}
            ({(totals.savedSec / 3600).toFixed(0)} hours reclaimed)
          </p>
        </>
      )}
    </div>
  );
}
