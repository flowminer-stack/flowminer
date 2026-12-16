import { useEffect, useState, useCallback } from 'react';
import { GitPullRequest, Plus, CheckCircle, XCircle, SendHorizontal, ChevronDown, ChevronUp } from 'lucide-react';
import { changeRequests } from '@/api/changeRequests';
import type { ChangeRequest, ChangeRequestCreate, ChangeRequestStatus } from '@/types/changeRequest';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import ErrorState from '@/components/common/ErrorState';
import Modal from '@/components/common/Modal';
import { Button, Card, CardHeader, EmptyState, Pill, type PillTone } from '@/components/ui';
import { useAuthStore, useUIStore } from '@/store';
import { useWriteLock } from '@/store/authStore';

// ─── Props ────────────────────────────────────────────────────────────────────

interface ChangeRequestsPanelProps {
  /** UUID of the project to list/create change requests for. */
  projectId: string;
}

// ─── Status config ────────────────────────────────────────────────────────────

const STATUS_LABEL: Record<ChangeRequestStatus, string> = {
  draft: 'Draft',
  submitted: 'Submitted',
  in_review: 'In review',
  approved: 'Approved',
  rejected: 'Rejected',
};

const STATUS_TONE: Record<ChangeRequestStatus, PillTone> = {
  draft: 'neutral',
  submitted: 'warning',
  in_review: 'info',
  approved: 'success',
  rejected: 'accent',
};

const STATUS_OPTIONS: Array<{ value: string; label: string }> = [
  { value: '', label: 'All statuses' },
  { value: 'draft', label: 'Draft' },
  { value: 'submitted', label: 'Submitted' },
  { value: 'in_review', label: 'In review' },
  { value: 'approved', label: 'Approved' },
  { value: 'rejected', label: 'Rejected' },
];

// ─── Helpers ─────────────────────────────────────────────────────────────────

