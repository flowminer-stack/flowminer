import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, Tags, X } from 'lucide-react';
import advancedAnalyses, { type CaseTag } from '@/api/advancedAnalyses';
import { useCanWrite } from '@/store';
import { Note, RequestError, RequestProgress, requestErrorText, useRequest } from './analysisKit';

interface Props { eventLogId: string; }

const LIST_CAP = 500;

export default function CaseTags({ eventLogId }: Props) {
  const canWrite = useCanWrite();
  const req = useRequest<CaseTag[]>(eventLogId, 'r006_case_tags');
  const [caseId, setCaseId] = useState('');
  const [tag, setTag] = useState('');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = () => req.run(() => advancedAnalyses.listCaseTags(eventLogId), 'Could not load the case tags.');
  useEffect(() => {
    if (!req.data && !req.loading && !req.error) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventLogId]);

  const groups = useMemo(() => {
    const out = new Map<string, CaseTag[]>();
    for (const t of req.data ?? []) {
      const list = out.get(t.tag) ?? [];
      list.push(t);
      out.set(t.tag, list);
    }
    return [...out.entries()].sort((a, b) => b[1].length - a[1].length);
  }, [req.data]);

  const add = async () => {
    if (!caseId.trim() || !tag.trim()) return;
    setSaving(true);
    setActionError(null);
    try {
      await advancedAnalyses.createCaseTag(eventLogId, caseId.trim(), tag.trim(), note.trim() || null);
      setCaseId('');
      setNote('');
      load();
    } catch (e) {
      setActionError(requestErrorText(e, 'Could not add the tag.'));
    } finally {
      setSaving(false);
    }
  };

  const remove = async (id: string) => {
    setActionError(null);
    try {
      await advancedAnalyses.deleteCaseTag(id);
      load();
    } catch (e) {
      setActionError(requestErrorText(e, 'Could not remove the tag.'));
    }
  };

  return (
    <div className="space-y-4">
      <Note>
        Labels on single cases, for example &quot;escalated&quot; or &quot;checked by audit&quot;. Action rules with the
        &quot;Tag case&quot; action add tags here too (see{' '}
        <Link to="/action-rules" className="text-accent hover:underline">Action rules</Link>). Tags are notes for
        people: no analysis or filter reads them yet. FlowMiner doesn&apos;t check that the case ID exists in the log.
      </Note>

      {canWrite && (
        <div className="flex flex-wrap items-end gap-2 text-[11px]">
          <div>
            <label htmlFor="r006-tag-case" className="mb-1 block font-medium text-fg-secondary">Case ID</label>
            <input id="r006-tag-case" value={caseId} onChange={(e) => setCaseId(e.target.value)}
              className="w-36 rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent" />
          </div>
          <div>
            <label htmlFor="r006-tag-name" className="mb-1 block font-medium text-fg-secondary">Tag</label>
            <input id="r006-tag-name" value={tag} onChange={(e) => setTag(e.target.value)} list="r006-tag-names"
              className="w-36 rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent" />
            <datalist id="r006-tag-names">
              {groups.map(([name]) => <option key={name} value={name} />)}
            </datalist>
          </div>
          <div className="min-w-[10rem] flex-1">
            <label htmlFor="r006-tag-note" className="mb-1 block font-medium text-fg-secondary">Note (optional)</label>
            <input id="r006-tag-note" value={note} onChange={(e) => setNote(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && add()}
              className="w-full rounded border border-line bg-surface-1 px-2 py-1 text-fg outline-none focus:border-accent" />
          </div>
          <button onClick={add} disabled={saving || !caseId.trim() || !tag.trim()} className="btn-primary text-[11px]">
            <Plus size={12} /> Add tag
          </button>
        </div>
      )}
      {actionError && <RequestError message={actionError} />}

      {req.loading && !req.data && <RequestProgress label="Loading tags" elapsedSec={req.elapsedSec} />}
      {req.error && <RequestError message={req.error} onRetry={load} />}
      {req.data && (
        groups.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-12 text-center">
            <Tags size={28} className="mb-2 text-fg-ghost" />
            <p className="text-[12px] text-fg-muted">No case in this log has a tag yet.</p>
          </div>
        ) : (
          <div className="space-y-3">
            {req.data.length >= LIST_CAP && <Note>Showing the {LIST_CAP} newest tags.</Note>}
            {groups.map(([name, list]) => (
              <div key={name} className="rounded-lg border border-line bg-surface-2 p-3">
                <p className="mb-2 text-[11px] font-semibold text-fg">
                  {name} <span className="font-normal text-fg-faint">{list.length} {list.length === 1 ? 'case' : 'cases'}</span>
                </p>
                <div className="flex flex-wrap gap-1">
                  {list.map((t) => (
                    <span key={t.id} className="inline-flex items-center gap-1 rounded bg-surface-1 px-1.5 py-0.5 text-[10px] text-fg-secondary" title={t.note ?? undefined}>
                      <span className="font-mono">{t.case_id}</span>
                      {t.note && <span className="text-fg-faint">({t.note})</span>}
                      {canWrite && (
                        <button onClick={() => remove(t.id)} className="text-fg-faint hover:text-danger" aria-label={`Remove ${name} from case ${t.case_id}`}>
                          <X size={10} />
                        </button>
                      )}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )
      )}
    </div>
  );
}
