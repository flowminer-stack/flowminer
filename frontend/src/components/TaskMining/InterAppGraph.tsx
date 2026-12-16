import { useEffect, useMemo, useState } from 'react';
import { Card, CardBody, CardHeader } from '@/components/ui';
import { vizColor } from '@/components/viz/vizKit';
import { competitive } from '@/api/client';
import type { InterAppGraphResponse } from '@/api/client';
import ErrorState from '@/components/common/ErrorState';
import { describeApiError } from '@/utils/apiError';

// How people move between applications. Every app is a node and every
// observed switch from A to B is an edge, as thick as the number of
// switches. A plain circle layout, so it needs no graph library.

function fmtDur(s: number): string {
  if (s < 60) return `${s.toFixed(0)}s`;
  if (s < 3600) return `${(s / 60).toFixed(0)}m`;
  return `${(s / 3600).toFixed(1)}h`;
}

export default function InterAppGraph({
  eventLogId,
  appColumn = 'application',
}: {
  eventLogId: string;
  appColumn?: string;
}) {
  const [data, setData] = useState<InterAppGraphResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    competitive
      .interAppGraph(eventLogId, appColumn)
      .then(setData)
      .catch((e) => setError(describeApiError(e, 'Could not load the application graph.').message))
      .finally(() => setLoading(false));
  }, [eventLogId, appColumn]);

  const { positions, size } = useMemo(() => {
    if (!data || data.apps.length === 0) return { positions: new Map(), size: 400 };
    const s = Math.max(380, 80 * Math.ceil(Math.sqrt(data.apps.length * 2)));
    const cx = s / 2;
    const cy = s / 2;
    const r = s / 2 - 50;
    const positions = new Map<string, { x: number; y: number }>();
    data.apps.forEach((app, i) => {
      const angle = (i / data.apps.length) * 2 * Math.PI - Math.PI / 2;
      positions.set(app, { x: cx + r * Math.cos(angle), y: cy + r * Math.sin(angle) });
    });
    return { positions, size: s };
  }, [data]);

  if (loading) return <p className="m-0 text-[13px] text-fg-muted">Loading the app switching graph…</p>;
  if (error) {
    return (
      <Card padding="md">
        <ErrorState compact message={error} />
      </Card>
    );
  }
  if (!data || data.apps.length === 0) {
    return (
      <Card padding="md">
        <p className="m-0 text-[13px] text-fg-muted">
          No application switches in this log. Task mining fills the <code className="font-mono">application</code>{' '}
          column.
        </p>
      </Card>
    );
  }

  const maxCount = Math.max(...data.edges.map((e) => e.count), 1);

  return (
    <Card aria-labelledby="tm-graph-h">
      <CardHeader
        id="tm-graph-h"
        title="Switches between applications"
        subtitle="Thicker lines mean more switches. Hover a line for the average time spent in the first app before switching."
      />
      <CardBody className="overflow-auto">
        <svg width={size} height={size} className="mx-auto block rounded-[10px] bg-surface-1" role="img" aria-label="Application switching graph">
          {data.edges.map((e, i) => {
            const p1 = positions.get(e.source_app);
            const p2 = positions.get(e.target_app);
            if (!p1 || !p2) return null;
            const w = 1 + (e.count / maxCount) * 5;
            return (
              <line
                key={i}
                x1={p1.x}
                y1={p1.y}
                x2={p2.x}
                y2={p2.y}
                style={{ stroke: vizColor.info }}
                strokeWidth={w}
                strokeOpacity={0.5}
              >
                <title>
                  {e.source_app} → {e.target_app} · {e.count} switches · average {fmtDur(e.avg_dwell_seconds)} in {e.source_app} first
                </title>
              </line>
            );
          })}
          {data.apps.map((app) => {
            const p = positions.get(app)!;
            return (
              <g key={app}>
                <circle cx={p.x} cy={p.y} r={18} style={{ fill: vizColor.surface, stroke: vizColor.info }} strokeWidth={1.5} />
                <text x={p.x} y={p.y + 34} textAnchor="middle" fontSize={12} style={{ fill: vizColor.fgSecondary }}>
                  {app}
                </text>
              </g>
            );
          })}
        </svg>
      </CardBody>
    </Card>
  );
}
