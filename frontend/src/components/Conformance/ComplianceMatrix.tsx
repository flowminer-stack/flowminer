import { useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import clsx from 'clsx';
import { Card, Input, Table } from '@/components/ui';
import { competitive } from '@/api/client';
import type { ComplianceMatrixResponse } from '@/api/client';
import { plural } from '@/utils/format';

// Minit / ARIS style compliance matrix: rules × segments heatmap of
// pass rates. Lets users pick which attribute to segment cases by
// (the column must exist in the log).

export default function ComplianceMatrix({
  eventLogId,
  defaultSegment = 'org:resource',
}: {
  eventLogId: string;
  defaultSegment?: string;
}) {
  const [segment, setSegment] = useState(defaultSegment);
  const [data, setData] = useState<ComplianceMatrixResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoading(true);
    setError(null);
    competitive
      .complianceMatrix(eventLogId, segment)
      .then(setData)
      .catch((e) => {
        setError(
          e?.response?.data?.detail ??
            'Failed to compute the matrix. Check the segment column.',
        );
        setData(null);
      })
      .finally(() => setLoading(false));
  }, [eventLogId, segment]);

  const cellFor = (rule: string, seg: string) =>
    data?.cells.find((c) => c.rule === rule && c.segment === seg) ?? null;

  const colorForRate = (rate: number) => {
    if (rate >= 0.95) return 'bg-success/20 text-success';
    if (rate >= 0.8) return 'bg-success/10 text-success';
    if (rate >= 0.6) return 'bg-warning/10 text-warning';
    return 'bg-danger/15 text-danger';
  };

  return (
    <Card padding="md" className="h-full">
      <div className="mb-1.5 flex items-center gap-2">
        <ShieldCheck size={15} className="text-fg-secondary" aria-hidden />
        <h2 className="text-[15px] font-semibold text-fg">Compliance by team</h2>
      </div>
      <p className="text-[13px] leading-normal text-fg-secondary">
        Rule pass rate per segment. Each cell shows the share of the segment's cases
        that meet the rule; red marks concentrated non-compliance. A case belongs to
        the segment of its first non-empty value in the chosen column.
      </p>
      <div className="mt-3">
        <Input
          id="cm-segment"
          label="Segment by column"
          size="sm"
          type="text"
          value={segment}
          onChange={(e) => setSegment(e.target.value)}
          className="w-56"
          controlClassName="font-mono"
          placeholder="e.g. org:resource"
        />
      </div>
      {loading ? (
        <p className="mt-4 text-[12px] text-fg-muted">Building matrix…</p>
      ) : error ? (
        <p className="mt-4 text-[12px] text-danger">{error}</p>
      ) : data && data.segments.length > 0 ? (
        <>
        {((data.total_segments ?? 0) > data.segments.length || (data.cases_without_segment ?? 0) > 0) && (
          <p className="mt-3 text-[12px] text-fg-muted">
            {(data.total_segments ?? 0) > data.segments.length
              ? `Showing the ${data.segments.length} largest of ${data.total_segments} segments. `
              : ''}
            {(data.cases_without_segment ?? 0) > 0
              ? data.cases_without_segment === 1
                ? '1 case has no value in this column and is not counted.'
                : `${plural(data.cases_without_segment!, 'case')} ${data.cases_without_segment === 1 ? 'has' : 'have'} no value in this column and are not counted.`
              : ''}
          </p>
        )}
        <div className="mt-4 rounded-lg border border-line">
          <Table minWidth={480}>
            <thead>
              <tr>
                <th>Rule</th>
                {data.segments.map((s) => (
                  <th key={s}>{s}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rules.map((r) => (
                <tr key={r}>
                  <th scope="row" className="font-normal">{r}</th>
                  {data.segments.map((s) => {
                    const cell = cellFor(r, s);
                    if (!cell) return <td key={s} className="text-fg-muted">–</td>;
                    return (
                      <td
                        key={s}
                        className={clsx('text-center font-mono font-semibold', colorForRate(cell.pass_rate))}
                        title={`${plural(cell.cases, 'case')}`}
                      >
                        {(cell.pass_rate * 100).toFixed(0)}%
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </Table>
        </div>
        </>
      ) : (
        <p className="mt-4 text-[12px] text-fg-muted">No data for this segment.</p>
      )}
    </Card>
  );
}
