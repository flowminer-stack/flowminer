import { useEffect, useState, useMemo } from 'react';
import { useParams } from 'react-router-dom';
import { GitCompare, GitCompareArrows } from 'lucide-react';
import clsx from 'clsx';
import { useActiveProcessFilter } from '@/store/filterStore';
import { useEventLogData } from '@/hooks/useProcessMining';
import { mining } from '@/api/client';
import FilterScopeNotice from '@/components/common/FilterScopeNotice';
import ErrorState from '@/components/common/ErrorState';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { VizPageHeader } from '@/components/viz/vizKit';
import { Button, ButtonLink, Card, CardHeader, EmptyState, Page, Pill, Table, num, type PillTone } from '@/components/ui';
import { formatDuration } from '@/utils/format';
import type { ComparisonResponse, ComparisonEdge } from '@/types';

const STATUS: Record<string, { label: string; tone: PillTone }> = {
  added: { label: 'Only in B', tone: 'success' },
  removed: { label: 'Only in A', tone: 'accent' },
  increased: { label: 'More in B', tone: 'info' },
  decreased: { label: 'Fewer in B', tone: 'warning' },
  unchanged: { label: 'Same', tone: 'neutral' },
};

/** Row limit before "Show all". */
const EDGE_ROWS = 15;

