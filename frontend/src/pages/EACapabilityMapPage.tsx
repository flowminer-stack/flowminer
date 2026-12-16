import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Plus, Trash2, ChevronDown, ChevronRight, Search, FileText, Link2, Network, X } from 'lucide-react';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import { Button, Card, CardHeader, EmptyState, Page, PageHeader } from '@/components/ui';
import { HowItWorks } from '@/components/Benchmark/HowItWorks';
import { useWriteLock } from '@/store/authStore';
import {
  governance,
  eventLogs as logsApi,
  projects as projectsApi,
  type Capability,
} from '@/api/client';
import type { EventLog, Project } from '@/types';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import { useProjectsStore } from '@/store';

// Mavim-style EA capability map backed by the ``capabilities`` table.
// Users build a tree of business capabilities (each with a parent),
// link one or more event logs per capability, and drill into a
// process view from any cell. KPI badges show total cases / events
// rolled up across linked logs.

interface CapNode extends Capability {
  children: CapNode[];
}

function buildTree(flat: Capability[]): CapNode[] {
  const map = new Map<string, CapNode>();
  for (const c of flat) map.set(c.id, { ...c, children: [] });
  const roots: CapNode[] = [];
  for (const n of map.values()) {
    if (n.parent_id && map.has(n.parent_id)) {
      map.get(n.parent_id)!.children.push(n);
    } else {
      roots.push(n);
    }
  }
  return roots;
}

