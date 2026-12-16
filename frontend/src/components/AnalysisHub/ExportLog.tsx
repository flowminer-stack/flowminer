import { useState } from 'react';
import { Download, FileDown } from 'lucide-react';
import advancedAnalyses from '@/api/advancedAnalyses';
import { useEventLogData } from '@/hooks/useProcessMining';
import { Note, RequestError, requestErrorText } from './analysisKit';

interface Props { eventLogId: string; }

type Kind = 'original' | 'xes' | 'inputs';

const ITEMS: { kind: Kind; title: string; body: string; button: string }[] = [
  {
    kind: 'original',
    title: 'Original file',
    body: 'The file as it was uploaded, byte for byte.',
    button: 'Download original',
  },
  {
    kind: 'xes',
    title: 'XES event log',
    body:
      'The standard exchange format for process mining tools such as ProM, Disco, Apromore and pm4py. It carries the ' +
      'mapped case, activity and timestamp, the resource as org:resource, and the other columns as event attributes. ' +
      'Large logs take a while to convert.',
    button: 'Download XES',
  },
  {
    kind: 'inputs',
    title: 'Simulation inputs (JSON)',
    body:
      'Numbers mined from this log for an outside simulator: for each activity the mean and spread of the time to ' +
      'the next event, the time between case starts, how many events each person handles at each hour of the day, ' +
      'and how often each next activity follows at a choice. Times are in seconds. The time to the next event ' +
      'includes waiting, because most logs record one timestamp per event.',
    button: 'Download JSON',
  },
];

export default function ExportLog({ eventLogId }: Props) {
  const { eventLog } = useEventLogData(eventLogId);
  const [busy, setBusy] = useState<Kind | null>(null);
  const [error, setError] = useState<string | null>(null);
  const name = eventLog?.name ?? 'event-log';

  const download = async (kind: Kind) => {
    setBusy(kind);
    setError(null);
    try {
      if (kind === 'original') await advancedAnalyses.downloadOriginal(eventLogId, name);
      else if (kind === 'xes') await advancedAnalyses.downloadXes(eventLogId, name);
      else await advancedAnalyses.downloadSimulationInputs(eventLogId, name);
    } catch (e) {
      setError(requestErrorText(e, 'The download failed.'));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <Note>Each download covers the whole log. The filter chips don&apos;t apply here.</Note>
      {error && <RequestError message={error} />}
      <div className="grid gap-3 md:grid-cols-3">
        {ITEMS.map((item) => (
          <div key={item.kind} className="flex flex-col rounded-lg border border-line bg-surface-2 p-3">
            <p className="mb-1 flex items-center gap-1.5 text-[12px] font-semibold text-fg">
              <FileDown size={13} className="text-fg-faint" /> {item.title}
            </p>
            <p className="mb-3 flex-1 text-[11px] leading-relaxed text-fg-muted">{item.body}</p>
            <button onClick={() => download(item.kind)} disabled={busy !== null} className="btn-secondary self-start text-[11px]">
              <Download size={12} /> {busy === item.kind ? 'Preparing...' : item.button}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