function statLabel(key: string): string {
  const s = key.replace(/_/g, ' ').replace(/\bseconds?\b/, '').trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function statValue(key: string, v: number): string {
  if (/duration|time/.test(key)) return formatDuration(v);
  return Number.isInteger(v) ? v.toLocaleString('en-US') : v.toFixed(2);
}

function relChange(a: number, b: number): string {
  if (a === 0) return b === 0 ? '0%' : 'new';
  const v = Math.round(((b - a) / a) * 1000) / 10;
  return `${v > 0 ? '+' : ''}${v}%`;
}

const inputClass =
  'h-9 w-full rounded-lg border border-line-strong bg-surface-2 px-3 text-[13px] text-fg placeholder:text-fg-muted focus:border-ink focus:outline-none';

export default function ComparisonPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const { eventLog, preview } = useEventLogData(eventLogId);

  const [splitAttribute, setSplitAttribute] = useState('');
  const [valueA, setValueA] = useState('');
  const [valueB, setValueB] = useState('');
  const [result, setResult] = useState<ComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);

  // Columns a log can be split by. The case id and timestamp make poor groups,
  // so they go last.
  const availableColumns = useMemo(() => {
    if (!preview) return [];
    const skip = new Set([eventLog?.case_id_column, eventLog?.timestamp_column].filter(Boolean));
    return [...preview.columns].sort((a, b) => Number(skip.has(a)) - Number(skip.has(b)));
  }, [preview, eventLog]);

  useEffect(() => {
    if (availableColumns.length > 0 && !splitAttribute) setSplitAttribute(availableColumns[0]);
  }, [availableColumns, splitAttribute]);

  // Values seen in the preview rows, offered as suggestions.
  const suggestions = useMemo(() => {
    if (!preview || !splitAttribute) return [];
    const seen = new Map<string, number>();
    for (const row of preview.sample_rows) {
      const v = row[splitAttribute];
      if (v === null || v === undefined || v === '') continue;
      const s = String(v);
      seen.set(s, (seen.get(s) ?? 0) + 1);
    }
    return [...seen.entries()].sort((a, b) => b[1] - a[1]).slice(0, 30).map(([v]) => v);
  }, [preview, splitAttribute]);

  // The filter chips scope both groups (A-007).
  const filters = useActiveProcessFilter(eventLogId);

  const handleCompare = async () => {
    if (!eventLogId || !splitAttribute || !valueA || !valueB) return;
    setLoading(true);
    setError(null);
    setResult(null);
    setShowAll(false);
    try {
      const res = await mining.compare(
        {
          event_log_id: eventLogId,
          split_attribute: splitAttribute,
          split_value_a: valueA,
          split_value_b: valueB,
        },
        filters,
      );
      setResult(res);
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
      setError(typeof detail === 'string' ? detail : e instanceof Error ? e.message : 'Comparison failed');
    } finally {
      setLoading(false);
    }
  };

  const edgeSummary = useMemo(() => {
    if (!result) return null;
    const count = (s: string[]) => result.edges.filter((e) => s.includes(e.status)).length;
    return { added: count(['added']), removed: count(['removed']), changed: count(['increased', 'decreased']) };
  }, [result]);

  // Biggest changes first.
  const edges = useMemo<ComparisonEdge[]>(
    () => [...(result?.edges ?? [])].sort((a, b) => Math.abs(b.diff) - Math.abs(a.diff)),
    [result],
  );

  const canCompare = !!splitAttribute && !!valueA && !!valueB;
  const statKeys = result ? [...new Set([...Object.keys(result.stats_a), ...Object.keys(result.stats_b)])] : [];

  return (
    <Page width="narrow" gap="md">
      <VizPageHeader
        eventLogId={eventLogId ?? ''}
        title="Compare two groups"
        subtitle="Split this log by an attribute and see which paths only one group takes."
        actions={
          eventLogId ? (
            <ButtonLink to={`/compare-logs/${eventLogId}`} icon={<GitCompareArrows size={15} />}>
              Compare with another log
            </ButtonLink>
          ) : undefined
        }
      />
      <FilterScopeNotice eventLogId={eventLogId} applied className="mt-0" />

      <Card aria-labelledby="cmp-setup-h">
        <CardHeader
          id="cmp-setup-h"
          title="Groups"
          subtitle="A group holds every case with at least one event where the attribute has that value. A case can be in both."
        />
        <form
          className="flex flex-wrap items-end gap-3 px-5 py-4"
          onSubmit={(e) => {
            e.preventDefault();
            handleCompare();
          }}
        >
          <label className="flex min-w-[180px] flex-1 flex-col gap-1.5">
            <span className="text-[12px] text-fg-muted">Split by</span>
            <select
              value={splitAttribute}
              onChange={(e) => {
                setSplitAttribute(e.target.value);
                setValueA('');
                setValueB('');
              }}
              className={clsx(inputClass, 'font-mono')}
            >
              {availableColumns.length === 0 && <option value="">Loading columns…</option>}
              {availableColumns.map((col) => (
                <option key={col} value={col}>
                  {col}
                </option>
              ))}
            </select>
          </label>
          <label className="flex min-w-[160px] flex-1 flex-col gap-1.5">
            <span className="text-[12px] text-fg-muted">Group A value</span>
            <input
              list="cmp-values"
              value={valueA}
              onChange={(e) => setValueA(e.target.value)}
              placeholder={suggestions[0] ? `e.g. ${suggestions[0]}` : 'Value'}
              className={inputClass}
            />
          </label>
          <label className="flex min-w-[160px] flex-1 flex-col gap-1.5">
            <span className="text-[12px] text-fg-muted">Group B value</span>
            <input
              list="cmp-values"
              value={valueB}
              onChange={(e) => setValueB(e.target.value)}
              placeholder={suggestions[1] ? `e.g. ${suggestions[1]}` : 'Value'}
              className={inputClass}
            />
          </label>
          <datalist id="cmp-values">
            {suggestions.map((v) => (
              <option key={v} value={v} />
            ))}
          </datalist>
          <Button type="submit" variant="primary" disabled={!canCompare || loading}>
            {loading ? 'Comparing…' : 'Compare'}
          </Button>
        </form>
        {suggestions.length > 1 && (
          <div className="flex flex-wrap items-center gap-1.5 border-t border-line-divider px-5 py-3 text-[12px] text-fg-muted">
            <span>Values in the first rows:</span>
            {suggestions.slice(0, 8).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => (!valueA || valueB ? (setValueA(v), setValueB('')) : setValueB(v))}
                className="rounded-full border border-line-strong bg-surface-2 px-2 py-0.5 font-mono text-[12px] text-fg-secondary hover:text-fg"
                title="Use as group A, then as group B"
              >
                {v}
              </button>
            ))}
          </div>
        )}
      </Card>

      {error && <ErrorState message={error} onRetry={handleCompare} compact />}
      {loading && <LoadingSpinner size="md" text="Comparing the two groups…" />}

      {result && !loading && (
        <>
          <Card aria-labelledby="cmp-stats-h">
            <CardHeader id="cmp-stats-h" title="Key numbers" />
            <Table minWidth={520}>
              <thead>
                <tr>
                  <th scope="col">Measure</th>
                  <th scope="col" className="!text-right">
                    A · <span className="font-mono">{valueA}</span>
                  </th>
                  <th scope="col" className="!text-right">
                    B · <span className="font-mono">{valueB}</span>
                  </th>
                  <th scope="col" className="!text-right">
                    B against A
                  </th>
                </tr>
              </thead>
              <tbody>
                {statKeys.map((k) => {
                  const a = result.stats_a[k] ?? 0;
                  const b = result.stats_b[k] ?? 0;
                  return (
                    <tr key={k}>
                      <th scope="row">{statLabel(k)}</th>
                      <td className={num}>{statValue(k, a)}</td>
                      <td className={num}>{statValue(k, b)}</td>
                      <td className={clsx(num, 'text-fg-secondary')}>{relChange(a, b)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </Card>

          <Card aria-labelledby="cmp-edges-h">
            <CardHeader
              id="cmp-edges-h"
              title="Paths that differ"
              subtitle="Biggest change in how often a path is taken first."
              action={
                edgeSummary && (
                  <div className="flex flex-wrap gap-1.5">
                    <Pill tone="success">
                      <span className="font-mono">{edgeSummary.added}</span> only in B
                    </Pill>
                    <Pill tone="accent">
                      <span className="font-mono">{edgeSummary.removed}</span> only in A
                    </Pill>
                    <Pill>
                      <span className="font-mono">{edgeSummary.changed}</span> changed
                    </Pill>
                  </div>
                )
              }
            />
            {edges.length === 0 ? (
              <EmptyState variant="inline" icon={GitCompare} title="No differences" description="Both groups take the same paths." />
            ) : (
              <>
                <Table minWidth={680}>
                  <thead>
                    <tr>
                      <th scope="col">Path</th>
                      <th scope="col" className="!text-right">
                        In A
                      </th>
                      <th scope="col" className="!text-right">
                        In B
                      </th>
                      <th scope="col" className="!text-right">
                        Change
                      </th>
                      <th scope="col">Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(showAll ? edges : edges.slice(0, EDGE_ROWS)).map((e) => {
                      const st = STATUS[e.status] ?? { label: e.status, tone: 'neutral' as PillTone };
                      return (
                        <tr key={`${e.source}→${e.target}`}>
                          <th scope="row" className="max-w-[360px]">
                            <span className="block truncate" title={`${e.source} → ${e.target}`}>
                              {e.source} <span className="text-fg-muted">→</span> {e.target}
                            </span>
                          </th>
                          <td className={num}>{e.frequency_a.toLocaleString('en-US')}</td>
                          <td className={num}>{e.frequency_b.toLocaleString('en-US')}</td>
                          <td className={clsx(num, e.diff > 0 ? 'text-success' : e.diff < 0 ? 'text-accent-strong' : 'text-fg-muted')}>
                            {e.diff > 0 ? '+' : ''}
                            {e.diff.toLocaleString('en-US')}
                          </td>
                          <td>
                            <Pill tone={st.tone} shape="tag">
                              {st.label}
                            </Pill>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </Table>
                {edges.length > EDGE_ROWS && (
                  <div className="border-t border-line-divider px-5 py-2.5">
                    <Button variant="ghost" size="sm" onClick={() => setShowAll((s) => !s)}>
                      {showAll ? 'Show fewer' : `Show all ${edges.length.toLocaleString('en-US')}`}
                    </Button>
                  </div>
                )}
              </>
            )}
          </Card>
        </>
      )}

      {!result && !loading && !error && (
        <EmptyState
          icon={GitCompare}
          title="Pick two groups to compare"
          description="Choose an attribute and two of its values, such as two regions or two months, then press Compare."
        />
      )}
    </Page>
  );
}
