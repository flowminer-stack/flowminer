import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { competitive } from '@/api/client';
import type { CaseGanttResponse } from '@/api/client';
import { SegmentedControl } from '@/components/ui';
import CaseTimelineRows, {
  TimelineLegend,
  activityPalette,
  type TimelineCase,
  type TimelineMode,
} from '@/components/viz/CaseTimelineRows';
import { VizCard } from '@/components/viz/vizKit';

// Case timelines for the performance tab: one row per case, one mark per
// event, in the same style as the case timelines page (Timelines.dc.html).

export default function CaseGantt({ eventLogId }: { eventLogId: string }) {
  const [data, setData] = useState<CaseGanttResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [mode, setMode] = useState<TimelineMode>('relative');

  useEffect(() => {
    let ignore = false;
    setLoading(true);
    setFailed(false);
    competitive
      .caseGantt(eventLogId, 20)
      .then((d) => !ignore && setData(d))
      .catch(() => !ignore && setFailed(true))
      .finally(() => !ignore && setLoading(false));
    return () => {
      ignore = true;
    };
  }, [eventLogId]);

  const model = useMemo(() => {
    if (!data) return null;
    const counts = new Map<string, number>();
    const cases: TimelineCase[] = data.cases
      .map((c) => ({
        id: c.case_id,
        events: c.events
          .map((e) => {
            counts.set(e.activity, (counts.get(e.activity) ?? 0) + 1);
            return { t: Date.parse(e.start), activity: e.activity };
          })
          .filter((e) => !Number.isNaN(e.t))
          .sort((a, b) => a.t - b.t),
      }))
      .filter((c) => c.events.length > 0);
    return { cases, palette: activityPalette(counts) };
  }, [data]);

  if (loading) return <p className="text-[12px] text-fg-muted">Loading case timelines…</p>;
  if (failed) return <p className="text-[12px] text-fg-muted">Case timelines could not be loaded.</p>;
  if (!model || model.cases.length === 0) return null;

  return (
    <VizCard labelledBy="case-gantt-h" className="overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line-divider px-5 py-4">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h3 id="case-gantt-h" className="m-0 text-[15px] font-semibold text-fg">
            Case timelines
          </h3>
          <span className="text-[12px] text-fg-muted">
            The first <span className="font-mono">{model.cases.length}</span> of{' '}
            <span className="font-mono">{data!.total.toLocaleString('en-US')}</span> cases. Gaps between marks are waiting
            time.{' '}
            <Link to={`/dotted-chart/${eventLogId}`} className="text-fg underline-offset-2 hover:text-accent-strong hover:underline">
              All timelines →
            </Link>
          </span>
        </div>
        <SegmentedControl
          label="Line up by"
          variant="muted"
          size="sm"
          value={mode}
          onChange={setMode}
          options={[
            { value: 'relative', label: 'Time since arrival' },
            { value: 'calendar', label: 'Calendar date' },
          ]}
        />
      </div>
      <div
        className="max-h-[520px] overflow-auto px-5 pb-3 pt-4 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent"
        tabIndex={0}
        role="region"
        aria-label="Case timelines"
      >
        <CaseTimelineRows cases={model.cases} mode={mode} colorFor={model.palette.colorFor} minWidth={720} />
      </div>
      <TimelineLegend
        items={model.palette.legend}
        others={model.palette.others}
        note={mode === 'relative' ? 'Time axis is logarithmic.' : 'Linear calendar time.'}
      />
    </VizCard>
  );
}
