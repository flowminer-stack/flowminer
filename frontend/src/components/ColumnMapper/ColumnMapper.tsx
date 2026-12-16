import { useMemo } from 'react';
import clsx from 'clsx';
import type { ColumnMappingKeys, RoleGuess, RoleKey } from '@/types';

// The column mapper from the ConnMap artboard. The connection flow and the
// file upload both use it: the left card picks a column for each role, the
// right card shows the log as FlowMiner will read it. It is controlled; the
// page owns the value and the footer with the next step.

export type MapperValue = Record<RoleKey, string>;

export const EMPTY_MAPPING: MapperValue = { case: '', activity: '', timestamp: '', resource: '', cost: '' };

const ROLES: { key: RoleKey; label: string; required: boolean; help: string }[] = [
  { key: 'case', label: 'Case ID', required: true, help: 'What one process run is about, e.g. an order.' },
  { key: 'activity', label: 'Activity', required: true, help: 'What happened, e.g. paid or shipped.' },
  { key: 'timestamp', label: 'Timestamp', required: true, help: 'When it happened.' },
  { key: 'resource', label: 'Resource', required: false, help: 'Who or what did it. Unlocks team analyses.' },
  { key: 'cost', label: 'Cost', required: false, help: 'Money per event. Unlocks ROI analyses.' },
];

const ROLE_KEY: Record<RoleKey, keyof ColumnMappingKeys> = {
  case: 'case_id_column',
  activity: 'activity_column',
  timestamp: 'timestamp_column',
  resource: 'resource_column',
  cost: 'cost_column',
};

/** Mapper value to the API's column_mapping keys. Empty roles are left out. */
export function toMappingKeys(value: MapperValue): ColumnMappingKeys {
  const out: ColumnMappingKeys = {};
  for (const r of ROLES) if (value[r.key]) out[ROLE_KEY[r.key]] = value[r.key];
  return out;
}

export function fromMappingKeys(m: ColumnMappingKeys | null | undefined): MapperValue {
  return {
    case: m?.case_id_column ?? '',
    activity: m?.activity_column ?? '',
    timestamp: m?.timestamp_column ?? '',
    resource: m?.resource_column ?? '',
    cost: m?.cost_column ?? '',
  };
}

/** The value the guesses suggest, keeping only columns that exist. */
export function valueFromGuesses(guesses: Partial<Record<RoleKey, RoleGuess>>, columns: string[]): MapperValue {
  const out = { ...EMPTY_MAPPING };
  for (const r of ROLES) {
    const col = guesses[r.key]?.column;
    if (col && columns.includes(col)) out[r.key] = col;
  }
  return out;
}

/** Why the mapping can't be used yet, or null when it can. */
export function mappingProblem(value: MapperValue): string | null {
  const missing = ROLES.filter((r) => r.required && !value[r.key]).map((r) => r.label);
  if (missing.length) {
    const list = missing.length === 1 ? missing[0] : `${missing.slice(0, -1).join(', ')} and ${missing[missing.length - 1]}`;
    return `Pick a column for ${list} to see the preview.`;
  }
  const req = ROLES.filter((r) => r.required);
  for (let i = 0; i < req.length; i++) {
    for (let j = i + 1; j < req.length; j++) {
      if (value[req[i].key] === value[req[j].key]) {
        return `${req[i].label} and ${req[j].label} can't use the same column.`;
      }
    }
  }
  return null;
}

export const MAPPING_NOTE_OK = 'Mapping is saved with this source and reused on every sync.';
export const MAPPING_NOTE_BAD = 'Case ID, activity and timestamp are needed.';

function pct(n: number) {
  return `${Math.round(n * 100)}%`;
}

function confidenceLine(guess: RoleGuess | undefined, current: string) {
  const guessed = guess?.column ?? '';
  if (current && current !== guessed) return { text: 'Changed by you', tone: 'changed' as const };
  if (!current) {
    return { text: guess?.reason && guess.level === 'none' ? guess.reason : 'Not mapped', tone: 'muted' as const };
  }
  if (!guess || guess.level === 'none') return { text: '', tone: 'muted' as const };
  if (guess.level === 'high') return { text: `High · ${pct(guess.confidence)}`, tone: 'high' as const };
  const reason = guess.reason ? `: ${guess.reason.replace(/\.$/, '').replace(/^./, (c) => c.toLowerCase())}` : '';
  return { text: `Review · ${pct(guess.confidence)}${reason}`, tone: 'review' as const };
}

function cell(v: unknown): string {
  if (v === null || v === undefined || v === '') return '—';
  return String(v);
}

export interface ColumnMapperProps {
  /** Column names in source order. */
  columns: string[];
  /** Sample rows keyed by column name. */
  rows: Record<string, unknown>[];
  value: MapperValue;
  onChange: (value: MapperValue) => void;
  /** Guessed roles with confidence, from the backend or guessRoles(). */
  guesses?: Partial<Record<RoleKey, RoleGuess>>;
  /** Extra columns to keep for filters (file upload only). */
  extras?: string[];
  onExtrasChange?: (cols: string[]) => void;
  /** Id prefix, so two mappers on one page don't clash. */
  idPrefix?: string;
}

