import { useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { CheckCircle2, X } from 'lucide-react';
import DataQualityBanner from './DataQualityBanner';
import { plural } from '@/utils/format';

/**
 * Shown on the process map right after "Build the event log" (the upload
 * page navigates with ``state.justUploaded``). It confirms the build, says
 * where the other first-look pages are, and carries the data quality
 * banner that used to live only on Mission control (P2-3).
 */
export default function JustBuiltNotice({
  eventLogId,
  cases,
  events,
}: {
  eventLogId: string;
  cases?: number | null;
  events?: number | null;
}) {
  const justUploaded = Boolean((useLocation().state as { justUploaded?: boolean } | null)?.justUploaded);
  const [hidden, setHidden] = useState(false);
  if (!justUploaded) return null;
  return (
    // The banner brings its own top margin; here it sits under the notice.
    <div className="flex flex-col gap-2 [&>*:last-child]:!mt-0">
      {!hidden && (
        <div className="flex items-start gap-2.5 rounded-lg border border-success/30 bg-success/5 px-3 py-2" role="status">
          <CheckCircle2 size={15} aria-hidden className="mt-0.5 shrink-0 text-success" />
          <p className="m-0 min-w-0 flex-1 text-[13px] leading-normal text-fg">
            Your event log is built
            {cases != null && events != null
              ? `: ${plural(cases, 'case')}, ${plural(events, 'event')}`
              : ''}
            . This is its process map. Mission control and every other analysis are under{' '}
            <Link to={`/process/${eventLogId}?tab=analysis`} className="font-medium text-accent hover:underline">
              All analyses
            </Link>
            .
          </p>
          <button
            type="button"
            onClick={() => setHidden(true)}
            className="shrink-0 rounded p-1 text-fg-faint hover:bg-tint hover:text-fg"
            aria-label="Hide this notice"
          >
            <X size={14} />
          </button>
        </div>
      )}
      <DataQualityBanner eventLogId={eventLogId} />
    </div>
  );
}
