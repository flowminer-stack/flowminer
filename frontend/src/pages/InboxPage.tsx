import { useEffect, useState, useMemo, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  Inbox,
  CheckCircle2,
  BellOff,
  Play,
  Trash2,
  Plus,
  Search,
  X,
  ArrowRight,
  RotateCcw,
  UserPlus,
  Zap,
} from 'lucide-react';
import { format } from 'date-fns';
import clsx from 'clsx';
import { tasks as tasksApi, eventLogs as eventLogsApi } from '@/api/client';
import { useProjectsStore, useUIStore } from '@/store';
import { useAuthStore, useWriteLock } from '@/store/authStore';
import { confirmDialog } from '@/components/common/ConfirmDialog';
import type { Task, TaskStatus, TaskPriority, TaskSummary } from '@/types';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import WhatsChangedDigest from '@/components/Inbox/WhatsChangedDigest';
import {
  Page,
  PageHeader,
  Button,
  ButtonLink,
  Pill,
  SegmentedControl,
  EmptyState,
  type PillTone,
} from '@/components/ui';
import { RankedListDetail, RankedListCard, DetailHeader, DetailFacts, DetailActions, DetailInset } from '@/components/patterns';

type Filter = TaskStatus | 'all';

const STATUS_LABEL: Record<TaskStatus, string> = {
  open: 'Open',
  in_progress: 'In progress',
  snoozed: 'Snoozed',
  resolved: 'Resolved',
  closed: 'Closed',
};

const STATUS_TONE: Record<TaskStatus, PillTone> = {
  open: 'accent',
  in_progress: 'info',
  snoozed: 'neutral',
  resolved: 'success',
  closed: 'neutral',
};

const PRIORITY_LABEL: Record<TaskPriority, string> = {
  urgent: 'Urgent',
  high: 'High',
  medium: 'Medium',
  low: 'Low',
};

const PRIORITY_TONE: Record<TaskPriority, PillTone> = {
  urgent: 'critical',
  high: 'accent',
  medium: 'neutral',
  low: 'neutral',
};

const PRIORITY_RANK: Record<TaskPriority, number> = { urgent: 0, high: 1, medium: 2, low: 3 };

const FILTERS: Filter[] = ['open', 'in_progress', 'snoozed', 'resolved', 'all'];

