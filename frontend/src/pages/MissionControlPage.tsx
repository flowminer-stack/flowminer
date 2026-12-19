import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Target, TrendingDown, Sparkles } from 'lucide-react';
import { Card, CardBody, CardHeader, EmptyState, Page, PageHeader, Pill, SegmentedControl, StatCard } from '@/components/ui';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import DataQualityBanner from '@/components/DataQuality/DataQualityBanner';
import { PageLoading, PageError } from '@/components/common/PageStates';
import { Markdown } from '@/components/common/Markdown';
import AiUnavailableNotice from '@/components/AI/AiUnavailableNotice';
import {
  mining as miningApi,
  competitive,
  ai as aiApi,
} from '@/api/client';
import type { InsightsResponse, CaseListResponse, LlmUnavailable } from '@/types';
import { plural } from '@/utils/format';

// Mission control ranks the open problems in one log by severity. It has no
// backend of its own. It merges the insights and the top automation
// candidate into one list.

function fmtMoney(v: number): string {
  if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  if (v >= 1e3) return `$${(v / 1e3).toFixed(0)}K`;
  return `$${v.toFixed(0)}`;
}

interface PriorityItem {
  severity: 'critical' | 'warning' | 'info';
  title: string;
  description: string;
  impact: string | null;
  category: string;
}

// The executive briefing loads on its own: an LLM answer can take a while
// and must not hold up the rest of the page.
type Briefing =
  | { state: 'loading' }
  | { state: 'ready'; markdown: string }
  | { state: 'unavailable'; info: LlmUnavailable };

interface SlaSummary {
  slaSeconds: number;
  withinSla: number;
  breached: number;
  total: number;
  slowestCases: Array<{ id: string; durationHours: number }>;
}

