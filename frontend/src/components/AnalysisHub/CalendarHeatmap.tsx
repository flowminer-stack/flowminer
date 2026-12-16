import { useState } from 'react';
import { analytics as analyticsApi } from '@/api/client';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import LoadingSpinner from '@/components/common/LoadingSpinner';

interface Props {
  eventLogId: string;
}

function heatColor(share: number): string {
  // 0..max -> transparent -> accent
  const intensity = Math.min(1, share * 20);
  return `rgba(6, 182, 212, ${intensity})`;
}

// The browser's own zone, offered next to "as recorded" and UTC.
const BROWSER_TZ = (() => {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
})();

export default function CalendarHeatmap({ eventLogId }: Props) {
  // 'source' = the wall-clock time each event was recorded at in the file.
  const [tz, setTz] = useState('source');
  const { data, loading, error, retry } = useAnalysisData<any>(
    eventLogId,
    `calendar_heatmap::${tz}`,
    (id) => analyticsApi.calendarHeatmap(id, tz),
    'Failed to load calendar heatmap',
  );

  const clockPicker = (
    <label className="flex items-center gap-2 text-[11px] text-fg-muted">
      Clock
      <select value={tz} onChange={(e) => setTz(e.target.value)} className="input py-1 text-[11px]">
        <option value="source">As recorded in the log</option>
        <option value="UTC">UTC</option>
        {BROWSER_TZ && BROWSER_TZ !== 'UTC' && <option value={BROWSER_TZ}>{BROWSER_TZ} (this browser)</option>}
      </select>
    </label>
  );

  if (loading)
    return (
      <div className="flex items-center justify-center py-16">
        <LoadingSpinner size="md" />
      </div>
    );
  if (error) return <ErrorState compact message={error} onRetry={retry} />;
  if (!data) return <p className="py-10 text-center text-[12px] text-fg-muted">No data</p>;

  const clockLabel = data.time_zone_label ?? 'UTC';

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[11px] text-fg-muted">
          Hours are <span className="text-fg">{clockLabel}</span>.
          {data.time_zone_note ? ` ${data.time_zone_note}` : ''}
        </p>
        {clockPicker}
      </div>
      <p className="text-[11px] text-fg-muted">
        Event activity by day of week and hour of day. Peak:{' '}
        <span className="text-fg">
          {data.peak_day} at {data.peak_hour}:00
        </span>
        . Off-hours events: <span className="text-fg">{data.off_hours_events.toLocaleString()}</span> (
        {Math.round((data.off_hours_share || 0) * 100)}%, before 06:00 or from 21:00)
      </p>

      <div className="overflow-x-auto">
        <table className="text-[10px]">
          <thead>
            <tr>
              <th></th>
              {data.hours.map((h: number) => (
                <th key={h} className="w-5 px-0.5 text-center text-fg-faint">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.matrix.map((row: any) => (
              <tr key={row.day}>
                <td className="pr-2 text-[11px] text-fg-muted">{row.day}</td>
                {row.values.map((v: any) => (
                  <td
                    key={`${row.day}-${v.hour}`}
                    className="h-5 w-5 rounded-sm"
                    style={{ background: heatColor(v.share) }}
                    title={`${row.day} ${v.hour}:00 (${clockLabel}): ${v.count} events`}
                  />
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