/** "3d", "5h", "just now": short enough for a list column. */
function age(iso: string): string {
  const ms = Date.now() - new Date(iso).getTime();
  if (ms < 60_000) return '1m';
  const m = Math.floor(ms / 60_000);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h`;
  const d = Math.floor(h / 24);
  if (d < 60) return `${d}d`;
  return `${Math.floor(d / 30)}mo`;
}

function ctxString(task: Task, key: string): string | null {
  const v = task.context?.[key];
  return typeof v === 'string' && v.trim() ? v : null;
}

export default function InboxPage() {
  const projects = useProjectsStore((s) => s.projects);
  const fetchProjects = useProjectsStore((s) => s.fetchProjects);
  const addNotification = useUIStore((s) => s.addNotification);
  const me = useAuthStore((s) => s.user);
  const lock = useWriteLock();

  const [taskList, setTaskList] = useState<Task[]>([]);
  const [summary, setSummary] = useState<TaskSummary | null>(null);
  const [logNames, setLogNames] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<Filter>('open');
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);

  const [createProjectId, setCreateProjectId] = useState('');
  const [createTitle, setCreateTitle] = useState('');
  const [createDescription, setCreateDescription] = useState('');
  const [createPriority, setCreatePriority] = useState<TaskPriority>('medium');

  useEffect(() => {
    fetchProjects();
  }, [fetchProjects]);

  const loadSummary = async () => {
    try {
      setSummary(await tasksApi.summary());
    } catch {
      /* the counts are a nicety */
    }
  };

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const [list, sum] = await Promise.all([tasksApi.list(), tasksApi.summary()]);
        if (cancelled) return;
        setTaskList(list);
        setSummary(sum);
        // Start on the first open tab that has something in it.
        if (sum.open === 0) {
          const first = (['in_progress', 'snoozed', 'resolved'] as TaskStatus[]).find((s) => (sum[s] ?? 0) > 0);
          setTab(first ?? (sum.total > 0 ? 'all' : 'open'));
        }
        // Log names for the list. One request per project that has tasks.
        const pids = [...new Set(list.filter((t) => t.event_log_id).map((t) => t.project_id))];
        const names: Record<string, string> = {};
        await Promise.all(
          pids.map(async (pid) => {
            try {
              for (const l of await eventLogsApi.list(pid)) names[l.id] = l.name;
            } catch {
              /* a project we can't list just shows no log name */
            }
          }),
        );
        if (!cancelled) setLogNames(names);
      } catch (err) {
        addNotification({
          type: 'error',
          title: "Couldn't load the inbox",
          message: err instanceof Error ? err.message : undefined,
        });
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [addNotification]);

  const projectById = useMemo(() => Object.fromEntries(projects.map((p) => [p.id, p])), [projects]);

  const filtered = useMemo(() => {
    let out = tab === 'all' ? taskList : taskList.filter((t) => t.status === tab);
    if (search.trim()) {
      const q = search.toLowerCase();
      out = out.filter(
        (t) =>
          t.title.toLowerCase().includes(q) ||
          (t.description || '').toLowerCase().includes(q) ||
          (t.case_id || '').toLowerCase().includes(q),
      );
    }
    return [...out].sort(
      (a, b) =>
        PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority] ||
        new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    );
  }, [taskList, tab, search]);

  // Keep a row selected so the detail panel always has something to show.
  const selected = filtered.find((t) => t.id === selectedId) ?? filtered[0] ?? null;

  const countFor = (s: Filter): number => {
    if (!summary) return 0;
    return s === 'all' ? summary.total : summary[s] ?? 0;
  };

  const update = async (task: Task, data: Parameters<typeof tasksApi.update>[1], done: string) => {
    if (lock) return;
    try {
      const updated = await tasksApi.update(task.id, data);
      setTaskList((prev) => prev.map((t) => (t.id === task.id ? updated : t)));
      setSelectedId(task.id);
      await loadSummary();
      addNotification({ type: 'success', title: done });
    } catch {
      addNotification({ type: 'error', title: "Couldn't update the task" });
    }
  };

  const deleteTask = async (task: Task) => {
    if (lock) return;
    const ok = await confirmDialog({
      title: `Delete "${task.title}"?`,
      message: 'The task is removed for everyone. This cannot be undone.',
      confirmLabel: 'Delete task',
      danger: true,
    });
    if (!ok) return;
    try {
      await tasksApi.delete(task.id);
      setTaskList((prev) => prev.filter((t) => t.id !== task.id));
      setSelectedId(null);
      await loadSummary();
      addNotification({ type: 'success', title: 'Task deleted' });
    } catch {
      addNotification({ type: 'error', title: "Couldn't delete the task" });
    }
  };

  const handleCreate = async () => {
    if (lock || !createProjectId || !createTitle.trim()) return;
    try {
      const t = await tasksApi.create({
        project_id: createProjectId,
        title: createTitle.trim(),
        description: createDescription.trim() || null,
        priority: createPriority,
      });
      setTaskList((prev) => [t, ...prev]);
      setSelectedId(t.id);
      await loadSummary();
      setCreateOpen(false);
      setCreateTitle('');
      setCreateDescription('');
      setCreatePriority('medium');
      addNotification({ type: 'success', title: 'Task created' });
    } catch {
      addNotification({ type: 'error', title: "Couldn't create the task" });
    }
  };

  const openCreate = () => {
    if (lock) return;
    setCreateProjectId(projects[0]?.id ?? '');
    setCreateOpen(true);
  };

  if (loading && taskList.length === 0) {
    return <LoadingSpinner size="lg" text="Loading inbox…" fullPage />;
  }

  const openCount = countFor('open') + countFor('in_progress');
  const projectCount = new Set(taskList.map((t) => t.project_id)).size;

  const newTaskButton = (
    <Button
      variant="primary"
      size="lg"
      icon={<Plus size={15} />}
      onClick={openCreate}
      disabled={!!lock}
      title={lock ?? undefined}
    >
      New task
    </Button>
  );

  return (
    <Page width="default" gap="lg">
      <PageHeader
        title="Inbox"
        subtitle={
          taskList.length === 0 ? (
            'Work that automations and people raise from your process data.'
          ) : (
            <>
              <span className="font-mono">{openCount}</span> to do across{' '}
              <span className="font-mono">{projectCount}</span> project{projectCount === 1 ? '' : 's'}
            </>
          )
        }
        actions={newTaskButton}
      />

      <WhatsChangedDigest />

      {taskList.length === 0 ? (
        <EmptyState
          icon={Inbox}
          title="Nothing in the inbox"
          description={
            <>
              Tasks land here when an automation fires on a case, for example "a sepsis case waits more than 4 hours
              for antibiotics, so open a task for the ward lead". You can also raise one by hand from any finding.
            </>
          }
          action={
            <>
              <ButtonLink to="/action-rules" variant="secondary" icon={<Zap size={14} />}>
                See automations
              </ButtonLink>
              {!lock && (
                <Button variant="secondary" icon={<Plus size={14} />} onClick={openCreate}>
                  New task
                </Button>
              )}
            </>
          }
        />
      ) : (
        <RankedListDetail
          detailLabel="Selected task"
          detailWidth={340}
          list={
            <RankedListCard
              id="inbox-list"
              title="Tasks"
              subtitle="Most urgent first"
              toolbar={
                <label className="relative">
                  <span className="sr-only">Search tasks</span>
                  <Search
                    size={13}
                    aria-hidden
                    className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-fg-muted"
                  />
                  <input
                    type="search"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search tasks"
                    className="input h-8 w-44 py-1 pl-7 pr-7 text-[13px]"
                  />
                  {search && (
                    <button
                      type="button"
                      onClick={() => setSearch('')}
                      aria-label="Clear search"
                      className="absolute right-2 top-1/2 -translate-y-1/2 text-fg-muted hover:text-fg"
                    >
                      <X size={12} />
                    </button>
                  )}
                </label>
              }
              footer={
                filtered.length > 0 ? (
                  <span className="font-mono">
                    {filtered.length} of {countFor(tab)}
                  </span>
                ) : undefined
              }
            >
              <div className="px-4 pb-3">
                <SegmentedControl<Filter>
                  label="Status"
                  variant="muted"
                  size="sm"
                  value={tab}
                  onChange={(v) => {
                    setTab(v);
                    setSelectedId(null);
                  }}
                  options={FILTERS.map((f) => ({
                    value: f,
                    label: (
                      <>
                        {f === 'all' ? 'All' : STATUS_LABEL[f]}
                        <span className="font-mono text-[11px] text-fg-muted">{countFor(f)}</span>
                      </>
                    ),
                    title: f === 'all' ? 'All' : STATUS_LABEL[f],
                  }))}
                />
              </div>
              {filtered.length === 0 ? (
                <EmptyState
                  variant="inline"
                  title={search ? `No tasks match "${search}"` : `No ${tab === 'all' ? '' : STATUS_LABEL[tab as TaskStatus].toLowerCase() + ' '}tasks`}
                  description={search ? 'Try a shorter search or another status.' : 'Pick another status to see the rest.'}
                />
              ) : (
                <ul className="border-t border-line-divider">
                  {filtered.map((task) => (
                    <TaskRow
                      key={task.id}
                      task={task}
                      logName={task.event_log_id ? logNames[task.event_log_id] : undefined}
                      projectName={projectById[task.project_id]?.name}
                      selected={selected?.id === task.id}
                      onSelect={() => setSelectedId(task.id)}
                    />
                  ))}
                </ul>
              )}
            </RankedListCard>
          }
          detail={
            selected ? (
              <TaskDetail
                task={selected}
                projectName={projectById[selected.project_id]?.name}
                logName={selected.event_log_id ? logNames[selected.event_log_id] : undefined}
                lock={lock}
                isMine={!!me && selected.assignee_id === me.id}
                onStatus={(s, done) => update(selected, { status: s }, done)}
                onAssignMe={() => me && update(selected, { assignee_id: me.id }, 'Assigned to you')}
                onDelete={() => deleteTask(selected)}
              />
            ) : (
              <p className="m-0 text-[13px] text-fg-muted">Pick a task to see what it is about.</p>
            )
          }
        />
      )}

      <Modal
        isOpen={createOpen}
        onClose={() => setCreateOpen(false)}
        title="New task"
        footer={
          <>
            <Button variant="secondary" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={handleCreate}
              disabled={!!lock || !createTitle.trim() || !createProjectId}
              title={lock ?? undefined}
            >
              Create task
            </Button>
          </>
        }
      >
        <div className="space-y-4">
          <Field label="Project">
            <select value={createProjectId} onChange={(e) => setCreateProjectId(e.target.value)} className="input w-full">
              <option value="">Pick a project</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Title">
            <input
              type="text"
              value={createTitle}
              onChange={(e) => setCreateTitle(e.target.value)}
              placeholder="Review late invoices for vendor X"
              className="input w-full"
              autoFocus
            />
          </Field>
          <Field label="Description" hint="optional">
            <textarea
              value={createDescription}
              onChange={(e) => setCreateDescription(e.target.value)}
              rows={3}
              className="input w-full resize-none"
            />
          </Field>
          <Field label="Priority">
            <SegmentedControl<TaskPriority>
              label="Priority"
              value={createPriority}
              onChange={setCreatePriority}
              options={(['low', 'medium', 'high', 'urgent'] as TaskPriority[]).map((p) => ({
                value: p,
                label: PRIORITY_LABEL[p],
              }))}
            />
          </Field>
        </div>
      </Modal>
    </Page>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div>
      <span className="mb-1.5 block text-[12px] font-medium text-fg-secondary">
        {label} {hint && <span className="font-normal text-fg-muted">({hint})</span>}
      </span>
      {children}
    </div>
  );
}

/* ── List row ───────────────────────────────────────────────────────────── */

function TaskRow({
  task,
  logName,
  projectName,
  selected,
  onSelect,
}: {
  task: Task;
  logName?: string;
  projectName?: string;
  selected: boolean;
  onSelect: () => void;
}) {
  const where = logName ?? projectName ?? 'Unknown project';
  return (
    <li className="border-b border-line-divider last:border-b-0">
      <button
        type="button"
        onClick={onSelect}
        aria-pressed={selected}
        className={clsx(
          'grid w-full grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1 px-4 py-2.5 text-left transition-colors',
          selected ? 'bg-accent-soft' : 'hover:bg-row-hover',
        )}
      >
        <span className="min-w-0">
          <span className="block truncate text-[14px] font-medium text-fg">{task.title}</span>
          <span className="mt-0.5 flex min-w-0 items-center gap-2 text-[12px] text-fg-muted">
            <span className={clsx('truncate', logName && 'font-mono')}>{where}</span>
            {task.case_id && <span className="shrink-0 font-mono">case {task.case_id}</span>}
          </span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          {task.priority !== 'medium' && task.priority !== 'low' && (
            <Pill tone={PRIORITY_TONE[task.priority]} shape="tag">
              {PRIORITY_LABEL[task.priority]}
            </Pill>
          )}
          <Pill tone={STATUS_TONE[task.status]} className="hidden sm:inline-flex">
            {STATUS_LABEL[task.status]}
          </Pill>
          <span
            className="w-9 text-right font-mono text-[12px] text-fg-muted"
            title={format(new Date(task.created_at), 'd MMM yyyy, HH:mm')}
          >
            {age(task.created_at)}
          </span>
        </span>
      </button>
    </li>
  );
}

/* ── Detail panel ───────────────────────────────────────────────────────── */

function TaskDetail({
  task,
  projectName,
  logName,
  lock,
  isMine,
  onStatus,
  onAssignMe,
  onDelete,
}: {
  task: Task;
  projectName?: string;
  logName?: string;
  lock: string | null;
  isMine: boolean;
  onStatus: (s: TaskStatus, done: string) => void;
  onAssignMe: () => void;
  onDelete: () => void;
}) {
  const lockProps = { disabled: !!lock, title: lock ?? undefined };
  const finding = ctxString(task, 'finding');
  const link = ctxString(task, 'link');
  const assigneeEmail = ctxString(task, 'assignee_email');
  const caseAttrs = Object.entries((task.context?.case as Record<string, unknown> | undefined) ?? {}).filter(
    ([k, v]) => k !== 'case_id' && v != null && typeof v !== 'object',
  );
  const evidenceTo =
    link ??
    (task.event_log_id
      ? task.case_id
        ? `/process/${task.event_log_id}?tab=cases&case=${encodeURIComponent(task.case_id)}`
        : `/process/${task.event_log_id}`
      : null);

  const assignee = isMine ? 'You' : assigneeEmail ?? (task.assignee_id ? 'Someone on the team' : 'Nobody yet');

  const history: { at: string; text: string }[] = [
    { at: task.created_at, text: task.source_rule_id ? 'Raised by an automation' : 'Created' },
  ];
  if (task.updated_at && Math.abs(new Date(task.updated_at).getTime() - new Date(task.created_at).getTime()) > 60_000)
    history.push({ at: task.updated_at, text: `Last change, now ${STATUS_LABEL[task.status].toLowerCase()}` });
  if (task.snoozed_until) history.push({ at: task.snoozed_until, text: 'Snoozed until' });
  if (task.resolved_at) history.push({ at: task.resolved_at, text: 'Resolved' });
  history.sort((a, b) => new Date(a.at).getTime() - new Date(b.at).getTime());

  const primary =
    task.status === 'open' || task.status === 'snoozed' ? (
      <Button variant="primary" icon={<Play size={14} />} onClick={() => onStatus('in_progress', 'Task started')} {...lockProps}>
        Start
      </Button>
    ) : task.status === 'in_progress' ? (
      <Button
        variant="primary"
        icon={<CheckCircle2 size={14} />}
        onClick={() => onStatus('resolved', 'Task resolved')}
        {...lockProps}
      >
        Resolve
      </Button>
    ) : (
      <Button variant="secondary" icon={<RotateCcw size={14} />} onClick={() => onStatus('open', 'Task reopened')} {...lockProps}>
        Reopen
      </Button>
    );

  const secondary: ReactNode[] = [];
  if (task.status === 'open' || task.status === 'snoozed')
    secondary.push(
      <Button key="resolve" icon={<CheckCircle2 size={14} />} onClick={() => onStatus('resolved', 'Task resolved')} {...lockProps}>
        Resolve
      </Button>,
    );
  if (task.status === 'open' || task.status === 'in_progress')
    secondary.push(
      <Button key="snooze" icon={<BellOff size={14} />} onClick={() => onStatus('snoozed', 'Task snoozed')} {...lockProps}>
        Snooze
      </Button>,
    );

  return (
    <>
      <DetailHeader eyebrow={projectName ?? 'Task'} title={task.title}>
        <span className="mt-1 flex flex-wrap items-center gap-1.5">
          <Pill tone={STATUS_TONE[task.status]} dot>
            {STATUS_LABEL[task.status]}
          </Pill>
          <Pill tone={PRIORITY_TONE[task.priority]} shape="tag">
            {PRIORITY_LABEL[task.priority]} priority
          </Pill>
        </span>
      </DetailHeader>

      {task.description && <p className="m-0 text-[13px] leading-normal text-fg-secondary">{task.description}</p>}

      <DetailFacts
        facts={[
          { label: 'Opened', value: `${age(task.created_at)} ago` },
          { label: 'Case', value: task.case_id ?? 'None' },
        ]}
      />

      {(evidenceTo || finding) && (
        <DetailInset title="Evidence">
          {finding && <p className="m-0 text-[13px] text-fg-secondary">{finding}</p>}
          {logName && <p className="m-0 font-mono text-[12px] text-fg-muted">{logName}</p>}
          {caseAttrs.length > 0 && (
            <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-[12px]">
              {caseAttrs.slice(0, 5).map(([k, v]) => (
                <div key={k} className="contents">
                  <dt className="text-fg-muted">{k.replace(/_/g, ' ')}</dt>
                  <dd className="m-0 truncate font-mono text-fg">{String(v)}</dd>
                </div>
              ))}
            </dl>
          )}
          {evidenceTo && (
            <Link
              to={evidenceTo}
              className="inline-flex items-center gap-1 text-[13px] font-medium text-fg hover:text-accent-strong"
            >
              {task.case_id ? 'Open the case' : link ? 'Open the finding' : 'Open the log'} <ArrowRight size={13} aria-hidden />
            </Link>
          )}
        </DetailInset>
      )}

      <div className="flex items-center justify-between gap-2 text-[13px]">
        <span className="text-fg-muted">Assignee</span>
        <span className="flex items-center gap-2">
          <span className="text-fg">{assignee}</span>
          {!isMine && (
            <Button size="sm" variant="ghost" icon={<UserPlus size={13} />} onClick={onAssignMe} {...lockProps}>
              Take it
            </Button>
          )}
        </span>
      </div>

      {task.source_rule_id && (
        <Link to="/action-rules" className="inline-flex items-center gap-1.5 text-[13px] text-fg-secondary hover:text-fg">
          <Zap size={13} aria-hidden /> See the automation that raised this
        </Link>
      )}

      <section aria-label="History" className="flex flex-col gap-2">
        <h3 className="m-0 text-[13px] font-semibold text-fg">History</h3>
        <ol className="m-0 flex list-none flex-col gap-2 border-l border-line-divider pl-3">
          {history.map((h, i) => (
            <li key={i} className="relative text-[12px]">
              <span aria-hidden className="absolute -left-[16px] top-[5px] h-[7px] w-[7px] rounded-full bg-fg-faint" />
              <span className="block text-fg-secondary">{h.text}</span>
              <span className="block font-mono text-[11px] text-fg-muted">{format(new Date(h.at), 'd MMM, HH:mm')}</span>
            </li>
          ))}
        </ol>
      </section>

      <DetailActions primary={primary} secondary={secondary} />
      <Button
        variant="ghost"
        size="sm"
        icon={<Trash2 size={13} />}
        onClick={onDelete}
        className="self-start text-fg-muted"
        {...lockProps}
      >
        Delete task
      </Button>
      {lock && <p className="m-0 text-[12px] text-fg-muted">{lock}</p>}
    </>
  );
}
