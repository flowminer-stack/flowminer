import { useEffect, useRef, useState } from 'react';
import { Button, Input, LockNote } from '@/components/ui';
import { eventLogs } from '@/api/client';
import { useWriteLock } from '@/store/authStore';
import { useUIStore } from '@/store';
import type { OverviewLogMetrics } from '@/types/dashboardData';
import { errorMessage, readLogTargets, refreshWorkspaceMetrics, writeLogTarget } from './workspaceMetrics';

// The SLA target behind a log's health score, with a way to change it. The
// target is saved in the log's settings, so everyone on the project sees the
// same one. Targets this browser kept before that are offered once.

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
  const lock = useWriteLock();
  const addNotification = useUIStore((s) => s.addNotification);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);
  const [local, setLocal] = useState<number | undefined>(() => readLogTargets()[logId]);
  const rootRef = useRef<HTMLDivElement>(null);
  const opened = useRef(false);
  const custom = metrics?.sla_source === 'custom';
  const canEdit = !!metrics?.sla_label && metrics.sla_source !== 'override';
  useEffect(() => {
    if (!openOnLoad || opened.current || !canEdit || !metrics) return;
    opened.current = true;
    setDraft(String(metrics.sla_days ?? ''));
    setEditing(true);
    rootRef.current?.scrollIntoView({ block: 'center' });
  }, [openOnLoad, canEdit, metrics]);

  if (!metrics?.sla_label) return null;

  const days = Number(draft);
  const invalid = draft.trim() !== '' && (!Number.isFinite(days) || days <= 0 || days > 3650);

  const saveTarget = async (value: number | null, done?: string) => {
    setBusy(true);
    try {
      await eventLogs.updateSettings(logId, { sla_target_days: value });
      refreshWorkspaceMetrics();
      setEditing(false);
      if (done) addNotification({ type: 'success', title: done });
      return true;
    } catch (e) {
      addNotification({ type: 'error', title: errorMessage(e, 'Could not save the target') });
      return false;
    } finally {
      setBusy(false);
    }
  };

  const forgetLocal = () => {
    writeLogTarget(logId, null);
    setLocal(undefined);
  };

  const start = () => {
    setDraft(String(metrics.sla_days ?? ''));
    setEditing(true);
  };
  const save = () => {
    if (invalid || draft.trim() === '' || lock) return;
    void saveTarget(days, 'Target saved for everyone on this project');
  };

  // A target this browser kept before targets were shared: offer it once.
  const offer = local !== undefined && !custom && metrics.sla_source !== 'override' && (
    <div className="flex basis-full flex-wrap items-center gap-2 rounded-lg bg-surface-2 px-3 py-2">
      <span className="text-fg">
        This browser has a target of {local} {local === 1 ? 'day' : 'days'} for this log from before targets were
        shared. Save this target for everyone?
      </span>
      <Button
        size="sm"
        variant="primary"
        lockReason={lock}
        disabled={busy}
        onClick={async () => {
          if (await saveTarget(local, 'Target saved for everyone on this project')) forgetLocal();
        }}
      >
        Save for everyone
      </Button>
      <Button size="sm" variant="ghost" onClick={forgetLocal}>
        Discard it
      </Button>
    </div>
  );

  return (
    <div
      ref={rootRef}
      className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line-divider px-5 py-2.5 text-[12px] text-fg-secondary"
    >
      {offer}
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
          <Button
            type="submit"
            size="sm"
            variant="primary"
            lockReason={lock}
            disabled={invalid || draft.trim() === '' || busy}
          >
            Save target
          </Button>
          {custom && (
            <Button
              type="button"
              size="sm"
              lockReason={lock}
              disabled={busy}
              onClick={() => void saveTarget(null, "Back to the log's typical duration")}
            >
              Use the typical duration
            </Button>
          )}
          <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)}>
            Cancel
          </Button>
          <span className="basis-full text-fg-muted">Saved for everyone on this project.</span>
          <LockNote reason={lock} className="basis-full" />
        </form>
      ) : (
        <>
          <span>{metrics.sla_label}</span>
          {metrics.sla_source === 'override' ? (
            <span className="text-fg-muted">This is the Overview setting. Open the log's project page to change its own target.</span>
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
