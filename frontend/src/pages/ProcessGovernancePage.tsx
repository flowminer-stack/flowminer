import { useCallback, useEffect, useState } from 'react';
import { FileCheck, Plus, Clock } from 'lucide-react';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import { Button, Card, CardHeader, EmptyState, Page, PageHeader, Pill, SegmentedControl, type PillTone } from '@/components/ui';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import { useWriteLock } from '@/store/authStore';
import { governance, type GovernanceEntry, type GovernanceStatus } from '@/api/client';
import ChangeRequestsPanel from '@/components/Governance/ChangeRequestsPanel';
import { useProjectsStore } from '@/store';
import { promptDialog } from '@/components/common/ConfirmDialog';

// ARIS Flows-style governance lifecycle. Backed by ``governance_entries``
// + ``governance_transitions`` so every promotion is recorded with
// actor + comment in an immutable audit trail. The previous MVP used
// localStorage; this is the real thing.

const STATUS_TONE: Record<GovernanceStatus, PillTone> = {
  draft: 'neutral',
  review: 'warning',
  approved: 'success',
  published: 'info',
  retired: 'accent',
};

const STATUS_LABEL: Record<GovernanceStatus, string> = {
  draft: 'Draft',
  review: 'Review',
  approved: 'Approved',
  published: 'Published',
  retired: 'Retired',
};

const STATUS_HINT: Record<GovernanceStatus, string> = {
  draft: 'work in progress',
  review: 'waiting for sign-off',
  approved: 'signed off',
  published: 'the official version',
  retired: 'replaced',
};

const STAGES: GovernanceStatus[] = ['draft', 'review', 'approved', 'published', 'retired'];

const nextState: Record<GovernanceStatus, GovernanceStatus | null> = {
  draft: 'review',
  review: 'approved',
  approved: 'published',
  published: 'retired',
  retired: null,
};

type Tab = 'entries' | 'change-requests';

