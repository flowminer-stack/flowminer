import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, Tags, X } from 'lucide-react';
import advancedAnalyses, { type CaseTag } from '@/api/advancedAnalyses';
import { useCanWrite } from '@/store';
import { Button, EmptyState } from '@/components/ui';
import { AnalysisCard, Note, RequestError, RequestProgress, requestErrorText, useRequest } from './analysisKit';
import { useWriteLock } from '@/store/authStore';

interface Props { eventLogId: string; }

const LIST_CAP = 500;

export default function CaseTags({ eventLogId }: Props) {
  const canWrite = useCanWrite();
  const writeLock = useWriteLock();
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

  const field = 'input h-9 py-0 text-[13px]';
  const fieldLabel = 'flex flex-col gap-1 text-[12px] text-fg-muted';

  return (
    <div className="flex flex-col gap-3.5">
      <Note>
        Labels on single cases, for example &quot;escalated&quot; or &quot;checked by audit&quot;. Action rules with the
        &quot;Tag case&quot; action add tags here too (see{' '}
        <Link to="/action-rules" className="font-medium text-accent-strong hover:underline">Action rules</Link>). Tags are
        notes for people. No analysis or filter reads them yet. FlowMiner doesn&apos;t check that the case ID exists in
        the log.
      </Note>

      {(canWrite || writeLock) && (
        <AnalysisCard title="Tag a case">
          <div className="flex flex-wrap items-end gap-2.5">
            <label htmlFor="r006-tag-case" className={fieldLabel}>
              Case ID
              <input id="r006-tag-case" disabled={!canWrite} value={caseId} onChange={(e) => setCaseId(e.target.value)} className={field + ' w-36 font-mono'} />
            </label>
            <label htmlFor="r006-tag-name" className={fieldLabel}>
              Tag
              <input id="r006-tag-name" disabled={!canWrite} value={tag} onChange={(e) => setTag(e.target.value)} list="r006-tag-names" className={field + ' w-40'} />
              <datalist id="r006-tag-names">
                {groups.map(([name]) => <option key={name} value={name} />)}
              </datalist>
            </label>
            <label htmlFor="r006-tag-note" className={fieldLabel + ' min-w-[10rem] flex-1'}>
              Note (optional)
              <input
                id="r006-tag-note"
                disabled={!canWrite}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && add()}
                className={field}
              />
            </label>
            <Button variant="primary" size="md" icon={<Plus size={14} />} onClick={add} disabled={!canWrite || saving || !caseId.trim() || !tag.trim()} title={writeLock ?? undefined}>
              Add tag
            </Button>
          </div>
        </AnalysisCard>
      )}
      {actionError && <RequestError message={actionError} />}

      {req.loading && !req.data && <RequestProgress label="Loading tags" elapsedSec={req.elapsedSec} />}
      {req.error && <RequestError message={req.error} onRetry={load} />}
      {req.data && (
        groups.length === 0 ? (
          <EmptyState icon={Tags} title="No tags yet" description="No case in this log has a tag yet." />
        ) : (
          <>
            {req.data.length >= LIST_CAP && <Note>Showing the {LIST_CAP} newest tags.</Note>}
            <AnalysisCard title="Tags, most used first" padded={false}>
              <ul className="m-0 list-none p-0">
                {groups.map(([name, list]) => (
                  <li key={name} className="flex flex-col gap-2 border-b border-line-divider px-[18px] py-3.5 last:border-b-0">
                    <p className="text-[14px] font-medium text-fg">
                      {name}{' '}
                      <span className="text-[12px] font-normal text-fg-muted">
                        <span className="font-mono">{list.length}</span> {list.length === 1 ? 'case' : 'cases'}
                      </span>
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {list.map((t) => (
                        <span
                          key={t.id}
                          className="inline-flex items-center gap-1.5 rounded-md bg-tint px-2 py-0.5 text-[12.5px] text-fg-secondary"
                          title={t.note ?? undefined}
                        >
                          <span className="font-mono">{t.case_id}</span>
                          {t.note && <span className="text-fg-muted">({t.note})</span>}
                          {canWrite && (
                            <button
                              type="button"
                              onClick={() => remove(t.id)}
                              className="rounded text-fg-muted hover:text-accent-strong"
                              aria-label={`Remove ${name} from case ${t.case_id}`}
                            >
                              <X size={12} />
                            </button>
                          )}
                        </span>
                      ))}
                    </div>
                  </li>
                ))}
              </ul>
            </AnalysisCard>
          </>
        )
      )}
    </div>
  );
}
