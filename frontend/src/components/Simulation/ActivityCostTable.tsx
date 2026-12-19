import { useEffect, useMemo, useState } from "react";
import { Clock, TrendingDown } from "lucide-react";
import { Button, Card, CardHeader, Input, Table } from "@/components/ui";
import { competitive } from "@/api/client";
import type { AutomationCandidatesResponse } from "@/types";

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
  return r.minutesPerRun != null && r.minutesPerRun > 0
    ? r.minutesPerRun * 60
    : null;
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

export default function ActivityCostTable({
  eventLogId,
}: {
  eventLogId: string;
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [source, setSource] =
    useState<AutomationCandidatesResponse["work_time_source"]>("none");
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
          measuredSec:
            c.work_time_basis === "measured" ? c.work_seconds_per_run : null,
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

  const applyDefault = () =>
    setRows((rs) => rs.map((r) => ({ ...r, hourlyCost: defaultHourly })));

  return (
    <Card aria-labelledby="cost-h">
      <CardHeader
        id="cost-h"
        title="Cost calculator"
        subtitle="What each step costs in hands-on work, and what automating part of it saves."
      />
      <div className="px-5 py-4">
        <p className="m-0 text-[12px] leading-relaxed text-fg-muted">
          Only hands-on work is priced, as runs × work per run × hourly rate.
          Waiting between steps is shown but not priced.{" "}
          {source === "none"
            ? "This log records one timestamp per event, so it has no work time. Enter the minutes one run takes to price a row."
            : `Work per run is measured from the log's ${source === "lifecycle" ? "start and complete events" : "start timestamps"}.`}
        </p>
        <div className="mt-3 flex items-center gap-3">
          <Input
            label="Default hourly rate"
            size="sm"
            type="number"
            value={defaultHourly}
            onChange={(e) => setDefaultHourly(Number(e.target.value))}
            className="!flex-row items-center gap-2"
            controlClassName="w-20 text-right font-mono"
          />
          <Button size="sm" onClick={applyDefault}>
            Apply to all
          </Button>
        </div>
        {loading ? (
          <p className="mt-4 text-[12px] text-fg-muted">Loading the steps…</p>
        ) : failed ? (
          <p className="mt-4 text-[12px] text-accent-strong">
            The steps could not be loaded.
          </p>
        ) : null}
      </div>
      {!loading && !failed && (
        <>
          <Table minWidth={900}>
            <thead>
              <tr>
                <th scope="col">Step</th>
                <th scope="col" className="!text-right">
                  Frequency
                </th>
                <th scope="col" className="!text-right">
                  Work per run
                </th>
                <th
                  scope="col"
                  className="!text-right"
                  title="Mean time to the next event. Mostly waiting, so it is not priced."
                >
                  Wait after, not priced
                </th>
                <th scope="col" className="!text-right">
                  Rate per hour
                </th>
                <th scope="col" className="!text-right">
                  Automated share
                </th>
                <th scope="col" className="!text-right">
                  Cost today
                </th>
                <th scope="col" className="!text-right">
                  Saved
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const perRun = workSec(r);
                const asIs =
                  perRun == null
                    ? null
                    : ((r.frequency * perRun) / 3600) * r.hourlyCost;
                const saved = asIs == null ? 0 : asIs * (r.automationPct / 100);
                return (
                  <tr key={r.activity}>
                    <th scope="row">{r.activity}</th>
                    <td className="text-right font-mono tabular-nums text-fg-secondary">
                      {r.frequency.toLocaleString()}
                    </td>
                    <td className="text-right font-mono tabular-nums text-fg-secondary">
                      {r.measuredSec != null ? (
                        <>
                          <Clock
                            size={11}
                            className="mr-1 inline text-fg-muted"
                          />
                          {fmtDur(r.measuredSec)}
                        </>
                      ) : (
                        <label className="inline-flex items-center gap-1">
                          <Input
                            size="sm"
                            type="number"
                            min={0}
                            placeholder="min"
                            value={r.minutesPerRun ?? ""}
                            onChange={(e) =>
                              updateRow(i, {
                                minutesPerRun:
                                  e.target.value === ""
                                    ? null
                                    : Number(e.target.value),
                              })
                            }
                            aria-label={`Minutes of work per run of ${r.activity}`}
                            className="w-16"
                            controlClassName="px-1.5 text-right font-mono"
                          />
                          <span className="text-fg-muted">min</span>
                        </label>
                      )}
                    </td>
                    <td className="text-right font-mono tabular-nums text-fg-faint">
                      {r.waitSec != null ? fmtDur(r.waitSec) : "—"}
                    </td>
                    <td className="text-right">
                      <Input
                        size="sm"
                        type="number"
                        aria-label={`Hourly rate for ${r.activity}`}
                        value={r.hourlyCost}
                        onChange={(e) =>
                          updateRow(i, { hourlyCost: Number(e.target.value) })
                        }
                        className="ml-auto w-20"
                        controlClassName="px-1.5 text-right font-mono"
                      />
                    </td>
                    <td className="text-right">
                      <Input
                        size="sm"
                        type="number"
                        aria-label={`Automation percent for ${r.activity}`}
                        min={0}
                        max={100}
                        value={r.automationPct}
                        onChange={(e) =>
                          updateRow(i, {
                            automationPct: Number(e.target.value),
                          })
                        }
                        className="ml-auto w-16"
                        controlClassName="px-1.5 text-right font-mono"
                      />
                    </td>
                    <td className="text-right font-mono tabular-nums text-fg">
                      {asIs == null ? (
                        <span className="text-fg-faint">not priced</span>
                      ) : (
                        fmtMoney(asIs)
                      )}
                    </td>
                    <td className="text-right font-mono tabular-nums text-success">
                      {saved > 0 ? `-${fmtMoney(saved)}` : "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr className="font-semibold">
                <td
                  colSpan={6}
                  className="border-t border-line-divider px-2 py-3 text-right text-fg-muted"
                >
                  Total
                </td>
                <td className="border-t border-line-divider px-2 py-3 text-right font-mono tabular-nums text-fg">
                  {fmtMoney(totals.asIsCost)}
                </td>
                <td className="border-t border-line-divider px-2 py-3 pr-5 text-right font-mono tabular-nums text-success">
                  <TrendingDown size={12} className="mr-1 inline" />
                  {fmtMoney(totals.savings)}
                </td>
              </tr>
            </tfoot>
          </Table>
          <p className="m-0 border-t border-line-divider px-5 py-3 text-[13px] text-fg-secondary">
            Projected savings{" "}
            <span className="font-mono font-semibold text-success">
              {fmtMoney(totals.savings)}
            </span>
            ,{" "}
            <span className="font-mono">
              {(totals.savedSec / 3600).toFixed(0)}
            </span>{" "}
            hours of work freed up.
          </p>
        </>
      )}
    </Card>
  );
}
