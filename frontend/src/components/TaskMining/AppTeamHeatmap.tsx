import { useEffect, useState } from 'react';
import { Card, CardHeader, Table, num } from '@/components/ui';
import { HeatLegend, heatFill, heatText } from '@/components/viz/vizKit';
import { competitive } from '@/api/client';
import type { AppTeamHeatmapResponse } from '@/api/client';
import ErrorState from '@/components/common/ErrorState';
import { describeApiError } from '@/utils/apiError';

// Heatmap of time spent: one row per team or resource, one column per
// application. The darkest cells are where most time goes.

function fmtDur(s: number): string {
  if (s < 60) return `${s.toFixed(0)}s`;
  if (s < 3600) return `${(s / 60).toFixed(0)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(1)}h`;
  return `${(s / 86400).toFixed(1)}d`;
}

export default function AppTeamHeatmap({ eventLogId }: { eventLogId: string }) {
  const [data, setData] = useState<AppTeamHeatmapResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    competitive
      .appTeamHeatmap(eventLogId)
      .then(setData)
      .catch((e) => setError(describeApiError(e, 'Could not load the team heatmap.').message))
      .finally(() => setLoading(false));
  }, [eventLogId]);

  if (loading) return <p className="m-0 text-[13px] text-fg-muted">Loading the team heatmap…</p>;
  if (error) {
    return (
      <Card padding="md">
        <ErrorState compact message={error} />
      </Card>
    );
  }
  if (!data || data.teams.length === 0) return null;

  const maxSec = Math.max(...data.cells.map((c) => c.seconds), 1);
  const cellFor = (team: string, app: string) => data.cells.find((c) => c.team === team && c.app === app);

  return (
    <Card aria-labelledby="tm-heat-h">
      <CardHeader
        id="tm-heat-h"
        title="Time per team and application"
        subtitle="An event's time is the gap to the next event in its case, so it includes waiting."
        action={<HeatLegend low="Less" high="More" />}
      />
      <Table minWidth={200 + data.apps.length * 110}>
        <thead>
          <tr>
            <th scope="col">Team</th>
            {data.apps.map((a) => (
              <th key={a} scope="col" className={num}>{a}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.teams.map((t) => (
            <tr key={t}>
              <th scope="row">{t}</th>
              {data.apps.map((a) => {
                const cell = cellFor(t, a);
                if (!cell) return <td key={a} className={`${num} text-fg-muted`}>-</td>;
                const v = cell.seconds / maxSec;
                return (
                  <td
                    key={a}
                    className={num}
                    style={{ backgroundColor: heatFill(v), color: heatText(v) }}
                    title={`${cell.seconds.toFixed(0)}s`}
                  >
                    {fmtDur(cell.seconds)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </Table>
    </Card>
  );
}