export default function EACapabilityMapPage() {
  const navigate = useNavigate();
  const [caps, setCaps] = useState<Capability[]>([]);
  const [allLogs, setAllLogs] = useState<EventLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  // Event-log link picker (replaces the old "paste the log ID" prompt).
  const [linkTarget, setLinkTarget] = useState<Capability | null>(null);
  const [logSearch, setLogSearch] = useState('');
  const [projById, setProjById] = useState<Map<string, string>>(new Map());
  // Name modal for add-root / add-child (replaces window.prompt).
  const [nameTarget, setNameTarget] = useState<{ parentId: string | null } | null>(null);
  const [nameValue, setNameValue] = useState('');
  // Every capability belongs to a project. A root needs one picked; a child
  // takes its parent's on the server.
  const currentProject = useProjectsStore((s) => s.currentProject);
  const [nameProjectId, setNameProjectId] = useState('');
  const nameInputRef = useRef<HTMLInputElement>(null);
  const lock = useWriteLock();

  // Capabilities (the tree) are the ONLY thing this page should block on.
  // Event logs power KPI badges, linked-log names and the link picker — they
  // load in the BACKGROUND so a user with many projects isn't stuck on
  // "Loading capability map…" while N per-project log requests resolve. The
  // old code awaited Promise.allSettled(projects.map(p => list logs)) before
  // clearing `loading`, so the spinner stayed up for the slowest project and
  // grew linearly with project count (there is no batch "all logs" endpoint).
  const reloadCaps = useCallback(
    () => governance.listCapabilities().then(setCaps),
    [],
  );

  const loadLogs = useCallback(() => {
    projectsApi
      .list()
      .then(async (projs) => {
        setProjById(new Map((projs as Project[]).map((p) => [p.id, p.name])));
        const logResults = await Promise.allSettled(
          (projs as Project[]).map((p) => logsApi.list(p.id)),
        );
        setAllLogs(
          logResults
            .filter(
              (r): r is PromiseFulfilledResult<EventLog[]> => r.status === 'fulfilled',
            )
            .flatMap((r) => r.value),
        );
      })
      .catch(() => {
        /* logs are non-critical for rendering the capability tree */
      });
  }, []);

  useEffect(() => {
    setLoading(true);
    reloadCaps().finally(() => setLoading(false));
    loadLogs();
  }, [reloadCaps, loadLogs]);

  const tree = useMemo(() => buildTree(caps), [caps]);
  const logById = useMemo(
    () => new Map(allLogs.map((l) => [l.id, l])),
    [allLogs],
  );

  const openNameModal = (parentId: string | null) => {
    setNameValue('');
    setNameProjectId(currentProject?.id ?? projById.keys().next().value ?? '');
    setNameTarget({ parentId });
    // Focus the input after the modal mounts.
    setTimeout(() => nameInputRef.current?.focus(), 50);
  };

  const handleAddRoot = () => openNameModal(null);
  const handleAddChild = (parentId: string) => openNameModal(parentId);

  const submitName = async () => {
    if (lock) return;
    const trimmed = nameValue.trim();
    if (!trimmed || !nameTarget) return;
    if (nameTarget.parentId) {
      await governance.createCapability({ name: trimmed, parent_id: nameTarget.parentId });
    } else {
      if (!nameProjectId) return;
      await governance.createCapability({ name: trimmed, project_id: nameProjectId });
    }
    setNameTarget(null);
    setNameValue('');
    reloadCaps();
  };

  const handleDelete = async (id: string) => {
    if (lock) return;
    const ok = await confirmDialog({ title: 'Delete this capability?', message: 'This capability and all its children will be permanently removed.', confirmLabel: 'Delete capability', danger: true });
    if (!ok) return;
    await governance.deleteCapability(id);
    reloadCaps();
  };

  const handleLinkLog = (cap: Capability) => {
    setLogSearch('');
    setLinkTarget(cap);
  };

  const doLinkLog = async (logId: string) => {
    if (lock) return;
    if (!linkTarget) return;
    await governance.updateCapability(linkTarget.id, {
      linked_event_log_ids: [...linkTarget.linked_event_log_ids, logId],
    });
    setLinkTarget(null);
    reloadCaps();
  };

  const handleUnlinkLog = async (cap: Capability, logId: string) => {
    if (lock) return;
    await governance.updateCapability(cap.id, {
      linked_event_log_ids: cap.linked_event_log_ids.filter((x) => x !== logId),
    });
    reloadCaps();
  };

  const toggle = (id: string) => {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const renderNode = (node: CapNode, depth = 0) => {
    const isOpen = expanded.has(node.id);
    const linkedLogs = node.linked_event_log_ids
      .map((id) => logById.get(id))
      .filter((l): l is EventLog => !!l);
    const totalCases = linkedLogs.reduce((s, l) => s + (l.total_cases ?? 0), 0);
    const totalEvents = linkedLogs.reduce((s, l) => s + (l.total_events ?? 0), 0);
    return (
      <div key={node.id}>
        <div
          className="flex flex-wrap items-start gap-2 border-b border-line-divider py-3 pr-5"
          style={{ paddingLeft: 12 + depth * 22 }}
        >
          <Button
            variant="ghost"
            size="sm"
            iconOnly
            onClick={() => toggle(node.id)}
            disabled={node.children.length === 0}
            aria-label={isOpen ? `Collapse ${node.name}` : `Expand ${node.name}`}
            aria-expanded={node.children.length > 0 ? isOpen : undefined}
            icon={
              node.children.length > 0 ? (
                isOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />
              ) : (
                <span className="inline-block w-3.5" />
              )
            }
            className="h-7 w-7"
          />
          <div className="min-w-0 flex-[1_1_300px] pt-1">
            <p className="m-0 text-[14px] font-medium text-fg">
              {node.name}
              {node.children.length > 0 && (
                <span className="ml-2 font-mono text-[12px] font-normal text-fg-muted">{node.children.length}</span>
              )}
            </p>
            {node.description && <p className="m-0 text-[12px] text-fg-muted">{node.description}</p>}
            {linkedLogs.length > 0 ? (
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                {linkedLogs.map((l) => (
                  <span
                    key={l.id}
                    className="inline-flex items-center gap-1 rounded-full border border-line-strong bg-surface-2 pl-2.5 pr-1 text-[12px]"
                  >
                    <button
                      type="button"
                      onClick={() => navigate(`/process/${l.id}`)}
                      className="font-mono text-fg-secondary hover:text-fg"
                      title="Open the process map"
                    >
                      {l.name}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleUnlinkLog(node, l.id)}
                      disabled={!!lock}
                      title={lock ?? `Unlink ${l.name}`}
                      aria-label={`Unlink ${l.name}`}
                      className="flex h-5 w-5 items-center justify-center rounded-full text-fg-muted hover:bg-tint hover:text-fg disabled:opacity-40"
                    >
                      <X size={11} />
                    </button>
                  </span>
                ))}
                <span className="text-[12px] text-fg-muted">
                  <span className="font-mono">{totalCases.toLocaleString('en-US')}</span> cases ·{' '}
                  <span className="font-mono">{totalEvents.toLocaleString('en-US')}</span> events
                </span>
              </div>
            ) : (
              <p className="m-0 mt-0.5 text-[12px] text-fg-muted">No log linked yet.</p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              icon={<Plus size={13} />}
              onClick={() => handleAddChild(node.id)}
              disabled={!!lock}
              title={lock ?? 'Add a capability under this one'}
            >
              Sub
            </Button>
            <Button
              size="sm"
              variant="ghost"
              icon={<Link2 size={13} />}
              onClick={() => handleLinkLog(node)}
              disabled={!!lock}
              title={lock ?? 'Link an event log'}
            >
              Log
            </Button>
            <Button
              size="sm"
              variant="ghost"
              iconOnly
              icon={<Trash2 size={13} />}
              onClick={() => handleDelete(node.id)}
              disabled={!!lock}
              title={lock ?? 'Delete capability'}
              aria-label="Delete capability"
            />
          </div>
        </div>
        {isOpen && node.children.map((c) => renderNode(c, depth + 1))}
      </div>
    );
  };

  const newButton = (
    <Button
      variant="primary"
      size="lg"
      icon={<Plus size={15} />}
      onClick={handleAddRoot}
      disabled={!!lock}
      title={lock ?? undefined}
    >
      New capability
    </Button>
  );

  return (
    <Page>
      <PageHeader
        title="Process landscape"
        subtitle="What your business does, as a tree of capabilities, with the event logs that carry each one out."
        actions={newButton}
      />
      <HowItWorks
        steps={[
          'Add a top-level capability, such as Procurement, then the capabilities under it, such as Purchase orders.',
          'Link the event log that carries out a capability. Its cases and events add up on the capability.',
          'Click a linked log to open its process map.',
        ]}
      />
      {loading ? (
        <LoadingSpinner size="md" text="Loading the landscape…" />
      ) : tree.length === 0 ? (
        <EmptyState
          icon={Network}
          title="No capabilities yet"
          description="Start with what the business does, such as Procurement or Order to cash, then link each one to the logs you mined. You see at a glance which capabilities have process data and which don't."
          action={
            <Button
              variant="primary"
              icon={<Plus size={14} />}
              onClick={handleAddRoot}
              disabled={!!lock}
              title={lock ?? undefined}
            >
              New capability
            </Button>
          }
        />
      ) : (
        <Card aria-labelledby="ea-h">
          <CardHeader
            id="ea-h"
            title="Capabilities"
            subtitle={
              <span>
                <span className="font-mono">{caps.length}</span> capabilit{caps.length === 1 ? 'y' : 'ies'},{' '}
                <span className="font-mono">{caps.filter((c) => c.linked_event_log_ids.length > 0).length}</span> with a
                linked log
              </span>
            }
            action={
              <Button
                variant="ghost"
                size="sm"
                onClick={() =>
                  setExpanded((prev) => (prev.size > 0 ? new Set() : new Set(caps.map((c) => c.id))))
                }
              >
                {expanded.size > 0 ? 'Collapse all' : 'Expand all'}
              </Button>
            }
          />
          <div className="-mb-px">{tree.map((n) => renderNode(n))}</div>
        </Card>
      )}

      {/* Name modal — add root / add sub-capability */}
      <Modal
        isOpen={!!nameTarget}
        onClose={() => setNameTarget(null)}
        title={nameTarget?.parentId ? 'New capability under this one' : 'New capability'}
        size="sm"
      >
        <div className="space-y-4">
          <div>
            <label className="mb-1 block text-[11px] font-medium text-fg-muted">
              Capability name
            </label>
            <input
              ref={nameInputRef}
              value={nameValue}
              onChange={(e) => setNameValue(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') submitName(); }}
              placeholder="e.g. Purchase Orders"
              className="h-9 w-full rounded-lg border border-line-strong bg-surface-2 px-3 text-[13px] text-fg placeholder:text-fg-muted focus:border-ink focus:outline-none"
            />
          </div>
          {!nameTarget?.parentId && (
            <div>
              <label className="mb-1 block text-[11px] font-medium text-fg-muted">Project</label>
              <select
                value={nameProjectId}
                onChange={(e) => setNameProjectId(e.target.value)}
                className="input w-full text-[12px]"
              >
                <option value="">Choose a project</option>
                {[...projById.entries()].map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <Button onClick={() => setNameTarget(null)}>Cancel</Button>
            <Button
              variant="primary"
              onClick={submitName}
              disabled={!nameValue.trim() || (!nameTarget?.parentId && !nameProjectId)}
            >
              Create
            </Button>
          </div>
        </div>
      </Modal>

      {linkTarget && (() => {
        const linked = new Set(linkTarget.linked_event_log_ids);
        // The API only links logs from the capability's own project.
        const available = allLogs.filter(
          (l) =>
            !linked.has(l.id) &&
            (!linkTarget.project_id || l.project_id === linkTarget.project_id),
        );
        const q = logSearch.trim().toLowerCase();
        const candidates = q
          ? available.filter(
              (l) =>
                l.name.toLowerCase().includes(q) ||
                (projById.get(l.project_id) ?? '').toLowerCase().includes(q),
            )
          : available;
        return (
          <Modal
            isOpen
            onClose={() => setLinkTarget(null)}
            title={`Link an event log to ${linkTarget.name}`}
            size="md"
          >
            {available.length === 0 ? (
              <p className="py-6 text-center text-[12px] text-fg-muted">
                {allLogs.length === 0
                  ? 'No event logs yet. Upload one to a project first.'
                  : 'Every log in this project is already linked to this capability.'}
              </p>
            ) : (
              <>
                <div className="relative mb-3">
                  <Search
                    size={13}
                    className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-fg-faint"
                  />
                  <input
                    value={logSearch}
                    onChange={(e) => setLogSearch(e.target.value)}
                    placeholder="Search logs by name or project"
                    className="w-full rounded-lg border border-line bg-surface-1 py-2 pl-8 pr-3 text-[12px] text-fg placeholder:text-fg-faint focus:border-accent focus:outline-none"
                  />
                </div>
                <div className="max-h-[50vh] space-y-1 overflow-y-auto">
                  {candidates.length === 0 ? (
                    <p className="py-6 text-center text-[12px] text-fg-muted">
                      No logs match {logSearch}.
                    </p>
                  ) : (
                    candidates.map((l) => (
                      <button
                        key={l.id}
                        type="button"
                        onClick={() => doLinkLog(l.id)}
                        className="flex w-full items-center gap-3 rounded-lg border border-line bg-surface-1 px-3 py-2 text-left transition-colors hover:bg-surface-3"
                      >
                        <FileText size={14} className="shrink-0 text-fg-muted" />
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-mono text-[13px] text-fg">{l.name}</p>
                          <p className="truncate text-[12px] text-fg-muted">
                            {projById.get(l.project_id) ?? 'Unknown project'}
                            {' · '}
                            {(l.total_cases ?? 0).toLocaleString()} cases ·{' '}
                            {(l.total_events ?? 0).toLocaleString()} events
                          </p>
                        </div>
                        <Plus size={13} className="shrink-0 text-fg-faint" />
                      </button>
                    ))
                  )}
                </div>
              </>
            )}
          </Modal>
        );
      })()}
    </Page>
  );
}
