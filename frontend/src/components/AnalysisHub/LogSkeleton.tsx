import { useEffect, useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { LogSkeletonResponse } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';

interface Props { eventLogId: string; }

// Maps constraint key to a readable sentence. Pairs follow pm4py's log
// skeleton: always_after [a, b] means b occurs later whenever a occurs, and
// always_before [a, b] means b occurred earlier whenever a occurs.
const CONSTRAINT_LABELS: Record<string, { label: string; template: (a: string, b: string) => string; color: string }> = {
  always_after: { label: 'Always after', template: (a, b) => `"${a}" is always followed later by "${b}"`, color: 'bg-success/8 text-success border-success/20' },
  always_before: { label: 'Always before', template: (a, b) => `"${a}" is always preceded by "${b}"`, color: 'bg-accent/8 text-accent border-accent/20' },
  directly_follows: { label: 'Directly follows', template: (a, b) => `"${a}" is always directly followed by "${b}"`, color: 'bg-accent/8 text-accent border-accent/20' },
  never_together: { label: 'Never together', template: (a, b) => `"${a}" never occurs in the same case as "${b}"`, color: 'bg-danger/8 text-danger border-danger/20' },
  equivalence: { label: 'Equivalence', template: (a, b) => `When "${a}" occurs, "${b}" occurs the same number of times`, color: 'bg-accent/8 text-accent border-accent/20' },
};

// Relations where [a, b] and [b, a] say the same thing: show each pair once.
const SYMMETRIC = new Set(['never_together']);

function formatCounts(counts: number[]): string {
  const sorted = [...counts].sort((x, y) => x - y);
  if (sorted.length === 1) return `${sorted[0]}`;
  return `${sorted.slice(0, -1).join(', ')} or ${sorted[sorted.length - 1]}`;
}

function parseConstraints(constraints: Record<string, unknown>) {
  const groups: Array<{ key: string; label: string; color: string; rows: string[] }> = [];

  for (const [key, val] of Object.entries(constraints)) {
    const meta = CONSTRAINT_LABELS[key];
    const rows: string[] = [];

    if (key === 'activ_freq' && typeof val === 'object' && val !== null && !Array.isArray(val)) {
      for (const [act, counts] of Object.entries(val as Record<string, unknown>)) {
        if (!Array.isArray(counts) || counts.length === 0) continue;
        rows.push(`"${act}" occurs ${formatCounts(counts.map(Number))} times per case`);
      }
      if (rows.length > 0) {
        groups.push({ key, label: 'Occurrences per case', color: 'bg-warning/8 text-warning border-warning/20', rows });
      }
      continue;
    }

    if (Array.isArray(val)) {
      for (const item of val) {
        if (!Array.isArray(item) || item.length < 2) continue;
        const [a, b] = item.map(String);
        if (SYMMETRIC.has(key) && a > b) continue;
        rows.push(meta ? meta.template(a, b) : `${a}, ${b}`);
      }
    }

    if (rows.length > 0) {
      groups.push({
        key,
        label: meta?.label ?? key.replace(/_/g, ' '),
        color: meta?.color ?? 'bg-tint text-fg-muted border-line',
        rows,
      });
    }
  }

  return groups;
}

export default function LogSkeleton({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<LogSkeletonResponse>(
    eventLogId, 'log_skeleton', miningApi.getLogSkeleton, 'Failed to load log skeleton',
    { applyFilters: true },
  );
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  // Auto-expand all groups when data loads
  useEffect(() => {
    if (data?.constraints) {
      setExpanded(new Set(Object.keys(data.constraints)));
    }
  }, [data]);

  if (loading) return <div className="flex items-center justify-center py-16"><LoadingSpinner size="md" /></div>;
  if (error) return <ErrorState compact message={error} onRetry={retry} />;
  if (!data) return null;

  const groups = parseConstraints(data.constraints ?? {});

  if (groups.length === 0) {
    return <p className="py-10 text-center text-[12px] text-fg-muted">No log skeleton constraints found.</p>;
  }

  const toggle = (key: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      next.has(key) ? next.delete(key) : next.add(key);
      return next;
    });

  return (
    <div className="space-y-3">
      <p className="mb-3 text-[11px] text-fg-muted">Constraints that hold in every case of the log, such as "A is always followed later by B" or "C never occurs in the same case as D".</p>
      <p className="text-[11px] text-fg-faint">{groups.reduce((s, g) => s + g.rows.length, 0)} constraints across {groups.length} relation types.</p>
      {groups.map((g) => (
        <div key={g.key} className={`overflow-hidden rounded-lg border ${g.color}`}>
          <button
            onClick={() => toggle(g.key)}
            className="flex w-full items-center justify-between px-3 py-2 text-left"
          >
            <span className="text-[11px] font-semibold">{g.label}</span>
            <span className="text-[10px] opacity-70">{g.rows.length} rule{g.rows.length !== 1 ? 's' : ''} {expanded.has(g.key) ? '▴' : '▾'}</span>
          </button>
          {expanded.has(g.key) && (
            <div className="border-t border-current/20 bg-surface-0 px-3 py-2">
              <div className="space-y-1">
                {g.rows.map((row, i) => (
                  <p key={i} className="text-[11px] text-fg-secondary">{row}</p>
                ))}
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