export default function ProcessGovernancePage() {
  const [tab, setTab] = useState<Tab>('entries');
  const [entries, setEntries] = useState<GovernanceEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState<Record<string, unknown[]>>({});

  // Entries and change requests both belong to a project.
  const projects = useProjectsStore((s) => s.projects);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);
  const currentProject = useProjectsStore((s) => s.currentProject);
  const activeProjectId = useActiveContextStore((s) => s.projectId);
  const [selectedProjectId, setSelectedProjectId] = useState<string>('');

  // The project in use: the open one, else the one the sidebar remembers,
  // else the picker.
  const currentProjectId = currentProject?.id ?? activeProjectId ?? '';
  const projectId = currentProjectId || selectedProjectId;
  const lock = useWriteLock();

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  // With no project open, start on the first one rather than an empty page.
  useEffect(() => {
    if (!currentProjectId && !selectedProjectId && projects.length > 0) setSelectedProjectId(projects[0].id);
  }, [currentProjectId, selectedProjectId, projects]);

  const reload = useCallback(() => {
    if (!projectId) {
      setEntries([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    governance
      .listEntries(projectId)
      .then(setEntries)
      .finally(() => setLoading(false));
  }, [projectId]);

  useEffect(reload, [reload]);

  const handleAdd = async () => {
    if (!projectId || lock) return;
    await governance.createEntry({
      name: 'Untitled process',
      version: '1.0',
      notes: '',
      project_id: projectId,
    });
    reload();
  };

  const updateField = async (id: string, patch: Partial<GovernanceEntry>) => {
    const e = entries.find((x) => x.id === id);
    if (!e || lock) return;
    await governance.updateEntry(id, {
      name: patch.name ?? e.name,
      version: patch.version ?? e.version,
      notes: patch.notes ?? e.notes,
    });
    setEntries((prev) => prev.map((x) => (x.id === id ? { ...x, ...patch } : x)));
  };

  const promote = async (id: string) => {
    const e = entries.find((x) => x.id === id);
    if (!e) return;
    const n = nextState[e.status];
    if (!n) return;
    const result = await promptDialog({
      title: `Move "${e.name}" to ${STATUS_LABEL[n].toLowerCase()}`,
      message: 'The move is logged with your name and comment.',
      confirmLabel: 'Move',
      fields: [{ key: 'comment', label: 'Comment (optional)', multiline: true }],
    });
    if (!result) return;
    await governance.promoteEntry(id, n, result.comment || undefined);
    reload();
  };

  const showHistory = async (id: string) => {
    if (expanded[id]) {
      setExpanded((p) => {
        const copy = { ...p };
        delete copy[id];
        return copy;
      });
      return;
    }
    const h = await governance.entryHistory(id);
    setExpanded((p) => ({ ...p, [id]: h }));
  };

  const header = (
    <PageHeader
      title="Process governance"
      subtitle="Approve process models step by step. Every move is logged with who made it and why."
      actions={
        tab === 'entries' ? (
          <Button
            variant="primary"
            size="lg"
            icon={<Plus size={15} />}
            onClick={handleAdd}
            disabled={!projectId || !!lock}
            title={lock ?? undefined}
          >
            New process entry
          </Button>
        ) : undefined
      }
    />
  );

  return (
    <Page>
      {header}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentedControl
          label="View"
          value={tab}
          onChange={setTab}
          options={[
            { value: 'entries', label: 'Lifecycle' },
            { value: 'change-requests', label: 'Change requests' },
          ]}
        />
        {!currentProjectId && (
          <label className="flex items-center gap-2 text-[13px] text-fg-secondary">
            Project
            <select
              value={selectedProjectId}
              onChange={(e) => setSelectedProjectId(e.target.value)}
              className="h-9 min-w-[220px] rounded-lg border border-line-strong bg-surface-2 px-3 text-[13px] text-fg"
            >
              <option value="">Choose a project</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {tab === 'entries' && (
        <>
          <ol
            aria-label="Lifecycle"
            className="m-0 flex list-none flex-wrap items-center gap-x-2 gap-y-2 rounded-xl border border-line bg-surface-2 px-5 py-3 text-[12px] text-fg-muted"
          >
            {STAGES.map((st, i) => (
              <li key={st} className="flex items-center gap-2">
                {i > 0 && <span aria-hidden>→</span>}
                <Pill tone={STATUS_TONE[st]} shape="tag">
                  {STATUS_LABEL[st]}
                </Pill>
                <span>{STATUS_HINT[st]}</span>
              </li>
            ))}
          </ol>

          {!projectId ? (
            <EmptyState icon={FileCheck} title="Choose a project" description="Entries and change requests belong to a project." />
          ) : loading ? (
            <LoadingSpinner size="md" text="Loading entries…" />
          ) : entries.length === 0 ? (
            <EmptyState
              icon={FileCheck}
              title="No process entries yet"
              description="Add a process model, such as Order to cash v2, then promote it step by step. Each promotion is logged with who made it and their comment."
              action={
                <Button
                  variant="primary"
                  icon={<Plus size={14} />}
                  onClick={handleAdd}
                  disabled={!!lock}
                  title={lock ?? undefined}
                >
                  New process entry
                </Button>
              }
            />
          ) : (
            <Card aria-labelledby="gov-h">
              <CardHeader
                id="gov-h"
                title="Entries"
                subtitle={
                  <span>
                    <span className="font-mono">{entries.length}</span> process model{entries.length === 1 ? '' : 's'}
                  </span>
                }
              />
              {entries.map((e) => {
                const history = expanded[e.id];
                const next = nextState[e.status];
                return (
                  <div key={e.id} className="border-b border-line-divider px-5 py-3.5 last:border-b-0">
                    <div className="flex flex-wrap items-start gap-3">
                      <div className="min-w-0 flex-[1_1_320px]">
                        <input
                          value={e.name}
                          readOnly={!!lock}
                          aria-label="Name"
                          onChange={(ev) => updateField(e.id, { name: ev.target.value })}
                          className="w-full bg-transparent text-[14px] font-medium text-fg outline-none"
                        />
                        <div className="mt-1 flex flex-wrap items-center gap-3 text-[12px] text-fg-muted">
                          <Pill tone={STATUS_TONE[e.status]} shape="tag">
                            {STATUS_LABEL[e.status]}
                          </Pill>
                          <span className="flex items-center font-mono">
                            v
                            <input
                              value={e.version}
                              readOnly={!!lock}
                              aria-label="Version"
                              onChange={(ev) => updateField(e.id, { version: ev.target.value })}
                              className="w-12 bg-transparent text-fg-secondary outline-none"
                            />
                          </span>
                          <span>
                            Updated <span className="font-mono">{new Date(e.updated_at).toLocaleDateString()}</span>
                          </span>
                        </div>
                        <textarea
                          value={e.notes ?? ''}
                          readOnly={!!lock}
                          aria-label="Notes"
                          onChange={(ev) => updateField(e.id, { notes: ev.target.value })}
                          placeholder={lock ? '' : 'Notes, reasons, open questions'}
                          className="mt-1 w-full resize-none bg-transparent text-[13px] text-fg-secondary outline-none"
                          rows={1}
                        />
                      </div>
                      <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                        <Button
                          variant="ghost"
                          size="sm"
                          icon={<Clock size={13} />}
                          onClick={() => showHistory(e.id)}
                          aria-expanded={!!history}
                        >
                          History
                        </Button>
                        {next && (
                          <Button
                            size="sm"
                            onClick={() => promote(e.id)}
                            disabled={!!lock}
                            title={lock ?? undefined}
                          >
                            Move to {STATUS_LABEL[next].toLowerCase()}
                          </Button>
                        )}
                      </div>
                    </div>
                    {history && Array.isArray(history) && (
                      <ol className="m-0 mt-3 list-none space-y-1 rounded-lg bg-surface-1 px-3 py-2 text-[12px] text-fg-muted">
                        {history.length === 0 && <li>No promotions yet.</li>}
                        {(
                          history as Array<{
                            id: string;
                            from_status: GovernanceStatus | null;
                            to_status: GovernanceStatus;
                            comment: string | null;
                            created_at: string;
                          }>
                        ).map((h) => (
                          <li key={h.id}>
                            <span className="font-medium text-fg">
                              {h.from_status ? STATUS_LABEL[h.from_status] : 'Created'} → {STATUS_LABEL[h.to_status]}
                            </span>{' '}
                            · <span className="font-mono">{new Date(h.created_at).toLocaleString()}</span>
                            {h.comment && <> · {h.comment}</>}
                          </li>
                        ))}
                      </ol>
                    )}
                  </div>
                );
              })}
            </Card>
          )}
        </>
      )}

      {tab === 'change-requests' &&
        (projectId ? (
          <ChangeRequestsPanel projectId={projectId} />
        ) : (
          <EmptyState icon={FileCheck} title="Choose a project" description="Change requests belong to a project." />
        ))}
    </Page>
  );
}
