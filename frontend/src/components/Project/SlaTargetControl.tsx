import { useEffect, useRef, useState } from 'react';
import { Button, Input } from '@/components/ui';
import type { OverviewLogMetrics } from '@/types/dashboardData';
import { readLogTargets, writeLogTarget } from './workspaceMetrics';

// The SLA target behind a log's health score, with a way to change it.
// FlowMiner has no per-log settings on the server, so a target set here is
// kept in this browser and sent with each metrics request.

export default function SlaTargetControl({
  logId,
  metrics,
  openOnLoad = false,
}: {
  logId: string;
  metrics: OverviewLogMetrics | null;
  /** Open the editor once the metrics arrive (Ctrl K "Change SLA target"). */
  openOnLoad?: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const custom = readLogTargets()[logId];
  const rootRef = useRef<HTMLDivElement>(null);
  const opened = useRef(false);
  const canEdit = !!metrics?.sla_label && metrics.sla_source !== 'override';
  useEffect(() => {
    if (!openOnLoad || opened.current || !canEdit || !metrics) return;
    opened.current = true;
    setDraft(String(readLogTargets()[logId] ?? metrics.sla_days ?? ''));
    setEditing(true);
    rootRef.current?.scrollIntoView({ block: 'center' });
  }, [openOnLoad, canEdit, metrics, logId]);

  if (!metrics?.sla_label) return null;

  const days = Number(draft);
  const invalid = draft.trim() !== '' && (!Number.isFinite(days) || days <= 0 || days > 3650);

  const start = () => {
    setDraft(String(custom ?? metrics.sla_days ?? ''));
    setEditing(true);
  };
  const save = () => {
    if (invalid || draft.trim() === '') return;
    writeLogTarget(logId, days);
    setEditing(false);
  };
  const reset = () => {
    writeLogTarget(logId, null);
    setEditing(false);
  };

  return (
    <div
      ref={rootRef}
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line-divider px-5 py-2.5 text-[12px] text-fg-secondary"
    >
      {editing ? (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            save();
          }}
        >
          <Input
            label="Target in days"
            size="sm"
            type="number"
            min={0.01}
            max={3650}
            step="any"
            inputMode="decimal"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            error={invalid ? 'Enter a number of days above 0.' : undefined}
            className="w-[140px]"
            autoFocus
          />
          <Button type="submit" size="sm" variant="primary" disabled={invalid || draft.trim() === ''}>
            Save target
          </Button>
          {custom !== undefined && (
            <Button type="button" size="sm" onClick={reset}>
              Use the typical duration
            </Button>
          )}
          <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)}>
            Cancel
          </Button>
          <span className="basis-full text-fg-muted">Saved in this browser only.</span>
        </form>
      ) : (
        <>
          <span>{metrics.sla_label}</span>
          {metrics.sla_source === 'override' ? (
            <span className="text-fg-muted">Set the Overview to "Per log" to use this log's own target.</span>
          ) : (
            <button
              type="button"
              onClick={start}
              className="rounded font-medium text-fg underline-offset-2 hover:text-accent-strong hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/40"
            >
              Change target
            </button>
          )}
          {metrics.health_note && <span className="basis-full text-fg-muted">{metrics.health_note}</span>}
        </>
      )}
    </div>
  );
}