export default function MissionControlPage() {
  const { eventLogId } = useParams<{ eventLogId: string }>();
  const [items, setItems] = useState<PriorityItem[]>([]);
  const [briefing, setBriefing] = useState<Briefing>({ state: 'loading' });
  const [loading, setLoading] = useState(true);
  const [allFailed, setAllFailed] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  const [retryTick, setRetryTick] = useState(0);
  const [topCost, setTopCost] = useState<number>(0);
  const [sla, setSla] = useState<SlaSummary | null>(null);
  const [slaDays, setSlaDays] = useState(7);
  const logName = useActiveContextStore((s) => (s.log && s.log.id === eventLogId ? s.log.name : null));

  useEffect(() => {
    if (!eventLogId) return;
    let cancelled = false;
    setBriefing({ state: 'loading' });
    aiApi
      .narrate(eventLogId)
      .then((r) => {
        if (cancelled) return;
        if (r.markdown) setBriefing({ state: 'ready', markdown: r.markdown });
        else
          setBriefing({
            state: 'unavailable',
            info: r.unavailable ?? {
              reason: 'provider_error',
              message: 'The AI returned an empty briefing.',
            },
          });
      })
      .catch(() => {
        if (!cancelled)
          setBriefing({
            state: 'unavailable',
            info: {
              reason: 'provider_error',
              message: 'The briefing could not be loaded. Reload the page to try again.',
            },
          });
      });
    return () => {
      cancelled = true;
    };
  }, [eventLogId, retryTick]);

  useEffect(() => {
    if (!eventLogId) return;
    setLoading(true);
    // Each call is optional, so a failure is not thrown. The first one is kept
    // so a missing log reads "not found", not "the server may be unreachable".
    let firstFailure: unknown = null;
    const keepFirstFailure = (e: unknown) => {
      firstFailure = firstFailure ?? e;
      return null;
    };
    setFailure(null);
    Promise.all([
      miningApi.getInsights(eventLogId).catch(keepFirstFailure),
      competitive.automationCandidates(eventLogId).catch(keepFirstFailure),
      miningApi.getCases(eventLogId).catch(keepFirstFailure),
    ])
      .then(([ins, autoc, cases]) => {
        // Each call is individually optional, but if every one failed this is
        // an outage, not a healthy-but-quiet process — don't render "all clear".
        setAllFailed(!ins && !autoc && !cases);
        setFailure(!ins && !autoc && !cases ? firstFailure : null);
        const combined: PriorityItem[] = [];
        if (ins) {
          for (const i of (ins as InsightsResponse).insights) {
            combined.push({
              severity: i.severity as PriorityItem['severity'],
              title: i.title,
              description: i.description,
              impact: i.impact_estimate ?? null,
              category: i.category,
            });
          }
        }
        if (autoc && autoc.candidates.length > 0) {
          const top = autoc.candidates[0];
          // Savings are priced on measured work time only. A log with one
          // timestamp per event has none, so the item names the candidate
          // without a money figure.
          if (top.estimated_cost_saved != null && top.estimated_hours_saved != null) {
            setTopCost(top.estimated_cost_saved);
            combined.push({
              severity: top.estimated_hours_saved > 40 ? 'critical' : 'warning',
              title: `Automation opportunity: ${top.activity}`,
              description: `${plural(top.frequency, 'run')} · ${top.estimated_hours_saved.toFixed(1)} hours of hands-on work in this log could be automated (at ${Math.round(autoc.automation_rate_used * 100)}% automatable).`,
              impact: `Est. ${fmtMoney(top.estimated_cost_saved)} at $${autoc.hourly_cost_used}/h, over the whole log`,
              category: 'automation',
            });
          } else {
            setTopCost(0);
            combined.push({
              severity: 'info',
              title: `Automation candidate: ${top.activity}`,
              description: `${plural(top.frequency, 'run')}. This log doesn't record how long each step takes to do, so the saving isn't priced. Enter the minutes per run on the Automation ROI page.`,
              impact: null,
              category: 'automation',
            });
          }
        }
        const order = { critical: 0, warning: 1, info: 2 } as const;
        combined.sort((a, b) => order[a.severity] - order[b.severity]);
        setItems(combined);

        // SLA burn-down: use the current slaDays threshold to split
        // cases into within/breached buckets from the list endpoint
        // (which returns duration per case).
        if (cases) {
          const list = (cases as CaseListResponse).cases ?? [];
          const threshold = slaDays * 86400;
          const withinSla = list.filter(
            (c) => (c.duration_seconds ?? 0) <= threshold,
          ).length;
          const breached = list.length - withinSla;
          const slowest = [...list]
            .sort((a, b) => (b.duration_seconds ?? 0) - (a.duration_seconds ?? 0))
            .slice(0, 5)
            .map((c) => ({
              id: c.case_id,
              durationHours: (c.duration_seconds ?? 0) / 3600,
            }));
          setSla({
            slaSeconds: threshold,
            withinSla,
            breached,
            total: list.length,
            slowestCases: slowest,
          });
        }
      })
      .finally(() => setLoading(false));
  }, [eventLogId, slaDays, retryTick]);

  if (loading) return <PageLoading title="Mission control" icon={Target} what="the priority feed" />;

  if (allFailed) {
    return (
      <PageError
        title="Mission control"
        icon={Target}
        error={failure}
        message="Mission control could not load any data for this log."
        onRetry={() => setRetryTick((t) => t + 1)}
      />
    );
  }

  const critical = items.filter((i) => i.severity === 'critical').length;
  const warnings = items.filter((i) => i.severity === 'warning').length;
  const breadcrumb = [
    { label: logName ?? 'Event log', to: `/process/${eventLogId}`, mono: true },
    { label: 'All analyses', to: `/process/${eventLogId}?tab=analysis` },
  ];

  return (
    <Page width="narrow">
      <PageHeader
        level="sub"
        breadcrumb={breadcrumb}
        title="Mission control"
        subtitle="The biggest problems in this log, worst first."
      />

      {eventLogId && <DataQualityBanner eventLogId={eventLogId} />}

      <div className="grid grid-cols-[repeat(auto-fit,minmax(200px,1fr))] gap-3.5">
        <StatCard label="Critical" value={critical} emphasis={critical > 0} footnote="Fix these first." />
        <StatCard label="Warnings" value={warnings} footnote="Worth a look this week." />
        <StatCard label="All findings" value={items.length} footnote="Insights plus the top automation candidate." />
        {topCost > 0 && (
          <StatCard label="Top automation saving" value={fmtMoney(topCost)} footnote="Priced at the hourly rate on the Automation ROI page." />
        )}
      </div>

      <Card aria-labelledby="brief-h">
        <CardHeader
          id="brief-h"
          title={
            <span className="inline-flex items-center gap-2">
              <Sparkles size={15} className="text-fg-muted" aria-hidden />
              Briefing
            </span>
          }
          subtitle="Written by the AI from this log's numbers."
        />
        <CardBody>
          {briefing.state === 'loading' && (
            <p className="flex items-center gap-2 text-[13px] text-fg-muted">
              <span className="h-3 w-3 animate-spin rounded-full border-[1.5px] border-line border-t-fg-muted" aria-hidden />
              Writing the briefing…
            </p>
          )}
          {briefing.state === 'ready' && (
            <div className="text-[13px] leading-relaxed text-fg-secondary">
              <Markdown text={briefing.markdown} variant="compact" />
            </div>
          )}
          {briefing.state === 'unavailable' && <AiUnavailableNotice info={briefing.info} />}
        </CardBody>
      </Card>

      <div className="flex flex-wrap items-start gap-3.5">
        <Card aria-labelledby="feed-h" className="flex-[2_1_560px] px-5 pb-2 pt-4">
          <h2 id="feed-h" className="mb-1.5 text-[16px] font-semibold text-fg">
            Needs attention
          </h2>
          {items.length === 0 ? (
            <EmptyState
              variant="inline"
              title="Nothing needs attention"
              description="FlowMiner found no bottlenecks, rework or automation candidates worth flagging in this log."
            />
          ) : (
            <ul>
              {items.map((it, i) => (
                <li key={i} className="flex items-start gap-3 border-b border-line-divider py-3 last:border-b-0">
                  <Pill tone={SEVERITY[it.severity].tone} shape="tag" className="mt-[3px] shrink-0">
                    {SEVERITY[it.severity].label}
                  </Pill>
                  <div className="flex min-w-0 flex-col gap-0.5">
                    <p className="m-0 text-[14px] font-medium text-fg">{it.title}</p>
                    <p className="m-0 text-[12px] leading-normal text-fg-muted">{it.description}</p>
                    {it.impact && (
                      <p className="m-0 mt-1 inline-flex items-center gap-1 text-[12px] font-medium text-accent-strong">
                        <TrendingDown size={12} aria-hidden /> {it.impact}
                      </p>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        {sla && (
          <Card aria-labelledby="sla-h" className="flex-[1_1_300px]">
            <CardHeader
              id="sla-h"
              title="SLA burn-down"
              subtitle={`Cases that finished within ${plural(slaDays, 'day')}.`}
              action={
                <SegmentedControl
                  label="SLA threshold"
                  size="sm"
                  value={String(slaDays)}
                  onChange={(v) => setSlaDays(Number(v))}
                  options={[7, 14, 30].map((d) => ({ value: String(d), label: `${d}d` }))}
                />
              }
            />
            <CardBody>
              <div className="flex h-2.5 overflow-hidden rounded-full bg-tint" role="img" aria-label={`${sla.withinSla} of ${plural(sla.total, 'case')} within SLA`}>
                <div className="bg-success" style={{ width: `${(sla.withinSla / Math.max(sla.total, 1)) * 100}%` }} />
                <div className="bg-accent" style={{ width: `${(sla.breached / Math.max(sla.total, 1)) * 100}%` }} />
              </div>
              <div className="mt-2 flex items-center justify-between font-mono text-[12px]">
                <span className="text-success">{sla.withinSla.toLocaleString()} within</span>
                <span className="text-accent-strong">{sla.breached.toLocaleString()} breached</span>
              </div>
              {sla.slowestCases.length > 0 && (
                <div className="mt-5">
                  <h3 className="m-0 mb-1.5 text-[12px] font-medium text-fg-muted">Slowest cases</h3>
                  <ul>
                    {sla.slowestCases.map((c) => (
                      <li key={c.id} className="flex items-center justify-between gap-3 border-b border-line-divider py-2 text-[13px] last:border-b-0">
                        <span className="truncate font-mono text-fg-secondary">{c.id}</span>
                        <span className="font-mono tabular-nums text-fg">{fmtHours(c.durationHours)}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </CardBody>
          </Card>
        )}
      </div>
    </Page>
  );
}

const SEVERITY = {
  critical: { tone: 'critical', label: 'Critical' },
  warning: { tone: 'warning', label: 'Warning' },
  info: { tone: 'neutral', label: 'Info' },
} as const;

function fmtHours(h: number): string {
  if (h >= 48) return `${(h / 24).toFixed(1)}d`;
  return `${h.toFixed(1)}h`;
}
