import { useState } from 'react';
import { Play } from 'lucide-react';
import { analytics as analyticsApi } from '@/api/client';
import { Button, Textarea } from '@/components/ui';
import { useAuthStore, useWriteLock } from '@/store/authStore';
import { AnalysisCard, Note, RequestError } from './analysisKit';
import { pluralWord } from '@/utils/format';

interface Props {
  eventLogId: string;
}

const SAMPLE_QUERY =
  'SELECT "concept:name" AS activity, COUNT(*) AS events\nFROM log\nGROUP BY "concept:name"\nORDER BY events DESC\nLIMIT 20';

export default function SqlSandbox({ eventLogId }: Props) {
  const [query, setQuery] = useState(SAMPLE_QUERY);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // Viewers may run queries. The public demo may not: the backend refuses
  // /analytics/sql-sandbox there, since a slow query would stall the API.
  const demoMode = useAuthStore((s) => s.demoMode);
  const writeLock = useWriteLock();
  const lock = demoMode ? writeLock : null;

  const run = async () => {
    if (lock) return;
    setLoading(true);
    setError(null);
    try {
      const r = await analyticsApi.sqlSandbox({ event_log_id: eventLogId, query, limit: 1000 });
      setResult(r);
    } catch (e: any) {
      setError(e?.response?.data?.detail || 'Query failed');
      setResult(null);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex flex-col gap-3.5">
      <Note>
        Run read-only SELECT queries against the event log, exposed as the table{' '}
        <code className="rounded bg-tint px-1 font-mono text-[12px] text-fg">log</code>.
      </Note>

      <AnalysisCard
        title="Query"
        action={
          <Button variant="primary" size="sm" icon={<Play size={14} />} onClick={run} lockReason={lock} disabled={loading}>
            {loading ? 'Running…' : 'Run query'}
          </Button>
        }
      >
        <Textarea
          aria-label="SQL query"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          rows={7}
          controlClassName="font-mono"
          spellCheck={false}
        />
      </AnalysisCard>

      {error && <RequestError message={String(error)} onRetry={run} />}

      {result && (
        <AnalysisCard
          title="Result"
          subtitle={
            <>
              <span className="font-mono">{result.row_count}</span> {pluralWord(result.row_count, 'row')} returned
              {result.truncated && ', cut off at the row limit'}
              {result.rows.length > 200 && '. The first 200 are shown'}.
            </>
          }
          padded={false}
        >
          <div className="max-h-[520px] overflow-auto">
            <table className="fm-table">
              <thead>
                <tr>
                  {result.columns.map((c: string) => (
                    <th key={c} scope="col" className="whitespace-nowrap">{c}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.rows.slice(0, 200).map((row: any, i: number) => (
                  <tr key={i}>
                    {result.columns.map((c: string) => (
                      <td key={c} className="whitespace-nowrap font-mono text-[12.5px] text-fg-secondary">
                        {String(row[c] ?? '')}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </AnalysisCard>
      )}
    </div>
  );
}
