import { useState } from 'react';
import { useLocation } from 'react-router-dom';
import { AlertTriangle, ShieldCheck, X } from 'lucide-react';
import clsx from 'clsx';
import { mining as miningApi } from '@/api/client';
import type { DataQualityResponse } from '@/types';
import { useAnalysisData } from '@/hooks/useAnalysisData';
import DataQualityCard from './DataQualityCard';
import { plural } from '@/utils/format';

const dismissKey = (eventLogId: string) => `flowminer-quality-dismissed::${eventLogId}`;

function readDismissed(eventLogId: string): boolean {
  try {
    return localStorage.getItem(dismissKey(eventLogId)) === '1';
  } catch {
    return false;
  }
}

/**
 * Data-quality warning for pages a user lands on after an upload.
 *
 * The upload flow lands on the process map (and used to land on Mission control), so the quality report
 * on the upload page's last step was never seen (U-051). This banner shows
 * when the score is below 80 or any issue is an error or a warning, lists
 * the first two issues and opens the full report in place. Dismissing it
 * hides it for this log in this browser.
 *
 * Right after an upload (the upload page navigates here with
 * ``state.justUploaded``) it also shows a one-line score when the log looks
 * fine, so the report is one click away on the first visit (R-002).
 */
export default function DataQualityBanner({ eventLogId }: { eventLogId: string }) {
  const { data } = useAnalysisData<DataQualityResponse>(
    eventLogId, 'data_quality', miningApi.getQuality, 'Failed to load quality report.',
  );
  const [dismissed, setDismissed] = useState(() => readDismissed(eventLogId));
  const [open, setOpen] = useState(false);
  const justUploaded = Boolean((useLocation().state as { justUploaded?: boolean } | null)?.justUploaded);

  if (!data || dismissed) return null;
  const serious = data.issues.filter((i) => i.severity === 'error' || i.severity === 'warning');
  if (data.overall_score >= 80 && serious.length === 0) {
    if (!justUploaded) return null;
    return (
      <div className="mt-6 rounded-lg border border-success/30 bg-success/5 p-3" role="status">
        <div className="flex items-center gap-2">
          <ShieldCheck size={15} className="shrink-0 text-success" />
          <p className="flex-1 text-[12px] text-fg">
            Data quality score {data.overall_score} of 100.{' '}
            {data.issues.length === 0
              ? 'No issues found in this log.'
              : `No serious issues. ${data.issues.length} note${data.issues.length !== 1 ? 's are' : ' is'} worth a look.`}
          </p>
          {data.issues.length > 0 && (
            <button
              type="button"
              onClick={() => setOpen((o) => !o)}
              className="shrink-0 text-[12px] font-medium text-accent hover:underline"
            >
              {open ? 'Hide the report' : 'Show the report'}
            </button>
          )}
        </div>
        {open && <DataQualityCard eventLogId={eventLogId} />}
      </div>
    );
  }

  const dismiss = () => {
    try {
      localStorage.setItem(dismissKey(eventLogId), '1');
    } catch {
      // Private mode: hide for this visit only.
    }
    setDismissed(true);
  };

  return (
    <div
      className={clsx(
        'mt-6 rounded-lg border p-4',
        data.overall_score < 50 ? 'border-danger/30 bg-danger/5' : 'border-warning/30 bg-warning/5',
      )}
      role="status"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle
          size={16}
          className={clsx('mt-0.5 shrink-0', data.overall_score < 50 ? 'text-danger' : 'text-warning')}
        />
        <div className="min-w-0 flex-1">
          <p className="text-[13px] font-semibold text-fg">
            Data quality score {data.overall_score} of 100: check the log before trusting the numbers
          </p>
          <ul className="mt-1 space-y-0.5 text-[12px] text-fg-muted">
            {(serious.length ? serious : data.issues).slice(0, 2).map((i) => (
              <li key={i.message}>{i.message}</li>
            ))}
          </ul>
          <button
            type="button"
            onClick={() => setOpen((o) => !o)}
            className="mt-2 text-[12px] font-medium text-accent hover:underline"
          >
            {open ? 'Hide the report' : `Show the full report (${plural(data.issues.length, 'issue')})`}
          </button>
        </div>
        <button
          type="button"
          onClick={dismiss}
          className="shrink-0 rounded p-1 text-fg-faint hover:bg-tint hover:text-fg"
          aria-label="Dismiss the data quality warning for this log"
          title="Don't show again for this log"
        >
          <X size={14} />
        </button>
      </div>
      {open && <DataQualityCard eventLogId={eventLogId} />}
    </div>
  );
}
