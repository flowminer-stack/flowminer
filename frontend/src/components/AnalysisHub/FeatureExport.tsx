import { mining as miningApi } from '@/api/client';
import type { FeatureExportResponse } from '@/types';
import { Download } from 'lucide-react';
import { Button, EmptyState } from '@/components/ui';
import { AnalysisCard, Note, RequestError, RequestProgress } from './analysisKit';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { csvCell } from '@/utils/csv';

interface Props { eventLogId: string; }

function toCsv(columns: string[], rows: Record<string, unknown>[]): string {
  const header = columns.map(csvCell).join(',');
  const body = rows.map((r) => columns.map((c) => csvCell(r[c])).join(',')).join('\n');
  return `${header}\n${body}`;
}

export default function FeatureExport({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<FeatureExportResponse>(
    eventLogId, 'features', miningApi.getFeatures, 'Failed to load feature data',
    { applyFilters: true },
  );

  const downloadCsv = () => {
    if (!data) return;
    const csv = toCsv(data.columns, data.rows);
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `features_${eventLogId}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (loading) return <RequestProgress label="Building the per-case features" elapsedSec={0} />;
  if (error) return <RequestError message={error} onRetry={retry} />;
  if (!data) return null;

  const previewRows = data.rows.slice(0, 10);

  return (
    <div className="flex flex-col gap-3.5">
      <Note>
        Features worked out per case, for machine learning or BI tools. Download them as CSV.
      </Note>
      {data.sampled && data.sample_note && <Note>{data.sample_note}</Note>}
      <AnalysisCard
        title="Case feature matrix"
        subtitle={
          <>
            <span className="font-mono">{data.total_cases.toLocaleString()}</span> cases by{' '}
            <span className="font-mono">{data.columns.length}</span> features.
            {data.total_cases > 10 && ' The preview shows the first 10 rows.'}
          </>
        }
        action={
          <Button variant="primary" size="sm" icon={<Download size={14} />} onClick={downloadCsv} disabled={data.columns.length === 0}>
            Download CSV
          </Button>
        }
        padded={false}
      >
        {data.columns.length === 0 ? (
          <EmptyState variant="inline" title="No feature columns" description="FlowMiner found no features to export for this log." />
        ) : (
          <div className="overflow-x-auto">
            <table className="fm-table">
              <thead>
                <tr>
                  {data.columns.map((col) => (
                    <th key={col} scope="col" className="whitespace-nowrap" title={col}>
                      {col.length > 18 ? col.slice(0, 18) + '…' : col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {previewRows.length === 0 ? (
                  <tr><td colSpan={data.columns.length} className="py-6 text-center text-fg-muted">No rows available.</td></tr>
                ) : previewRows.map((row, i) => (
                  <tr key={i}>
                    {data.columns.map((col) => {
                      const val = row[col];
                      const s = val === null || val === undefined ? '-' : String(val);
                      return (
                        <td key={col} className="whitespace-nowrap font-mono text-[12.5px] text-fg-secondary" title={s}>
                          {s.length > 16 ? s.slice(0, 16) + '…' : s}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </AnalysisCard>
    </div>
  );
}
