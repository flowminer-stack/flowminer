import { useEffect, useMemo, useState } from 'react';
import { GitBranch, Plus, Trash2, Download } from 'lucide-react';
import { governance, type LogVersion } from '@/api/client';
import { useFilterStore } from '@/store/filterStore';
import { useWriteLock } from '@/store/authStore';
import { Button } from '@/components/ui';
import { confirmDialog, promptDialog } from '@/components/common/ConfirmDialog';

// Apromore-style log version tree. Users snapshot the current filter
// state as a named version, optionally branched off a parent. The
// backend stores the filter payload JSON so loading a version pipes
// the saved chips back into the shared filter store, re-scoping every
// downstream analysis.

interface TreeNode extends LogVersion {
  children: TreeNode[];
}

function buildVersionTree(flat: LogVersion[]): TreeNode[] {
  const map = new Map<string, TreeNode>();
  for (const v of flat) map.set(v.id, { ...v, children: [] });
  const roots: TreeNode[] = [];
  for (const n of map.values()) {
    if (n.parent_id && map.has(n.parent_id)) {
      map.get(n.parent_id)!.children.push(n);
    } else {
      roots.push(n);
    }
  }
  return roots;
}

export default function LogVersionTree({ eventLogId }: { eventLogId: string }) {
  const [versions, setVersions] = useState<LogVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [selectedParent, setSelectedParent] = useState<string | null>(null);
  const lock = useWriteLock();
  const serialise = useFilterStore((s) => s.serialise);
  const deserialise = useFilterStore((s) => s.deserialise);

  const reload = () => {
    setLoading(true);
    governance
      .listLogVersions(eventLogId)
      .then(setVersions)
      .finally(() => setLoading(false));
  };

  useEffect(reload, [eventLogId]);

  const tree = useMemo(() => buildVersionTree(versions), [versions]);

  const handleSnapshot = async () => {
    const result = await promptDialog({
      title: 'Save snapshot',
      confirmLabel: 'Save snapshot',
      fields: [
        { key: 'name', label: 'Snapshot name', required: true },
        { key: 'description', label: 'Description (optional)' },
      ],
    });
    if (!result) return;
    const name = result.name;
    const description = result.description || undefined;
    const filterJson = serialise();
    try {
      await governance.createLogVersion({
        event_log_id: eventLogId,
        parent_id: selectedParent,
        name,
        description,
        filter_payload: JSON.parse(filterJson),
      });
      reload();
    } catch (e) {
      console.error(e);
    }
  };

  const handleLoad = (v: LogVersion) => {
    if (v.filter_payload) {
      deserialise(JSON.stringify(v.filter_payload));
    }
  };

  const handleDelete = async (id: string) => {
    const ok = await confirmDialog({ title: 'Delete this version?', message: 'Child branches will become roots and will not be deleted.', confirmLabel: 'Delete version', danger: true });
    if (!ok) return;
    await governance.deleteLogVersion(id);
    reload();
  };

  const renderNode = (node: TreeNode, depth = 0) => (
    <div key={node.id} style={{ marginLeft: depth * 16 }}>
      <div
        className={`mt-1 flex items-center gap-2 rounded-lg border px-2 py-1 transition-colors ${
          selectedParent === node.id
            ? 'border-fg-muted bg-tint'
            : 'border-line bg-surface-2 hover:border-line-strong'
        }`}
      >
        <button
          type="button"
          onClick={() => setSelectedParent(node.id === selectedParent ? null : node.id)}
          aria-pressed={selectedParent === node.id}
          className="flex min-w-0 flex-1 items-center gap-2 py-1 text-left"
          title="Click to select as parent for the next snapshot"
        >
          <GitBranch size={13} className="shrink-0 text-fg-muted" aria-hidden />
          <span className="truncate text-[13px] font-medium text-fg">{node.name}</span>
          {node.description && <span className="truncate text-[12px] text-fg-muted">· {node.description}</span>}
        </button>
        <Button
          size="sm"
          variant="ghost"
          icon={<Download size={13} />}
          onClick={() => handleLoad(node)}
          title="Load this version's filters"
        >
          Load
        </Button>
        <Button
          size="sm"
          variant="ghost"
          iconOnly
          icon={<Trash2 size={13} />}
          onClick={() => handleDelete(node.id)}
          disabled={!!lock}
          title={lock ?? 'Delete this version'}
          aria-label="Delete this version"
        />
      </div>
      {node.children.map((c) => renderNode(c, depth + 1))}
    </div>
  );

  return (
    <div className="rounded-xl border border-line bg-surface-1 p-3">
      <div className="mb-2 flex items-center gap-2">
        <GitBranch size={13} className="text-fg-muted" aria-hidden />
        <span className="text-[13px] font-medium text-fg">Log version tree</span>
        <Button
          size="sm"
          className="ml-auto"
          icon={<Plus size={14} />}
          onClick={handleSnapshot}
          disabled={!!lock}
          title={lock ?? 'Snapshot current filters as a new version'}
        >
          Snapshot
        </Button>
      </div>
      {selectedParent && (
        <p className="mb-2 text-[12px] text-fg-muted">
          Parent selected. The next snapshot branches from{' '}
          <span className="font-medium text-fg">{versions.find((v) => v.id === selectedParent)?.name}</span>.{' '}
          <button type="button" onClick={() => setSelectedParent(null)} className="text-fg-secondary underline hover:text-fg">
            Clear
          </button>
        </p>
      )}
      {loading ? (
        <p className="text-[12px] text-fg-muted">Loading…</p>
      ) : tree.length === 0 ? (
        <p className="text-[12px] text-fg-muted">No versions yet. Apply some filters, then hit Snapshot.</p>
      ) : (
        <div>{tree.map((n) => renderNode(n))}</div>
      )}
    </div>
  );
}