export default function ColumnMapper({
  columns,
  rows,
  value,
  onChange,
  guesses = {},
  extras,
  onExtrasChange,
  idPrefix = 'map',
}: ColumnMapperProps) {
  const problem = mappingProblem(value);
  const mapped = ROLES.filter((r) => value[r.key]);

  const stats = useMemo(() => {
    if (problem) return null;
    const cases = new Set(rows.map((r) => String(r[value.case] ?? ''))).size;
    const acts = new Set(rows.map((r) => String(r[value.activity] ?? ''))).size;
    return `${cases.toLocaleString()} ${cases === 1 ? 'case' : 'cases'} · ${rows.length.toLocaleString()} events · ${acts.toLocaleString()} ${acts === 1 ? 'activity' : 'activities'} in the preview`;
  }, [problem, rows, value.case, value.activity]);

  const formatFound = useMemo(() => {
    if (!value.timestamp) return null;
    const v = rows.find((r) => r[value.timestamp] != null && r[value.timestamp] !== '')?.[value.timestamp];
    return v == null ? null : String(v);
  }, [rows, value.timestamp]);

  const used = new Set(Object.values(value).filter(Boolean));
  const extraChoices = columns.filter((c) => !used.has(c));

  return (
    <div className="flex flex-wrap items-start gap-3.5">
      <section
        aria-label="Column mapping"
        className="min-w-0 flex-[1_1_420px] rounded-[14px] border border-line bg-surface-2 px-5 pb-[18px] pt-2"
      >
        {ROLES.map((r) => {
          const id = `${idPrefix}-${r.key}`;
          const conf = confidenceLine(guesses[r.key], value[r.key]);
          return (
            <div
              key={r.key}
              className="grid grid-cols-1 items-center gap-x-3.5 gap-y-1.5 border-b border-line-divider py-3.5 sm:grid-cols-[minmax(0,1fr)_190px]"
            >
              <span className="flex flex-col gap-0.5">
                <span className="flex items-center gap-2">
                  <label htmlFor={id} className="text-[14.5px] font-semibold text-fg">
                    {r.label}
                  </label>
                  {r.required ? (
                    <span className="rounded-full bg-surface-4 px-[7px] py-px text-[11px] font-medium text-fg">Required</span>
                  ) : (
                    <span className="rounded-full border border-line px-[7px] py-px text-[11px] font-medium text-fg-muted">Optional</span>
                  )}
                </span>
                <span className="text-[12.5px] text-fg-muted">{r.help}</span>
              </span>
              <span className="flex flex-col items-stretch gap-[5px]">
                <select
                  id={id}
                  value={value[r.key]}
                  onChange={(e) => onChange({ ...value, [r.key]: e.target.value })}
                  aria-describedby={conf.text ? `${id}-conf` : undefined}
                  className="h-[38px] rounded-lg border border-line-strong bg-surface-2 px-2.5 font-mono text-[13px] text-fg focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                >
                  <option value="">— Not mapped —</option>
                  {columns.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
                {conf.text && (
                  <span
                    id={`${id}-conf`}
                    className={clsx(
                      'text-[11.5px] leading-[1.35]',
                      conf.tone === 'high' && 'text-success',
                      conf.tone === 'review' && 'rounded-md bg-warning/10 px-[7px] py-[3px] text-warning',
                      conf.tone === 'changed' && 'text-info',
                      conf.tone === 'muted' && 'text-fg-muted',
                    )}
                  >
                    {conf.text}
                  </span>
                )}
              </span>
            </div>
          );
        })}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pt-3.5 text-[13px]">
          <span className="text-fg-secondary">Times are read as written, with no time zone change.</span>
          {formatFound && (
            <span className="text-fg-muted">
              Format found: <span className="font-mono">{formatFound}</span>
            </span>
          )}
        </div>
        {onExtrasChange && extraChoices.length > 0 && (
          <fieldset className="mt-4 border-t border-line-divider pt-3.5">
            <legend className="sr-only">Other columns to keep</legend>
            <p className="m-0 text-[13px] font-medium text-fg">Other columns to keep</p>
            <p className="m-0 mt-0.5 text-[12.5px] text-fg-muted">Kept as case and event attributes for filters.</p>
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {extraChoices.map((c) => {
                const on = extras?.includes(c) ?? false;
                return (
                  <button
                    key={c}
                    type="button"
                    aria-pressed={on}
                    onClick={() => onExtrasChange(on ? (extras ?? []).filter((x) => x !== c) : [...(extras ?? []), c])}
                    className={clsx(
                      'h-7 rounded-full px-2.5 font-mono text-[12px] transition-colors',
                      on ? 'bg-ink text-ink-fg' : 'border border-line-strong bg-surface-2 text-fg-secondary hover:text-fg',
                    )}
                  >
                    {c}
                  </button>
                );
              })}
            </div>
          </fieldset>
        )}
      </section>

      <section
        aria-label="Preview"
        className="min-w-0 flex-[1_1_560px] overflow-hidden rounded-[14px] border border-line bg-surface-2"
      >
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1.5 border-b border-line-divider px-4 py-3.5">
          <h2 className="m-0 text-[15px] font-semibold text-fg">Your event log, as FlowMiner will read it</h2>
          {stats && <span className="text-[13px] text-fg-secondary">{stats}</span>}
        </div>
        {problem ? (
          <div className="px-5 py-7 text-[14px] leading-normal text-accent-strong" role="status">
            {problem}
          </div>
        ) : rows.length === 0 ? (
          <div className="px-5 py-7 text-[14px] text-fg-muted">No sample rows to show.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-separate border-spacing-0 text-[12.5px]">
              <thead>
                <tr className="bg-surface-1 text-left">
                  {mapped.map((r) => (
                    <th key={r.key} scope="col" className="whitespace-nowrap border-b border-line-divider px-3.5 py-[9px] font-semibold text-fg">
                      {r.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.slice(0, 20).map((row, i) => (
                  <tr key={i}>
                    {mapped.map((r) => (
                      <td key={r.key} className="whitespace-nowrap border-b border-line-divider px-3.5 py-[7px] font-mono text-fg-secondary">
                        {cell(row[value[r.key]])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

/** "Review" in the page lead, as the design writes it. */
export function ReviewWord() {
  return <b className="font-semibold text-warning">Review</b>;
}
