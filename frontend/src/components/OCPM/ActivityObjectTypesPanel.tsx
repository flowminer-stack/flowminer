import type { ActivityObjectTypesResponse } from '@/types';
import { Table, num } from '@/components/ui';
import { HeatLegend, heatFill, heatText } from '@/components/viz/vizKit';
import { formatNumber, intensity } from './shared';
import { TypeLabel } from './TypeLabel';

// ─── Activity × Object Type Panel ────────────────────────────────────────────

export default function ActivityObjectTypesPanel({
  data,
  objectTypes,
}: {
  data: ActivityObjectTypesResponse;
  objectTypes: string[];
}) {
  if (data.activities.length === 0) {
    return <p className="m-0 py-4 text-center text-[13px] text-fg-muted">No activities to show.</p>;
  }

  const colTypes =
    objectTypes.length > 0
      ? objectTypes
      : Array.from(new Set(data.activities.flatMap((a) => Object.keys(a.object_types)))).sort();

  const maxInCol = new Map<string, number>();
  for (const colType of colTypes) {
    const vals = data.activities.map((a) => a.object_types[colType] ?? 0);
    maxInCol.set(colType, Math.max(...vals, 1));
  }

  return (
    <div className="flex flex-col gap-2">
      <Table minWidth={260 + colTypes.length * 90}>
        <thead>
          <tr>
            <th scope="col">Activity</th>
            <th scope="col" className={num}>Events</th>
            {colTypes.map((t) => (
              <th key={t} scope="col" className={num}>
                <TypeLabel types={objectTypes} type={t} maxWidth={90} className="justify-end" />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.activities.map((row) => (
            <tr key={row.activity}>
              <th scope="row" className="whitespace-nowrap">{row.activity}</th>
              <td className={num}>{formatNumber(row.total_events)}</td>
              {colTypes.map((colType) => {
                const val = row.object_types[colType] ?? 0;
                const t = intensity(val, maxInCol.get(colType) ?? 1);
                return (
                  <td
                    key={colType}
                    className={num}
                    style={val > 0 ? { backgroundColor: heatFill(t), color: heatText(t) } : undefined}
                  >
                    {val > 0 ? (
                      val.toLocaleString(undefined, { maximumFractionDigits: 2 })
                    ) : (
                      <span className="text-fg-muted">-</span>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </Table>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="m-0 text-[12px] text-fg-muted">
          Each cell is the average number of objects of that type per event of the activity. Events without an object of
          the type count as 0. Shading is per column.
        </p>
        <HeatLegend low="Fewer" high="More" />
      </div>
    </div>
  );
}
