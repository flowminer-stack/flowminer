import { useEffect, useState } from 'react';
import { Lightbulb } from 'lucide-react';
import { Card, Pill } from '@/components/ui';
import { ocel } from '@/api/client';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { getCached, setCached } from '@/store/analysisCache';

// ─── OCEL-Native: Insights ────────────────────────────────────────────────────

type OCELInsightsData = { insights: Array<{ severity: string; title: string; description: string; recommendation: string | null }>; summary: string };

export default function OCELInsightsPanel({ ocelId }: { ocelId: string }) {
  const cached = getCached<OCELInsightsData>(ocelId, 'ocel_insights');
  const [data, setData] = useState<OCELInsightsData | null>(cached);
  const [loading, setLoading] = useState(!cached);
  const [expanded, setExpanded] = useState(true);

  useEffect(() => {
    const existing = getCached<OCELInsightsData>(ocelId, 'ocel_insights');
    if (existing) { setData(existing); setLoading(false); return; }
    setLoading(true);
    ocel.getInsights(ocelId)
      .then((d) => { setCached(ocelId, 'ocel_insights', d); setData(d); })
      .catch(() => setData(null))
      .finally(() => setLoading(false));
  }, [ocelId]);

  if (loading) return <div className="flex items-center gap-2 py-2 text-[13px] text-fg-muted"><LoadingSpinner size="sm" /> Looking for findings…</div>;
  if (!data || data.insights.length === 0) return null;

  const sev = (s: string) =>
    s === 'critical'
      ? { tone: 'critical' as const, label: 'Critical' }
      : s === 'warning'
        ? { tone: 'warning' as const, label: 'Warning' }
        : { tone: 'neutral' as const, label: 'Info' };
  const shown = expanded ? data.insights : data.insights.slice(0, 3);

  return (
    <Card aria-labelledby="ocel-ins-h" className="px-5 pb-2 pt-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="ocel-ins-h" className="m-0 text-[16px] font-semibold text-fg">Findings</h2>
        {data.insights.length > 3 && (
          <button type="button" onClick={() => setExpanded(!expanded)} className="text-[12px] font-medium text-accent-strong hover:underline">
            {expanded ? 'Show fewer' : `Show all ${data.insights.length}`}
          </button>
        )}
      </div>
      <p className="m-0 mt-0.5 text-[12px] text-fg-muted">{data.summary}</p>
      <ul className="mt-1.5">
        {shown.map((insight, i) => {
          const s = sev(insight.severity);
          return (
            <li key={i} className="flex items-start gap-3 border-b border-line-divider py-3 last:border-b-0">
              <Pill tone={s.tone} shape="tag" className="mt-[3px]">{s.label}</Pill>
              <div className="min-w-0">
                <p className="m-0 text-[14px] font-medium text-fg">{insight.title}</p>
                <p className="m-0 mt-0.5 text-[12px] text-fg-muted">{insight.description}</p>
                {insight.recommendation && (
                  <p className="m-0 mt-1.5 flex items-start gap-1.5 text-[12px] text-fg-secondary">
                    <Lightbulb size={12} className="mt-0.5 shrink-0 text-fg-muted" aria-hidden />
                    {insight.recommendation}
                  </p>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
