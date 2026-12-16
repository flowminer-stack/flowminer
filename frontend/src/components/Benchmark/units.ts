/** A duration unit that a whole column or chart axis shares. */
export interface DurationUnit {
  seconds: number;
  /** Short label after a number: "d", "h". */
  label: string;
  /** Word for a subtitle: "days". */
  long: string;
}

const UNITS: DurationUnit[] = [
  { seconds: 86400, label: 'd', long: 'days' },
  { seconds: 3600, label: 'h', long: 'hours' },
  { seconds: 60, label: 'min', long: 'minutes' },
  { seconds: 1, label: 's', long: 'seconds' },
];

/**
 * The largest unit in which the biggest value is still at least 2, so that
 * 6,180,000 seconds reads as 71.5 d rather than 1716.6 h.
 */
export function pickDurationUnit(valuesInSeconds: number[]): DurationUnit {
  const max = Math.max(0, ...valuesInSeconds.filter((v) => Number.isFinite(v)));
  return UNITS.find((u) => max >= 2 * u.seconds) ?? UNITS[UNITS.length - 1];
}

/** "71.5 d". One decimal under 100, none above. */
export function formatInUnit(seconds: number, unit: DurationUnit): string {
  if (!Number.isFinite(seconds)) return 'none';
  const v = seconds / unit.seconds;
  const text = v >= 100 ? Math.round(v).toLocaleString('en-US') : v.toFixed(1);
  return `${text} ${unit.label}`;
}
