import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Map, Plus, Trash2, Pencil, ChevronRight, X } from 'lucide-react';
import clsx from 'clsx';
import { Button, Card, EmptyState, Page, PageHeader, Pill } from '@/components/ui';
import { useWriteLock } from '@/store/authStore';
import { useActiveContextStore } from '@/components/Layout/useActiveContext';
import ErrorState from '@/components/common/ErrorState';
import ProjectSubnav from '@/components/Project/ProjectSubnav';
import LoadingSpinner from '@/components/common/LoadingSpinner';
import Modal from '@/components/common/Modal';
import { journeys as journeysApi } from '@/api/journeys';
import { useUIStore } from '@/store';
import type { Journey, JourneyStage, JourneyCreate, JourneyUpdate } from '@/types/journey';
import { confirmDialog } from '@/components/common/ConfirmDialog';

// ─── Helpers ──────────────────────────────────────────────────────────────────

/** Label, pill tone and bar colour for a 0 to 100 sentiment score. */
function sentimentMeta(score: number): { label: string; tone: 'success' | 'warning' | 'accent'; bar: string } {
  if (score >= 70) return { label: 'Positive', tone: 'success', bar: 'bg-success' };
  if (score >= 40) return { label: 'Neutral', tone: 'warning', bar: 'bg-warning' };
  return { label: 'Negative', tone: 'accent', bar: 'bg-accent' };
}

/** Sentiment as a thin bar with the score. */
function SentimentBar({ value }: { value: number }) {
  const { bar } = sentimentMeta(value);
  return (
    <div className="mt-2 flex items-center gap-2">
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-tint">
        <div className={clsx('h-full rounded-full', bar)} style={{ width: `${value}%` }} />
      </div>
      <span className="font-mono text-[12px] tabular-nums text-fg-secondary">{value}</span>
    </div>
  );
}

// ─── Stage card ───────────────────────────────────────────────────────────────

interface StageCardProps {
  stage: JourneyStage;
  index: number;
  total: number;
  lock: string | null;
  onEdit: (stage: JourneyStage) => void;
  onDelete: (id: string) => void;
}

