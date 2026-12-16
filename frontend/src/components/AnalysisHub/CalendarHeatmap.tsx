import { useMemo, useState } from 'react';
import { analytics as analyticsApi } from '@/api/client';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { RequestProgress } from './analysisKit';
import { AnalysisHeaderActions } from './analysisHeader';
import { SegmentedControl } from '@/components/ui';
import { HeatLegend, VizCard, VizControl, VizNotice, VizStat, fmtInt, heatFill, infoTint } from '@/components/viz/vizKit';

// Calendar (Calendar.dc.html): events by weekday and hour, with the hour and
// day totals in the margins.

interface Props {
  eventLogId: string;
}

interface CalendarResponse {
  matrix: { day: string; values: { hour: number; count: number; share: number }[] }[];
  hours: number[];
  peak_day: string;
  peak_hour: number;
  off_hours_events: number;
  off_hours_share: number;
  time_zone_label?: string;
  time_zone_note?: string;
}

// The browser's own zone, offered next to "as recorded" and UTC.
const BROWSER_TZ = (() => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
})();

const hh = (h: number) => String(h % 24).padStart(2, '0');

export default function CalendarHeatmap({ eventLogId }: Props) {
  // 'source' = the wall-clock time each event was recorded at in the file.
  const [tz, setTz] = useState('source');
  const [sel, setSel] = useState<[number, number] | null>(null);
  const { data, loading, error, retry, elapsedSec } = useAnalysisData<CalendarResponse>(
    eventLogId,
    `calendar_heatmap::${tz}`,
    (id) => analyticsApi.calendarHeatmap(id, tz),
    'Failed to load the calendar',
  );

  const model = useMemo(() => {
    if (!data?.matrix?.length) return null;
    const grid = data.matrix.map((r) => {
      const row = Array<number>(24).fill(0);
      r.values.forEach((v) => {
        if (v.hour >= 0 && v.hour < 24) row[v.hour] = v.count;
      });
      return row;
    });
    const max = Math.max(1, ...grid.flat());
    const dayTotals = grid.map((r) => r.reduce((a, b) => a + b, 0));
    const hourTotals = Array.from({ length: 24 }, (_, h) => grid.reduce((s, r) => s + r[h], 0));
    const total = dayTotals.reduce((a, b) => a + b, 0);
    const busiest = hourTotals.indexOf(Math.max(...hourTotals));
    // On how many days is that same hour the busiest, and how far above a
    // typical hour of the day does it sit?
    const peakDays = grid.filter((r) => r.some((v) => v > 0) && r.indexOf(Math.max(...r)) === busiest).length;
    const sortedHours = [...hourTotals].sort((a, b) => a - b);
    const typical = sortedHours[12] || 1;
    const spike = hourTotals[busiest] / typical;
    const weekend = grid.length >= 7 ? dayTotals[5] + dayTotals[6] : 0;
    return { grid, max, dayTotals, hourTotals, total, busiest, peakDays, spike, weekend };
  }, [data]);

  const clock = (
    <VizControl label="Clock">
      <SegmentedControl
        label="Clock"
        variant="muted"
        value={tz === 'source' || tz === 'UTC' ? tz : 'local'}
        onChange={(v) => {
          setSel(null);
          setTz(v === 'local' ? BROWSER_TZ ?? 'UTC' : v);
        }}
        options={[
          { value: 'source', label: 'As recorded' },
          { value: 'UTC', label: 'UTC' },
          ...(BROWSER_TZ && BROWSER_TZ !== 'UTC'
            ? [{ value: 'local', label: 'My time zone', title: BROWSER_TZ }]
            : []),
        ]}
      />
    </VizControl>
  );

  let body: React.ReactNode;
  if (loading) body = <RequestProgress label="Counting events by weekday and hour" elapsedSec={elapsedSec} />;
  else if (error) body = <ErrorState compact message={error} onRetry={retry} />;
  else if (!data || !model || model.total === 0)
    body = <p className="py-10 text-center text-[13px] text-fg-muted">This log has no events with a time.</p>;
  else {
    const { grid, max, dayTotals, hourTotals, busiest, peakDays, spike } = model;
    const days = data.matrix.map((r) => r.day);
    const [sd, sh] = sel ?? [Math.max(0, days.indexOf(data.peak_day)), data.peak_hour ?? busiest];
    const dayMax = Math.max(1, ...dayTotals);
    const hourMax = Math.max(1, ...hourTotals);
    const cols = '44px repeat(24, minmax(0, 1fr)) 90px';
    const batchy = peakDays >= 5 && spike >= 2;
    body = (
      <>
        <div className="grid grid-cols-[repeat(auto-fit,minmax(220px,1fr))] gap-3">
          <VizStat
            label="Busiest hour"
            value={
              <>
                {hh(busiest)}:00–{hh(busiest + 1)}:00
              </>
            }
            note={
              peakDays >= days.length
                ? 'Every day of the week, weekends included'
                : `The busiest hour on ${peakDays} of ${days.length} days`
            }
          />
          <VizStat
            label="Off-hours events"
            value={fmtInt(data.off_hours_events)}
            unit={`· ${Math.round((data.off_hours_share || 0) * 100)}%`}
            note="Before 06:00 or from 21:00"
          />
          {batchy ? (
            <VizNotice tone="warning" title={<span className="text-[12px] font-normal">Worth checking</span>}>
              <span className="text-[14px] font-medium leading-snug">
                A sharp {hh(busiest)}:00 spike on {peakDays} of {days.length} days, {spike.toFixed(1)}× a typical hour, often
                means events were entered in a batch, not done at that time.
              </span>
            </VizNotice>
          ) : (
            <VizStat
              label="Weekend events"
              value={fmtInt(model.weekend)}
              unit={`· ${Math.round((model.weekend / model.total) * 100)}%`}
              note="Saturday and Sunday"
            />
          )}
        </div>

        <VizCard label="Weekday by hour" className="px-[18px] py-4">
          <div className="overflow-x-auto">
            <div className="flex min-w-[860px] flex-col gap-[3px]">
              <div className="grid h-[54px] items-end gap-[3px]" style={{ gridTemplateColumns: cols }} aria-hidden>
                <span />
                {hourTotals.map((v, h) => (
                  <span
                    key={h}
                    title={`${hh(h)}:00, ${fmtInt(v)} events`}
                    className="block rounded-t-sm"
                    style={{ height: Math.max(2, Math.round((v / hourMax) * 48)), background: infoTint(28) }}
                  />
                ))}
                <span className="pl-2 text-[11px] text-fg-muted">Per day</span>
              </div>
              {grid.map((row, di) => (
                <div key={days[di]} className="grid items-center gap-[3px]" style={{ gridTemplateColumns: cols }}>
                  <span className="text-[12px] font-medium text-fg-secondary">{days[di]}</span>
                  {row.map((v, h) => {
                    const on = di === sd && h === sh;
                    return (
                      <button
                        key={h}
                        type="button"
                        aria-pressed={on}
                        aria-label={`${days[di]} ${hh(h)}:00, ${fmtInt(v)} events`}
                        title={`${days[di]} ${hh(h)}:00, ${fmtInt(v)} events`}
                        onClick={() => setSel([di, h])}
                        className="h-7 rounded p-0 hover:outline hover:outline-[1.5px] hover:-outline-offset-1 hover:outline-fg focus-visible:outline-2 focus-visible:outline-accent"
                        style={{
                          background: heatFill(Math.sqrt(v / max)),
                          boxShadow: on ? '0 0 0 2px rgb(var(--c-fg))' : undefined,
                        }}
                      />
                    );
                  })}
                  <span className="flex items-center gap-1.5 pl-2">
                    <span
                      aria-hidden
                      className="h-2 rounded-sm"
                      style={{ width: Math.round((dayTotals[di] / dayMax) * 40), background: infoTint(45) }}
                    />
                    <span className="font-mono text-[11px] text-fg-secondary">{fmtInt(dayTotals[di])}</span>
                  </span>
                </div>
              ))}
              <div className="grid gap-[3px] pt-1" style={{ gridTemplateColumns: cols }} aria-hidden>
                <span />
                {hourTotals.map((_, h) => (
                  <span key={h} className="text-center font-mono text-[10.5px] text-fg-muted">
                    {h % 3 === 0 ? hh(h) : ''}
                  </span>
                ))}
                <span />
              </div>
            </div>
          </div>
          <div className="mt-3.5 flex flex-wrap items-center gap-x-4 gap-y-2.5 border-t border-line-divider pt-3 text-[13px]">
            <span className="font-semibold text-fg" aria-live="polite">
              {days[sd]} {hh(sh)}:00–{hh(sh + 1)}:00
            </span>
            <span className="font-mono text-fg">{fmtInt(grid[sd]?.[sh] ?? 0)} events</span>
            <span className="ml-auto">
              <HeatLegend low="Fewer" high="More" />
            </span>
          </div>
        </VizCard>
        <p className="m-0 text-[12px] text-fg-muted">
          Hours are <span className="text-fg-secondary">{data.time_zone_label ?? 'UTC'}</span>.
          {data.time_zone_note ? ` ${data.time_zone_note}` : ''}
        </p>
      </>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <AnalysisHeaderActions>{clock}</AnalysisHeaderActions>
      {body}
    </div>
  );
}
