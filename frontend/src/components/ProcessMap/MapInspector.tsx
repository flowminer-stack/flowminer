import { type ReactNode } from 'react';
import { X } from 'lucide-react';
import { Button, ButtonLink, LockNote, Pill } from '@/components/ui';
import { formatDuration, plural } from '@/utils/format';
import type { Bottleneck, ProcessEdge, ProcessNode } from '@/types';
import { useWriteLock } from '@/store/authStore';

/* The map's right-hand panel. With nothing selected it lists the log's
   findings; with a step or a path selected it shows that step's numbers,
   where cases come from and go to, and what to do next. */

export function severityPill(b: Bottleneck | undefined) {
  if (!b) return <Pill shape="tag">Not rated</Pill>;
  // too_few_events counts measured waits (gaps from the previous event), not
  // runs: a first step can run a thousand times and have none.
  if (b.too_few_events && b.frequency === 0)
    return (
      <Pill shape="tag" title="Cases start here, so there is no wait before this step to rate.">
        No wait to rate
      </Pill>
    );
  if (b.too_few_events)
    return (
      <Pill shape="tag" title={`Only ${b.frequency.toLocaleString()} waits before this step were measured, too few to rate.`}>
        Few waits measured
      </Pill>
    );
  if (!b.is_bottleneck) return <Pill shape="tag">Not flagged</Pill>;
  if (b.severity === 'critical') return <Pill tone="critical" shape="tag">Critical bottleneck</Pill>;
  if (b.severity === 'high') return <Pill tone="accent" shape="tag">High bottleneck</Pill>;
  if (b.severity === 'medium') return <Pill tone="accent" shape="tag">Medium bottleneck</Pill>;
  return <Pill shape="tag">Not flagged</Pill>;
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5 rounded-lg bg-surface-0 p-2.5">
      <span className="text-[11px] text-fg-muted">{label}</span>
      <span className="truncate font-mono text-[14px] font-medium tabular-nums text-fg">{value}</span>
    </div>
  );
}

const dur = (s: number | null | undefined) => (s == null ? '–' : formatDuration(s));