function formatDate(iso: string | null): string {
  if (!iso) return 'none';
  return new Date(iso).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

// ─── Sub-component: single row ────────────────────────────────────────────────

function CRRow({
  cr,
  isAdmin,
  onSubmit,
  onApprove,
  onReject,
  busy,
  lock,
}: {
  cr: ChangeRequest;
  lock: string | null;
  isAdmin: boolean;
  onSubmit: (id: string) => void;
  onApprove: (id: string) => void;
  onReject: (id: string) => void;
  busy: string | null;
}) {
  const [expanded, setExpanded] = useState(false);
  const isBusy = busy === cr.id;
  const status = cr.status as ChangeRequestStatus;

  const canSubmit = status === 'draft';
  const canApproveReject = isAdmin && (status === 'submitted' || status === 'in_review');

  return (
    <div className="border-b border-line-divider last:border-b-0">
      <div className="flex flex-wrap items-start gap-3 px-5 py-3.5">
        <div className="min-w-0 flex-[1_1_320px]">
          <div className="flex flex-wrap items-center gap-2">
            <p className="m-0 truncate text-[14px] font-medium text-fg">{cr.title}</p>
            <Pill tone={STATUS_TONE[status]} shape="tag">
              {STATUS_LABEL[status]}
            </Pill>
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12px] text-fg-muted">
            <span>
              {cr.entity_type.replace(/_/g, ' ')} <span className="font-mono">{cr.entity_id.slice(0, 8)}</span>
            </span>
            <span>Created {formatDate(cr.created_at)}</span>
          </div>
          {cr.description && <p className="m-0 mt-1 line-clamp-2 text-[13px] text-fg-secondary">{cr.description}</p>}
          {cr.rejection_reason && (
            <p className="m-0 mt-1 text-[12px] text-accent-strong">Rejected because: {cr.rejection_reason}</p>
          )}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">
          {canSubmit && (
            <Button
              size="sm"
              disabled={isBusy || !!lock}
              title={lock ?? undefined}
              onClick={() => onSubmit(cr.id)}
              icon={<SendHorizontal size={13} />}
            >
              Submit
            </Button>
          )}
          {canApproveReject && (
            <>
              <Button
                size="sm"
                disabled={isBusy || !!lock}
                title={lock ?? undefined}
                onClick={() => onApprove(cr.id)}
                icon={<CheckCircle size={13} />}
              >
                Approve
              </Button>
              <Button
                size="sm"
                disabled={isBusy || !!lock}
                title={lock ?? undefined}
                onClick={() => onReject(cr.id)}
                icon={<XCircle size={13} />}
              >
                Reject
              </Button>
            </>
          )}
          <Button
            variant="ghost"
            size="sm"
            iconOnly
            onClick={() => setExpanded((v) => !v)}
            aria-label={expanded ? 'Hide details' : 'Show details'}
            icon={expanded ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          />
        </div>
      </div>

      {/* Expandable detail */}
      {expanded && (
        <div className="space-y-1 border-t border-line-divider bg-surface-1 px-5 py-2.5 text-[12px] text-fg-muted">
          <div className="flex gap-4 flex-wrap">
            <span><span className="font-medium text-fg">Applies on approval:</span> {cr.apply_on_approve ? 'yes' : 'no'}</span>
            {cr.approver_id && <span><span className="font-medium text-fg">Approver:</span> <span className="font-mono">{cr.approver_id.slice(0, 8)}</span></span>}
            {cr.reviewers.length > 0 && (
              <span><span className="font-medium text-fg">Reviewers:</span> {cr.reviewers.join(', ')}</span>
            )}
          </div>
          {cr.after_payload && (
            <div>
              <p className="mb-0.5 font-medium text-fg">Fields it changes</p>
              <div className="flex flex-wrap gap-1">
                {Object.keys(cr.after_payload).map((k) => (
                  <Pill key={k} shape="tag">{k}</Pill>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// ─── Panel ────────────────────────────────────────────────────────────────────

export default function ChangeRequestsPanel({ projectId }: ChangeRequestsPanelProps) {
  const addNotification = useUIStore((s) => s.addNotification);
  const user = useAuthStore((s) => s.user);
  const isAdmin = user?.role === 'admin';
  const lock = useWriteLock();

  const [items, setItems] = useState<ChangeRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState('');

  // Create form state
  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState<{
    title: string;
    description: string;
    entity_type: string;
    entity_id: string;
  }>({ title: '', description: '', entity_type: 'dashboard', entity_id: '' });

  // Action busy state: holds the CR id being acted on
  const [busy, setBusy] = useState<string | null>(null);

  // Reject modal
  const [rejectTarget, setRejectTarget] = useState<string | null>(null);
  const [rejectReason, setRejectReason] = useState('');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await changeRequests.list(projectId, {
        status: statusFilter || undefined,
      });
      setItems(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load change requests');
    } finally {
      setLoading(false);
    }
  }, [projectId, statusFilter]);

  useEffect(() => {
    load();
  }, [load]);

  // ── Create ────────────────────────────────────────────────────────────────

  const handleCreate = async () => {
    if (!form.title.trim()) {
      addNotification({ type: 'error', title: 'Title is required' });
      return;
    }
    if (!form.entity_id.trim()) {
      addNotification({ type: 'error', title: 'Entity ID is required' });
      return;
    }
    setCreating(true);
    try {
      const body: ChangeRequestCreate = {
        project_id: projectId,
        entity_type: form.entity_type,
        entity_id: form.entity_id.trim(),
        title: form.title.trim(),
        description: form.description.trim() || undefined,
      };
      const created = await changeRequests.create(body);
      setItems((prev) => [created, ...prev]);
      setShowCreate(false);
      setForm({ title: '', description: '', entity_type: 'dashboard', entity_id: '' });
      addNotification({ type: 'success', title: 'Change request created', message: created.title });
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'Failed to create change request',
        message: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setCreating(false);
    }
  };

  // ── Submit ────────────────────────────────────────────────────────────────

  const handleSubmit = async (id: string) => {
    setBusy(id);
    try {
      const updated = await changeRequests.submit(id);
      setItems((prev) => prev.map((c) => (c.id === id ? updated : c)));
      addNotification({ type: 'success', title: 'Change request submitted for review' });
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'Submit failed',
        message: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setBusy(null);
    }
  };

  // ── Approve ───────────────────────────────────────────────────────────────

  const handleApprove = async (id: string) => {
    setBusy(id);
    try {
      const updated = await changeRequests.approve(id);
      setItems((prev) => prev.map((c) => (c.id === id ? updated : c)));
      addNotification({ type: 'success', title: 'Change request approved' });
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'Approve failed',
        message: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setBusy(null);
    }
  };

  // ── Reject ────────────────────────────────────────────────────────────────

  const handleConfirmReject = async () => {
    if (!rejectTarget) return;
    setBusy(rejectTarget);
    try {
      const updated = await changeRequests.reject(rejectTarget, rejectReason.trim() || undefined);
      setItems((prev) => prev.map((c) => (c.id === rejectTarget ? updated : c)));
      setRejectTarget(null);
      setRejectReason('');
      addNotification({ type: 'success', title: 'Change request rejected' });
    } catch (err) {
      addNotification({
        type: 'error',
        title: 'Reject failed',
        message: err instanceof Error ? err.message : undefined,
      });
    } finally {
      setBusy(null);
    }
  };

  // ── Render ───────────────────────────────────────────────────────────────

  return (
    <Card aria-labelledby="cr-h">
      <CardHeader
        id="cr-h"
        title="Change requests"
        subtitle={
          !loading && items.length > 0 ? (
            <span>
              <span className="font-mono">{items.length}</span> request{items.length === 1 ? '' : 's'}
            </span>
          ) : (
            'Propose a change to a published process and get it approved.'
          )
        }
        action={
          <>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              aria-label="Status"
              className="h-8 rounded-lg border border-line-strong bg-surface-2 px-2 text-[13px] text-fg"
            >
              {STATUS_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
            <Button
              size="sm"
              onClick={() => setShowCreate(true)}
              disabled={!!lock}
              title={lock ?? undefined}
              icon={<Plus size={13} />}
            >
              New request
            </Button>
          </>
        }
      />

      {loading ? (
        <LoadingSpinner size="sm" text="Loading change requests…" className="py-6" />
      ) : error ? (
        <div className="p-4">
          <ErrorState compact message={error} onRetry={load} />
        </div>
      ) : items.length === 0 ? (
        <EmptyState
          variant="inline"
          icon={GitPullRequest}
          title="No change requests"
          description={
            statusFilter
              ? `None with the status ${STATUS_LABEL[statusFilter as ChangeRequestStatus] ?? statusFilter}.`
              : 'A change request proposes a change to a dashboard, log or process model. It starts as a draft, then goes to review.'
          }
        />
      ) : (
        <div>
          {items.map((cr) => (
            <CRRow
              key={cr.id}
              cr={cr}
              lock={lock}
              isAdmin={isAdmin}
              onSubmit={handleSubmit}
              onApprove={handleApprove}
              onReject={(id) => {
                setRejectTarget(id);
                setRejectReason('');
              }}
              busy={busy}
            />
          ))}
        </div>
      )}

      {/* Create modal */}
      <Modal
        isOpen={showCreate}
        onClose={() => setShowCreate(false)}
        title="New change request"
        size="md"
        footer={
          <div className="flex items-center gap-2">
            <button onClick={() => setShowCreate(false)} className="btn-secondary">
              Cancel
            </button>
            <button
              onClick={handleCreate}
              disabled={creating || !form.title.trim() || !form.entity_id.trim()}
              className="btn-primary"
            >
              {creating ? <LoadingSpinner size="sm" /> : <Plus size={13} />}
              Create
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          <div>
            <label className="mb-1.5 block text-[12px] font-medium text-fg-muted">
              Title <span className="text-accent-strong">*</span>
            </label>
            <input
              type="text"
              value={form.title}
              onChange={(e) => setForm((f) => ({ ...f, title: e.target.value }))}
              placeholder="e.g. Update invoice approval threshold"
              className="input w-full"
              autoFocus
            />
          </div>
          <div>
            <label className="mb-1.5 block text-[12px] font-medium text-fg-muted">
              Description
            </label>
            <textarea
              value={form.description}
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
              placeholder="Why is this change needed?"
              className="input w-full resize-none"
              rows={3}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1.5 block text-[12px] font-medium text-fg-muted">
                Entity type
              </label>
              <select
                value={form.entity_type}
                onChange={(e) => setForm((f) => ({ ...f, entity_type: e.target.value }))}
                className="input w-full"
              >
                <option value="dashboard">Dashboard</option>
                <option value="event_log">Event log</option>
                <option value="process_model">Process model</option>
                <option value="governance_entry">Governance entry</option>
              </select>
            </div>
            <div>
              <label className="mb-1.5 block text-[12px] font-medium text-fg-muted">
                Entity ID <span className="text-accent-strong">*</span>
              </label>
              <input
                type="text"
                value={form.entity_id}
                onChange={(e) => setForm((f) => ({ ...f, entity_id: e.target.value }))}
                placeholder="Id of the thing to change"
                className="input w-full font-mono text-[11px]"
              />
            </div>
          </div>
          <p className="text-[11px] text-fg-faint">
            It starts as a draft. Submit it when it is ready for review.
          </p>
        </div>
      </Modal>

      {/* Reject modal */}
      <Modal
        isOpen={!!rejectTarget}
        onClose={() => setRejectTarget(null)}
        title="Reject change request"
        size="sm"
        footer={
          <div className="flex items-center gap-2">
            <button onClick={() => setRejectTarget(null)} className="btn-secondary">
              Cancel
            </button>
            <button
              onClick={handleConfirmReject}
              disabled={!!busy}
              className="btn-primary"
            >
              {busy ? <LoadingSpinner size="sm" /> : <XCircle size={13} />}
              Reject
            </button>
          </div>
        }
      >
        <div>
          <label className="mb-1.5 block text-[12px] font-medium text-fg-muted">
            Reason <span className="font-normal text-fg-faint">(optional)</span>
          </label>
          <textarea
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Explain why this request is being rejected…"
            className="input w-full resize-none"
            rows={3}
            autoFocus
          />
        </div>
      </Modal>
    </Card>
  );
}
