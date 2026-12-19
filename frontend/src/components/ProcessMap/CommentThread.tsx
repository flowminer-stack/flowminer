import { useEffect, useState } from 'react';
import { MessageSquare, Send, Trash2 } from 'lucide-react';
import { annotations as annotationsApi } from '@/api/client';
import type { Annotation } from '@/types';
import { useWriteLock } from '@/store/authStore';
import { Button, Input, useLockProps } from '@/components/ui';

// Signavio-style threaded comments anchored to a specific activity
// node or DFG edge. Uses the existing /annotations endpoint — we
// just filter by activity_name (or edge pair) on the client since
// the API already returns per-log lists.

interface CommentThreadProps {
  eventLogId: string;
  projectId?: string;
  activityName?: string;
  edgeSource?: string;
  edgeTarget?: string;
}

export default function CommentThread({
  eventLogId,
  projectId,
  activityName,
  edgeSource,
  edgeTarget,
}: CommentThreadProps) {
  const [items, setItems] = useState<Annotation[]>([]);
  const [loading, setLoading] = useState(true);
  const [text, setText] = useState('');
  const [posting, setPosting] = useState(false);
  const lock = useWriteLock();
  const locked = useLockProps(lock);

  const reload = () => {
    setLoading(true);
    annotationsApi
      .list(eventLogId)
      .then((all) => {
        setItems(
          all.filter((a) => {
            if (activityName) return a.activity_name === activityName;
            if (edgeSource && edgeTarget)
              return a.edge_source === edgeSource && a.edge_target === edgeTarget;
            return false;
          }),
        );
      })
      .finally(() => setLoading(false));
  };

  useEffect(reload, [eventLogId, activityName, edgeSource, edgeTarget]);

  const post = async () => {
    if (lock || !text.trim() || !projectId) return;
    setPosting(true);
    try {
      await annotationsApi.create({
        project_id: projectId,
        event_log_id: eventLogId,
        activity_name: activityName ?? null,
        edge_source: edgeSource ?? null,
        edge_target: edgeTarget ?? null,
        content: text.trim(),
      });
      setText('');
      reload();
    } finally {
      setPosting(false);
    }
  };

  const remove = async (id: string) => {
    if (lock) return;
    await annotationsApi.delete(id);
    reload();
  };

  return (
    <div className="mt-3 rounded-xl border border-line bg-surface-1 p-3">
      <div className="mb-2 flex items-center gap-2">
        <MessageSquare size={13} className="text-fg-muted" aria-hidden />
        <span className="text-[13px] font-medium text-fg">
          Comments{' '}
          <span className="font-normal text-fg-muted">({items.length})</span>
        </span>
      </div>
      {loading ? (
        <p className="text-[12px] text-fg-muted">Loading…</p>
      ) : items.length === 0 ? (
        <p className="text-[12px] text-fg-muted">
          No comments yet. Add one to start a thread on this {activityName ? 'activity' : 'edge'}.
        </p>
      ) : (
        <div className="mb-2 max-h-40 space-y-1.5 overflow-y-auto">
          {items.map((a) => (
            <div
              key={a.id}
              className="group rounded-lg border border-line bg-surface-2 px-2.5 py-2"
            >
              <div className="flex items-start justify-between gap-2">
                <p className="flex-1 text-[12px] text-fg-secondary">{a.content}</p>
                <button
                  type="button"
                  onClick={() => remove(a.id)}
                  className="shrink-0 text-fg-muted opacity-0 transition-opacity hover:text-danger focus-visible:opacity-100 group-hover:opacity-100 aria-disabled:cursor-not-allowed aria-disabled:hover:text-fg-muted"
                  title="Delete comment"
                  {...locked.props}
                  aria-label="Delete comment"
                >
                  <Trash2 size={12} />
                  {locked.description}
                </button>
              </div>
              <p className="mt-0.5 text-[11px] text-fg-muted">
                {new Date(a.created_at).toLocaleString()}
              </p>
            </div>
          ))}
        </div>
      )}
      {projectId && (
        <div className="flex items-center gap-1.5">
          <Input
            size="sm"
            type="text"
            label="Add a comment"
            hideLabel
            className="flex-1"
            value={text}
            onChange={(e) => setText(e.target.value)}
            disabled={!!lock}
            title={lock ?? undefined}
            onKeyDown={(e) => {
              if (e.key === 'Enter') post();
            }}
            placeholder={lock ? 'Comments are read-only here' : 'Add a comment'}
          />
          <Button
            size="sm"
            variant="ghost"
            iconOnly
            onClick={post}
            lockReason={lock}
            disabled={!text.trim() || posting}
            title="Post comment (Enter)"
            aria-label="Post comment"
            icon={<Send size={13} />}
          />
        </div>
      )}
    </div>
  );
}
