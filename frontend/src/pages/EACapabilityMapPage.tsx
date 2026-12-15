import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Grid3x3, Plus, Trash2, ChevronDown, ChevronRight, Search, FileText } from 'lucide-react';
import PageHeader from '@/components/common/PageHeader';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import FeatureGuide from '@/components/common/FeatureGuide';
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
    if (!linkTarget) return;
    await governance.updateCapability(linkTarget.id, {
      linked_event_log_ids: [...linkTarget.linked_event_log_ids, logId],
    });
    setLinkTarget(null);
    reloadCaps();
  };

  const handleUnlinkLog = async (cap: Capability, logId: string) => {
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
      <div key={node.id} style={{ marginLeft: depth * 18 }}>
        <div className="mt-1.5 flex items-start gap-2 rounded-lg border border-line bg-surface-1 p-3">
          <button
            type="button"
            onClick={() => toggle(node.id)}
            className="mt-0.5 text-fg-faint hover:text-fg"
          >
            {node.children.length > 0 ? (
              isOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />
            ) : (
              <span className="inline-block w-3" />
            )}
          </button>
          <div className="min-w-0 flex-1">
            <p className="text-[12px] font-semibold text-fg">{node.name}</p>
            {node.description && (
              <p className="text-[10px] text-fg-muted">{node.description}</p>
            )}
            {linkedLogs.length > 0 && (
              <div className="mt-1 flex flex-wrap gap-2 text-[10px] text-fg-faint">
                <span>{totalCases.toLocaleString()} cases</span>
                <span>·</span>
                <span>{totalEvents.toLocaleString()} events</span>
                <span>·</span>
                <span>{linkedLogs.length} log{linkedLogs.length !== 1 ? 's' : ''}</span>
              </div>
            )}
            {linkedLogs.length > 0 && (
              <div className="mt-1.5 flex flex-wrap gap-1">
                {linkedLogs.map((l) => (
                  <span
                    key={l.id}
                    className="group flex items-center gap-1 rounded bg-tint px-1.5 py-0.5 text-[10px] text-fg-secondary"
                  >
                    <button
                      type="button"
                      onClick={() => navigate(`/process/${l.id}`)}
                      className="hover:text-accent"
                    >
                      {l.name}
                    </button>
                    <button
                      type="button"
                      onClick={() => handleUnlinkLog(node, l.id)}
                      className="text-fg-ghost opacity-0 hover:text-danger group-hover:opacity-100"
                    >
                      <Trash2 size={9} />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1 text-[10px]">
            <button
              type="button"
              onClick={() => handleAddChild(node.id)}
              className="inline-flex items-center gap-1 whitespace-nowrap rounded border border-line bg-surface-0 px-2 py-1 text-fg-muted hover:border-accent hover:text-accent"
            >
              <Plus size={9} /> Sub
            </button>
            <button
              type="button"
              onClick={() => handleLinkLog(node)}
              className="inline-flex items-center gap-1 whitespace-nowrap rounded border border-line bg-surface-0 px-2 py-1 text-fg-muted hover:border-accent hover:text-accent"
            >
              <Plus size={9} /> Log
            </button>
            <button
              type="button"
              onClick={() => handleDelete(node.id)}
              aria-label="Delete capability"
              className="inline-flex items-center rounded border border-line bg-surface-0 px-2 py-1 text-fg-muted hover:border-danger hover:text-danger"
            >
              <Trash2 size={9} />
            </button>
          </div>
        </div>
        {isOpen && node.children.map((c) => renderNode(c, depth + 1))}
      </div>
    );
  };

  return (
    <div>
      <PageHeader
        title="EA capability map"
        icon={Grid3x3}
        description="Bird's-eye grid of your business capabilities with live KPI badges — click a cell to drill into its process view"
      />
      <FeatureGuide
        storageKey="capability-map"
        icon={Grid3x3}
        title="What the capability map is"
        lead="A capability map models what your business does as a hierarchy (e.g. Procurement, then Purchase Orders) and links each capability to the event log(s) that realise it — connecting strategy to the processes you have actually mined."
        steps={[
          { label: 'Build the tree', detail: 'Add a top-level capability, then sub-capabilities under it.' },
          { label: 'Link an event log', detail: 'Attach the process that delivers a capability; its cases and events roll up as KPI badges.' },
          { label: 'Drill in', detail: 'Click a linked log to jump straight to its process map.' },
        ]}
      />
      <div className="mt-6 flex items-center justify-end">
        <button onClick={handleAddRoot} className="btn-primary text-[11px]">
          <Plus size={11} />
          New root capability
        </button>
      </div>
      {loading ? (
        <LoadingSpinner fullPage text="Loading capability map…" />
      ) : tree.length === 0 ? (
        <div className="mt-12 rounded-lg border border-dashed border-line bg-surface-1 p-8 text-center">
          <Grid3x3 size={28} className="mx-auto mb-3 text-fg-faint" />
          <p className="text-[13px] font-semibold text-fg">No capabilities defined yet</p>
          <p className="mt-1 text-[12px] text-fg-muted">
            A capability map links what your business does (Procurement, Fulfilment…) to the
            process logs that deliver it — so you can see coverage at a glance.
          </p>
          <button onClick={handleAddRoot} className="btn-primary mt-5 text-[11px]">
            <Plus size={11} />
            New root capability
          </button>
        </div>
      ) : (
        <div className="mt-6">{tree.map((n) => renderNode(n))}</div>
      )}

      {/* Name modal — add root / add sub-capability */}
      <Modal
        isOpen={!!nameTarget}
        onClose={() => setNameTarget(null)}
        title={nameTarget?.parentId ? 'Add sub-capability' : 'Add root capability'}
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
              className="w-full rounded-lg border border-line bg-surface-1 px-3 py-2 text-[12px] text-fg placeholder:text-fg-faint focus:border-accent focus:outline-none"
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
                <option value="">Select a project…</option>
                {[...projById.entries()].map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setNameTarget(null)}
              className="rounded-lg border border-line bg-surface-0 px-3 py-1.5 text-[11px] text-fg-muted hover:text-fg"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={submitName}
              disabled={!nameValue.trim() || (!nameTarget?.parentId && !nameProjectId)}
              className="btn-primary text-[11px] disabled:opacity-40"
            >
              Create
            </button>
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
            title={`Link an event log to “${linkTarget.name}”`}
            size="md"
          >
            {available.length === 0 ? (
              <p className="py-6 text-center text-[12px] text-fg-muted">
                {allLogs.length === 0
                  ? 'No event logs yet — upload one from a project first.'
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
                    placeholder="Search logs by name or project…"
                    className="w-full rounded-lg border border-line bg-surface-1 py-2 pl-8 pr-3 text-[12px] text-fg placeholder:text-fg-faint focus:border-accent focus:outline-none"
                  />
                </div>
                <div className="max-h-[50vh] space-y-1 overflow-y-auto">
                  {candidates.length === 0 ? (
                    <p className="py-6 text-center text-[12px] text-fg-muted">
                      No logs match “{logSearch}”.
                    </p>
                  ) : (
                    candidates.map((l) => (
                      <button
                        key={l.id}
                        type="button"
                        onClick={() => doLinkLog(l.id)}
                        className="flex w-full items-center gap-3 rounded-lg border border-line bg-surface-1 px-3 py-2 text-left transition-colors hover:border-accent hover:bg-tint"
                      >
                        <FileText size={14} className="shrink-0 text-accent" />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[12px] font-medium text-fg">{l.name}</p>
                          <p className="truncate text-[10px] text-fg-faint">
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
    </div>
  );
}
