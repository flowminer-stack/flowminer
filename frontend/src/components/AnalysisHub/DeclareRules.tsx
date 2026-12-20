import { useState } from 'react';
import { mining as miningApi } from '@/api/client';
import type { DeclareResponse, DeclareRule } from '@/types';
import { Button, EmptyState, Input, Pill, Table, num } from '@/components/ui';
import {
  RankedListDetail,
  RankedListCard,
  RowSelectButton,
  rankedRowClass,
  SummaryStrip,
  DetailHeader,
  DetailFacts,
  DetailInset,
} from '@/components/patterns';
import { RequestError, RequestProgress } from './analysisKit';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { plural } from '@/utils/format';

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

const PAGE = 50;

function shareTone(share: number): 'success' | 'warning' | 'accent' {
  if (share >= 0.9) return 'success';
  if (share >= 0.7) return 'warning';
  return 'accent';
}

function ruleText(r: DeclareRule): string {
  return r.narrative ?? templateDesc(r.template).replace(/\bA\b/g, `"${r.activity_a}"`).replace(/\bB\b/g, `"${r.activity_b ?? ''}"`);
}

export default function DeclareRules({ eventLogId }: Props) {
  const { data, loading, error, retry } = useAnalysisData<DeclareResponse>(
    eventLogId, 'declare', miningApi.getDeclare, 'Failed to load DECLARE rules',
    { applyFilters: true },
  );
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState(0);
  const [shown, setShown] = useState(PAGE);

  if (loading) return <RequestProgress label="Finding the rules your cases follow" elapsedSec={0} />;
  if (error) return <RequestError message={error} onRetry={retry} />;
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
    return (
      <EmptyState
        title="No rules found"
        description="No DECLARE rule holds in enough cases of this log to be worth showing."
      />
    );
  }

  const sel = filtered[Math.min(selected, filtered.length - 1)];
  const threshold =
    data.support_threshold != null && data.support_threshold > 0
      ? ` Rules below ${Math.round(data.support_threshold * 100)}% support are hidden.`
      : '';

  return (
    <RankedListDetail
      summary={
        <SummaryStrip
          ariaLabel="Rules summary"
          emphasis={false}
          value={sorted.length.toLocaleString()}
          label={sorted.length === 1 ? 'rule your cases follow' : 'rules your cases follow'}
          sub={data.total_cases != null ? `from ${plural(data.total_cases, 'case')}` : undefined}
        >
          Support is the share of all cases where a rule applies and holds. Confidence is the share of cases
          where it applies in which it holds.{threshold}
        </SummaryStrip>
      }
      list={
        <RankedListCard
          id="declare-h"
          title="Rules, most common first"
          subtitle="Select a rule to read it in plain words."
          toolbar={
            <Input
              type="search"
              size="sm"
              aria-label="Search rules"
              placeholder="Search rules…"
              value={search}
              onChange={(e) => { setSearch(e.target.value); setSelected(0); setShown(PAGE); }}
              controlClassName="w-48"
            />
          }
          footer={filtered.length !== sorted.length ? `${filtered.length.toLocaleString()} of ${plural(sorted.length, 'rule')} match.` : undefined}
        >
          <Table minWidth={620}>
            <thead>
              <tr>
                <th scope="col">Rule</th>
                <th scope="col">Activity A</th>
                <th scope="col">Activity B</th>
                <th scope="col" className="!text-right">Support</th>
                <th scope="col" className="!text-right">Confidence</th>
              </tr>
            </thead>
            <tbody>
              {filtered.length === 0 ? (
                <tr><td colSpan={5} className="py-6 text-center text-fg-muted">No rules match your search.</td></tr>
              ) : filtered.slice(0, shown).map((r, i) => {
                const on = r === sel;
                return (
                  <tr key={`${r.template}-${r.activity_a}-${r.activity_b}-${i}`} className={rankedRowClass(on)}>
                    <td className="!py-1.5">
                      <RowSelectButton selected={on} onSelect={() => setSelected(i)} className="!text-[13px]">
                        {templateLabel(r.template)}
                      </RowSelectButton>
                    </td>
                    <td className="text-fg-secondary">{r.activity_a || '-'}</td>
                    <td className="text-fg-secondary">{r.activity_b || '-'}</td>
                    <td className={num}>
                      <Pill tone={shareTone(r.support)} shape="tag" className="font-mono">{(r.support * 100).toFixed(0)}%</Pill>
                    </td>
                    <td className={num}>
                      {r.confidence != null ? (
                        <Pill tone={shareTone(r.confidence)} shape="tag" className="font-mono">{(r.confidence * 100).toFixed(0)}%</Pill>
                      ) : (
                        <span className="text-fg-muted">-</span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
          {filtered.length > shown && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line-divider px-4 py-2.5 text-[12px] text-fg-muted">
              <span>
                Showing <span className="font-mono">{shown.toLocaleString()}</span> of{' '}
                <span className="font-mono">{filtered.length.toLocaleString()}</span> {filtered.length === 1 ? 'rule' : 'rules'}.
              </span>
              <Button size="sm" onClick={() => setShown((n) => n + PAGE)}>Show {Math.min(PAGE, filtered.length - shown)} more</Button>
            </div>
          )}
        </RankedListCard>
      }
      detailLabel="Selected rule"
      detail={
        sel && (
          <>
            <DetailHeader eyebrow={templateLabel(sel.template)} title={ruleText(sel)} />
            <DetailFacts
              facts={[
                { label: 'Support', value: `${(sel.support * 100).toFixed(1)}%` },
                { label: 'Confidence', value: sel.confidence != null ? `${(sel.confidence * 100).toFixed(1)}%` : '-' },
              ]}
            />
            <DetailInset title="How often it holds">
              <span className="text-[13px] leading-normal text-fg-secondary">
                It applies and holds in {(sel.support * 100).toFixed(1)}% of all cases.
                {sel.confidence != null &&
                  (sel.confidence < 1
                    ? ` It is broken in ${((1 - sel.confidence) * 100).toFixed(1)}% of the cases it applies to.`
                    : ' It is never broken where it applies.')}
              </span>
              <span className="text-[12px] text-fg-muted">Rule type: {templateDesc(sel.template)}.</span>
            </DetailInset>
          </>
        )
      }
    />
  );
}
