import { useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { DeclareResponse, DeclareRule } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import { useAnalysisData } from '@/hooks/useAnalysisData';

interface Props { eventLogId: string; }

// Fallback descriptions, keyed by the backend's template names. The backend
// also sends a narrative per rule, which takes precedence.
const TEMPLATE_DESCRIPTIONS: Record<string, string> = {
  Existence: 'A occurs at least once',
  Absence: 'A never occurs',
  ExactlyOne: 'A occurs exactly once',
  Init: 'A is the first activity',
  End: 'A is the last activity',
  RespondedExistence: 'If A occurs, B also occurs',
  Response: 'If A occurs, B eventually follows',
  Precedence: 'B only occurs after A has occurred',
  Succession: 'Every A is followed by B, and every B comes after an A',
  AlternateResponse: 'Each A is followed by B before the next A',
  AlternatePrecedence: 'Each B comes after an A that follows the previous B',
  AlternateSuccession: 'A and B alternate',
  ChainResponse: 'A is immediately followed by B',
  ChainPrecedence: 'B is immediately preceded by A',
  ChainSuccession: 'A and B only occur as a direct pair',
  CoExistence: 'A and B occur together or not at all',
  NotCoExistence: 'A and B never occur in the same case',
  Choice: 'A or B occurs in every case',
  ExclusiveChoice: 'Exactly one of A and B occurs in every case',
};

// "NotCoExistence" -> "Not co existence", "ChainResponse" -> "Chain response".
function templateLabel(template: string): string {
  const words = template.replace(/_/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function templateDesc(template: string): string {
  return TEMPLATE_DESCRIPTIONS[template] ?? templateLabel(template);
}

function supportColor(support: number): string {
  if (support >= 0.9) return 'bg-success/10 text-success';
  if (support >= 0.7) return 'bg-warning/10 text-warning';
  return 'bg-danger/10 text-danger';
}

export default function DeclareRules({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<DeclareResponse>(
    eventLogId, 'declare', miningApi.getDeclare, 'Failed to load DECLARE rules',
    { applyFilters: true },
  );
  const [search, setSearch] = useState('');

  if (loading) return <div className="flex items-center justify-center py-16"><LoadingSpinner size="md" /></div>;
  if (error) return <ErrorState compact message={error} onRetry={retry} />;
  if (!data) return null;

  const sorted = [...data.rules].sort((a: DeclareRule, b: DeclareRule) => b.support - a.support);
  const filtered = sorted.filter((r) => {
    if (!search) return true;
    const q = search.toLowerCase();
    return r.template.toLowerCase().includes(q) ||
      r.activity_a.toLowerCase().includes(q) ||
      (r.activity_b ?? '').toLowerCase().includes(q) ||
      (r.narrative ?? '').toLowerCase().includes(q);
  });

  if (sorted.length === 0) {
    return <p className="py-10 text-center text-[12px] text-fg-muted">No DECLARE rules found.</p>;
  }

  return (
    <div className="space-y-3">
      <p className="mb-3 text-[11px] text-fg-muted">
        Process rules mined from the log. Support is the share of all cases where the rule applies and holds.
        Confidence is the share of cases where the rule applies (A occurs, or B for precedence rules) in which it holds.
      </p>
      <div className="flex items-center justify-between">
        <p className="text-[11px] text-fg-faint">
          {sorted.length} rule{sorted.length !== 1 ? 's' : ''}
          {data.total_cases != null ? ` from ${data.total_cases.toLocaleString()} cases` : ''}, sorted by support.
          {data.support_threshold != null && data.support_threshold > 0
            ? ` Rules below ${Math.round(data.support_threshold * 100)}% support are hidden.`
            : ''}
        </p>
        <input
          type="text"
          placeholder="Search rules…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="rounded border border-line bg-surface-1 px-2 py-1 text-[11px] text-fg placeholder-fg-ghost outline-none focus:border-accent"
        />
      </div>
      <div className="overflow-auto rounded-lg border border-line">
        <table className="min-w-full text-[11px]">
          <thead>
            <tr className="border-b border-line bg-surface-1">
              <th className="px-3 py-2 text-left font-semibold text-fg-faint">Template</th>
              <th className="px-3 py-2 text-left font-semibold text-fg-faint">Activity A</th>
              <th className="px-3 py-2 text-left font-semibold text-fg-faint">Activity B</th>
              <th className="px-3 py-2 text-left font-semibold text-fg-faint">Narrative</th>
              <th className="px-3 py-2 text-right font-semibold text-fg-faint">Support</th>
              <th className="px-3 py-2 text-right font-semibold text-fg-faint">Confidence</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 ? (
              <tr><td colSpan={6} className="py-6 text-center text-fg-muted">No rules match your search.</td></tr>
            ) : filtered.map((r, i) => (
              <tr key={i} className={i % 2 === 0 ? 'bg-surface-0' : 'bg-surface-1'}>
                <td className="px-3 py-1.5 font-medium text-fg">{templateLabel(r.template)}</td>
                <td className="px-3 py-1.5 text-fg-secondary">{r.activity_a || '—'}</td>
                <td className="px-3 py-1.5 text-fg-secondary">{r.activity_b || '—'}</td>
                <td className="px-3 py-1.5 text-fg-faint italic max-w-xs truncate" title={r.narrative ?? templateDesc(r.template)}>
                  {r.narrative ?? templateDesc(r.template)}
                </td>
                <td className="px-3 py-1.5 text-right">
                  <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-medium tabular-nums ${supportColor(r.support)}`}>
                    {(r.support * 100).toFixed(0)}%
                  </span>
                </td>
                <td className="px-3 py-1.5 text-right">
                  {r.confidence != null ? (
                    <span className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-medium tabular-nums ${supportColor(r.confidence)}`}>
                      {(r.confidence * 100).toFixed(0)}%
                    </span>
                  ) : (
                    <span className="text-fg-ghost">—</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