function StageCard({ stage, index, total, lock, onEdit, onDelete }: StageCardProps) {
  const { tone, label } = sentimentMeta(stage.sentiment);
  return (
    <div className="relative flex shrink-0 flex-col" style={{ width: 220 }}>
      {index < total - 1 && (
        <div className="absolute right-0 top-1/2 z-10 -translate-y-1/2 translate-x-[calc(50%+6px)]" aria-hidden>
          <ChevronRight size={16} className="text-fg-muted" />
        </div>
      )}
      <div className="flex flex-1 flex-col rounded-[10px] border border-line bg-surface-2 p-3.5">
        <div className="flex items-center justify-between gap-2">
          <span className="font-mono text-[11px] text-fg-muted">Stage {index + 1}</span>
          <div className="flex gap-0.5">
            <Button
              variant="ghost"
              size="sm"
              iconOnly
              aria-label={`Edit ${stage.label}`}
              title={lock ?? 'Edit stage'}
              disabled={!!lock}
              onClick={() => onEdit(stage)}
              icon={<Pencil size={13} />}
              className="h-7 w-7"
            />
            <Button
              variant="ghost"
              size="sm"
              iconOnly
              aria-label={`Remove ${stage.label}`}
              title={lock ?? 'Remove stage'}
              disabled={!!lock}
              onClick={() => onDelete(stage.id)}
              icon={<X size={13} />}
              className="h-7 w-7"
            />
          </div>
        </div>

        <p className="m-0 mt-1 text-[14px] font-medium leading-snug text-fg">{stage.label}</p>

        <SentimentBar value={stage.sentiment} />
        <Pill tone={tone} className="mt-1.5 self-start">{label}</Pill>

        {stage.touchpoints.length > 0 && (
          <div className="mt-3">
            <p className="m-0 text-[12px] font-medium text-fg-muted">Touchpoints</p>
            <ul className="m-0 mt-1 list-disc space-y-0.5 pl-4">
              {stage.touchpoints.map((tp, i) => (
                <li key={i} className="text-[12px] leading-snug text-fg-secondary">
                  {tp}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Stage editor modal ───────────────────────────────────────────────────────

interface StageEditorProps {
  isOpen: boolean;
  initial: Partial<JourneyStage> | null;
  onClose: () => void;
  onSave: (stage: JourneyStage) => void;
}

function StageEditor({ isOpen, initial, onClose, onSave }: StageEditorProps) {
  const [label, setLabel] = useState('');
  const [sentiment, setSentiment] = useState(50);
  const [touchpointText, setTouchpointText] = useState('');

  useEffect(() => {
    if (isOpen) {
      setLabel(initial?.label ?? '');
      setSentiment(initial?.sentiment ?? 50);
      setTouchpointText((initial?.touchpoints ?? []).join('\n'));
    }
  }, [isOpen, initial]);

  const handleSave = () => {
    if (!label.trim()) return;
    const touchpoints = touchpointText
      .split('\n')
      .map((t) => t.trim())
      .filter(Boolean);
    onSave({
      id: initial?.id ?? crypto.randomUUID(),
      label: label.trim(),
      sentiment,
      touchpoints,
      widgets: initial?.widgets ?? [],
    });
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={initial?.id ? 'Edit stage' : 'Add stage'} size="sm">
      <div className="space-y-4">
        <Field label="Stage name">
          <input
            className="input w-full"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            placeholder="Awareness"
            autoFocus
          />
        </Field>

        <Field label={`Sentiment, ${sentiment} of 100`}>
          <input
            type="range"
            min={0}
            max={100}
            value={sentiment}
            onChange={(e) => setSentiment(Number(e.target.value))}
            className="w-full accent-fg"
            aria-label="Sentiment"
          />
          <div className="mt-1 flex justify-between text-[11px] text-fg-muted">
            <span>Negative</span>
            <span>Neutral</span>
            <span>Positive</span>
          </div>
        </Field>

        <Field label="Touchpoints" help="One per line.">
          <textarea
            className="input w-full resize-none"
            rows={4}
            value={touchpointText}
            onChange={(e) => setTouchpointText(e.target.value)}
            placeholder="Email campaign&#10;Sales call&#10;Demo"
          />
        </Field>

        <div className="flex justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={handleSave} disabled={!label.trim()}>
            {initial?.id ? 'Save changes' : 'Add stage'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ─── Journey editor modal ─────────────────────────────────────────────────────

interface JourneyEditorProps {
  isOpen: boolean;
  projectId: string;
  initial: Journey | null; // null = create
  onClose: () => void;
  onSaved: (journey: Journey) => void;
}

function JourneyEditor({ isOpen, projectId, initial, onClose, onSaved }: JourneyEditorProps) {
  const addNotification = useUIStore((s) => s.addNotification);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [journeyType, setJourneyType] = useState('customer');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setName(initial?.name ?? '');
      setDescription(initial?.description ?? '');
      setJourneyType(initial?.journey_type ?? 'customer');
    }
  }, [isOpen, initial]);

  const handleSave = async () => {
    if (!name.trim()) return;
    setSaving(true);
    try {
      let saved: Journey;
      if (initial) {
        const update: JourneyUpdate = {
          name: name.trim(),
          description: description.trim() || undefined,
        };
        saved = await journeysApi.update(initial.id, update);
      } else {
        const create: JourneyCreate = {
          project_id: projectId,
          name: name.trim(),
          description: description.trim() || undefined,
          journey_type: journeyType,
          stages: [],
        };
        saved = await journeysApi.create(create);
      }
      onSaved(saved);
      onClose();
    } catch {
      addNotification({ type: 'error', title: initial ? "The journey didn't save" : "The journey wasn't created" });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={initial ? 'Edit journey' : 'New journey'} size="sm">
      <div className="space-y-4">
        <Field label="Journey name">
          <input
            className="input w-full"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Customer onboarding"
            autoFocus
          />
        </Field>
        <Field label="Description" help="Optional. One line on what the journey covers.">
          <input
            className="input w-full"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
        {!initial && (
          <Field label="Journey type">
            <select
              className="input w-full"
              value={journeyType}
              onChange={(e) => setJourneyType(e.target.value)}
            >
              <option value="customer">Customer</option>
              <option value="employee">Employee</option>
              <option value="partner">Partner</option>
            </select>
          </Field>
        )}
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" onClick={handleSave} disabled={saving || !name.trim()}>
            {saving ? 'Saving…' : initial ? 'Save changes' : 'Create journey'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}

// ─── Stage map canvas ─────────────────────────────────────────────────────────

interface StageMapProps {
  journey: Journey;
  lock: string | null;
  onStagesChange: (stages: JourneyStage[]) => void;
}

function StageMap({ journey, lock, onStagesChange }: StageMapProps) {
  const addNotification = useUIStore((s) => s.addNotification);
  const [stageEditorOpen, setStageEditorOpen] = useState(false);
  const [editingStage, setEditingStage] = useState<Partial<JourneyStage> | null>(null);
  const [saving, setSaving] = useState(false);

  const persistStages = async (newStages: JourneyStage[]) => {
    setSaving(true);
    try {
      const updated = await journeysApi.update(journey.id, { stages: newStages });
      onStagesChange(updated.stages);
    } catch {
      addNotification({ type: 'error', title: "The stages didn't save" });
    } finally {
      setSaving(false);
    }
  };

  const handleAddStage = () => {
    setEditingStage(null);
    setStageEditorOpen(true);
  };

  const handleEditStage = (stage: JourneyStage) => {
    setEditingStage(stage);
    setStageEditorOpen(true);
  };

  const handleDeleteStage = async (stageId: string) => {
    const ok = await confirmDialog({ title: 'Remove this stage?', message: 'The stage and its touchpoints are deleted from this journey for good.', confirmLabel: 'Remove stage', danger: true });
    if (!ok) return;
    await persistStages(journey.stages.filter((s) => s.id !== stageId));
  };

  const handleSaveStage = async (stage: JourneyStage) => {
    setStageEditorOpen(false);
    const existing = journey.stages.find((s) => s.id === stage.id);
    const newStages = existing
      ? journey.stages.map((s) => (s.id === stage.id ? stage : s))
      : [...journey.stages, stage];
    await persistStages(newStages);
  };

  return (
    <>
      {journey.stages.length === 0 ? (
        <EmptyState
          title="No stages yet"
          description="Add the first stage, such as Awareness or Sign-up, then give it a sentiment score and touchpoints."
          action={
            <Button variant="secondary" onClick={handleAddStage} disabled={saving || !!lock} title={lock ?? undefined} icon={<Plus size={14} />}>
              Add stage
            </Button>
          }
        />
      ) : (
        <>
          <div className="flex items-stretch gap-5 overflow-x-auto pb-2">
            {journey.stages.map((stage, i) => (
              <StageCard
                key={stage.id}
                stage={stage}
                index={i}
                total={journey.stages.length}
                lock={lock}
                onEdit={handleEditStage}
                onDelete={handleDeleteStage}
              />
            ))}
          </div>
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={handleAddStage} disabled={saving || !!lock} title={lock ?? undefined} icon={<Plus size={13} />}>
              Add stage
            </Button>
            {saving && <LoadingSpinner size="sm" text="Saving…" />}
          </div>
        </>
      )}

      <StageEditor
        isOpen={stageEditorOpen}
        initial={editingStage}
        onClose={() => setStageEditorOpen(false)}
        onSave={handleSaveStage}
      />
    </>
  );
}

// ─── Journey list sidebar ─────────────────────────────────────────────────────

interface JourneyListProps {
  journeys: Journey[];
  selected: Journey | null;
  lock: string | null;
  onSelect: (j: Journey) => void;
  onEdit: (j: Journey) => void;
  onDelete: (id: string) => void;
}

function JourneyList({ journeys: list, selected, lock, onSelect, onEdit, onDelete }: JourneyListProps) {
  return (
    <ul className="m-0 list-none p-0">
      {list.map((j) => {
        const active = selected?.id === j.id;
        return (
          <li key={j.id} className="group relative border-b border-line-divider last:border-b-0">
            <button
              type="button"
              onClick={() => onSelect(j)}
              aria-current={active ? 'true' : undefined}
              className={clsx(
                'w-full px-4 py-3 pr-20 text-left transition-colors',
                active ? 'bg-tint' : 'hover:bg-row-hover',
              )}
            >
              <p className="m-0 truncate text-[14px] font-medium text-fg">{j.name}</p>
              {j.description && <p className="m-0 mt-0.5 truncate text-[12px] text-fg-muted">{j.description}</p>}
              <p className="m-0 mt-1 text-[12px] text-fg-muted">
                <span className="capitalize">{j.journey_type}</span> ·{' '}
                <span className="font-mono">{j.stages.length}</span> stage{j.stages.length !== 1 ? 's' : ''}
              </p>
            </button>
            <div className="absolute right-2 top-2.5 flex gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
              <Button
                variant="ghost"
                size="sm"
                iconOnly
                aria-label={`Rename ${j.name}`}
                title={lock ?? 'Rename'}
                disabled={!!lock}
                onClick={() => onEdit(j)}
                icon={<Pencil size={13} />}
                className="h-7 w-7"
              />
              <Button
                variant="ghost"
                size="sm"
                iconOnly
                aria-label={`Delete ${j.name}`}
                title={lock ?? 'Delete'}
                disabled={!!lock}
                onClick={() => onDelete(j.id)}
                icon={<Trash2 size={13} />}
                className="h-7 w-7"
              />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function JourneyMapPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const addNotification = useUIStore((s) => s.addNotification);
  const lock = useWriteLock();
  const project = useActiveContextStore((s) => (s.project && s.project.id === projectId ? s.project : null));

  const [list, setList] = useState<Journey[]>([]);
  const [selected, setSelected] = useState<Journey | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [journeyEditorOpen, setJourneyEditorOpen] = useState(false);
  const [editingJourney, setEditingJourney] = useState<Journey | null>(null);

  // ── Data ────────────────────────────────────────────────────────────────────

  const load = async () => {
    if (!projectId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await journeysApi.list(projectId);
      setList(data);
      // Keep the selected journey in sync (re-fetched data may have updated stages)
      if (selected) {
        const refreshed = data.find((j) => j.id === selected.id);
        setSelected(refreshed ?? data[0] ?? null);
      } else if (data.length > 0) {
        setSelected(data[0]);
      }
    } catch {
      setError("Journeys didn't load.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(); }, [projectId]); // eslint-disable-line react-hooks/exhaustive-deps

  // ── Journey CRUD ─────────────────────────────────────────────────────────────

  const handleNewJourney = () => {
    setEditingJourney(null);
    setJourneyEditorOpen(true);
  };

  const handleEditJourney = (j: Journey) => {
    setEditingJourney(j);
    setJourneyEditorOpen(true);
  };

  const handleJourneySaved = (saved: Journey) => {
    setList((prev) => {
      const exists = prev.find((j) => j.id === saved.id);
      return exists ? prev.map((j) => (j.id === saved.id ? saved : j)) : [saved, ...prev];
    });
    setSelected(saved);
  };

  const handleDeleteJourney = async (id: string) => {
    const journeyName = list.find((j) => j.id === id)?.name ?? 'this journey';
    const ok = await confirmDialog({ title: `Delete "${journeyName}"?`, message: 'Every stage in this journey is deleted for good.', confirmLabel: 'Delete journey', danger: true });
    if (!ok) return;
    try {
      await journeysApi.delete(id);
      setList((prev) => prev.filter((j) => j.id !== id));
      setSelected((prev) => (prev?.id === id ? list.find((j) => j.id !== id) ?? null : prev));
    } catch {
      addNotification({ type: 'error', title: "The journey wasn't deleted" });
    }
  };

  // ── Stage changes (bubble up from StageMap) ──────────────────────────────────

  const handleStagesChange = (stages: JourneyStage[]) => {
    if (!selected) return;
    const updated: Journey = { ...selected, stages };
    setSelected(updated);
    setList((prev) => prev.map((j) => (j.id === updated.id ? updated : j)));
  };

  // ── Render ───────────────────────────────────────────────────────────────────

  if (loading) return <LoadingSpinner size="lg" text="Loading journeys…" fullPage />;

  const newJourneyButton = (
    <Button
      variant="primary"
      size="lg"
      onClick={handleNewJourney}
      disabled={!!lock}
      title={lock ?? undefined}
      icon={<Plus size={15} />}
    >
      New journey
    </Button>
  );

  return (
    <Page gap="md">
      <PageHeader
        breadcrumb={project ? [{ label: 'Projects', to: '/projects' }, { label: project.name, to: `/projects/${project.id}` }] : undefined}
        title="Journey maps"
        subtitle="Map a customer or employee journey stage by stage, with touchpoints and how each stage feels."
        actions={newJourneyButton}
      />
      {projectId && <ProjectSubnav projectId={projectId} active="journeys" />}

      {error ? (
        <ErrorState message={error} onRetry={load} />
      ) : list.length === 0 ? (
        <EmptyState
          icon={Map}
          title="No journeys yet"
          description="A journey map lays out the stages someone goes through, like awareness, sign-up and first use, with what they touch and how they feel at each one."
          action={lock ? <p className="m-0 text-[12px] text-fg-muted">{lock}</p> : newJourneyButton}
        />
      ) : (
        <div className="flex flex-wrap items-start gap-3.5">
          <Card aria-label="Journeys" className="flex-[1_1_240px] md:max-w-[280px]">
            <p className="m-0 border-b border-line-divider px-4 py-2.5 text-[12px] font-medium text-fg-muted">
              Journeys · <span className="font-mono">{list.length}</span>
            </p>
            <JourneyList
              journeys={list}
              selected={selected}
              lock={lock}
              onSelect={setSelected}
              onEdit={handleEditJourney}
              onDelete={handleDeleteJourney}
            />
          </Card>

          <div className="min-w-0 flex-[3_1_560px]">
            {selected ? (
              <Card aria-labelledby="journey-h" className="flex flex-col gap-4 p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 id="journey-h" className="m-0 text-[18px] font-semibold text-fg">{selected.name}</h2>
                      <Pill className="capitalize">{selected.journey_type}</Pill>
                    </div>
                    {selected.description && <p className="m-0 mt-1 text-[13px] text-fg-secondary">{selected.description}</p>}
                    <p className="m-0 mt-1 text-[12px] text-fg-muted">
                      <span className="font-mono">{selected.stages.length}</span> stage{selected.stages.length !== 1 ? 's' : ''}
                      {selected.updated_at && <> · updated {new Date(selected.updated_at).toLocaleDateString()}</>}
                    </p>
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => handleEditJourney(selected)}
                    disabled={!!lock}
                    title={lock ?? undefined}
                    icon={<Pencil size={13} />}
                  >
                    Edit
                  </Button>
                </div>

                <StageMap journey={selected} lock={lock} onStagesChange={handleStagesChange} />
              </Card>
            ) : (
              <EmptyState icon={Map} title="Pick a journey" description="Choose a journey on the left to see its stages." />
            )}
          </div>
        </div>
      )}

      <JourneyEditor
        isOpen={journeyEditorOpen}
        projectId={projectId ?? ''}
        initial={editingJourney}
        onClose={() => setJourneyEditorOpen(false)}
        onSaved={handleJourneySaved}
      />
    </Page>
  );
}

// ─── Shared Field helper ──────────────────────────────────────────────────────

function Field({ label, help, children }: { label: string; help?: string; children: React.ReactNode }) {
  return (
    <label className="flex flex-col gap-1">
      <span className="text-[12px] font-medium text-fg-secondary">{label}</span>
      {children}
      {help && <span className="text-[12px] text-fg-muted">{help}</span>}
    </label>
  );
}
