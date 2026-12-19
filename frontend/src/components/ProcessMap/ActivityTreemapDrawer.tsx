import { useEffect, useMemo, useState } from 'react';
import { competitive } from '@/api/client';
import type { ActivityTreemapResponse } from '@/api/client';
import { Drawer, Input } from '@/components/ui';
import { plural } from '@/utils/format';

// ABBYY Timeline-style mid-map treemap drill-down. When a user asks
// "break this activity down by X", we fetch the attribute split and
// render it as a squarified treemap — cells sized by volume, coloured
// by average dwell.
//
// Squarified treemap algorithm: sort by value descending, then greedy-
// fill rows to keep aspect ratios close to 1. ~60 lines, no library.

interface Props {
  eventLogId: string;
  activity: string;
  onClose: () => void;
}

function fmtDur(s: number): string {
  if (s < 60) return `${s.toFixed(0)}s`;
  if (s < 3600) return `${(s / 60).toFixed(0)}m`;
  if (s < 86400) return `${(s / 3600).toFixed(1)}h`;
  return `${(s / 86400).toFixed(1)}d`;
}

type Cell = { label: string; value: number; avg: number | null };
type Rect = { x: number; y: number; w: number; h: number };

function squarify(cells: Cell[], rect: Rect): Array<Cell & { r: Rect }> {
  // Standard squarified treemap — simplified for ~20 cells.
  const total = cells.reduce((s, c) => s + c.value, 0);
  if (total === 0) return [];
  const scale = (rect.w * rect.h) / total;
  const scaled = cells.map((c) => ({ ...c, area: c.value * scale }));
  const out: Array<Cell & { r: Rect }> = [];

  let x = rect.x;
  let y = rect.y;
  let w = rect.w;
  let h = rect.h;
  let i = 0;

  while (i < scaled.length) {
    const short = Math.min(w, h);
    const row: typeof scaled = [];
    let rowSum = 0;
    let bestRatio = Infinity;

    while (i < scaled.length) {
      const next = scaled[i];
      const newSum = rowSum + next.area;
      const rowMax = Math.max(...row.map((r) => r.area), next.area);
      const rowMin = Math.min(...row.map((r) => r.area), next.area);
      const ratio = Math.max(
        (short * short * rowMax) / (newSum * newSum),
        (newSum * newSum) / (short * short * rowMin),
      );
      if (row.length > 0 && ratio > bestRatio) break;
      row.push(next);
      rowSum = newSum;
      bestRatio = ratio;
      i++;
    }

    // Lay out the row along the short axis.
    const rowLen = rowSum / short;
    let cursor = 0;
    for (const cell of row) {
      const cellShort = cell.area / rowLen;
      const r: Rect =
        w >= h
          ? { x, y: y + cursor, w: rowLen, h: cellShort }
          : { x: x + cursor, y, w: cellShort, h: rowLen };
      out.push({ label: cell.label, value: cell.value, avg: cell.avg, r });
      cursor += cellShort;
    }

    if (w >= h) {
      x += rowLen;
      w -= rowLen;
    } else {
      y += rowLen;
      h -= rowLen;
    }
  }
  return out;
}

export default function ActivityTreemapDrawer({ eventLogId, activity, onClose }: Props) {
  const [splitBy, setSplitBy] = useState('org:resource');
  const [data, setData] = useState<ActivityTreemapResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    competitive
      .activityTreemap(eventLogId, activity, splitBy)
      .then(setData)
      .catch((e) => setError(e?.response?.data?.detail ?? 'Failed to load treemap'))
      .finally(() => setLoading(false));
  }, [eventLogId, activity, splitBy]);

  const rects = useMemo(() => {
    if (!data) return [];
    const cells: Cell[] = data.cells
      .sort((a, b) => b.value - a.value)
      .map((c) => ({ label: c.label, value: c.value, avg: c.avg_duration_seconds }));
    return squarify(cells, { x: 0, y: 0, w: 540, h: 320 });
  }, [data]);

  const maxAvg = Math.max(...rects.map((r) => r.avg ?? 0), 1);

  return (
    <Drawer open onClose={onClose} title="Activity breakdown" description={activity} width="lg">
      <div className="mb-4 flex items-center gap-2">
        <Input
          size="sm"
          label="Split by"
          value={splitBy}
          onChange={(e) => setSplitBy(e.target.value)}
          className="w-56"
          controlClassName="font-mono"
        />
      </div>
      {loading ? (
        <p className="text-[13px] text-fg-muted">Loading…</p>
      ) : error ? (
        <p className="text-[13px] text-danger">{error}</p>
      ) : rects.length === 0 ? (
        <p className="text-[13px] text-fg-muted">No data for this split.</p>
      ) : (
        <>
          <p className="mb-2 text-[12px] text-fg-muted">
            Cell area is volume. Colour intensity is the average time from the
            activity to the next step (wait plus work). Hover a cell for exact numbers.
          </p>
          <svg
            viewBox="0 0 540 320"
            width="100%"
            role="img"
            aria-label={`Treemap of ${activity} split by ${splitBy}`}
            className="rounded-lg bg-surface-1"
          >
            {rects.map((r, i) => {
              const intensity = r.avg ? r.avg / maxAvg : 0;
              return (
                <g key={i}>
                  <rect
                    x={r.r.x}
                    y={r.r.y}
                    width={Math.max(0, r.r.w - 1)}
                    height={Math.max(0, r.r.h - 1)}
                    style={{
                      fill: `rgb(var(--c-info) / ${(0.15 + intensity * 0.55).toFixed(2)})`,
                      stroke: 'rgb(var(--c-info))',
                      strokeWidth: 0.5,
                    }}
                  >
                    <title>
                      {r.label}: {plural(r.value, 'event')}
                      {r.avg ? `, avg ${fmtDur(r.avg)} until the next step` : ''}
                    </title>
                  </rect>
                  {r.r.w > 60 && r.r.h > 18 && (
                    <text
                      x={r.r.x + 4}
                      y={r.r.y + 14}
                      fontSize={10}
                      style={{ pointerEvents: 'none', fill: 'rgb(var(--c-fg))' }}
                    >
                      {r.label.slice(0, 22)}
                    </text>
                  )}
                  {r.r.w > 60 && r.r.h > 30 && (
                    <text
                      x={r.r.x + 4}
                      y={r.r.y + 26}
                      fontSize={9}
                      style={{ pointerEvents: 'none', fill: 'rgb(var(--c-fgm))' }}
                    >
                      {r.value} · {r.avg ? fmtDur(r.avg) : '—'}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
        </>
      )}
    </Drawer>
  );
}
