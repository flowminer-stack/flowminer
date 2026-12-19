import { X } from 'lucide-react';
import { Button, Select } from '@/components/ui';
import type { SimulationModification } from '@/types';

// ─── Modification Card ────────────────────────────────────────────────────────

type ModType = SimulationModification['type'];

const MOD_LABELS: Record<ModType, string> = {
  duration_scale: 'Scale duration',
  remove_activity: 'Remove activity',
  adjust_frequency: 'Adjust frequency',
};

interface ModCardProps {
  mod: SimulationModification;
  activities: string[];
  onChange: (mod: SimulationModification) => void;
  onDelete: () => void;
}

export default function ModificationCard({ mod, activities, onChange, onDelete }: ModCardProps) {
  const modTypes: ModType[] = ['duration_scale', 'remove_activity', 'adjust_frequency'];
  // Keep a chosen activity selectable even if it dropped out of the list.
  const activityOptions = (activities.includes(mod.activity) || !mod.activity ? activities : [mod.activity, ...activities]).map(
    (a) => ({ value: a, label: a }),
  );

  return (
    <div className="rounded-xl border border-line bg-surface-2 p-3">
      <div className="mb-2.5 flex items-center justify-between">
        <span className="text-[13px] font-medium text-fg-secondary">Modification</span>
        <Button variant="ghost" size="sm" iconOnly onClick={onDelete} aria-label="Remove modification" icon={<X size={14} />} />
      </div>

      <div className="mb-2.5 flex flex-col gap-2.5">
        <Select
          label="Type"
          size="sm"
          value={mod.type}
          onChange={(e) => {
            const t = e.target.value as ModType;
            onChange({ ...mod, type: t, value: t === 'remove_activity' ? 0 : t === 'duration_scale' ? 1.0 : 100 });
          }}
          options={modTypes.map((t) => ({ value: t, label: MOD_LABELS[t] }))}
        />
        <Select
          label="Activity"
          size="sm"
          value={mod.activity ?? ''}
          onChange={(e) => onChange({ ...mod, activity: e.target.value })}
          placeholder={activities.length === 0 ? 'No activities available' : 'Select activity…'}
          options={activityOptions}
        />
      </div>

      {/* Value input */}
      {mod.type !== 'remove_activity' && (
        <div>
          <label className="mb-1 block text-[12px] font-medium text-fg-secondary">
            {mod.type === 'duration_scale'
              ? `Scale factor: ${mod.value.toFixed(2)}x`
              : `Frequency: ${mod.value}%`}
          </label>
          <input
            type="range"
            min={mod.type === 'duration_scale' ? 0.1 : 0}
            max={mod.type === 'duration_scale' ? 3.0 : 100}
            step={mod.type === 'duration_scale' ? 0.05 : 1}
            value={mod.value}
            onChange={(e) => onChange({ ...mod, value: parseFloat(e.target.value) })}
            className="w-full accent-[rgb(var(--c-fg))]"
          />
          <div className="mt-0.5 flex justify-between text-[11px] text-fg-muted">
            <span>{mod.type === 'duration_scale' ? '0.1x' : '0%'}</span>
            <span>{mod.type === 'duration_scale' ? '3.0x' : '100%'}</span>
          </div>
          <p className="m-0 mt-1.5 text-[12px] text-fg-muted">
            {mod.type === 'duration_scale'
              ? 'Scales the time from this activity to the next event in each case.'
              : 'Keeps this share of the cases that go through the activity.'}
          </p>
        </div>
      )}

      {mod.type === 'remove_activity' && (
        <div className="rounded-lg bg-danger/10 px-2.5 py-1.5">
          <p className="m-0 text-[12px] text-danger">
            Removes this activity&apos;s events and the time from each one to the next event in the case.
          </p>
        </div>
      )}
    </div>
  );
}
