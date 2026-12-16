import { useEffect, useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import clsx from 'clsx';
import { competitive } from '@/api/client';
import type { ComplianceMatrixResponse } from '@/api/client';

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
    <div className="card h-full px-[18px] py-4">
      <div className="mb-1.5 flex items-center gap-2">
        <ShieldCheck size={15} className="text-fg-secondary" aria-hidden />
        <h2 className="text-[15px] font-semibold text-fg">Compliance by team</h2>
      </div>
      <p className="text-[13px] leading-normal text-fg-secondary">
        Rule pass rate per segment. Each cell shows the share of the segment's cases
        that meet the rule; red marks concentrated non-compliance. A case belongs to
        the segment of its first non-empty value in the chosen column.
      </p>
      <div className="mt-3 flex items-center gap-2 text-[12px]">
        <label htmlFor="cm-segment" className="text-fg-muted">Segment by column</label>
        <input
          id="cm-segment"
          type="text"
          value={segment}
          onChange={(e) => setSegment(e.target.value)}
          className="input w-48 py-1 font-mono text-[12px]"
          placeholder="e.g. org:resource"
        />
      </div>
      {loading ? (
        <p className="mt-4 text-[11px] text-fg-muted">Building matrix…</p>
      ) : error ? (
        <p className="mt-4 text-[11px] text-danger">{error}</p>
      ) : data && data.segments.length > 0 ? (
        <>
        {((data.total_segments ?? 0) > data.segments.length || (data.cases_without_segment ?? 0) > 0) && (
          <p className="mt-3 text-[11px] text-fg-faint">
            {(data.total_segments ?? 0) > data.segments.length
              ? `Showing the ${data.segments.length} largest of ${data.total_segments} segments. `
              : ''}
            {(data.cases_without_segment ?? 0) > 0
              ? data.cases_without_segment === 1
                ? '1 case has no value in this column and is not counted.'
                : `${data.cases_without_segment!.toLocaleString()} cases have no value in this column and are not counted.`
              : ''}
          </p>
        )}
        <div className="mt-4 overflow-auto rounded-lg border border-line">
          <table className="min-w-full text-[11px]">
            <thead>
              <tr className="border-b border-line bg-surface-1">
                <th className="sticky left-0 bg-surface-1 px-3 py-2 text-left font-semibold text-fg-faint">
                  Rule
                </th>
                {data.segments.map((s) => (
                  <th key={s} className="px-3 py-2 text-left font-semibold text-fg-faint">
                    {s}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rules.map((r, ri) => (
                <tr key={r} className={ri % 2 === 0 ? 'bg-surface-0' : 'bg-surface-1'}>
                  <td className="sticky left-0 bg-surface-0 px-3 py-1.5 text-fg">{r}</td>
                  {data.segments.map((s) => {
                    const cell = cellFor(r, s);
                    if (!cell)
                      return (
                        <td key={s} className="px-3 py-1.5 text-fg-ghost">—</td>
                      );
                    return (
                      <td
                        key={s}
                        className={clsx(
                          'px-3 py-1.5 text-center font-semibold',
                          colorForRate(cell.pass_rate),
                        )}
                        title={`${cell.cases} cases`}
                      >
                        {(cell.pass_rate * 100).toFixed(0)}%
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        </>
      ) : (
        <p className="mt-4 text-[11px] text-fg-muted">No data for this segment.</p>
      )}
    </div>
  );
}
