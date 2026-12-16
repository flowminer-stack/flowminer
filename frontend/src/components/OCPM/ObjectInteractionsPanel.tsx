import type { ObjectInteractionsResponse } from '@/types';
import { Table, num } from '@/components/ui';
import { HeatLegend, heatFill, heatText } from '@/components/viz/vizKit';
import { formatNumber, intensity } from './shared';
import { TypeLabel } from './TypeLabel';

// ─── Object Interactions Panel ────────────────────────────────────────────────

export default function ObjectInteractionsPanel({
  data,
  objectTypes,
}: {
  data: ObjectInteractionsResponse;
  objectTypes: string[];
}) {
  if (data.interactions.length === 0) {
    return <p className="m-0 py-4 text-center text-[13px] text-fg-muted">No two object types share an event.</p>;
  }

  const typesInvolved = Array.from(new Set(data.interactions.flatMap((i) => [i.type_a, i.type_b]))).sort();

  // The API lists each pair of types once (type_a <= type_b), so the matrix
  // is symmetric: both cells of a pair show the same count. The diagonal is
  // pairs of objects of the same type.
  const countMap = new Map<string, number>();
  const maxCount = Math.max(...data.interactions.map((i) => i.interaction_count), 1);
  for (const interaction of data.interactions) {
    countMap.set(`${interaction.type_a}|||${interaction.type_b}`, interaction.interaction_count);
  }
  const getCount = (a: string, b: string) => countMap.get(`${a}|||${b}`) ?? countMap.get(`${b}|||${a}`) ?? 0;

  return (
    <div className="flex flex-col gap-2">
      <Table minWidth={160 + typesInvolved.length * 90}>
        <thead>
          <tr>
            <th scope="col">Type</th>
            {typesInvolved.map((t) => (
              <th key={t} scope="col" className={num}>
                <TypeLabel types={objectTypes} type={t} maxWidth={90} className="justify-end" />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {typesInvolved.map((rowType) => (
            <tr key={rowType}>
              <th scope="row">
                <TypeLabel types={objectTypes} type={rowType} />
              </th>
              {typesInvolved.map((colType) => {
                const count = getCount(rowType, colType);
                const t = intensity(count, maxCount);
                return (
                  <td
                    key={colType}
                    className={num}
                    style={count > 0 ? { backgroundColor: heatFill(t), color: heatText(t) } : undefined}
                    title={count > 0 ? `${rowType} and ${colType}: ${count.toLocaleString()} object pairs share an event` : undefined}
                  >
                    {count > 0 ? formatNumber(count) : <span className="text-fg-muted">-</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </Table>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="m-0 text-[12px] text-fg-muted">
          Each cell counts pairs of objects that share an event, once per event. Total{' '}
          <span className="font-mono">{formatNumber(data.total_interactions)}</span>.
        </p>
        <HeatLegend low="Fewer" high="More" />
      </div>
    </div>
  );
}