function Flows({
  title,
  rows,
  empty,
}: {
  title: string;
  rows: { key: string; other: string; count: number; time: number | null }[];
  empty: string;
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[12px] font-medium text-fg-secondary">{title}</span>
      {rows.length === 0 ? (
        <span className="text-[13px] text-fg-muted">{empty}</span>
      ) : (
        <ul className="flex flex-col gap-1">
          {rows.map((r) => (
            <li key={r.key} className="flex items-center gap-2 text-[13px]">
              <span className="min-w-0 flex-1 truncate" title={r.other}>
                {r.other}
              </span>
              <span className="font-mono text-fg-secondary">{r.count.toLocaleString()}×</span>
              <span className="w-[64px] text-right font-mono">{dur(r.time)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function PanelHead({ kicker, title, onClose, children }: { kicker: string; title: string; onClose: () => void; children?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-2">
      <div className="flex min-w-0 flex-col gap-1.5">
        <span className="text-[12px] text-fg-muted">{kicker}</span>
        <h2 className="break-words text-[18px] font-semibold leading-tight tracking-[-0.01em] text-fg">{title}</h2>
        {children}
      </div>
      <Button variant="secondary" size="sm" iconOnly aria-label="Close" onClick={onClose} icon={<X size={15} />} />
    </div>
  );
}

export interface StepInspectorProps {
  node: ProcessNode;
  nodes: ProcessNode[];
  edges: ProcessEdge[];
  bottleneck?: Bottleneck;
  eventLogId: string;
  onClose: () => void;
  onScope: () => void;
  onTrackFix?: () => void;
  onDetails: () => void;
  /** Comments and other extras under the actions. */
  footer?: ReactNode;
}

export function StepInspector({
  node,
  nodes,
  edges,
  bottleneck,
  eventLogId,
  onClose,
  onScope,
  onTrackFix,
  onDetails,
  footer,
}: StepInspectorProps) {
  const writeLock = useWriteLock();
  const name = (id: string) => nodes.find((n) => n.id === id)?.label ?? id;
  const ins = edges
    .filter((e) => e.target === node.id && e.source !== node.id)
    .sort((a, b) => b.frequency - a.frequency)
    .slice(0, 4)
    .map((e) => ({ key: e.source, other: name(e.source), count: e.frequency, time: e.avg_duration }));
  const outs = edges
    .filter((e) => e.source === node.id && e.target !== node.id)
    .sort((a, b) => b.frequency - a.frequency)
    .slice(0, 4)
    .map((e) => ({ key: e.target, other: name(e.target), count: e.frequency, time: e.avg_duration }));

  return (
    <>
      <PanelHead kicker="Activity" title={node.label} onClose={onClose}>
        <span className="self-start">{severityPill(bottleneck)}</span>
      </PanelHead>
      <div className="grid grid-cols-3 gap-2">
        <Metric label="Runs" value={node.frequency.toLocaleString()} />
        <Metric label="Avg wait" value={dur(node.avg_duration)} />
        <Metric label="Median" value={dur(node.median_duration)} />
      </div>
      <Flows title="Comes from" rows={ins} empty={node.is_start ? 'Process start' : 'No paths into this step'} />
      <Flows title="Goes to" rows={outs} empty={node.is_end ? 'Process end' : 'No paths out of this step'} />
      <div className="mt-auto flex flex-col gap-2">
        <Button variant="primary" size="lg" className="w-full text-[13px]" onClick={onScope}>
          Scope to cases with this step
        </Button>
        <div className="flex gap-2">
          <ButtonLink
            to={`/bottlenecks/${eventLogId}?activity=${encodeURIComponent(node.label)}`}
            size="lg"
            className="flex-1 text-[13px]"
          >
            Why so slow?
          </ButtonLink>
          <Button
            size="lg"
            className="flex-1 text-[13px]"
            onClick={onTrackFix}
            lockReason={writeLock}
            disabled={!onTrackFix}
            title="Start an initiative to cut the wait before this step"
          >
            Track fix
          </Button>
        </div>
        <LockNote reason={writeLock} />
        <Button variant="ghost" size="sm" onClick={onDetails} className="self-center">
          More about this step
        </Button>
      </div>
      {footer}
    </>
  );
}

export interface PathInspectorProps {
  edge: ProcessEdge;
  sourceLabel: string;
  targetLabel: string;
  /** The hand-offs back from target to source, drawn on the same line. */
  otherWay?: ProcessEdge;
  onOtherWay?: () => void;
  onClose: () => void;
  onScope: () => void;
  onExclude: () => void;
  onDetails: () => void;
}

export function PathInspector({ edge, sourceLabel, targetLabel, otherWay, onOtherWay, onClose, onScope, onExclude, onDetails }: PathInspectorProps) {
  return (
    <>
      <PanelHead kicker="Path" title={`${sourceLabel} → ${targetLabel}`} onClose={onClose} />
      <div className="grid grid-cols-3 gap-2">
        <Metric label="Hand-offs" value={edge.frequency.toLocaleString()} />
        <Metric label="Avg time" value={dur(edge.avg_duration)} />
        <Metric label="Median" value={dur(edge.median_duration)} />
      </div>
      <p className="text-[13px] leading-[1.5] text-fg-secondary">
        {plural(edge.frequency, 'time')} a case went straight from {sourceLabel} to {targetLabel}
        {edge.avg_duration != null ? `, taking ${formatDuration(edge.avg_duration)} on average.` : '.'}
      </p>
      {otherWay && (
        <Button size="sm" onClick={onOtherWay} className="self-start text-[13px]">
          See the way back ({otherWay.frequency.toLocaleString()})
        </Button>
      )}
      <div className="mt-auto flex flex-col gap-2">
        <Button variant="primary" size="lg" className="w-full text-[13px]" onClick={onScope}>
          Scope to cases with this path
        </Button>
        <div className="flex gap-2">
          <Button size="lg" className="flex-1 text-[13px]" onClick={onExclude}>
            Leave these out
          </Button>
          <Button size="lg" className="flex-1 text-[13px]" onClick={onDetails}>
            Path details
          </Button>
        </div>
      </div>
    </>
  );
}
