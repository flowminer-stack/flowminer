import { RefreshCw } from 'lucide-react';
import type { Connector } from '@/types';

/** What changed in the edit flow, for the notice's last words. */
export type SourceChange = 'table' | 'query' | 'object' | 'mapping' | 'settings';

const CHANGE_WORDS: Record<SourceChange, string> = {
  table: 'the new table',
  query: 'the new query',
  object: 'the new selection',
  mapping: 'the new column mapping',
  settings: 'the new settings',
};

function casesText(connector: Connector): string {
  const n = connector.event_log?.total_cases;
  if (n == null || n <= 0) return "the cases in this source's log";
  return `the ${n.toLocaleString()} ${n === 1 ? 'case' : 'cases'} in this source's log`;
}

/**
 * Shown in the edit flow of a connector that already filled a log, when the
 * next sync will throw that log's rows away. Changing the table, query or
 * mapping makes the backend start over instead of appending.
 */
export function ReplaceLogNotice({
  connector,
  change,
  when = 'now',
}: {
  connector: Connector;
  change: SourceChange;
  /** "now": the button below syncs. "later": the sync is a step away. */
  when?: 'now' | 'later';
}) {
  const what = CHANGE_WORDS[change];
  const lead = when === 'now' ? 'This replaces' : 'Using this data replaces';
  const logName = connector.event_log?.name;
  return (
    <div
      role="status"
      className="flex items-start gap-2.5 rounded-xl border border-warning-line bg-warning-soft px-4 py-3 text-[13.5px] leading-normal text-fg"
    >
      <RefreshCw size={16} className="mt-0.5 shrink-0 text-warning" aria-hidden />
      <span>
        <b className="font-semibold">
          {lead} {casesText(connector)} with data from {what}.
        </b>{' '}
        {when === 'now'
          ? `The rows read before${logName ? ` into "${logName}"` : ''} are removed when the sync starts. Saved views and analyses of the log will show the new data.`
          : 'Nothing changes until you sync on the next step.'}
      </span>
    </div>
  );
}
