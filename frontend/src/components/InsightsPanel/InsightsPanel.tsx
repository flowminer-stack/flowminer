import { useState } from 'react';
import { Sparkles } from 'lucide-react';
import { mining as miningApi } from '@/api/client';
import type { Insight, InsightsResponse } from '@/types';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import { useUIStore } from '@/store';
import { Pill } from '@/components/ui';
import { plural } from '@/utils/format';

interface InsightsPanelProps {
  eventLogId: string;
  /** Select an activity on the map. Called with the finding's first related activity. */
  onPick?: (activity: string) => void;
}

const SHOW_INITIAL = 3;

function SeverityTag({ severity }: { severity: Insight['severity'] }) {
  if (severity === 'critical') return <Pill tone="critical" shape="tag">Critical</Pill>;
  if (severity === 'warning') return <Pill tone="accent" shape="tag">Medium</Pill>;
  return <Pill shape="tag">Note</Pill>;
}

function FindingCard({ insight, onPick }: { insight: Insight; onPick?: (activity: string) => void }) {
  const askAI = useUIStore((s) => s.askAI);
  const activity = insight.related_activities?.[0];
  const explain = () =>
    askAI(
      `Explain this finding in plain English and tell me how to fix it: "${insight.title}". Context: ${insight.description}${insight.recommendation ? ` Suggested next step: ${insight.recommendation}` : ''}`,
    );
  return (
    <li className="flex flex-col gap-1.5 rounded-[10px] border border-line bg-surface-2 p-3 transition-colors hover:border-line-strong">
      <button
        type="button"
        onClick={() => (activity && onPick ? onPick(activity) : explain())}
        className="flex flex-col gap-1 text-left"
        title={activity && onPick ? `Show ${activity} on the map` : 'Explain this finding with AI'}
      >
        <span className="flex items-start gap-2">
          <SeverityTag severity={insight.severity} />
          <span className="text-[14px] font-medium leading-snug text-fg">{insight.title}</span>
        </span>
        <span className="line-clamp-3 text-[13px] leading-[1.45] text-fg-secondary" title={insight.description}>
          {insight.description}
        </span>
      </button>
      {insight.impact_estimate && (
        <p className="line-clamp-2 text-[12px] font-medium text-accent-strong" title={insight.impact_estimate}>
          {insight.impact_estimate}
        </p>
      )}
      {activity && onPick && (
        <button
          type="button"
          onClick={explain}
          className="inline-flex min-h-6 items-center gap-1 self-start rounded-md text-[12px] text-fg-muted hover:text-fg touch:min-h-10"
        >
          <Sparkles size={12} aria-hidden />
          Explain with AI
        </button>
      )}
    </li>
  );
}

/**
 * The findings for a log, as the map inspector lists them when nothing is
 * selected: a severity tag, a title and one or two plain sentences. A
 * finding about an activity selects it on the map.
 */
export default function InsightsPanel({ eventLogId, onPick }: InsightsPanelProps) {
  const { data, loading, error } = useAnalysisData<InsightsResponse>(
    eventLogId,
    'insights',
    miningApi.getInsights,
    undefined,
    { applyFilters: true },
  );
  const [showAll, setShowAll] = useState(false);

  const insights = data?.insights ?? [];
  const visible = showAll ? insights : insights.slice(0, SHOW_INITIAL);
  const n = insights.length;

  return (
    <section aria-labelledby="findings-h" className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h2 id="findings-h" className="text-[15px] font-semibold text-fg">
          {loading ? 'Looking for findings…' : n === 0 ? 'No findings in this log' : `${n} finding${n === 1 ? '' : 's'} in this log`}
        </h2>
        <span className="text-[13px] text-fg-muted">
          {loading
            ? 'Checking the log for slow steps, rework and outliers.'
            : error
              ? 'Findings could not be loaded. Click any step on the map to inspect it.'
              : n === 0
                ? 'Nothing stands out. Click any step on the map to inspect it.'
                : 'Pick one, or click any step on the map.'}
        </span>
      </div>
      {loading ? (
        <div className="flex flex-col gap-2" aria-hidden>
          {[0, 1, 2].map((i) => (
            <div key={i} className="skeleton h-[74px] rounded-[10px]" />
          ))}
        </div>
      ) : (
        n > 0 && (
          <>
            <ul className="flex flex-col gap-2">
              {visible.map((insight, i) => (
                <FindingCard key={i} insight={insight} onPick={onPick} />
              ))}
            </ul>
            {n > SHOW_INITIAL && (
              <button
                type="button"
                onClick={() => setShowAll((v) => !v)}
                className="inline-flex min-h-6 items-center self-start text-[13px] font-medium text-fg-secondary hover:text-accent-strong touch:min-h-10"
              >
                {showAll ? 'Show fewer' : `Show all ${plural(n, 'finding')}`}
              </button>
            )}
          </>
        )
      )}
    </section>
  );
}
