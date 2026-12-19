import { useEffect, useState } from 'react';
import clsx from 'clsx';
import { connectors as connectorsApi } from '@/api/client';
import type { Connector } from '@/types';
import { apiErrorMessage } from '@/utils/apiError';
import { SCHEDULE_NOTE, scheduleChoice, type ScheduleChoice } from './catalog';
import { useWriteLock } from '@/store/authStore';
import { LockNote, useLockProps } from '@/components/ui';

// Off / Daily / Hourly / Custom. Used on the sync summary (ConnSync) and in a
// source's schedule panel (ConnSources). Each pick is saved at once.

const CHOICES: { id: ScheduleChoice; label: string }[] = [
  { id: 'off', label: 'Off' },
  { id: 'daily', label: 'Daily' },
  { id: 'hourly', label: 'Hourly' },
  { id: 'custom', label: 'Custom' },
];

export function ScheduleChooser({
  connector,
  onSaved,
  variant,
}: {
  connector: Connector;
  onSaved: (c: Connector) => void;
  variant: 'fieldset' | 'inline';
}) {
  const writeLock = useWriteLock();
  const pillLock = useLockProps(writeLock);
  const saveLock = useLockProps(writeLock);
  const [choice, setChoice] = useState<ScheduleChoice>(scheduleChoice(connector.schedule));
  const [custom, setCustom] = useState(choice === 'custom' ? connector.schedule ?? '' : '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setChoice(scheduleChoice(connector.schedule));
  }, [connector.schedule]);

  const save = async (schedule: string | null) => {
    setSaving(true);
    setError(null);
    try {
      onSaved(await connectorsApi.update(connector.id, { schedule }));
    } catch (e) {
      setError(apiErrorMessage(e, 'Could not change the schedule.'));
      setChoice(scheduleChoice(connector.schedule));
    } finally {
      setSaving(false);
    }
  };

  const pick = (c: ScheduleChoice) => {
    setChoice(c);
    if (c === 'off') void save(null);
    else if (c === 'daily' || c === 'hourly') void save(c);
  };

  const pills = (
    <div role="radiogroup" aria-label="Sync schedule" className="flex flex-wrap gap-2">
      {CHOICES.map((c) => {
        const on = c.id === choice;
        return (
          <button
            key={c.id}
            type="button"
            role="radio"
            aria-checked={on}
            disabled={saving}
            {...pillLock.props}
            onClick={() => pick(c.id)}
            className={clsx(
              'rounded-full border transition-colors disabled:opacity-60 aria-disabled:opacity-60',
              variant === 'fieldset' ? 'h-9 px-4 text-[13.5px]' : 'h-[30px] px-3 text-[12.5px]',
              on ? 'border-ink bg-ink font-medium text-ink-fg' : 'border-line-strong bg-surface-2 text-fg hover:bg-surface-3',
            )}
          >
            {c.label}
          </button>
        );
      })}
      {pillLock.description}
    </div>
  );

  const customRow = choice === 'custom' && (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (custom.trim()) void save(custom.trim());
      }}
    >
      <label htmlFor={`sched-${connector.id}`} className="sr-only">
        Custom schedule
      </label>
      <input
        id={`sched-${connector.id}`}
        type="text"
        value={custom}
        onChange={(e) => setCustom(e.target.value)}
        placeholder="0 6 * * 1-5"
        className="h-[30px] w-44 rounded-lg border border-line-strong bg-surface-2 px-2.5 font-mono text-[12.5px] text-fg placeholder:text-fg-faint"
      />
      <button
        type="submit"
        disabled={!custom.trim() || saving}
        {...saveLock.props}
        className="h-[30px] rounded-lg border border-line-strong bg-surface-2 px-3 text-[12.5px] font-medium text-fg hover:bg-surface-3 disabled:opacity-50 aria-disabled:opacity-50"
      >
        Save
        {saveLock.description}
      </button>
    </form>
  );

  const note = (
    <>
      <span className="text-[12.5px] text-fg-muted">
        {saving ? 'Saving…' : choice === 'off' && variant === 'inline' ? 'Sync by hand only.' : SCHEDULE_NOTE[choice]}
      </span>
      <LockNote reason={writeLock} className="text-[12.5px]" />
    </>
  );

  if (variant === 'fieldset') {
    return (
      <fieldset className="m-0 flex flex-col gap-2.5 rounded-xl border border-line p-4">
        <legend className="px-1.5 text-[14px] font-semibold">Keep it up to date?</legend>
        {pills}
        {customRow}
        {note}
        {error && <span className="text-[12.5px] text-accent-strong">{error}</span>}
      </fieldset>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <span className="text-[13px] font-semibold">Sync</span>
      {pills}
      {customRow}
      {note}
      {error && <span className="w-full text-[12.5px] text-accent-strong">{error}</span>}
    </div>
  );
}
